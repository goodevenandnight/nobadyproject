"""工作中心接口：项目、任务、交付物引用与工作日志（无任何执行/扫描端点）。"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import Principal, get_current_principal
from app.models import WorkItem, WorkLink, WorkLog, WorkProject
from app.schemas import (
    WorkItemCreate,
    WorkItemDetailOut,
    WorkItemListOut,
    WorkItemOut,
    WorkItemUpdate,
    WorkLinkCreate,
    WorkLinkListOut,
    WorkLinkOut,
    WorkLogCreate,
    WorkLogListOut,
    WorkLogOut,
    WorkLogUpdate,
    WorkProjectCountsOut,
    WorkProjectCreate,
    WorkProjectListOut,
    WorkProjectOut,
    WorkProjectUpdate,
    WorkSummaryOut,
)
from app.services import work
from app.timeutil import local_today

router = APIRouter(prefix="/work", tags=["work"])


def _project_out(project: WorkProject, counts: dict[str, int]) -> WorkProjectOut:
    return WorkProjectOut(
        id=project.id,
        name=project.name,
        type=project.type,
        status=project.status,
        goal=project.goal,
        description_md=project.description_md,
        started_on=project.started_on,
        due_on=project.due_on,
        completed_at=project.completed_at,
        archived_at=project.archived_at,
        progress=work.progress(counts),
        counts=WorkProjectCountsOut(**counts),
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _item_out(item: WorkItem, project_name: str) -> WorkItemOut:
    return WorkItemOut(
        id=item.id,
        project_id=item.project_id,
        project_name=project_name,
        title=item.title,
        status=item.status,
        priority=item.priority,
        due_on=item.due_on,
        overdue=work.is_overdue(item, local_today()),
        closed_at=item.closed_at,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _link_out(link: WorkLink, resolved: bool) -> WorkLinkOut:
    return WorkLinkOut(
        id=link.id,
        project_id=link.project_id,
        item_id=link.item_id,
        target_type=link.target_type,
        target_id=link.target_id,
        target_title=link.target_title,
        note=link.note,
        resolved=resolved,
        created_at=link.created_at,
    )


async def _item_base(session: AsyncSession, item: WorkItem) -> WorkItemOut:
    names = await work.project_names(session, [item.project_id])
    return _item_out(item, names.get(item.project_id, ""))


async def _item_detail(session: AsyncSession, item: WorkItem) -> WorkItemDetailOut:
    base = await _item_base(session, item)
    link_count = int(
        (
            await session.execute(
                select(func.count()).select_from(WorkLink).where(WorkLink.item_id == item.id)
            )
        ).scalar_one()
    )
    log_count = int(
        (
            await session.execute(
                select(func.count()).select_from(WorkLog).where(WorkLog.item_id == item.id)
            )
        ).scalar_one()
    )
    return WorkItemDetailOut(
        **base.model_dump(),
        description_md=item.description_md,
        link_count=link_count,
        log_count=log_count,
    )


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
@router.get("/summary", response_model=WorkSummaryOut)
async def work_summary(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkSummaryOut:
    return WorkSummaryOut(**await work.summary(session))


# ---------------------------------------------------------------------------
# 项目
# ---------------------------------------------------------------------------
@router.get("/projects", response_model=WorkProjectListOut)
async def list_projects(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[str | None, Query(pattern="^(active|completed|archived)$")] = None,
    q: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkProjectListOut:
    rows, total = await work.list_projects(session, status=status, q=q, limit=limit, offset=offset)
    return WorkProjectListOut(
        items=[_project_out(project, counts) for project, counts in rows], total=total
    )


@router.post("/projects", response_model=WorkProjectOut, status_code=201)
async def create_project(
    payload: WorkProjectCreate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkProjectOut:
    project, counts = await work.create_project(
        session,
        name=payload.name,
        type_=payload.type,
        goal=payload.goal,
        description_md=payload.description_md,
        started_on=payload.started_on,
        due_on=payload.due_on,
        actor=principal.username,
    )
    return _project_out(project, counts)


@router.get("/projects/{project_id}", response_model=WorkProjectOut)
async def get_project(
    project_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkProjectOut:
    project, counts = await work.project_detail(session, project_id)
    return _project_out(project, counts)


@router.patch("/projects/{project_id}", response_model=WorkProjectOut)
async def update_project(
    project_id: uuid.UUID,
    payload: WorkProjectUpdate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkProjectOut:
    project = await work.get_project(session, project_id)
    project, counts = await work.update_project(
        session, project, payload.model_dump(exclude_unset=True), actor=principal.username
    )
    return _project_out(project, counts)


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(
    project_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    force: Annotated[bool, Query()] = False,
) -> Response:
    project = await work.get_project(session, project_id)
    await work.delete_project(session, project, force=force, actor=principal.username)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------
@router.get("/projects/{project_id}/items", response_model=WorkItemListOut)
async def list_project_items(
    project_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[str | None, Query(pattern="^(todo|doing|blocked|done)$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkItemListOut:
    project = await work.get_project(session, project_id)
    items, total = await work.list_items(
        session,
        project_id=project.id,
        status=status,
        due_before=None,
        overdue_only=False,
        q=None,
        limit=limit,
        offset=offset,
    )
    return WorkItemListOut(items=[_item_out(item, project.name) for item in items], total=total)


@router.post("/projects/{project_id}/items", response_model=WorkItemOut, status_code=201)
async def create_item(
    project_id: uuid.UUID,
    payload: WorkItemCreate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkItemOut:
    project = await work.get_project(session, project_id)
    item = await work.create_item(
        session,
        project,
        title=payload.title,
        description_md=payload.description_md,
        status=payload.status,
        priority=payload.priority,
        due_on=payload.due_on,
        actor=principal.username,
    )
    return _item_out(item, project.name)


@router.get("/items", response_model=WorkItemListOut)
async def list_items(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    project_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[str | None, Query(pattern="^(todo|doing|blocked|done)$")] = None,
    due_before: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    overdue: Annotated[bool | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkItemListOut:
    due_date = date.fromisoformat(due_before) if due_before else None
    items, total = await work.list_items(
        session,
        project_id=project_id,
        status=status,
        due_before=due_date,
        overdue_only=bool(overdue),
        q=q,
        limit=limit,
        offset=offset,
    )
    names = await work.project_names(session, [item.project_id for item in items])
    return WorkItemListOut(
        items=[_item_out(item, names.get(item.project_id, "")) for item in items],
        total=total,
    )


@router.get("/items/{item_id}", response_model=WorkItemDetailOut)
async def get_item(
    item_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkItemDetailOut:
    item = await work.get_item(session, item_id)
    return await _item_detail(session, item)


@router.patch("/items/{item_id}", response_model=WorkItemOut)
async def update_item(
    item_id: uuid.UUID,
    payload: WorkItemUpdate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkItemOut:
    item = await work.get_item(session, item_id)
    item = await work.update_item(
        session, item, payload.model_dump(exclude_unset=True), actor=principal.username
    )
    return await _item_base(session, item)


@router.delete("/items/{item_id}", status_code=204)
async def delete_item(
    item_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    item = await work.get_item(session, item_id)
    await work.delete_item(session, item, actor=principal.username)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# 引用
# ---------------------------------------------------------------------------
async def _link_list_payload(
    session: AsyncSession, links: list[WorkLink], total: int
) -> WorkLinkListOut:
    flags = await work.resolved_flags(session, links)
    return WorkLinkListOut(
        items=[_link_out(link, flags.get(link.id, False)) for link in links], total=total
    )


@router.get("/items/{item_id}/links", response_model=WorkLinkListOut)
async def list_item_links(
    item_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    target_type: Annotated[str | None, Query(pattern="^(asset|note|job|artifact)$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkLinkListOut:
    await work.get_item(session, item_id)
    links, total = await work.list_item_links(
        session, item_id, target_type=target_type, limit=limit, offset=offset
    )
    return await _link_list_payload(session, links, total)


@router.post("/items/{item_id}/links", response_model=WorkLinkOut, status_code=201)
async def create_item_link(
    item_id: uuid.UUID,
    payload: WorkLinkCreate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkLinkOut:
    await work.get_item(session, item_id)
    link = await work.create_link(
        session,
        project_id=None,
        item_id=item_id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        note=payload.note,
        actor=principal.username,
    )
    flags = await work.resolved_flags(session, [link])
    return _link_out(link, flags.get(link.id, False))


@router.get("/projects/{project_id}/links", response_model=WorkLinkListOut)
async def list_project_links(
    project_id: uuid.UUID,
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    target_type: Annotated[str | None, Query(pattern="^(asset|note|job|artifact)$")] = None,
    include_item_links: Annotated[bool, Query()] = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkLinkListOut:
    await work.get_project(session, project_id)
    links, total = await work.list_project_links(
        session,
        project_id,
        target_type=target_type,
        include_item_links=include_item_links,
        limit=limit,
        offset=offset,
    )
    return await _link_list_payload(session, links, total)


@router.post("/projects/{project_id}/links", response_model=WorkLinkOut, status_code=201)
async def create_project_link(
    project_id: uuid.UUID,
    payload: WorkLinkCreate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkLinkOut:
    await work.get_project(session, project_id)
    link = await work.create_link(
        session,
        project_id=project_id,
        item_id=None,
        target_type=payload.target_type,
        target_id=payload.target_id,
        note=payload.note,
        actor=principal.username,
    )
    flags = await work.resolved_flags(session, [link])
    return _link_out(link, flags.get(link.id, False))


@router.delete("/links/{link_id}", status_code=204)
async def delete_link(
    link_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    link = await work.get_link(session, link_id)
    await work.delete_link(session, link, actor=principal.username)
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# 工作日志
# ---------------------------------------------------------------------------
@router.get("/logs", response_model=WorkLogListOut)
async def list_logs(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    project_id: Annotated[uuid.UUID | None, Query()] = None,
    item_id: Annotated[uuid.UUID | None, Query()] = None,
    date_from: Annotated[str | None, Query(alias="from", pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    date_to: Annotated[str | None, Query(alias="to", pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> WorkLogListOut:
    logs, total = await work.list_logs(
        session,
        project_id=project_id,
        item_id=item_id,
        date_from=date.fromisoformat(date_from) if date_from else None,
        date_to=date.fromisoformat(date_to) if date_to else None,
        limit=limit,
        offset=offset,
    )
    return WorkLogListOut(items=[_log_out(log) for log in logs], total=total)


def _log_out(log: WorkLog) -> WorkLogOut:
    return WorkLogOut(
        id=log.id,
        project_id=log.project_id,
        item_id=log.item_id,
        log_date=log.log_date,
        summary=log.summary,
        source=log.source,
        created_at=log.created_at,
        updated_at=log.updated_at,
    )


@router.post("/logs", response_model=WorkLogOut, status_code=201)
async def create_log(
    payload: WorkLogCreate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkLogOut:
    log = await work.create_log(
        session,
        project_id=payload.project_id,
        item_id=payload.item_id,
        log_date=payload.log_date,
        summary=payload.summary,
        actor=principal.username,
    )
    return _log_out(log)


@router.patch("/logs/{log_id}", response_model=WorkLogOut)
async def update_log(
    log_id: uuid.UUID,
    payload: WorkLogUpdate,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> WorkLogOut:
    log = await work.get_log(session, log_id)
    log = await work.update_log(
        session, log, payload.model_dump(exclude_unset=True), actor=principal.username
    )
    return _log_out(log)


@router.delete("/logs/{log_id}", status_code=204)
async def delete_log(
    log_id: uuid.UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    log = await work.get_log(session, log_id)
    await work.delete_log(session, log, actor=principal.username)
    return Response(status_code=204)
