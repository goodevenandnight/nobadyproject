"""标签逻辑（P1 资料库 / P2 知识库与博客共用）。

标签名在全局 tags 表中唯一；关联表由各模块自己的多对多表承载。
"""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import BadRequestError
from app.models import BlogPostTag, KbNoteTag, LibAssetTag, Tag

MAX_TAGS_PER_ENTITY = 20
MAX_TAG_LENGTH = 32

# scope -> (关联表, 关联表里的所有者列)
TAG_SCOPES: dict[str, tuple[Any, str]] = {
    "asset": (LibAssetTag, "asset_id"),
    "note": (KbNoteTag, "note_id"),
    "blog": (BlogPostTag, "post_id"),
}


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
    if len(result) > MAX_TAGS_PER_ENTITY:
        raise BadRequestError(
            "invalid_params",
            f"单个条目最多 {MAX_TAGS_PER_ENTITY} 个标签",
            details={"count": len(result)},
        )
    return result


async def get_or_create_tags(session: AsyncSession, names: list[str]) -> list[Tag]:
    if not names:
        return []
    lowered = [n.lower() for n in names]
    existing = {
        tag.name.lower(): tag
        for tag in (await session.execute(select(Tag).where(func.lower(Tag.name).in_(lowered))))
        .scalars()
        .all()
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


async def replace_tags(
    session: AsyncSession,
    link_model: Any,
    owner_column: str,
    owner_id: uuid.UUID,
    names: list[str],
) -> list[str]:
    """整体替换某个实体的标签（先删后插）。"""
    normalized = normalize_tags(names)
    column = getattr(link_model, owner_column)
    rows = (await session.execute(select(link_model).where(column == owner_id))).scalars()
    for row in rows:
        await session.delete(row)
    await session.flush()
    tags = await get_or_create_tags(session, normalized)
    for tag in tags:
        session.add(link_model(**{owner_column: owner_id, "tag_id": tag.id}))
    await session.flush()
    return normalized


async def tags_for(
    session: AsyncSession,
    link_model: Any,
    owner_column: str,
    owner_ids: list[uuid.UUID],
) -> dict[uuid.UUID, list[str]]:
    result: dict[uuid.UUID, list[str]] = {owner_id: [] for owner_id in owner_ids}
    if not owner_ids:
        return result
    column = getattr(link_model, owner_column)
    rows = await session.execute(
        select(column, Tag.name)
        .join(Tag, link_model.tag_id == Tag.id)
        .where(column.in_(owner_ids))
        .order_by(Tag.name)
    )
    for owner_id, name in rows.all():
        result[owner_id].append(name)
    return result


async def _counts(session: AsyncSession, link_model: Any, owner_column: str) -> dict[str, int]:
    column = getattr(link_model, owner_column)
    rows = await session.execute(
        select(Tag.name, func.count(column))
        .join(link_model, link_model.tag_id == Tag.id)
        .group_by(Tag.name)
        .having(func.count(column) > 0)
    )
    return {name: int(count) for name, count in rows.all()}


async def tag_counts(session: AsyncSession, scope: str = "asset") -> list[tuple[str, int]]:
    """按使用次数倒序返回仍有引用的标签；零引用标签不出现。"""
    if scope == "all":
        merged: dict[str, int] = {}
        for model, owner_column in TAG_SCOPES.values():
            for name, count in (await _counts(session, model, owner_column)).items():
                merged[name] = merged.get(name, 0) + count
        return sorted(merged.items(), key=lambda item: (-item[1], item[0]))

    entry = TAG_SCOPES.get(scope)
    if entry is None:
        raise BadRequestError("invalid_params", f"未知的标签 scope: {scope}")
    counts = await _counts(session, entry[0], entry[1])
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))
