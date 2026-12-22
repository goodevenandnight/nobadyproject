"""资料库领域服务：上传、产物归档、标签与检索。

设计要点：
- 内容只存 blobs（sha256 内容寻址），资料条目仅引用 blob_id，不复制文件；
- 归档按 source_artifact_id 幂等：同一产物重复归档返回已有条目；
- 上传按 (blob_id, title) 去重，重复上传不新增条目。
"""

import mimetypes
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.errors import BadRequestError, ConflictError, NotFoundError, PayloadTooLargeError
from app.models import (
    Blob,
    Job,
    JobArtifact,
    JobStatus,
    LibAsset,
    LibAssetMeta,
    LibAssetTag,
    Tag,
)
from app.services import audit
from app.services import jobs as job_service
from app.services.storage import StorageProvider

MAX_TAGS_PER_ASSET = 20
MAX_TAG_LENGTH = 32
TITLE_FALLBACK = "未命名资料"


def normalize_tags(raw: list[str] | None) -> list[str]:
    """去空白、去重（忽略大小写）并限制数量/长度。"""
    if not raw:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in raw:
        name = " ".join(str(item).split())
        if not name:
            continue
        if len(name) > MAX_TAG_LENGTH:
            raise BadRequestError(
                "invalid_params",
                f"标签长度不能超过 {MAX_TAG_LENGTH} 个字符",
                details={"tag": name},
            )
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(name)
    if len(result) > MAX_TAGS_PER_ASSET:
        raise BadRequestError(
            "invalid_params",
            f"单个资料最多 {MAX_TAGS_PER_ASSET} 个标签",
            details={"count": len(result)},
        )
    return result


def _safe_title(value: str | None, fallback: str) -> str:
    title = (value or "").strip() or fallback
    return title[:255] or TITLE_FALLBACK


def _basename(name: str) -> str:
    return Path(name).name[:255] or "artifact"


async def _get_or_create_tags(session: AsyncSession, names: list[str]) -> list[Tag]:
    if not names:
        return []
    existing = {
        tag.name.lower(): tag
        for tag in (
            (
                await session.execute(
                    select(Tag).where(func.lower(Tag.name).in_([n.lower() for n in names]))
                )
            )
            .scalars()
            .all()
        )
    }
    tags: list[Tag] = []
    for name in names:
        tag = existing.get(name.lower())
        if tag is None:
            tag = Tag(name=name)
            session.add(tag)
            await session.flush()
            existing[name.lower()] = tag
        tags.append(tag)
    return tags


async def _apply_tags(session: AsyncSession, asset: LibAsset, names: list[str]) -> None:
    tags = await _get_or_create_tags(session, names)
    if not tags:
        return
    current = set(
        (await session.execute(select(LibAssetTag.tag_id).where(LibAssetTag.asset_id == asset.id)))
        .scalars()
        .all()
    )
    for tag in tags:
        if tag.id not in current:
            session.add(LibAssetTag(asset_id=asset.id, tag_id=tag.id))
            current.add(tag.id)


async def tags_for_assets(
    session: AsyncSession, asset_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    result: dict[uuid.UUID, list[str]] = {asset_id: [] for asset_id in asset_ids}
    if not asset_ids:
        return result
    rows = await session.execute(
        select(LibAssetTag.asset_id, Tag.name)
        .join(Tag, LibAssetTag.tag_id == Tag.id)
        .where(LibAssetTag.asset_id.in_(asset_ids))
        .order_by(Tag.name)
    )
    for asset_id, name in rows.all():
        result[asset_id].append(name)
    return result


async def create_upload_asset(
    session: AsyncSession,
    storage: StorageProvider,
    *,
    filename: str,
    content: bytes,
    content_type: str,
    title: str | None,
    description: str | None,
    tags: list[str] | None,
    actor: str,
) -> tuple[LibAsset, bool]:
    settings = get_settings()
    if len(content) > settings.max_upload_bytes:
        raise PayloadTooLargeError(
            f"文件超过上传上限（{settings.max_upload_bytes} 字节）",
            details={"size": len(content), "limit": settings.max_upload_bytes},
        )
    if not content:
        raise BadRequestError("invalid_params", "不能上传空文件")

    safe_name = Path(filename).name[:255] or "upload.bin"
    mime = content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    asset_title = _safe_title(title, Path(safe_name).stem or safe_name)
    normalized = normalize_tags(tags)

    blob = await job_service.get_or_create_blob(
        session, storage, content, key_hint=f"library/{uuid.uuid4().hex}", mime=mime
    )
    existing = (
        await session.execute(
            select(LibAsset).where(
                LibAsset.blob_id == blob.id,
                LibAsset.title == asset_title,
                LibAsset.source_type == "upload",
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        await _apply_tags(session, existing, normalized)
        await session.commit()
        return existing, True

    asset = LibAsset(
        title=asset_title,
        kind="file",
        source_type="upload",
        blob_id=blob.id,
        filename=safe_name,
        mime=mime,
        size=len(content),
        description=(description or "").strip() or None,
        created_by=actor,
    )
    session.add(asset)
    await session.flush()
    await _apply_tags(session, asset, normalized)
    audit.record(
        session,
        actor=actor,
        action="asset.uploaded",
        target_type="asset",
        target_id=str(asset.id),
        detail={"filename": safe_name, "size": len(content), "sha256": blob.sha256},
    )
    await session.commit()
    return asset, False


async def get_asset(session: AsyncSession, asset_id: uuid.UUID) -> tuple[LibAsset, Blob | None]:
    row = (
        await session.execute(
            select(LibAsset, Blob)
            .outerjoin(Blob, LibAsset.blob_id == Blob.id)
            .where(LibAsset.id == asset_id)
        )
    ).first()
    if row is None:
        raise NotFoundError("asset_not_found", f"资料不存在: {asset_id}")
    return row[0], row[1]


async def asset_meta(session: AsyncSession, asset_id: uuid.UUID) -> dict[str, str]:
    rows = await session.execute(
        select(LibAssetMeta.key, LibAssetMeta.value).where(LibAssetMeta.asset_id == asset_id)
    )
    return {key: value for key, value in rows.all()}


def _filters(
    *,
    q: str | None,
    tag: str | None,
    kind: str | None,
    source_type: str | None,
    source_job_id: uuid.UUID | None,
) -> list[Any]:
    filters: list[Any] = []
    if kind:
        filters.append(LibAsset.kind == kind)
    if source_type:
        filters.append(LibAsset.source_type == source_type)
    if source_job_id:
        filters.append(LibAsset.source_job_id == source_job_id)
    if tag:
        filters.append(
            LibAsset.id.in_(
                select(LibAssetTag.asset_id)
                .join(Tag, LibAssetTag.tag_id == Tag.id)
                .where(Tag.name == tag)
            )
        )
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        matching_tags = (
            select(LibAssetTag.asset_id)
            .join(Tag, LibAssetTag.tag_id == Tag.id)
            .where(func.lower(Tag.name).like(like))
        )
        filters.append(
            or_(
                func.lower(LibAsset.title).like(like),
                func.lower(LibAsset.filename).like(like),
                func.lower(func.coalesce(LibAsset.description, "")).like(like),
                LibAsset.id.in_(matching_tags),
            )
        )
    return filters


async def list_assets(
    session: AsyncSession,
    *,
    q: str | None,
    tag: str | None,
    kind: str | None,
    source_type: str | None,
    source_job_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[LibAsset, Blob | None]], int]:
    filters = _filters(
        q=q,
        tag=tag,
        kind=kind,
        source_type=source_type,
        source_job_id=source_job_id,
    )
    stmt = (
        select(LibAsset, Blob)
        .outerjoin(Blob, LibAsset.blob_id == Blob.id)
        .where(*filters)
        .order_by(LibAsset.created_at.desc(), LibAsset.id)
        .limit(limit)
        .offset(offset)
    )
    count_stmt = select(func.count()).select_from(LibAsset).where(*filters)
    rows = await session.execute(stmt)
    total = (await session.execute(count_stmt)).scalar_one()
    return [(row[0], row[1]) for row in rows.all()], int(total)


async def list_tags(session: AsyncSession) -> list[tuple[str, int]]:
    """只返回仍有资料引用的标签，避免零计数标签污染筛选。"""
    rows = await session.execute(
        select(Tag.name, func.count(LibAssetTag.asset_id))
        .join(LibAssetTag, LibAssetTag.tag_id == Tag.id)
        .group_by(Tag.name)
        .having(func.count(LibAssetTag.asset_id) > 0)
        .order_by(func.count(LibAssetTag.asset_id).desc(), Tag.name)
    )
    return [(name, int(count)) for name, count in rows.all()]


async def set_asset_tags(
    session: AsyncSession, asset: LibAsset, tags: list[str], *, actor: str
) -> list[str]:
    normalized = normalize_tags(tags)
    existing = (
        await session.execute(select(LibAssetTag).where(LibAssetTag.asset_id == asset.id))
    ).scalars()
    for row in existing:
        await session.delete(row)
    await session.flush()
    await _apply_tags(session, asset, normalized)
    audit.record(
        session,
        actor=actor,
        action="asset.tags_updated",
        target_type="asset",
        target_id=str(asset.id),
        detail={"tags": normalized},
    )
    await session.commit()
    return normalized


async def archive_job_artifacts(
    session: AsyncSession,
    job: Job,
    *,
    artifact_ids: list[uuid.UUID] | None,
    title: str | None,
    tags: list[str] | None,
    actor: str,
) -> tuple[list[tuple[LibAsset, Blob]], int, int]:
    """把任务产物归档为资料条目（引用同一 blob，不复制文件）。"""
    if job.status != JobStatus.SUCCEEDED:
        raise ConflictError(
            "job_not_archivable",
            f"任务状态为 {job.status}，只有成功任务可以归档",
            details={"status": job.status},
        )

    rows = await session.execute(
        select(JobArtifact, Blob)
        .join(Blob, JobArtifact.blob_id == Blob.id)
        .where(JobArtifact.job_id == job.id)
        .order_by(JobArtifact.name)
    )
    pairs = [(row[0], row[1]) for row in rows.all()]
    if not pairs:
        raise ConflictError("job_not_archivable", "任务没有可归档的产物")

    if artifact_ids:
        wanted = set(artifact_ids)
        pairs = [(artifact, blob) for artifact, blob in pairs if artifact.id in wanted]
        found = {artifact.id for artifact, _ in pairs}
        missing = wanted - found
        if missing:
            raise NotFoundError("artifact_not_found", f"产物不存在: {sorted(map(str, missing))[0]}")
    if not pairs:
        raise NotFoundError("artifact_not_found", "未找到可归档的产物")
    if title and len(pairs) > 1:
        raise BadRequestError("invalid_params", "批量归档时不支持自定义标题")

    normalized = normalize_tags(tags)
    assets: list[tuple[LibAsset, Blob]] = []
    created = 0
    deduplicated = 0
    for artifact, blob in pairs:
        existing = (
            await session.execute(
                select(LibAsset).where(LibAsset.source_artifact_id == artifact.id)
            )
        ).scalar_one_or_none()
        if existing is not None:
            deduplicated += 1
            asset = existing
        else:
            basename = _basename(artifact.name)
            asset = LibAsset(
                title=_safe_title(title, basename),
                kind="file",
                source_type="archive",
                blob_id=blob.id,
                filename=basename,
                mime=blob.mime,
                size=blob.size,
                description=f"来自任务 {job.id} 的产物 {artifact.name}",
                source_job_id=job.id,
                source_artifact_id=artifact.id,
                created_by=actor,
            )
            session.add(asset)
            await session.flush()
            created += 1
        await _apply_tags(session, asset, normalized)
        assets.append((asset, blob))

    audit.record(
        session,
        actor=actor,
        action="asset.archived",
        target_type="job",
        target_id=str(job.id),
        detail={
            "assets": [str(asset.id) for asset, _ in assets],
            "created": created,
            "deduplicated": deduplicated,
        },
    )
    await session.commit()
    return assets, created, deduplicated
