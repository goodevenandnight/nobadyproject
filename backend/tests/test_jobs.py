import hashlib
import json

from httpx import AsyncClient

from app import worker


async def _drain_worker() -> None:
    """把当前所有排队任务跑完（local 执行器，真实执行 runners/hash）。"""
    while await worker.run_once("test-worker"):
        pass


async def test_hash_job_end_to_end(authed_client: AsyncClient) -> None:
    content = b"nobady p0 closed loop\n"
    expected_sha256 = hashlib.sha256(content).hexdigest()

    created = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "hash", "params": json.dumps({"algorithms": "all"})},
        files={"file": ("hello.txt", content, "text/plain")},
    )
    assert created.status_code == 202, created.text
    job_id = created.json()["job_id"]
    assert created.json()["status"] == "queued"

    await _drain_worker()

    detail = await authed_client.get(f"/api/v1/jobs/{job_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "succeeded", body
    assert body["inputs"][0]["sha256"] == expected_sha256

    artifact_names = {artifact["name"] for artifact in body["artifacts"]}
    assert artifact_names == {"result.json", "hashes.txt"}

    result_artifact = next(a for a in body["artifacts"] if a["name"] == "result.json")
    download = await authed_client.get(result_artifact["download_url"])
    assert download.status_code == 200
    result = json.loads(download.content)
    assert result["hashes"]["sha256"] == expected_sha256
    assert result["size"] == len(content)

    events = await authed_client.get(f"/api/v1/jobs/{job_id}/events/history")
    assert events.status_code == 200
    messages = [event["message"] for event in events.json()]
    assert any("开始执行工具 hash" in message for message in messages)
    assert any("任务完成" in message for message in messages)


async def test_hash_job_single_algorithm(authed_client: AsyncClient) -> None:
    created = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "hash", "params": json.dumps({"algorithms": "md5"})},
        files={"file": ("a.bin", b"abc", "application/octet-stream")},
    )
    assert created.status_code == 202
    job_id = created.json()["job_id"]
    await _drain_worker()

    detail = (await authed_client.get(f"/api/v1/jobs/{job_id}")).json()
    assert detail["status"] == "succeeded"
    result_artifact = next(a for a in detail["artifacts"] if a["name"] == "result.json")
    result = json.loads((await authed_client.get(result_artifact["download_url"])).content)
    assert result["hashes"] == {"md5": "900150983cd24fb0d6963f7d28e17f72"}


async def test_job_rejects_invalid_params(authed_client: AsyncClient) -> None:
    response = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "hash", "params": json.dumps({"algorithms": "sha512"})},
        files={"file": ("x.txt", b"x", "text/plain")},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_params"


async def test_job_unknown_tool(authed_client: AsyncClient) -> None:
    response = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "not-exists"},
        files={"file": ("x.txt", b"x", "text/plain")},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "tool_not_found"


async def test_cancel_queued_job(authed_client: AsyncClient) -> None:
    created = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "hash"},
        files={"file": ("cancel.txt", b"cancel me", "text/plain")},
    )
    job_id = created.json()["job_id"]

    canceled = await authed_client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert canceled.status_code == 200
    assert canceled.json()["status"] == "canceled"

    detail = (await authed_client.get(f"/api/v1/jobs/{job_id}")).json()
    assert detail["status"] == "canceled"


async def test_job_list_and_sse_done(authed_client: AsyncClient) -> None:
    listed = await authed_client.get("/api/v1/jobs", params={"limit": 5})
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["total"] >= 1
    assert len(payload["items"]) <= 5

    job_id = payload["items"][0]["id"]
    async with authed_client.stream("GET", f"/api/v1/jobs/{job_id}/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        chunks: list[str] = []
        async for line in response.aiter_lines():
            chunks.append(line)
            if "event: done" in line:
                break
    assert any(line.startswith("event: log") for line in chunks)
    assert any(line.startswith("event: done") for line in chunks)
