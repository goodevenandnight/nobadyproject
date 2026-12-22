"""P2 测试辅助：构造项目/任务/笔记/资料与测试用 job。"""

import json
import uuid
from typing import Any

from httpx import AsyncClient

from app.db import get_session_factory
from app.models import Blob, Job, JobArtifact


async def create_project(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"name": f"项目-{uuid.uuid4().hex[:8]}", "type": "firmware"}
    payload.update(overrides)
    response = await client.post("/api/v1/work/projects", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def create_item(client: AsyncClient, project_id: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"title": f"任务-{uuid.uuid4().hex[:8]}"}
    payload.update(overrides)
    response = await client.post(f"/api/v1/work/projects/{project_id}/items", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def upload_asset(
    client: AsyncClient,
    *,
    title: str | None = None,
    content: bytes | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    unique = uuid.uuid4().hex[:8]
    data: dict[str, str] = {"title": title or f"资料-{unique}"}
    if tags is not None:
        data["tags"] = json.dumps(tags)
    response = await client.post(
        "/api/v1/assets",
        data=data,
        files={"file": (f"{unique}.txt", content or f"内容 {unique}".encode(), "text/plain")},
    )
    assert response.status_code == 201, response.text
    return response.json()["asset"]


async def create_note(
    client: AsyncClient,
    *,
    title: str | None = None,
    body_md: str = "",
    tags: list[str] | None = None,
    folder: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "title": title or f"笔记-{uuid.uuid4().hex[:8]}",
        "body_md": body_md,
    }
    if tags is not None:
        payload["tags"] = tags
    if folder is not None:
        payload["folder"] = folder
    response = await client.post("/api/v1/kb/notes", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def create_job(*, module: str = "tool", tool_name: str = "hash") -> uuid.UUID:
    async with get_session_factory()() as session:
        job = Job(tool_name=tool_name, module=module, params={})
        session.add(job)
        await session.commit()
        return job.id


async def create_artifact(*, module: str = "tool") -> tuple[uuid.UUID, uuid.UUID]:
    """构造一条 job + artifact 记录，返回 (job_id, artifact_id)。"""
    async with get_session_factory()() as session:
        job = Job(tool_name="hash", module=module, params={})
        blob = Blob(
            sha256=uuid.uuid4().hex,
            size=16,
            mime="application/json",
            storage_key=f"test/{uuid.uuid4().hex}",
        )
        session.add_all([job, blob])
        await session.flush()
        artifact = JobArtifact(job_id=job.id, blob_id=blob.id, name="result.json")
        session.add(artifact)
        await session.commit()
        return job.id, artifact.id


async def create_post(
    client: AsyncClient,
    *,
    title: str | None = None,
    body_md: str = "",
    slug: str | None = None,
    summary: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "title": title or f"Post {uuid.uuid4().hex[:8]}",
        "body_md": body_md,
    }
    if slug is not None:
        payload["slug"] = slug
    if summary is not None:
        payload["summary"] = summary
    if tags is not None:
        payload["tags"] = tags
    response = await client.post("/api/v1/blog/posts", json=payload)
    assert response.status_code == 201, response.text
    return response.json()
