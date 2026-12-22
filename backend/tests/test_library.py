"""资料库：上传去重、检索/标签、产物归档。"""

import hashlib
import json

from httpx import AsyncClient
from sqlalchemy import func, select

from app import worker
from app.db import get_session_factory
from app.models import Blob


async def _drain_worker() -> None:
    while await worker.run_once("test-worker"):
        pass


async def _succeeded_hash_job(client: AsyncClient, content: bytes) -> dict[str, object]:
    created = await client.post(
        "/api/v1/jobs",
        data={"tool_name": "hash", "params": json.dumps({"algorithms": "all"})},
        files={"file": ("archive.txt", content, "text/plain")},
    )
    assert created.status_code == 202, created.text
    await _drain_worker()
    detail = await client.get(f"/api/v1/jobs/{created.json()['job_id']}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["status"] == "succeeded", payload
    return payload


async def _upload(
    client: AsyncClient,
    *,
    name: str,
    content: bytes,
    title: str,
    tags: list[str] | None = None,
    mime: str = "text/plain",
) -> dict[str, object]:
    data = {"title": title}
    if tags is not None:
        data["tags"] = json.dumps(tags)
    response = await client.post(
        "/api/v1/assets",
        data=data,
        files={"file": (name, content, mime)},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_upload_dedup_blob_and_search(authed_client: AsyncClient) -> None:
    content = b"P1 library dedup content\n"
    digest = hashlib.sha256(content).hexdigest()

    first = await _upload(
        authed_client, name="note.txt", content=content, title="P1 去重笔记", tags=["测试", "P1"]
    )
    assert first["deduplicated"] is False
    asset = first["asset"]
    assert asset["sha256"] == digest
    assert set(asset["tags"]) == {"测试", "P1"}

    second = await _upload(
        authed_client, name="note.txt", content=content, title="P1 去重笔记", tags=["测试"]
    )
    assert second["deduplicated"] is True
    assert second["asset"]["id"] == asset["id"]

    # 同内容不同标题：允许建新条目，但底层 blob 只有一份
    third = await _upload(authed_client, name="copy.txt", content=content, title="P1 副本")
    assert third["asset"]["id"] != asset["id"]
    assert third["asset"]["sha256"] == digest

    async with get_session_factory()() as session:
        blob_count = await session.scalar(
            select(func.count()).select_from(Blob).where(Blob.sha256 == digest)
        )
    assert blob_count == 1

    searched = await authed_client.get("/api/v1/assets", params={"q": "去重"})
    assert searched.status_code == 200
    body = searched.json()
    assert body["total"] >= 1
    assert any(item["id"] == asset["id"] for item in body["items"])

    by_tag = await authed_client.get("/api/v1/assets", params={"tag": "测试"})
    assert by_tag.status_code == 200
    assert {item["id"] for item in by_tag.json()["items"]} == {asset["id"]}

    tags = await authed_client.get("/api/v1/tags")
    assert tags.status_code == 200
    tag_counts = {row["name"]: row["count"] for row in tags.json()}
    assert tag_counts["测试"] >= 1


async def test_asset_detail_tags_preview_and_download(authed_client: AsyncClient) -> None:
    content = "第一行\n第二行\n".encode()
    uploaded = await _upload(
        authed_client, name="readme.md", content=content, title="P1 预览", tags=["旧的"]
    )
    asset_id = uploaded["asset"]["id"]

    updated = await authed_client.put(
        f"/api/v1/assets/{asset_id}/tags", json={"tags": ["新标签", "P1"]}
    )
    assert updated.status_code == 200, updated.text
    assert set(updated.json()["tags"]) == {"新标签", "P1"}

    detail = await authed_client.get(f"/api/v1/assets/{asset_id}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["title"] == "P1 预览"
    assert payload["sha256"] == hashlib.sha256(content).hexdigest()
    assert set(payload["tags"]) == {"新标签", "P1"}
    assert payload["preview_url"].endswith(f"/assets/{asset_id}/preview")

    # 移除标签后，零计数标签不再出现在筛选项中
    pruned = await authed_client.put(f"/api/v1/assets/{asset_id}/tags", json={"tags": ["P1"]})
    assert pruned.status_code == 200
    tag_rows = await authed_client.get("/api/v1/tags")
    assert "新标签" not in {row["name"] for row in tag_rows.json()}
    assert "旧的" not in {row["name"] for row in tag_rows.json()}

    preview = await authed_client.get(f"/api/v1/assets/{asset_id}/preview")
    assert preview.status_code == 200
    assert preview.content == content
    assert preview.headers["content-disposition"].startswith("inline")

    download = await authed_client.get(f"/api/v1/assets/{asset_id}/download")
    assert download.status_code == 200
    assert download.content == content

    binary = await _upload(
        authed_client,
        name="blob.bin",
        content=b"\x00\x01\x02",
        title="P1 二进制",
        mime="application/octet-stream",
    )
    unsupported = await authed_client.get(f"/api/v1/assets/{binary['asset']['id']}/preview")
    assert unsupported.status_code == 415
    assert unsupported.json()["error"]["code"] == "preview_not_supported"


async def test_archive_job_artifacts_is_idempotent(authed_client: AsyncClient) -> None:
    job = await _succeeded_hash_job(authed_client, b"archive me\n")
    job_id = job["id"]
    artifacts = await authed_client.get(f"/api/v1/jobs/{job_id}/artifacts")
    assert artifacts.status_code == 200
    artifact_list = artifacts.json()
    assert {item["name"] for item in artifact_list} == {"result.json", "hashes.txt"}
    result_artifact = next(item for item in artifact_list if item["name"] == "result.json")

    archived = await authed_client.post(
        f"/api/v1/jobs/{job_id}/archive",
        json={"artifact_ids": [result_artifact["id"]], "tags": ["归档"]},
    )
    assert archived.status_code == 200, archived.text
    payload = archived.json()
    assert payload["created"] == 1
    assert payload["deduplicated"] == 0
    asset = payload["assets"][0]
    assert asset["source_type"] == "archive"
    assert asset["source_job_id"] == job_id
    assert asset["sha256"] == result_artifact["sha256"]
    assert asset["tags"] == ["归档"]

    by_job = await authed_client.get("/api/v1/assets", params={"source_job_id": job_id})
    assert by_job.status_code == 200
    assert by_job.json()["total"] == 1
    assert by_job.json()["items"][0]["id"] == asset["id"]

    again = await authed_client.post(
        f"/api/v1/jobs/{job_id}/archive",
        json={"artifact_ids": [result_artifact["id"]]},
    )
    assert again.status_code == 200
    assert again.json()["created"] == 0
    assert again.json()["deduplicated"] == 1
    assert again.json()["assets"][0]["id"] == asset["id"]

    queued = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "hash"},
        files={"file": ("queued.txt", b"queued", "text/plain")},
    )
    queued_id = queued.json()["job_id"]
    rejected = await authed_client.post(f"/api/v1/jobs/{queued_id}/archive", json={})
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "job_not_archivable"

    await authed_client.post(f"/api/v1/jobs/{queued_id}/cancel")


async def test_archive_rejects_foreign_artifact(authed_client: AsyncClient) -> None:
    job = await _succeeded_hash_job(authed_client, b"first job\n")
    other = await _succeeded_hash_job(authed_client, b"second job\n")
    other_artifacts = (await authed_client.get(f"/api/v1/jobs/{other['id']}/artifacts")).json()

    response = await authed_client.post(
        f"/api/v1/jobs/{job['id']}/archive",
        json={"artifact_ids": [other_artifacts[0]["id"]]},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "artifact_not_found"


async def test_upload_empty_and_oversize(authed_client: AsyncClient, monkeypatch) -> None:
    empty = await authed_client.post(
        "/api/v1/assets", files={"file": ("empty.txt", b"", "text/plain")}
    )
    assert empty.status_code == 400
    assert empty.json()["error"]["code"] == "invalid_params"

    from app.api import assets as assets_api
    from app.config import get_settings

    monkeypatch.setattr(
        assets_api,
        "get_settings",
        lambda: get_settings().model_copy(update={"max_upload_bytes": 10}),
    )
    oversized = await authed_client.post(
        "/api/v1/assets",
        files={"file": ("big.bin", b"x" * 20, "application/octet-stream")},
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "payload_too_large"


async def test_job_oversize_and_manifest_accept(authed_client: AsyncClient, monkeypatch) -> None:
    rejected = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "convert-document", "params": json.dumps({"target": "pdf"})},
        files={"file": ("image.png", b"not-an-image", "image/png")},
    )
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "invalid_params"

    from app.api import jobs as jobs_api
    from app.config import get_settings

    monkeypatch.setattr(
        jobs_api,
        "get_settings",
        lambda: get_settings().model_copy(update={"max_upload_bytes": 10}),
    )
    oversized = await authed_client.post(
        "/api/v1/jobs",
        data={"tool_name": "hash"},
        files={"file": ("big.txt", b"x" * 20, "text/plain")},
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "payload_too_large"
