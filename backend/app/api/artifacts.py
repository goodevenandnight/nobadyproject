"""产物下载：S3 走短期签名 URL，本地存储直接流式返回。"""

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import Principal, get_current_principal
from app.errors import NotFoundError
from app.models import Blob, JobArtifact
from app.services.storage import get_storage

router = APIRouter(prefix="/artifacts", tags=["artifacts"])


@router.get("/{artifact_id}/download")
async def download_artifact(
    artifact_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    settings = get_settings()
    row = (
        await session.execute(
            select(JobArtifact, Blob)
            .join(Blob, JobArtifact.blob_id == Blob.id)
            .where(JobArtifact.id == artifact_id)
        )
    ).first()
    if row is None:
        raise NotFoundError("artifact_not_found", f"产物不存在: {artifact_id}")

    artifact, blob = row
    storage = get_storage()
    url = storage.presigned_url(blob.storage_key, settings.s3_presign_seconds)
    if url:
        return RedirectResponse(url, status_code=307)

    data = await storage.get(blob.storage_key)
    filename = quote(artifact.name.rsplit("/", 1)[-1])
    return Response(
        content=data,
        media_type=blob.mime,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Cache-Control": "private, max-age=60",
        },
    )
