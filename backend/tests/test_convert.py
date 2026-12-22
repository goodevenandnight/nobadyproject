"""文件转换工具：真实执行 runner-convert（宿主机需 pandoc / libreoffice）。"""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from httpx import AsyncClient

from app import worker

HAS_PANDOC = shutil.which("pandoc") is not None
HAS_SOFFICE = shutil.which("soffice") is not None or shutil.which("libreoffice") is not None


async def _drain_worker() -> None:
    while await worker.run_once("test-worker"):
        pass


async def _run_convert(client: AsyncClient, name: str, content: bytes, target: str) -> dict:
    created = await client.post(
        "/api/v1/jobs",
        data={"tool_name": "convert-document", "params": json.dumps({"target": target})},
        files={"file": (name, content, "application/octet-stream")},
    )
    assert created.status_code == 202, created.text
    await _drain_worker()
    detail = await client.get(f"/api/v1/jobs/{created.json()['job_id']}")
    assert detail.status_code == 200
    return detail.json()


@pytest.mark.skipif(not HAS_PANDOC, reason="宿主机未安装 pandoc")
async def test_convert_markdown_to_html(authed_client: AsyncClient) -> None:
    detail = await _run_convert(
        authed_client, "convert.md", "# 转换测试\n\n中文段落\n".encode(), "html"
    )
    assert detail["status"] == "succeeded", detail
    artifact_names = [artifact["name"] for artifact in detail["artifacts"]]
    assert "convert.html" in artifact_names

    artifact = next(a for a in detail["artifacts"] if a["name"] == "convert.html")
    download = await authed_client.get(artifact["download_url"])
    assert download.status_code == 200
    assert "转换测试" in download.content.decode("utf-8")


@pytest.mark.skipif(not (HAS_PANDOC and HAS_SOFFICE), reason="宿主机缺少 pandoc 或 libreoffice")
async def test_convert_docx_to_pdf(authed_client: AsyncClient) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        md = Path(tmp) / "source.md"
        docx = Path(tmp) / "source.docx"
        md.write_text("# P1 文档转换\n\n这是 docx 转 PDF 的验证内容。\n", encoding="utf-8")
        subprocess.run(
            [str(shutil.which("pandoc")), str(md), "-o", str(docx)],
            check=True,
            capture_output=True,
        )
        detail = await _run_convert(authed_client, "source.docx", docx.read_bytes(), "pdf")

    assert detail["status"] == "succeeded", detail
    artifact = next(a for a in detail["artifacts"] if a["name"].endswith(".pdf"))
    download = await authed_client.get(artifact["download_url"])
    assert download.status_code == 200
    assert download.content.startswith(b"%PDF")
    assert len(download.content) > 1000
