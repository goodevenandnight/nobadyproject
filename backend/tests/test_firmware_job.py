"""固件提取工具的任务端到端、manifest 与契约测试（local 执行器）。"""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from httpx import AsyncClient

from app import worker
from tests.firmware_samples import initramfs_gzip, zip_archive


async def _drain_worker() -> None:
    while await worker.run_once("test-worker"):
        pass


async def _submit(
    client: AsyncClient,
    filename: str,
    content: bytes,
    params: dict[str, Any] | None = None,
) -> dict:
    created = await client.post(
        "/api/v1/jobs",
        data={
            "tool_name": "firmware-extract",
            "params": json.dumps(params or {}),
        },
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert created.status_code == 202, created.text
    await _drain_worker()
    detail = await client.get(f"/api/v1/jobs/{created.json()['job_id']}")
    assert detail.status_code == 200
    return detail.json()


def _artifact(detail: dict, name: str) -> dict:
    artifact = next((item for item in detail["artifacts"] if item["name"] == name), None)
    assert artifact is not None, detail["artifacts"]
    return artifact


async def test_firmware_tool_manifest(authed_client: AsyncClient) -> None:
    response = await authed_client.get("/api/v1/tools")
    assert response.status_code == 200
    tools = {tool["name"]: tool for tool in response.json()}
    assert "firmware-extract" in tools
    tool = tools["firmware-extract"]
    assert tool["category"] == "toolbox"
    assert tool["network"] == "none"
    assert tool["inputs"][0]["max_size"] == 104857600
    assert tool["params"]["properties"]["depth"]["default"] == 4
    assert tool["params"]["properties"]["package_bytes"]["default"] == 67108864
    assert {output["name"] for output in tool["outputs"]} == {
        "report",
        "package",
        "summary",
    }


async def test_firmware_job_end_to_end(authed_client: AsyncClient) -> None:
    detail = await _submit(authed_client, "initramfs.cpio.gz", initramfs_gzip())

    assert detail["status"] == "succeeded", detail
    assert detail["inputs"][0]["filename"] == "initramfs.cpio.gz"
    assert {artifact["name"] for artifact in detail["artifacts"]} == {
        "report.json",
        "summary.txt",
        "extracted.zip",
    }

    report_artifact = _artifact(detail, "report.json")
    report_response = await authed_client.get(report_artifact["download_url"])
    assert report_response.status_code == 200
    report = report_response.json()
    assert report["status"] == "succeeded"
    assert report["input"]["format"] == "gzip"
    paths = {node["path"] for node in report["tree"]}
    assert "initramfs.cpio.d/rootfs/etc/passwd" in paths
    assert report["stats"]["packaged_files"] >= 2

    package_artifact = _artifact(detail, "extracted.zip")
    package_response = await authed_client.get(package_artifact["download_url"])
    assert package_response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(package_response.content)) as archive:
        names = set(archive.namelist())
    assert "initramfs.cpio.d/rootfs/etc/passwd" in names

    summary_artifact = _artifact(detail, "summary.txt")
    summary = await authed_client.get(summary_artifact["download_url"])
    assert summary.status_code == 200
    assert "固件提取报告" in summary.text

    events = await authed_client.get(f"/api/v1/jobs/{detail['id']}/events/history")
    messages = [event["message"] for event in events.json()]
    assert any("开始执行工具 firmware-extract" in message for message in messages)
    assert any("任务完成" in message for message in messages)
    assert any("[extract]" in message for message in messages)


async def test_firmware_job_skips_path_traversal(authed_client: AsyncClient) -> None:
    content = zip_archive([("../../evil.txt", b"pwned"), ("safe/ok.txt", b"ok")])
    detail = await _submit(authed_client, "evil.zip", content)

    assert detail["status"] == "succeeded", detail
    report_artifact = _artifact(detail, "report.json")
    report = (await authed_client.get(report_artifact["download_url"])).json()
    assert any(warning["code"] == "unsafe_path" for warning in report["warnings"])
    package = await authed_client.get(_artifact(detail, "extracted.zip")["download_url"])
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        names = archive.namelist()
    assert names == ["evil.zip.d/safe/ok.txt"]


async def test_firmware_job_corrupt_input_fails(authed_client: AsyncClient) -> None:
    detail = await _submit(authed_client, "corrupt.gz", b"\x1f\x8b\x08\x00" + b"\x00" * 32)

    assert detail["status"] == "failed", detail
    assert detail["error_code"] == "tool_failed"
    assert "解压失败" in (detail["error_message"] or "")
    assert detail["artifacts"] == []


async def test_firmware_job_unknown_format_is_partial(authed_client: AsyncClient) -> None:
    detail = await _submit(authed_client, "random.bin", b"not a known firmware image")

    assert detail["status"] == "succeeded", detail
    report = (await authed_client.get(_artifact(detail, "report.json")["download_url"])).json()
    assert report["status"] == "partial"
    assert any(warning["code"] == "unknown_format" for warning in report["warnings"])
    package = await authed_client.get(_artifact(detail, "extracted.zip")["download_url"])
    with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
        assert archive.namelist() == []


async def test_firmware_job_rejects_invalid_params(authed_client: AsyncClient) -> None:
    response = await authed_client.post(
        "/api/v1/jobs",
        data={
            "tool_name": "firmware-extract",
            "params": json.dumps({"depth": 0}),
        },
        files={"file": ("x.bin", b"x", "application/octet-stream")},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_params"
