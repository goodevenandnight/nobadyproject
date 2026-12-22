"""知识库接口：笔记 CRUD、双链/反链、预览、资料引用与转博客。"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import Principal, get_current_principal
from app.models import KbNote
from app.schemas import (
    KbAssetAddRequest,
    KbAssetListOut,
    KbAssetRefOut,
    KbBacklinkListOut,
    KbBacklinkOut,
    KbNoteCreate,
    KbNoteLinkOut,
    KbNoteListItemOut,
    KbNoteListOut,
    KbNoteOut,
    KbNoteUpdate,
    KbPreviewOut,
    KbPreviewRequest,
    KbPublishToBlogOut,
    KbPublishToBlogRequest,
)
from app.services import kb

router = APIRouter(prefix="/kb", tags=["kb"])


async def _detail_out(session: AsyncSession, note: KbNote) -> KbNoteOut:
    payload = await kb.note_detail_payload(session, note)
    return KbNoteOut(
        id=note.id,
        title=note.title,
        body_md=note.body_md,
        excerpt=note.excerpt,
        html=payload["html"],
        folder=note.folder,
        tags=payload["tags"],
        links=[KbNoteLinkOut(**item) for item in payload["links"]],
        backlinks=[KbBacklinkOut(**item) for item in payload["backlinks"]],
        asset_refs=[KbAssetRefOut(**item) for item in payload["asset_refs"]],
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


@router.get("/notes", response_model=KbNoteListOut)
async def list_notes(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    q: Annotated[str | None, Query(max_length=128)] = None,
    tag: Annotated[str | None, Query(max_length=32)] = None,
    folder: Annotated[str | None, Query(max_length=255)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> KbNoteListOut:
    rows, total = await kb.list_notes(
        session, q=q, tag=tag, folder=folder, limit=limit, offset=offset
    )
    return KbNoteListOut(
        items=[
            KbNoteListItemOut(
                id=note.id,
                title=note.title,
                excerpt=note.excerpt,
                folder=note.folder,
                tags=tags,
                backlink_count=backlink_count,
                created_at=note.created_at,
                updated_at=note.updated_at,
            )
            for note, tags, backlink_count in rows
        ],
        total=total,
    )


@router.post("/notes", response_model=KbNoteOut, status_code=201)
async def create_note(
    payload: KbNoteCreate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> KbNoteOut:
    note = await kb.create_note(
        session,
        title=payload.title,
        body_md=payload.body_md,
        folder=payload.folder,
        tags=payload.tags,
        actor=principal.username,
    )
    return await _detail_out(session, note)


@router.get("/notes/{note_id}", response_model=KbNoteOut)
async def get_note(
    note_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> KbNoteOut:
    note = await kb.get_note(session, note_id)
    return await _detail_out(session, note)


@router.patch("/notes/{note_id}", response_model=KbNoteOut)
async def update_note(
    note_id: uuid.UUID,
    payload: KbNoteUpdate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> KbNoteOut:
    note = await kb.get_note(session, note_id)
    note = await kb.update_note(
        session, note, payload.model_dump(exclude_unset=True), actor=principal.username
    )
    return await _detail_out(session, note)


@router.delete("/notes/{note_id}", status_code=204)
async def delete_note(
    note_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    note = await kb.get_note(session, note_id)
    await kb.delete_note(session, note, actor=principal.username)
    return Response(status_code=204)


@router.get("/notes/{note_id}/backlinks", response_model=KbBacklinkListOut)
async def list_backlinks(
    note_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> KbBacklinkListOut:
    note = await kb.get_note(session, note_id)
    rows, total = await kb.backlinks(session, note, limit=limit, offset=offset)
    return KbBacklinkListOut(
        items=[KbBacklinkOut(id=row.id, title=row.title) for row in rows], total=total
    )


@router.post("/preview", response_model=KbPreviewOut)
async def preview_note(
    payload: KbPreviewRequest,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> KbPreviewOut:
    result = await kb.preview(session, payload.body_md)
    return KbPreviewOut(
        html=result["html"],
        links=[KbNoteLinkOut(**item) for item in result["links"]],
        asset_refs=[KbAssetRefOut(**item) for item in result["asset_refs"]],
    )


@router.get("/notes/{note_id}/assets", response_model=KbAssetListOut)
async def list_note_assets(
    note_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> KbAssetListOut:
    await kb.get_note(session, note_id)
    rows, total = await kb.note_assets(session, note_id, limit=limit, offset=offset)
    return KbAssetListOut(
        items=[KbAssetRefOut(**kb.asset_ref_payload(row)) for row in rows], total=total
    )


@router.post("/notes/{note_id}/assets", response_model=KbAssetRefOut, status_code=201)
async def add_note_asset(
    note_id: uuid.UUID,
    payload: KbAssetAddRequest,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    response: Response,
) -> KbAssetRefOut:
    note = await kb.get_note(session, note_id)
    asset, created = await kb.add_note_asset(
        session, note, payload.asset_id, actor=principal.username
    )
    if not created:
        response.status_code = 200
    return KbAssetRefOut(**kb.asset_ref_payload(asset))


@router.delete("/notes/{note_id}/assets/{asset_id}", status_code=204)
async def remove_note_asset(
    note_id: uuid.UUID,
    asset_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    note = await kb.get_note(session, note_id)
    await kb.remove_note_asset(session, note, asset_id, actor=principal.username)
    return Response(status_code=204)


@router.post("/notes/{note_id}/publish-to-blog", response_model=KbPublishToBlogOut)
async def publish_to_blog(
    note_id: uuid.UUID,
    payload: KbPublishToBlogRequest,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    response: Response,
) -> KbPublishToBlogOut:
    note = await kb.get_note(session, note_id)
    post, created = await kb.publish_to_blog(
        session,
        note,
        slug=payload.slug,
        title=payload.title,
        summary=payload.summary,
        actor=principal.username,
    )
    response.status_code = 201 if created else 200
    return KbPublishToBlogOut(post_id=post.id, slug=post.slug, status=post.status, created=created)
