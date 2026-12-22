"""资料库接口：上传、列表/检索、详情、标签、预览与下载。"""

import json
import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session
from app.deps import Principal, get_current_principal
from app.errors import AppError, BadRequestError, NotFoundError, PayloadTooLargeError
from app.models import Blob, LibAsset
from app.schemas import (
    AssetCreatedOut,
    AssetDetailOut,
    AssetListOut,
    AssetOut,
    AssetReferencesOut,
    TagsUpdateRequest,
)
from app.services import library, references
from app.services.storage import get_storage

router = APIRouter(prefix="/assets", tags=["assets"])

PREVIEW_PREFIXES = ("image/", "text/")
PREVIEW_MIMES = {
    "application/pdf",
    "application/json",
    "application/xml",
    "application/xhtml+xml",
    "application/javascript",
    "application/x-yaml",
}


def asset_out(
    settings: Settings,
    asset: LibAsset,
    blob: Blob | None,
    tags: list[str],
) -> AssetOut:
    download_url = f"{settings.api_prefix}/assets/{asset.id}/download"
    preview_url = (
        f"{settings.api_prefix}/assets/{asset.id}/preview"
        if blob is not None and _previewable(blob.mime)
        else None
    )
    return AssetOut(
        id=asset.id,
        title=asset.title,
        kind=asset.kind,
        source_type=asset.source_type,
        filename=asset.filename,
        mime=asset.mime,
        size=asset.size,
        sha256=blob.sha256 if blob is not None else None,
        description=asset.description,
        source_job_id=asset.source_job_id,
        source_artifact_id=asset.source_artifact_id,
        tags=tags,
        download_url=download_url,
        preview_url=preview_url,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
    )


def _previewable(mime: str) -> bool:
    return mime.startswith(PREVIEW_PREFIXES) or mime in PREVIEW_MIMES


def _parse_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BadRequestError("invalid_params", "tags 必须是 JSON 数组字符串") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise BadRequestError("invalid_params", "tags 必须是字符串数组")
    return value


@router.post("", response_model=AssetCreatedOut, status_code=201)
async def upload_asset(
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form()] = None,
    description: Annotated[str | None, Form()] = None,
    tags: Annotated[str | None, Form()] = None,
) -> AssetCreatedOut:
    settings = get_settings()
    limit = settings.max_upload_bytes
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise PayloadTooLargeError(f"文件超过上传上限（{limit} 字节）", details={"limit": limit})
    asset, deduplicated = await library.create_upload_asset(
        session,
        get_storage(),
        filename=file.filename or "",
        content=content,
        content_type=file.content_type or "",
        title=title,
        description=description,
        tags=_parse_tags(tags),
        actor=principal.username,
    )
    blob = await session.get(Blob, asset.blob_id) if asset.blob_id else None
    tag_map = await library.tags_for_assets(session, [asset.id])
    return AssetCreatedOut(
        asset=asset_out(settings, asset, blob, tag_map[asset.id]),
        deduplicated=deduplicated,
    )


@router.get("", response_model=AssetListOut)
async def list_assets(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    q: Annotated[str | None, Query(max_length=128)] = None,
    tag: Annotated[str | None, Query(max_length=32)] = None,
    kind: Annotated[str | None, Query(pattern="^(file|url)$")] = None,
    source_type: Annotated[str | None, Query(pattern="^(upload|archive|url)$")] = None,
    source_job_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AssetListOut:
    settings = get_settings()
    rows, total = await library.list_assets(
        session,
        q=q,
        tag=tag,
        kind=kind,
        source_type=source_type,
        source_job_id=source_job_id,
        limit=limit,
        offset=offset,
    )
    tag_map = await library.tags_for_assets(session, [asset.id for asset, _ in rows])
    items = [asset_out(settings, asset, blob, tag_map[asset.id]) for asset, blob in rows]
    return AssetListOut(items=items, total=total)


@router.get("/{asset_id}/references", response_model=AssetReferencesOut)
async def asset_references(
    asset_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AssetReferencesOut:
    """反查引用该资料的笔记与工作项（P2 §5.3，只读聚合）。"""
    payload = await references.asset_references(session, asset_id)
    return AssetReferencesOut(**payload)


@router.get("/{asset_id}", response_model=AssetDetailOut)
async def get_asset(
    asset_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AssetDetailOut:
    settings = get_settings()
    asset, blob = await library.get_asset(session, asset_id)
    tag_map = await library.tags_for_assets(session, [asset.id])
    base = asset_out(settings, asset, blob, tag_map[asset.id])
    return AssetDetailOut(
        **base.model_dump(),
        source_url=asset.source_url,
        meta=await library.asset_meta(session, asset.id),
    )


@router.put("/{asset_id}/tags", response_model=AssetOut)
async def update_asset_tags(
    asset_id: uuid.UUID,
    payload: TagsUpdateRequest,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AssetOut:
    settings = get_settings()
    asset, blob = await library.get_asset(session, asset_id)
    names = await library.set_asset_tags(session, asset, payload.tags, actor=principal.username)
    return asset_out(settings, asset, blob, names)


def _disposition(kind: str, filename: str) -> str:
    encoded = quote(filename.rsplit("/", 1)[-1])
    return f"{kind}; filename*=UTF-8''{encoded}"


@router.get("/{asset_id}/download")
async def download_asset(
    asset_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    settings = get_settings()
    asset, blob = await library.get_asset(session, asset_id)
    if blob is None:
        raise NotFoundError("asset_not_found", f"资料没有可下载的文件: {asset_id}")
    storage = get_storage()
    url = storage.presigned_url(blob.storage_key, settings.s3_presign_seconds)
    if url:
        return RedirectResponse(url, status_code=307)
    data = await storage.get(blob.storage_key)
    return Response(
        content=data,
        media_type=blob.mime,
        headers={
            "Content-Disposition": _disposition("attachment", asset.filename or asset.title),
            "Cache-Control": "private, max-age=60",
        },
    )


@router.get("/{asset_id}/preview")
async def preview_asset(
    asset_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    settings = get_settings()
    asset, blob = await library.get_asset(session, asset_id)
    if blob is None:
        raise NotFoundError("asset_not_found", f"资料没有可预览的文件: {asset_id}")
    if not _previewable(blob.mime):
        raise AppError(415, "preview_not_supported", f"暂不支持预览 {blob.mime} 类型")
    if blob.size > settings.max_preview_bytes:
        raise AppError(
            413,
            "payload_too_large",
            "文件过大，无法在线预览，请直接下载",
            details={"size": blob.size, "limit": settings.max_preview_bytes},
        )
    storage = get_storage()
    url = storage.presigned_url(blob.storage_key, settings.s3_presign_seconds)
    if url:
        return RedirectResponse(url, status_code=307)
    data = await storage.get(blob.storage_key)
    return Response(
        content=data,
        media_type=blob.mime,
        headers={
            "Content-Disposition": _disposition("inline", asset.filename or asset.title),
            "Cache-Control": "private, max-age=60",
            "X-Content-Type-Options": "nosniff",
        },
    )
