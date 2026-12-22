"""知识库领域服务：笔记、双链、反链、搜索、资料引用、转博客草稿。

关键口径（P2 设计 §4.3 / ADR-P2-3）：
- ``title_key``（小写 + 空白压缩）唯一，是双链解析的唯一键；
- 保存笔记时重建该笔记的出边（先删后插），反链在读取时按 ``target_key`` 连接；
- 重命名只改自身 ``title_key``，不改写其他笔记正文（旧链接变红链）。
"""

import uuid
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.errors import BadRequestError, ConflictError, NotFoundError, PayloadTooLargeError
from app.models import BlogPost, KbLink, KbNote, KbNoteAsset, KbNoteTag, LibAsset, Tag
from app.services import audit, markdown, tagging

MAX_BODY_BYTES = 256 * 1024
MAX_TITLE_CHARS = 200
MAX_FOLDER_CHARS = 255
PREVIEW_LIMIT = 20


def normalize_title_key(title: str) -> str:
    """标题归一化：小写 + 连续空白压成单空格 + 去首尾。"""
    return " ".join(title.split()).lower()


def _ensure_title(title: str) -> str:
    clean = title.strip()
    if not clean:
        raise BadRequestError("invalid_params", "笔记标题不能为空")
    if len(clean) > MAX_TITLE_CHARS:
        raise PayloadTooLargeError(
            f"笔记标题不能超过 {MAX_TITLE_CHARS} 个字符",
            details={"field": "title", "limit": MAX_TITLE_CHARS},
        )
    return clean


def _ensure_body(body_md: str) -> str:
    if len(body_md.encode("utf-8")) > MAX_BODY_BYTES:
        raise PayloadTooLargeError(
            f"笔记正文不能超过 {MAX_BODY_BYTES // 1024} KiB",
            details={"field": "body_md", "limit": MAX_BODY_BYTES},
        )
    return body_md


def _ensure_folder(folder: str | None) -> str | None:
    if folder is None:
        return None
    clean = folder.strip()
    if not clean:
        return None
    if len(clean) > MAX_FOLDER_CHARS:
        raise PayloadTooLargeError(
            f"文件夹不能超过 {MAX_FOLDER_CHARS} 个字符",
            details={"field": "folder", "limit": MAX_FOLDER_CHARS},
        )
    return clean


async def get_note(session: AsyncSession, note_id: uuid.UUID) -> KbNote:
    note = await session.get(KbNote, note_id)
    if note is None:
        raise NotFoundError("note_not_found", f"笔记不存在: {note_id}")
    return note


async def _ensure_title_available(
    session: AsyncSession, title_key: str, *, exclude_id: uuid.UUID | None = None
) -> None:
    stmt = select(KbNote.id).where(KbNote.title_key == title_key)
    if exclude_id is not None:
        stmt = stmt.where(KbNote.id != exclude_id)
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(
            "note_title_conflict",
            "已存在同名笔记（忽略大小写与空白）",
            details={"note_id": str(existing)},
        )


async def _rebuild_links(session: AsyncSession, note: KbNote) -> None:
    await session.execute(delete(KbLink).where(KbLink.from_note_id == note.id))
    seen: set[str] = set()
    for raw_title, alias in markdown.extract_wikilinks(note.body_md):
        target_key = normalize_title_key(raw_title)
        if not target_key or target_key in seen:
            continue
        seen.add(target_key)
        session.add(
            KbLink(
                from_note_id=note.id,
                target_title=raw_title[:MAX_TITLE_CHARS],
                target_key=target_key[:MAX_TITLE_CHARS],
                display_text=(alias[:MAX_TITLE_CHARS] if alias else None),
            )
        )
    await session.flush()


async def _add_asset_refs(session: AsyncSession, note: KbNote) -> None:
    """正文 ``asset://<uuid>`` 解析入库（只增不删，且只登记仍存在的资料）。"""
    asset_ids = markdown.extract_asset_ids(note.body_md)
    if not asset_ids:
        return
    existing_ids = set(
        (await session.execute(select(LibAsset.id).where(LibAsset.id.in_(asset_ids))))
        .scalars()
        .all()
    )
    current = set(
        (await session.execute(select(KbNoteAsset.asset_id).where(KbNoteAsset.note_id == note.id)))
        .scalars()
        .all()
    )
    for asset_id in asset_ids:
        if asset_id in existing_ids and asset_id not in current:
            session.add(KbNoteAsset(note_id=note.id, asset_id=asset_id))
    await session.flush()


async def _asset_out(
    session: AsyncSession, asset_ids: list[uuid.UUID]
) -> dict[uuid.UUID, LibAsset]:
    if not asset_ids:
        return {}
    rows = await session.execute(select(LibAsset).where(LibAsset.id.in_(asset_ids)))
    return {asset.id: asset for asset in rows.scalars().all()}


def asset_ref_payload(asset: LibAsset) -> dict[str, Any]:
    settings = get_settings()
    prefix = settings.api_prefix
    return {
        "asset_id": asset.id,
        "title": asset.title,
        "mime": asset.mime,
        "size": asset.size,
        "preview_url": f"{prefix}/assets/{asset.id}/preview",
        "download_url": f"{prefix}/assets/{asset.id}/download",
        "resolved": True,
    }


async def _note_tags(
    session: AsyncSession, note_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    return await tagging.tags_for(session, KbNoteTag, "note_id", note_ids)


async def list_notes(
    session: AsyncSession,
    *,
    q: str | None,
    tag: str | None,
    folder: str | None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[KbNote, list[str], int]], int]:
    filters: list[Any] = []
    if folder:
        filters.append(KbNote.folder == folder)
    if tag:
        filters.append(
            KbNote.id.in_(
                select(KbNoteTag.note_id)
                .join(Tag, KbNoteTag.tag_id == Tag.id)
                .where(Tag.name == tag)
            )
        )
    if q and q.strip():
        like = f"%{escape_like(q.strip().lower())}%"
        matching_tags = (
            select(KbNoteTag.note_id)
            .join(Tag, KbNoteTag.tag_id == Tag.id)
            .where(func.lower(Tag.name).like(like, escape="\\"))
        )
        filters.append(
            or_(
                func.lower(KbNote.title).like(like, escape="\\"),
                func.lower(KbNote.body_md).like(like, escape="\\"),
                KbNote.id.in_(matching_tags),
            )
        )

    rows = (
        (
            await session.execute(
                select(KbNote)
                .where(*filters)
                .order_by(KbNote.updated_at.desc(), KbNote.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(KbNote).where(*filters))
        ).scalar_one()
    )
    notes = list(rows)
    tag_map = await _note_tags(session, [note.id for note in notes])
    backlink_map = await _backlink_counts(session, notes)
    return [(note, tag_map[note.id], backlink_map.get(note.title_key, 0)) for note in notes], total


def escape_like(value: str) -> str:
    """转义 LIKE 通配符，避免用户输入 % / _ 变成通配。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _backlink_counts(session: AsyncSession, notes: list[KbNote]) -> dict[str, int]:
    keys = [note.title_key for note in notes]
    if not keys:
        return {}
    rows = await session.execute(
        select(KbLink.target_key, func.count())
        .where(KbLink.target_key.in_(keys))
        .group_by(KbLink.target_key)
    )
    return {key: int(count) for key, count in rows.all()}


async def create_note(
    session: AsyncSession,
    *,
    title: str,
    body_md: str,
    folder: str | None,
    tags: list[str] | None,
    actor: str,
) -> KbNote:
    clean_title = _ensure_title(title)
    title_key = normalize_title_key(clean_title)
    await _ensure_title_available(session, title_key)
    body = _ensure_body(body_md)
    note = KbNote(
        title=clean_title,
        title_key=title_key,
        body_md=body,
        excerpt=markdown.excerpt(body),
        folder=_ensure_folder(folder),
    )
    session.add(note)
    await session.flush()
    await _rebuild_links(session, note)
    await _add_asset_refs(session, note)
    await tagging.replace_tags(session, KbNoteTag, "note_id", note.id, tags or [])
    audit.record(
        session,
        actor=actor,
        action="kb.note.created",
        target_type="kb_note",
        target_id=str(note.id),
        detail={"title": note.title},
    )
    await session.commit()
    await session.refresh(note)
    return note


async def update_note(
    session: AsyncSession, note: KbNote, changes: dict[str, Any], *, actor: str
) -> KbNote:
    if "title" in changes and changes["title"] is not None:
        clean_title = _ensure_title(str(changes["title"]))
        title_key = normalize_title_key(clean_title)
        if title_key != note.title_key:
            await _ensure_title_available(session, title_key, exclude_id=note.id)
        note.title = clean_title
        note.title_key = title_key
    if "body_md" in changes and changes["body_md"] is not None:
        note.body_md = _ensure_body(str(changes["body_md"]))
        note.excerpt = markdown.excerpt(note.body_md)
    if "folder" in changes:
        note.folder = _ensure_folder(changes["folder"])
    if "body_md" in changes or "title" in changes:
        await _rebuild_links(session, note)
        await _add_asset_refs(session, note)
    if "tags" in changes:
        await tagging.replace_tags(session, KbNoteTag, "note_id", note.id, changes["tags"] or [])
    audit.record(
        session,
        actor=actor,
        action="kb.note.updated",
        target_type="kb_note",
        target_id=str(note.id),
        detail={"fields": sorted(changes)},
    )
    await session.commit()
    await session.refresh(note)
    return note


async def delete_note(session: AsyncSession, note: KbNote, *, actor: str) -> None:
    # 入链不删：其他笔记的 [[旧标题]] 变成未解析（红链），这是文档化行为
    await session.execute(delete(KbLink).where(KbLink.from_note_id == note.id))
    await session.execute(delete(KbNoteTag).where(KbNoteTag.note_id == note.id))
    await session.execute(delete(KbNoteAsset).where(KbNoteAsset.note_id == note.id))
    await session.delete(note)
    audit.record(
        session,
        actor=actor,
        action="kb.note.deleted",
        target_type="kb_note",
        target_id=str(note.id),
        detail={"title": note.title},
    )
    await session.commit()


async def out_links(session: AsyncSession, note: KbNote) -> list[dict[str, Any]]:
    links = (
        (
            await session.execute(
                select(KbLink)
                .where(KbLink.from_note_id == note.id)
                .order_by(KbLink.created_at, KbLink.target_key)
            )
        )
        .scalars()
        .all()
    )
    keys = [link.target_key for link in links]
    resolved: dict[str, uuid.UUID] = {}
    if keys:
        rows = await session.execute(
            select(KbNote.title_key, KbNote.id).where(KbNote.title_key.in_(keys))
        )
        resolved = {key: note_id for key, note_id in rows.all()}
    return [
        {
            "title": link.target_title,
            "note_id": resolved.get(link.target_key),
            "resolved": link.target_key in resolved,
        }
        for link in links
    ]


async def backlinks(
    session: AsyncSession, note: KbNote, *, limit: int, offset: int
) -> tuple[list[KbNote], int]:
    filters = [KbLink.target_key == note.title_key, KbLink.from_note_id != note.id]
    rows = (
        (
            await session.execute(
                select(KbNote)
                .join(KbLink, KbLink.from_note_id == KbNote.id)
                .where(*filters)
                .order_by(KbNote.updated_at.desc(), KbNote.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(
                select(func.count(func.distinct(KbLink.from_note_id))).where(*filters)
            )
        ).scalar_one()
    )
    return list(rows), total


async def note_assets(
    session: AsyncSession, note_id: uuid.UUID, *, limit: int, offset: int
) -> tuple[list[LibAsset], int]:
    rows = (
        (
            await session.execute(
                select(LibAsset)
                .join(KbNoteAsset, KbNoteAsset.asset_id == LibAsset.id)
                .where(KbNoteAsset.note_id == note_id)
                .order_by(LibAsset.title, LibAsset.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(
                select(func.count()).select_from(KbNoteAsset).where(KbNoteAsset.note_id == note_id)
            )
        ).scalar_one()
    )
    return list(rows), total


async def add_note_asset(
    session: AsyncSession, note: KbNote, asset_id: uuid.UUID, *, actor: str
) -> tuple[LibAsset, bool]:
    asset = await session.get(LibAsset, asset_id)
    if asset is None:
        raise NotFoundError("asset_not_found", f"资料不存在: {asset_id}")
    existing = await session.get(KbNoteAsset, {"note_id": note.id, "asset_id": asset_id})
    created = existing is None
    if created:
        session.add(KbNoteAsset(note_id=note.id, asset_id=asset_id))
        audit.record(
            session,
            actor=actor,
            action="kb.asset.linked",
            target_type="kb_note",
            target_id=str(note.id),
            detail={"asset_id": str(asset_id)},
        )
    await session.commit()
    return asset, created


async def remove_note_asset(
    session: AsyncSession, note: KbNote, asset_id: uuid.UUID, *, actor: str
) -> None:
    row = await session.get(KbNoteAsset, {"note_id": note.id, "asset_id": asset_id})
    if row is None:
        raise NotFoundError("asset_not_found", f"笔记未引用该资料: {asset_id}")
    await session.delete(row)
    audit.record(
        session,
        actor=actor,
        action="kb.asset.unlinked",
        target_type="kb_note",
        target_id=str(note.id),
        detail={"asset_id": str(asset_id)},
    )
    await session.commit()


async def preview(session: AsyncSession, body_md: str) -> dict[str, Any]:
    """预览不落库：双链与 asset:// 均按当前数据库状态解析。"""
    _ensure_body(body_md)
    pairs = markdown.extract_wikilinks(body_md)
    keys = {normalize_title_key(title) for title, _ in pairs}
    resolved: dict[str, uuid.UUID] = {}
    if keys:
        rows = await session.execute(
            select(KbNote.title_key, KbNote.id).where(KbNote.title_key.in_(keys))
        )
        resolved = {key: note_id for key, note_id in rows.all()}

    link_items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for title, _alias in pairs:
        key = normalize_title_key(title)
        if not key or key in seen:
            continue
        seen.add(key)
        link_items.append(
            {"title": title, "note_id": resolved.get(key), "resolved": key in resolved}
        )

    asset_ids = markdown.extract_asset_ids(body_md)
    assets = await _asset_out(session, asset_ids)
    asset_refs: list[dict[str, Any]] = []
    for asset_id in asset_ids:
        asset = assets.get(asset_id)
        if asset is None:
            asset_refs.append(
                {
                    "asset_id": asset_id,
                    "title": None,
                    "mime": None,
                    "size": None,
                    "preview_url": None,
                    "download_url": None,
                    "resolved": False,
                }
            )
        else:
            asset_refs.append(asset_ref_payload(asset))

    html = markdown.render_markdown(body_md, resolve=lambda title: _lookup(resolved, title))
    return {"html": html, "links": link_items, "asset_refs": asset_refs}


def _lookup(resolved: dict[str, uuid.UUID], title: str) -> str | None:
    note_id = resolved.get(normalize_title_key(title))
    return str(note_id) if note_id else None


async def note_detail_payload(session: AsyncSession, note: KbNote) -> dict[str, Any]:
    tags_map = await _note_tags(session, [note.id])
    links = await out_links(session, note)
    backlink_rows, _ = await backlinks(session, note, limit=PREVIEW_LIMIT, offset=0)
    asset_rows, _ = await note_assets(session, note.id, limit=PREVIEW_LIMIT, offset=0)
    resolved_map = {normalize_title_key(link["title"]): link["note_id"] for link in links}
    html = markdown.render_markdown(
        note.body_md, resolve=lambda title: _lookup(resolved_map, title)
    )
    return {
        "tags": tags_map[note.id],
        "links": links,
        "backlinks": [{"id": row.id, "title": row.title} for row in backlink_rows],
        "asset_refs": [asset_ref_payload(row) for row in asset_rows],
        "html": html,
    }


async def notes_for_asset(
    session: AsyncSession, asset_id: uuid.UUID, *, limit: int = 50, offset: int = 0
) -> tuple[list[KbNote], int]:
    filters = [KbNoteAsset.asset_id == asset_id]
    rows = (
        (
            await session.execute(
                select(KbNote)
                .join(KbNoteAsset, KbNoteAsset.note_id == KbNote.id)
                .where(*filters)
                .order_by(KbNote.updated_at.desc(), KbNote.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(
                select(func.count())
                .select_from(KbNoteAsset)
                .where(KbNoteAsset.asset_id == asset_id)
            )
        ).scalar_one()
    )
    return list(rows), total


async def publish_to_blog(
    session: AsyncSession,
    note: KbNote,
    *,
    slug: str | None,
    title: str | None,
    summary: str | None,
    actor: str,
) -> tuple[Any, bool]:
    """转博客草稿：幂等（source_note_id 唯一）。"""
    from app.services import blog as blog_service

    existing = (
        await session.execute(select(BlogPost).where(BlogPost.source_note_id == note.id))
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False
    post = await blog_service.create_post(
        session,
        title=title or note.title,
        slug=slug,
        summary=summary or note.excerpt or None,
        body_md=note.body_md,
        tags=None,
        source_note_id=note.id,
        actor=actor,
    )
    return post, True
