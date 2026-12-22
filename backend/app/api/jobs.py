"""任务接口：创建 / 列表 / 详情 / 事件流（SSE）/ 取消。"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.assets import asset_out
from app.config import get_settings
from app.db import get_session, get_session_factory
from app.deps import Principal, get_current_principal
from app.errors import BadRequestError, NotFoundError, PayloadTooLargeError
from app.models import Job, JobEvent, JobStatus
from app.schemas import (
    ArchiveRequest,
    ArchiveResultOut,
    ArtifactOut,
    EventOut,
    JobCreatedOut,
    JobDetailOut,
    JobInputOut,
    JobListOut,
    JobOut,
)
from app.services import jobs as job_service
from app.services import library as library_service
from app.services.events import EventBus, get_event_bus
from app.services.manifest import ToolParamError, apply_params
from app.services.storage import get_storage

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("", response_model=JobCreatedOut, status_code=202)
async def create_job(
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    tool_name: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    params: Annotated[str, Form()] = "{}",
) -> JobCreatedOut:
    settings = get_settings()
    manifest = await job_service.get_manifest(session, tool_name)

    try:
        raw_params: Any = json.loads(params or "{}")
    except json.JSONDecodeError as exc:
        raise BadRequestError("invalid_params", "params 必须是合法 JSON") from exc
    if not isinstance(raw_params, dict):
        raise BadRequestError("invalid_params", "params 必须是 JSON 对象")
    try:
        parsed_params = apply_params(manifest, raw_params)
    except ToolParamError as exc:
        raise BadRequestError("invalid_params", str(exc), details=exc.details) from exc

    if not manifest.accepts_mime(file.content_type):
        raise BadRequestError(
            "invalid_params",
            f"文件类型不在工具允许范围内: {file.content_type or '未知'}",
            details={"accept": manifest.inputs[0].accept},
        )

    limit = manifest.max_input_bytes(settings.max_upload_bytes)
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise PayloadTooLargeError(
            f"文件超过该工具上限（{limit} 字节）",
            details={"limit": limit},
        )

    job = await job_service.create_job(
        session,
        manifest=manifest,
        params=parsed_params,
        filename=file.filename or "",
        content=content,
        content_type=file.content_type or "",
        actor=principal.username,
        storage=get_storage(),
        bus=get_event_bus(),
        max_upload_bytes=settings.max_upload_bytes,
    )
    return JobCreatedOut(job_id=job.id, status=job.status)


@router.get("", response_model=JobListOut)
async def list_jobs(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[
        str | None, Query(pattern="^(queued|running|succeeded|failed|canceled|timeout)$")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListOut:
    rows, total = await job_service.list_jobs(session, status=status, limit=limit, offset=offset)
    return JobListOut(items=[JobOut.model_validate(row) for row in rows], total=total)


@router.get("/{job_id}", response_model=JobDetailOut)
async def get_job(
    job_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JobDetailOut:
    settings = get_settings()
    job = await job_service.get_job(session, job_id)
    inputs = await job_service.job_inputs(session, job_id)
    artifacts = await job_service.job_artifacts(session, job_id)
    return JobDetailOut(
        **JobOut.model_validate(job).model_dump(),
        params=job.params,
        inputs=[
            JobInputOut(
                filename=job_input.filename,
                role=job_input.role,
                size=blob.size,
                sha256=blob.sha256,
            )
            for job_input, blob in inputs
        ],
        artifacts=[
            ArtifactOut(
                id=artifact.id,
                name=artifact.name,
                kind=artifact.kind,
                size=blob.size,
                sha256=blob.sha256,
                mime=blob.mime,
                download_url=f"{settings.api_prefix}/artifacts/{artifact.id}/download",
            )
            for artifact, blob in artifacts
        ],
    )


@router.get("/{job_id}/artifacts", response_model=list[ArtifactOut])
async def list_job_artifacts(
    job_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ArtifactOut]:
    settings = get_settings()
    await job_service.get_job(session, job_id)
    rows = await job_service.job_artifacts(session, job_id)
    return [
        ArtifactOut(
            id=artifact.id,
            name=artifact.name,
            kind=artifact.kind,
            size=blob.size,
            sha256=blob.sha256,
            mime=blob.mime,
            download_url=f"{settings.api_prefix}/artifacts/{artifact.id}/download",
        )
        for artifact, blob in rows
    ]


@router.post("/{job_id}/archive", response_model=ArchiveResultOut)
async def archive_job(
    job_id: uuid.UUID,
    payload: ArchiveRequest,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ArchiveResultOut:
    settings = get_settings()
    job = await job_service.get_job(session, job_id)
    assets, created, deduplicated = await library_service.archive_job_artifacts(
        session,
        job,
        artifact_ids=payload.artifact_ids,
        title=payload.title,
        tags=payload.tags,
        actor=principal.username,
    )
    tag_map = await library_service.tags_for_assets(session, [asset.id for asset, _ in assets])
    return ArchiveResultOut(
        assets=[asset_out(settings, asset, blob, tag_map[asset.id]) for asset, blob in assets],
        created=created,
        deduplicated=deduplicated,
    )


def _sse(event: str, payload: dict[str, Any], event_id: int | None = None) -> str:
    lines = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(payload, ensure_ascii=False)}")
    return "\n".join(lines) + "\n\n"


def _event_payload(event: JobEvent) -> dict[str, Any]:
    return EventOut.model_validate(event).model_dump(mode="json")


@router.get("/{job_id}/events")
async def stream_events(
    job_id: uuid.UUID,
    request: Request,
    _: Annotated[Principal, Depends(get_current_principal)],
    cursor: Annotated[int, Query(ge=0)] = 0,
) -> StreamingResponse:
    factory = get_session_factory()
    bus: EventBus = get_event_bus()

    # 先确认任务存在，避免对无效 id 建立长连接
    async with factory() as session:
        exists = await session.scalar(select(Job.id).where(Job.id == job_id))
    if exists is None:
        raise NotFoundError("job_not_found", f"任务不存在: {job_id}")

    async def _stream() -> AsyncIterator[str]:
        last = cursor
        async with bus.subscription(job_id) as wait:
            while True:
                if await request.is_disconnected():
                    return
                async with factory() as session:
                    events = (
                        (
                            await session.execute(
                                select(JobEvent)
                                .where(JobEvent.job_id == job_id, JobEvent.id > last)
                                .order_by(JobEvent.id)
                                .limit(200)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    status = await session.scalar(select(Job.status).where(Job.id == job_id))
                if status is None:
                    yield _sse("error", {"code": "job_not_found", "message": "任务已不存在"})
                    return
                for event in events:
                    last = event.id
                    yield _sse("log", _event_payload(event), event_id=event.id)
                if status in JobStatus.terminal() and not events:
                    yield _sse("done", {"status": status})
                    return
                if not events:
                    await wait(0.8)

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{job_id}/cancel", response_model=JobOut)
async def cancel_job(
    job_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Job:
    return await job_service.cancel_job(
        session, job_id, actor=principal.username, bus=get_event_bus()
    )


@router.get("/{job_id}/events/history", response_model=list[EventOut])
async def events_history(
    job_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[EventOut]:
    await job_service.get_job(session, job_id)
    rows = (
        (
            await session.execute(
                select(JobEvent)
                .where(JobEvent.job_id == job_id, JobEvent.id > cursor)
                .order_by(JobEvent.id)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [EventOut.model_validate(row) for row in rows]
