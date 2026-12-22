"""博客后台接口：文章 CRUD、预览、发布/下线与全量重建（公开站不走本进程）。"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import Principal, get_current_principal
from app.models import BlogPost
from app.schemas import (
    BlogPostCreate,
    BlogPostDetailOut,
    BlogPostListOut,
    BlogPostOut,
    BlogPostUpdate,
    BlogPreviewOut,
    BlogPublishOut,
    BlogRebuildOut,
    BlogRenderedOut,
    BlogStatusOut,
    BlogWarningOut,
)
from app.services import blog

router = APIRouter(prefix="/blog", tags=["blog"])


def _post_base(post: BlogPost, tags: list[str]) -> BlogPostOut:
    settings = get_settings()
    return BlogPostOut(
        id=post.id,
        slug=post.slug,
        title=post.title,
        summary=post.summary,
        status=post.status,
        tags=tags,
        published_at=post.published_at,
        source_note_id=post.source_note_id,
        public_url=(blog.public_url(settings, post.slug) if post.status == "published" else None),
        created_at=post.created_at,
        updated_at=post.updated_at,
    )


async def _detail(session: AsyncSession, post: BlogPost) -> BlogPostDetailOut:
    tags = await blog.get_tags(session, [post.id])
    base = _post_base(post, tags[post.id])
    return BlogPostDetailOut(**base.model_dump(), body_md=post.body_md)


@router.get("/status", response_model=BlogStatusOut)
async def blog_status(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogStatusOut:
    return BlogStatusOut(**await blog.status(session))


@router.get("/posts", response_model=BlogPostListOut)
async def list_posts(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[str | None, Query(pattern="^(draft|published)$")] = None,
    q: Annotated[str | None, Query(max_length=128)] = None,
    tag: Annotated[str | None, Query(max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BlogPostListOut:
    posts, total = await blog.list_posts(
        session, status=status, q=q, tag=tag, limit=limit, offset=offset
    )
    tag_map = await blog.get_tags(session, [post.id for post in posts])
    return BlogPostListOut(
        items=[_post_base(post, tag_map[post.id]) for post in posts], total=total
    )


@router.post("/posts", response_model=BlogPostDetailOut, status_code=201)
async def create_post(
    payload: BlogPostCreate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogPostDetailOut:
    post = await blog.create_post(
        session,
        title=payload.title,
        slug=payload.slug,
        summary=payload.summary,
        body_md=payload.body_md,
        tags=payload.tags,
        source_note_id=None,
        actor=principal.username,
    )
    return await _detail(session, post)


@router.get("/posts/{post_id}", response_model=BlogPostDetailOut)
async def get_post(
    post_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogPostDetailOut:
    post = await blog.get_post(session, post_id)
    return await _detail(session, post)


@router.patch("/posts/{post_id}", response_model=BlogPostDetailOut)
async def update_post(
    post_id: uuid.UUID,
    payload: BlogPostUpdate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogPostDetailOut:
    post = await blog.get_post(session, post_id)
    post = await blog.update_post(
        session, post, payload.model_dump(exclude_unset=True), actor=principal.username
    )
    return await _detail(session, post)


@router.delete("/posts/{post_id}", status_code=204)
async def delete_post(
    post_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    post = await blog.get_post(session, post_id)
    await blog.delete_post(session, post, actor=principal.username)
    return Response(status_code=204)


@router.get("/posts/{post_id}/preview", response_model=BlogPreviewOut)
async def preview_post(
    post_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogPreviewOut:
    post = await blog.get_post(session, post_id)
    result = blog.preview_payload(post)
    return BlogPreviewOut(
        html=result["html"],
        warnings=[BlogWarningOut(**item) for item in result["warnings"]],
        word_count=result["word_count"],
    )


@router.post("/posts/{post_id}/publish", response_model=BlogPublishOut)
async def publish_post(
    post_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogPublishOut:
    post = await blog.get_post(session, post_id)
    post, result, warnings = await blog.publish_post(session, post, actor=principal.username)
    return BlogPublishOut(
        post=await _detail(session, post),
        rendered=BlogRenderedOut(posts=result.posts, tags=result.tags, pages=result.pages),
        warnings=[BlogWarningOut(**item) for item in warnings],
    )


@router.post("/posts/{post_id}/unpublish", response_model=BlogRebuildOut)
async def unpublish_post(
    post_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogRebuildOut:
    post = await blog.get_post(session, post_id)
    result = await blog.unpublish_post(session, post, actor=principal.username)
    return BlogRebuildOut(
        rendered=BlogRenderedOut(posts=result.posts, tags=result.tags, pages=result.pages),
        duration_ms=result.duration_ms,
    )


@router.post("/rebuild", response_model=BlogRebuildOut)
async def rebuild_site(
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BlogRebuildOut:
    result = await blog.rebuild(session, actor=principal.username)
    return BlogRebuildOut(
        rendered=BlogRenderedOut(posts=result.posts, tags=result.tags, pages=result.pages),
        duration_ms=result.duration_ms,
    )
