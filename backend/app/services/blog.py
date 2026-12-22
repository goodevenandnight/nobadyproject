"""博客后台领域服务：文章 CRUD、发布/下线校验、状态补偿。

公私边界（ADR-P2-7）：公开面只渲染 ``status=published`` 的文章，发布前拦截
``asset://``、``/api/v1/``、``nobady_session`` 与非法链接协议；``[[...]]`` 转纯文本。
"""

import re
import unicodedata
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.errors import AppError, BadRequestError, ConflictError, NotFoundError, PayloadTooLargeError
from app.models import BlogPost, BlogPostTag, Tag
from app.services import audit, blog_site, markdown, tagging

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,126}[a-z0-9])$")
MAX_BODY_BYTES = 256 * 1024
MAX_TITLE_CHARS = 200
MAX_SUMMARY_CHARS = 500

PRIVATE_MARKERS = ("asset://", "/api/v1/", "nobady_session")


def slugify(title: str) -> str:
    normalized = unicodedata.normalize("NFKD", title)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:128].rstrip("-")


def _validate_slug(slug: str) -> str:
    clean = slug.strip()
    if not SLUG_RE.match(clean):
        raise BadRequestError(
            "invalid_params",
            "slug 只能包含小写字母、数字与中划线，且不能以中划线开头/结尾",
            details={"slug": clean},
        )
    return clean


def _ensure_title(title: str) -> str:
    clean = title.strip()
    if not clean:
        raise BadRequestError("invalid_params", "文章标题不能为空")
    if len(clean) > MAX_TITLE_CHARS:
        raise PayloadTooLargeError(
            f"文章标题不能超过 {MAX_TITLE_CHARS} 个字符",
            details={"field": "title", "limit": MAX_TITLE_CHARS},
        )
    return clean


def _ensure_body(body_md: str) -> str:
    if len(body_md.encode("utf-8")) > MAX_BODY_BYTES:
        raise PayloadTooLargeError(
            f"文章正文不能超过 {MAX_BODY_BYTES // 1024} KiB",
            details={"field": "body_md", "limit": MAX_BODY_BYTES},
        )
    return body_md


def _ensure_summary(summary: str | None) -> str | None:
    if summary is None:
        return None
    clean = summary.strip()
    if not clean:
        return None
    if len(clean) > MAX_SUMMARY_CHARS:
        raise PayloadTooLargeError(
            f"摘要不能超过 {MAX_SUMMARY_CHARS} 个字符",
            details={"field": "summary", "limit": MAX_SUMMARY_CHARS},
        )
    return clean


async def get_post(session: AsyncSession, post_id: uuid.UUID) -> BlogPost:
    post = await session.get(BlogPost, post_id)
    if post is None:
        raise NotFoundError("blog_post_not_found", f"文章不存在: {post_id}")
    return post


async def _ensure_slug_available(
    session: AsyncSession, slug: str, *, exclude_id: uuid.UUID | None = None
) -> None:
    stmt = select(BlogPost.id).where(BlogPost.slug == slug)
    if exclude_id is not None:
        stmt = stmt.where(BlogPost.id != exclude_id)
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(
            "blog_slug_conflict", "slug 已被占用", details={"slug": slug, "post_id": str(existing)}
        )


async def _unique_slug(session: AsyncSession, base: str) -> str:
    candidate = base
    suffix = 2
    while (
        await session.execute(select(BlogPost.id).where(BlogPost.slug == candidate))
    ).scalar_one_or_none() is not None:
        candidate = f"{base[:124]}-{suffix}"
        suffix += 1
    return candidate


def _auto_slug(title: str, post_id: uuid.UUID) -> str:
    slug = slugify(title)
    if slug:
        return slug
    return f"note-{post_id.hex[:8]}"


async def get_tags(session: AsyncSession, post_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    return await tagging.tags_for(session, BlogPostTag, "post_id", post_ids)


def public_url(settings: Settings, slug: str) -> str | None:
    base = settings.blog_base_url.strip().rstrip("/")
    if not base:
        return None
    return f"{base}/posts/{slug}.html"


async def list_posts(
    session: AsyncSession,
    *,
    status: str | None,
    q: str | None,
    tag: str | None,
    limit: int,
    offset: int,
) -> tuple[list[BlogPost], int]:
    filters: list[Any] = []
    if status:
        filters.append(BlogPost.status == status)
    if tag:
        filters.append(
            BlogPost.id.in_(
                select(BlogPostTag.post_id)
                .join(Tag, BlogPostTag.tag_id == Tag.id)
                .where(Tag.name == tag)
            )
        )
    if q and q.strip():
        like = f"%{_escape_like(q.strip().lower())}%"
        filters.append(
            or_(
                func.lower(BlogPost.title).like(like, escape="\\"),
                func.lower(BlogPost.body_md).like(like, escape="\\"),
            )
        )
    rows = (
        (
            await session.execute(
                select(BlogPost)
                .where(*filters)
                .order_by(BlogPost.updated_at.desc(), BlogPost.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(BlogPost).where(*filters))
        ).scalar_one()
    )
    return list(rows), total


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def create_post(
    session: AsyncSession,
    *,
    title: str,
    slug: str | None,
    summary: str | None,
    body_md: str,
    tags: list[str] | None,
    source_note_id: uuid.UUID | None,
    actor: str,
) -> BlogPost:
    clean_title = _ensure_title(title)
    body = _ensure_body(body_md)
    post_id = uuid.uuid4()
    if slug and slug.strip():
        final_slug = _validate_slug(slug)
        await _ensure_slug_available(session, final_slug)
    else:
        final_slug = await _unique_slug(session, _auto_slug(clean_title, post_id))

    post = BlogPost(
        id=post_id,
        slug=final_slug,
        title=clean_title,
        summary=_ensure_summary(summary),
        body_md=body,
        status="draft",
        source_note_id=source_note_id,
    )
    session.add(post)
    await session.flush()
    await tagging.replace_tags(session, BlogPostTag, "post_id", post.id, tags or [])
    audit.record(
        session,
        actor=actor,
        action="blog.post.created",
        target_type="blog_post",
        target_id=str(post.id),
        detail={
            "slug": post.slug,
            "source_note_id": str(source_note_id) if source_note_id else None,
        },
    )
    await session.commit()
    await session.refresh(post)
    return post


async def update_post(
    session: AsyncSession, post: BlogPost, changes: dict[str, Any], *, actor: str
) -> BlogPost:
    if "status" in changes:
        # 状态只能走 publish/unpublish
        raise BadRequestError("invalid_params", "文章状态只能通过发布/下线端点变更")

    if "slug" in changes and changes["slug"] is not None:
        new_slug = _validate_slug(str(changes["slug"]))
        if new_slug != post.slug:
            if post.status == "published":
                raise ConflictError("blog_slug_locked", "已发布文章的 slug 不可修改，请先下线")
            await _ensure_slug_available(session, new_slug, exclude_id=post.id)
            post.slug = new_slug
    if "title" in changes and changes["title"] is not None:
        post.title = _ensure_title(str(changes["title"]))
    if "summary" in changes:
        post.summary = _ensure_summary(changes["summary"])
    if "body_md" in changes and changes["body_md"] is not None:
        post.body_md = _ensure_body(str(changes["body_md"]))
    if "tags" in changes:
        await tagging.replace_tags(session, BlogPostTag, "post_id", post.id, changes["tags"] or [])

    audit.record(
        session,
        actor=actor,
        action="blog.post.updated",
        target_type="blog_post",
        target_id=str(post.id),
        detail={"fields": sorted(changes)},
    )
    await session.commit()
    await session.refresh(post)
    return post


async def delete_post(session: AsyncSession, post: BlogPost, *, actor: str) -> None:
    if post.status == "published":
        raise ConflictError("blog_post_published", "已发布文章不能删除，请先下线")
    await session.execute(delete(BlogPostTag).where(BlogPostTag.post_id == post.id))
    slug = post.slug
    await session.delete(post)
    audit.record(
        session,
        actor=actor,
        action="blog.post.deleted",
        target_type="blog_post",
        target_id=str(post.id),
        detail={"slug": slug},
    )
    await session.commit()


def find_private_references(body_md: str, summary: str | None = None) -> list[str]:
    """返回命中的私有引用片段（顺序稳定，最多 5 条）。"""
    hits: list[str] = []
    text = f"{summary or ''}\n{body_md}"
    for marker in PRIVATE_MARKERS:
        if marker in text:
            hits.append(marker)
    for target, is_image in markdown.markdown_link_targets(body_md):
        scheme = markdown.url_scheme(target)
        if scheme in {"http", "https"}:
            continue
        if scheme == "mailto" and not is_image:
            continue
        hits.append(target[:120])
    seen: set[str] = set()
    result: list[str] = []
    for hit in hits:
        if hit in seen:
            continue
        seen.add(hit)
        result.append(hit)
    return result[:5]


def preview_payload(post: BlogPost) -> dict[str, Any]:
    """后台预览：使用公开站同一渲染规则。"""
    html = markdown.render_markdown(post.body_md, mode="blog")
    warnings: list[dict[str, str]] = []
    wikilinks = markdown.extract_wikilinks(post.body_md)
    if wikilinks:
        warnings.append(
            {
                "code": "wikilinks_plain",
                "message": f"正文包含 {len(wikilinks)} 个双链，发布后将转为纯文本",
            }
        )
    private_hits = find_private_references(post.body_md, post.summary)
    if private_hits:
        warnings.append(
            {
                "code": "blog_private_reference",
                "message": "正文包含私有引用或非绝对 http(s) 链接，无法发布："
                + "、".join(private_hits),
            }
        )
    return {"html": html, "warnings": warnings, "word_count": markdown.word_count(post.body_md)}


def _validate_publishable(post: BlogPost) -> None:
    if not post.title.strip():
        raise BadRequestError("invalid_params", "文章标题不能为空")
    if not post.body_md.strip():
        raise BadRequestError("invalid_params", "文章正文不能为空")
    if not SLUG_RE.match(post.slug):
        raise BadRequestError("invalid_params", "slug 不合法", details={"slug": post.slug})
    hits = find_private_references(post.body_md, post.summary)
    if hits:
        raise ConflictError(
            "blog_private_reference",
            "正文包含私有引用或非法链接，不能发布到公开站",
            details={"matches": hits},
        )


async def publish_post(
    session: AsyncSession, post: BlogPost, *, actor: str
) -> tuple[BlogPost, blog_site.BuildResult, list[dict[str, str]]]:
    settings = get_settings()
    if not settings.blog_enabled:
        raise ConflictError("blog_disabled", "博客功能未启用")
    _validate_publishable(post)
    await _ensure_slug_available(session, post.slug, exclude_id=post.id)

    if post.status != "published":
        post.status = "published"
    if post.published_at is None:
        post.published_at = datetime.now(UTC)
    audit.record(
        session,
        actor=actor,
        action="blog.post.published",
        target_type="blog_post",
        target_id=str(post.id),
        detail={"slug": post.slug},
    )
    await session.commit()

    try:
        result = await blog_site.build_site(session, settings)
    except Exception as exc:  # noqa: BLE001 - 需要把任何渲染失败统一映射为 blog_render_failed
        post.status = "draft"
        post.published_at = None
        audit.record(
            session,
            actor=actor,
            action="blog.post.publish_failed",
            target_type="blog_post",
            target_id=str(post.id),
            detail={"reason": type(exc).__name__},
        )
        await session.commit()
        raise AppError(
            500,
            "blog_render_failed",
            "静态站渲染失败，已回滚为草稿",
            details={"stage": "build"},
        ) from exc

    warnings: list[dict[str, str]] = []
    wikilinks = markdown.extract_wikilinks(post.body_md)
    if wikilinks:
        warnings.append(
            {
                "code": "wikilinks_plain",
                "message": f"正文中 {len(wikilinks)} 个双链已转为纯文本",
            }
        )
    await session.refresh(post)
    return post, result, warnings


async def unpublish_post(
    session: AsyncSession, post: BlogPost, *, actor: str
) -> blog_site.BuildResult:
    settings = get_settings()
    if not settings.blog_enabled:
        raise ConflictError("blog_disabled", "博客功能未启用")
    if post.status != "published":
        raise ConflictError("blog_post_not_published", "文章尚未发布")
    post.status = "draft"
    audit.record(
        session,
        actor=actor,
        action="blog.post.unpublished",
        target_type="blog_post",
        target_id=str(post.id),
        detail={"slug": post.slug},
    )
    await session.commit()
    try:
        return await blog_site.build_site(session, settings)
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            500,
            "blog_render_failed",
            "文章已下线，但公开站重建失败，请重试 POST /blog/rebuild",
            details={"stage": "build"},
        ) from exc


async def rebuild(session: AsyncSession, *, actor: str) -> blog_site.BuildResult:
    settings = get_settings()
    if not settings.blog_enabled:
        raise ConflictError("blog_disabled", "博客功能未启用")
    try:
        result = await blog_site.build_site(session, settings)
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            500, "blog_render_failed", "静态站重建失败", details={"stage": "build"}
        ) from exc
    audit.record(
        session,
        actor=actor,
        action="blog.site.rebuilt",
        target_type="blog_site",
        target_id=None,
        detail={"posts": result.posts, "tags": result.tags, "pages": result.pages},
    )
    await session.commit()
    return result


async def status(session: AsyncSession) -> dict[str, Any]:
    settings = get_settings()
    draft = int(
        (
            await session.execute(
                select(func.count()).select_from(BlogPost).where(BlogPost.status == "draft")
            )
        ).scalar_one()
    )
    published = int(
        (
            await session.execute(
                select(func.count()).select_from(BlogPost).where(BlogPost.status == "published")
            )
        ).scalar_one()
    )
    return {
        "enabled": settings.blog_enabled,
        "draft_posts": draft,
        "published_posts": published,
        "last_built_at": blog_site.last_built_at(settings),
        "dist_dir": str(settings.blog_dist_dir),
        "base_url": settings.blog_base_url or None,
    }


async def published_posts(
    session: AsyncSession,
) -> list[tuple[BlogPost, list[str]]]:
    rows = (
        (
            await session.execute(
                select(BlogPost)
                .where(BlogPost.status == "published")
                .order_by(
                    BlogPost.published_at.desc(),
                    BlogPost.updated_at.desc(),
                    BlogPost.id,
                )
            )
        )
        .scalars()
        .all()
    )
    posts = list(rows)
    tag_map = await get_tags(session, [post.id for post in posts])
    return [(post, tag_map[post.id]) for post in posts]
