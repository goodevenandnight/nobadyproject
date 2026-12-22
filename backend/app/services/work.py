"""工作中心领域服务：项目 / 任务 / 交付物引用 / 工作日志。

边界（P2 设计 §2）：
- 只有 4 张表，进度与统计实时计算，不落库；
- 引用只存 ``target_type + target_id``，跨模块不建外键；
- 工作中心没有任何执行/扫描能力，``job`` 引用只允许 ``module='tool'``。
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
)
from app.models import (
    Job,
    JobArtifact,
    KbNote,
    LibAsset,
    WorkItem,
    WorkLink,
    WorkLog,
    WorkProject,
)
from app.services import audit
from app.timeutil import local_today, week_start

MAX_DESCRIPTION_BYTES = 32 * 1024
MAX_LOG_CHARS = 4000
MAX_TITLE_CHARS = 200
MAX_PROJECT_NAME_CHARS = 128
MAX_GOAL_CHARS = 500
MAX_LINK_NOTE_CHARS = 255

PROJECT_TRANSITIONS: dict[str, set[str]] = {
    "active": {"completed", "archived"},
    "completed": {"active", "archived"},
    "archived": {"active"},
}

ITEM_TRANSITIONS: dict[str, set[str]] = {
    "todo": {"doing", "blocked", "done"},
    "doing": {"todo", "blocked", "done"},
    "blocked": {"todo", "doing"},
    "done": {"doing"},
}


# ---------------------------------------------------------------------------
# 校验与通用查询
# ---------------------------------------------------------------------------
def _ensure_chars(value: str, limit: int, field: str) -> str:
    text = value.strip()
    if len(text) > limit:
        raise PayloadTooLargeError(
            f"{field}不能超过 {limit} 个字符", details={"field": field, "limit": limit}
        )
    return text


def _ensure_bytes(value: str, limit: int, field: str) -> str:
    if len(value.encode("utf-8")) > limit:
        raise PayloadTooLargeError(
            f"{field}不能超过 {limit // 1024} KiB", details={"field": field, "limit": limit}
        )
    return value


async def get_project(session: AsyncSession, project_id: uuid.UUID) -> WorkProject:
    project = await session.get(WorkProject, project_id)
    if project is None:
        raise NotFoundError("project_not_found", f"项目不存在: {project_id}")
    return project


async def get_item(session: AsyncSession, item_id: uuid.UUID) -> WorkItem:
    item = await session.get(WorkItem, item_id)
    if item is None:
        raise NotFoundError("work_item_not_found", f"任务不存在: {item_id}")
    return item


async def project_names(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(
        select(WorkProject.id, WorkProject.name).where(WorkProject.id.in_(ids))
    )
    return {row[0]: row[1] for row in rows.all()}


def is_overdue(item: WorkItem, today: date) -> bool:
    return item.due_on is not None and item.due_on < today and item.status != "done"


# ---------------------------------------------------------------------------
# 项目
# ---------------------------------------------------------------------------
async def _counts_map(
    session: AsyncSession, project_ids: list[uuid.UUID], today: date
) -> dict[uuid.UUID, dict[str, int]]:
    result: dict[uuid.UUID, dict[str, int]] = {
        pid: {
            "items_total": 0,
            "items_done": 0,
            "items_doing": 0,
            "items_blocked": 0,
            "items_overdue": 0,
            "links_total": 0,
            "note_count": 0,
            "log_count": 0,
        }
        for pid in project_ids
    }
    if not project_ids:
        return result

    status_rows = await session.execute(
        select(WorkItem.project_id, WorkItem.status, func.count())
        .where(WorkItem.project_id.in_(project_ids))
        .group_by(WorkItem.project_id, WorkItem.status)
    )
    for project_id, status, count in status_rows.all():
        bucket = result[project_id]
        bucket["items_total"] += int(count)
        if status in {"done", "doing", "blocked"}:
            bucket[f"items_{status}"] += int(count)

    overdue_rows = await session.execute(
        select(WorkItem.project_id, func.count())
        .where(
            WorkItem.project_id.in_(project_ids),
            WorkItem.status != "done",
            WorkItem.due_on.is_not(None),
            WorkItem.due_on < today,
        )
        .group_by(WorkItem.project_id)
    )
    for project_id, count in overdue_rows.all():
        result[project_id]["items_overdue"] = int(count)

    project_links = await session.execute(
        select(WorkLink.project_id, WorkLink.target_type, WorkLink.target_id).where(
            WorkLink.project_id.in_(project_ids)
        )
    )
    item_links = await session.execute(
        select(WorkItem.project_id, WorkLink.target_type, WorkLink.target_id)
        .join(WorkLink, WorkLink.item_id == WorkItem.id)
        .where(WorkItem.project_id.in_(project_ids))
    )
    note_sets: dict[uuid.UUID, set[uuid.UUID]] = {pid: set() for pid in project_ids}
    for project_id, target_type, target_id in list(project_links.all()) + list(item_links.all()):
        if project_id is None:
            continue
        result[project_id]["links_total"] += 1
        if target_type == "note":
            note_sets[project_id].add(target_id)
    for project_id, notes in note_sets.items():
        result[project_id]["note_count"] = len(notes)

    log_rows = await session.execute(
        select(WorkLog.project_id, func.count())
        .where(WorkLog.project_id.in_(project_ids))
        .group_by(WorkLog.project_id)
    )
    for project_id, count in log_rows.all():
        result[project_id]["log_count"] = int(count)
    return result


def progress(counts: dict[str, int]) -> int:
    total = counts["items_total"]
    if total == 0:
        return 0
    return round(counts["items_done"] / total * 100)


async def list_projects(
    session: AsyncSession,
    *,
    status: str | None,
    q: str | None,
    limit: int,
    offset: int,
) -> tuple[list[tuple[WorkProject, dict[str, int]]], int]:
    filters: list[Any] = []
    if status:
        filters.append(WorkProject.status == status)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        filters.append(
            or_(
                func.lower(WorkProject.name).like(like),
                func.lower(func.coalesce(WorkProject.goal, "")).like(like),
                func.lower(func.coalesce(WorkProject.description_md, "")).like(like),
            )
        )
    rows = (
        (
            await session.execute(
                select(WorkProject)
                .where(*filters)
                .order_by(WorkProject.updated_at.desc(), WorkProject.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(WorkProject).where(*filters))
        ).scalar_one()
    )
    counts = await _counts_map(session, [row.id for row in rows], local_today())
    return [(row, counts[row.id]) for row in rows], total


async def project_detail(
    session: AsyncSession, project_id: uuid.UUID
) -> tuple[WorkProject, dict[str, int]]:
    project = await get_project(session, project_id)
    counts = await _counts_map(session, [project.id], local_today())
    return project, counts[project.id]


async def create_project(
    session: AsyncSession,
    *,
    name: str,
    type_: str,
    goal: str | None,
    description_md: str | None,
    started_on: date | None,
    due_on: date | None,
    actor: str,
) -> tuple[WorkProject, dict[str, int]]:
    clean_name = _ensure_chars(name, MAX_PROJECT_NAME_CHARS, "项目名")
    if not clean_name:
        raise BadRequestError("invalid_params", "项目名不能为空")
    if type_ not in {"firmware", "protocol", "tooling", "learning", "other"}:
        raise BadRequestError("invalid_params", f"未知项目类型: {type_}")
    project = WorkProject(
        name=clean_name,
        type=type_,
        goal=_ensure_chars(goal, MAX_GOAL_CHARS, "项目目标") if goal else None,
        description_md=(
            _ensure_bytes(description_md, MAX_DESCRIPTION_BYTES, "项目说明")
            if description_md
            else None
        ),
        status="active",
        started_on=started_on,
        due_on=due_on,
    )
    session.add(project)
    await session.flush()
    audit.record(
        session,
        actor=actor,
        action="work.project.created",
        target_type="work_project",
        target_id=str(project.id),
        detail={"name": project.name},
    )
    await session.commit()
    await session.refresh(project)
    counts = await _counts_map(session, [project.id], local_today())
    return project, counts[project.id]


async def update_project(
    session: AsyncSession,
    project: WorkProject,
    changes: dict[str, Any],
    *,
    actor: str,
) -> tuple[WorkProject, dict[str, int]]:
    if "name" in changes and changes["name"] is not None:
        name = _ensure_chars(str(changes["name"]), MAX_PROJECT_NAME_CHARS, "项目名")
        if not name:
            raise BadRequestError("invalid_params", "项目名不能为空")
        project.name = name
    if "type" in changes and changes["type"] is not None:
        if changes["type"] not in {"firmware", "protocol", "tooling", "learning", "other"}:
            raise BadRequestError("invalid_params", f"未知项目类型: {changes['type']}")
        project.type = str(changes["type"])
    if "goal" in changes:
        goal = changes["goal"]
        project.goal = _ensure_chars(goal, MAX_GOAL_CHARS, "项目目标") if goal else None
    if "description_md" in changes:
        body = changes["description_md"]
        project.description_md = (
            _ensure_bytes(body, MAX_DESCRIPTION_BYTES, "项目说明") if body else None
        )
    if "started_on" in changes:
        project.started_on = changes["started_on"]
    if "due_on" in changes:
        project.due_on = changes["due_on"]

    if "status" in changes and changes["status"] is not None:
        target = str(changes["status"])
        if target != project.status:
            if target not in PROJECT_TRANSITIONS.get(project.status, set()):
                raise ConflictError(
                    "invalid_status_transition",
                    f"项目状态不能从 {project.status} 变为 {target}",
                    details={"from": project.status, "to": target},
                )
            project.status = target
            now = datetime.now(UTC)
            project.completed_at = now if target == "completed" else None
            project.archived_at = now if target == "archived" else None

    audit.record(
        session,
        actor=actor,
        action="work.project.updated",
        target_type="work_project",
        target_id=str(project.id),
        detail={"fields": sorted(changes)},
    )
    await session.commit()
    # updated_at 由数据库 onupdate 生成，commit 后需要刷新再序列化
    await session.refresh(project)
    counts = await _counts_map(session, [project.id], local_today())
    return project, counts[project.id]


async def delete_project(
    session: AsyncSession, project: WorkProject, *, force: bool, actor: str
) -> None:
    item_ids = list(
        (await session.execute(select(WorkItem.id).where(WorkItem.project_id == project.id)))
        .scalars()
        .all()
    )
    link_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(WorkLink)
                .where(
                    or_(
                        WorkLink.project_id == project.id,
                        WorkLink.item_id.in_(item_ids),
                    )
                    if item_ids
                    else WorkLink.project_id == project.id
                )
            )
        ).scalar_one()
    )
    log_count = int(
        (
            await session.execute(
                select(func.count()).select_from(WorkLog).where(WorkLog.project_id == project.id)
            )
        ).scalar_one()
    )
    if not force and (item_ids or link_count or log_count):
        raise ConflictError(
            "project_not_empty",
            "项目下仍有任务、引用或日志，需 force=true 才能删除",
            details={
                "items": len(item_ids),
                "links": link_count,
                "logs": log_count,
            },
        )

    # sqlite 外键默认不执行级联动作，这里显式清理子行（双保险）
    await session.execute(delete(WorkLink).where(WorkLink.project_id == project.id))
    if item_ids:
        await session.execute(delete(WorkLink).where(WorkLink.item_id.in_(item_ids)))
    await session.execute(delete(WorkLog).where(WorkLog.project_id == project.id))
    await session.execute(delete(WorkItem).where(WorkItem.project_id == project.id))
    await session.delete(project)
    audit.record(
        session,
        actor=actor,
        action="work.project.deleted",
        target_type="work_project",
        target_id=str(project.id),
        detail={"items": len(item_ids), "links": link_count, "logs": log_count},
    )
    await session.commit()


# ---------------------------------------------------------------------------
# 任务（工作项）
# ---------------------------------------------------------------------------
async def list_items(
    session: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    status: str | None,
    due_before: date | None,
    overdue_only: bool,
    q: str | None,
    limit: int,
    offset: int,
) -> tuple[list[WorkItem], int]:
    today = local_today()
    filters: list[Any] = []
    if project_id:
        filters.append(WorkItem.project_id == project_id)
    if status:
        filters.append(WorkItem.status == status)
    if due_before:
        filters.append(WorkItem.due_on.is_not(None))
        filters.append(WorkItem.due_on <= due_before)
    if overdue_only:
        filters.append(WorkItem.status != "done")
        filters.append(WorkItem.due_on.is_not(None))
        filters.append(WorkItem.due_on < today)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        filters.append(
            or_(
                func.lower(WorkItem.title).like(like),
                func.lower(func.coalesce(WorkItem.description_md, "")).like(like),
            )
        )
    rows = (
        (
            await session.execute(
                select(WorkItem)
                .where(*filters)
                .order_by(
                    case((WorkItem.due_on.is_(None), 1), else_=0),
                    WorkItem.due_on.asc(),
                    WorkItem.created_at.desc(),
                    WorkItem.id,
                )
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(WorkItem).where(*filters))
        ).scalar_one()
    )
    return list(rows), total


async def create_item(
    session: AsyncSession,
    project: WorkProject,
    *,
    title: str,
    description_md: str | None,
    status: str,
    priority: str,
    due_on: date | None,
    actor: str,
) -> WorkItem:
    clean_title = _ensure_chars(title, MAX_TITLE_CHARS, "任务标题")
    if not clean_title:
        raise BadRequestError("invalid_params", "任务标题不能为空")
    if status not in ITEM_TRANSITIONS:
        raise BadRequestError("invalid_params", f"未知任务状态: {status}")
    if priority not in {"low", "medium", "high"}:
        raise BadRequestError("invalid_params", f"未知优先级: {priority}")
    item = WorkItem(
        project_id=project.id,
        title=clean_title,
        description_md=(
            _ensure_bytes(description_md, MAX_DESCRIPTION_BYTES, "任务说明")
            if description_md
            else None
        ),
        status=status,
        priority=priority,
        due_on=due_on,
        closed_at=datetime.now(UTC) if status == "done" else None,
    )
    session.add(item)
    await session.flush()
    audit.record(
        session,
        actor=actor,
        action="work.item.created",
        target_type="work_item",
        target_id=str(item.id),
        detail={"project_id": str(project.id), "title": item.title},
    )
    await session.commit()
    await session.refresh(item)
    return item


async def update_item(
    session: AsyncSession, item: WorkItem, changes: dict[str, Any], *, actor: str
) -> WorkItem:
    if "title" in changes and changes["title"] is not None:
        title = _ensure_chars(str(changes["title"]), MAX_TITLE_CHARS, "任务标题")
        if not title:
            raise BadRequestError("invalid_params", "任务标题不能为空")
        item.title = title
    if "description_md" in changes:
        body = changes["description_md"]
        item.description_md = (
            _ensure_bytes(body, MAX_DESCRIPTION_BYTES, "任务说明") if body else None
        )
    if "priority" in changes and changes["priority"] is not None:
        if changes["priority"] not in {"low", "medium", "high"}:
            raise BadRequestError("invalid_params", f"未知优先级: {changes['priority']}")
        item.priority = str(changes["priority"])
    if "due_on" in changes:
        item.due_on = changes["due_on"]
    if "status" in changes and changes["status"] is not None:
        target = str(changes["status"])
        if target not in ITEM_TRANSITIONS:
            raise BadRequestError("invalid_params", f"未知任务状态: {target}")
        if target != item.status:
            if target not in ITEM_TRANSITIONS.get(item.status, set()):
                raise ConflictError(
                    "invalid_status_transition",
                    f"任务状态不能从 {item.status} 变为 {target}",
                    details={"from": item.status, "to": target},
                )
            item.status = target
            item.closed_at = datetime.now(UTC) if target == "done" else None

    audit.record(
        session,
        actor=actor,
        action="work.item.updated",
        target_type="work_item",
        target_id=str(item.id),
        detail={"fields": sorted(changes)},
    )
    await session.commit()
    await session.refresh(item)
    return item


async def delete_item(session: AsyncSession, item: WorkItem, *, actor: str) -> None:
    await session.execute(delete(WorkLink).where(WorkLink.item_id == item.id))
    # 日志保留：只把关联置空（与迁移里的 ON DELETE SET NULL 一致）
    await session.execute(update(WorkLog).where(WorkLog.item_id == item.id).values(item_id=None))
    await session.delete(item)
    audit.record(
        session,
        actor=actor,
        action="work.item.deleted",
        target_type="work_item",
        target_id=str(item.id),
        detail={"project_id": str(item.project_id)},
    )
    await session.commit()


# ---------------------------------------------------------------------------
# 交付物引用
# ---------------------------------------------------------------------------
async def _target_snapshot(session: AsyncSession, target_type: str, target_id: uuid.UUID) -> str:
    if target_type not in {"asset", "note", "job", "artifact"}:
        raise BadRequestError("invalid_params", f"未知引用类型: {target_type}")
    if target_type == "asset":
        asset = await session.get(LibAsset, target_id)
        if asset is None:
            raise NotFoundError("link_target_not_found", f"引用目标不存在: {target_id}")
        return asset.title
    if target_type == "note":
        note = await session.get(KbNote, target_id)
        if note is None:
            raise NotFoundError("link_target_not_found", f"引用目标不存在: {target_id}")
        return note.title
    if target_type == "job":
        job = await session.get(Job, target_id)
        if job is None:
            raise NotFoundError("link_target_not_found", f"引用目标不存在: {target_id}")
        if job.module != "tool":
            raise ConflictError(
                "work_link_forbidden",
                "只允许引用工具箱（module=tool）的执行任务",
                details={"module": job.module},
            )
        return job.tool_name
    artifact = await session.get(JobArtifact, target_id)
    if artifact is None:
        raise NotFoundError("link_target_not_found", f"引用目标不存在: {target_id}")
    job = await session.get(Job, artifact.job_id)
    if job is not None and job.module != "tool":
        raise ConflictError(
            "work_link_forbidden",
            "只允许引用工具箱（module=tool）的产物",
            details={"module": job.module},
        )
    return artifact.name


async def create_link(
    session: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    item_id: uuid.UUID | None,
    target_type: str,
    target_id: uuid.UUID,
    note: str | None,
    actor: str,
) -> WorkLink:
    if (project_id is None) == (item_id is None):
        raise BadRequestError("invalid_params", "project_id 与 item_id 必须恰有其一")
    if project_id is not None:
        await get_project(session, project_id)
    else:
        assert item_id is not None
        await get_item(session, item_id)

    snapshot = await _target_snapshot(session, target_type, target_id)

    duplicate = (
        await session.execute(
            select(WorkLink).where(
                WorkLink.target_type == target_type,
                WorkLink.target_id == target_id,
                (WorkLink.project_id == project_id)
                if project_id is not None
                else (WorkLink.item_id == item_id),
            )
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise ConflictError(
            "work_link_exists",
            "该目标已被引用",
            details={"link_id": str(duplicate.id)},
        )

    link = WorkLink(
        project_id=project_id,
        item_id=item_id,
        target_type=target_type,
        target_id=target_id,
        target_title=snapshot[:255],
        note=_ensure_chars(note, MAX_LINK_NOTE_CHARS, "引用备注") if note else None,
    )
    session.add(link)
    await session.flush()
    audit.record(
        session,
        actor=actor,
        action="work.link.created",
        target_type="work_link",
        target_id=str(link.id),
        detail={
            "target_type": target_type,
            "target_id": str(target_id),
            "project_id": str(project_id) if project_id else None,
            "item_id": str(item_id) if item_id else None,
        },
    )
    await session.commit()
    await session.refresh(link)
    return link


async def resolved_flags(session: AsyncSession, links: list[WorkLink]) -> dict[uuid.UUID, bool]:
    """批量判断引用目标是否仍存在（软引用，不因目标删除而报错）。"""
    by_type: dict[str, set[uuid.UUID]] = {}
    for link in links:
        by_type.setdefault(link.target_type, set()).add(link.target_id)
    existing: dict[str, set[uuid.UUID]] = {}
    models: dict[str, Any] = {
        "asset": LibAsset,
        "note": KbNote,
        "job": Job,
        "artifact": JobArtifact,
    }
    for target_type, ids in by_type.items():
        model = models.get(target_type)
        if model is None:
            existing[target_type] = set()
            continue
        rows = await session.execute(select(model.id).where(model.id.in_(ids)))
        existing[target_type] = set(rows.scalars().all())
    return {link.id: link.target_id in existing.get(link.target_type, set()) for link in links}


async def list_item_links(
    session: AsyncSession,
    item_id: uuid.UUID,
    *,
    target_type: str | None,
    limit: int,
    offset: int,
) -> tuple[list[WorkLink], int]:
    filters: list[Any] = [WorkLink.item_id == item_id]
    if target_type:
        filters.append(WorkLink.target_type == target_type)
    rows = (
        (
            await session.execute(
                select(WorkLink)
                .where(*filters)
                .order_by(WorkLink.created_at.desc(), WorkLink.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(WorkLink).where(*filters))
        ).scalar_one()
    )
    return list(rows), total


async def list_project_links(
    session: AsyncSession,
    project_id: uuid.UUID,
    *,
    target_type: str | None,
    include_item_links: bool,
    limit: int,
    offset: int,
) -> tuple[list[WorkLink], int]:
    filters: list[Any] = []
    if include_item_links:
        item_ids = select(WorkItem.id).where(WorkItem.project_id == project_id)
        filters.append(or_(WorkLink.project_id == project_id, WorkLink.item_id.in_(item_ids)))
    else:
        filters.append(WorkLink.project_id == project_id)
    if target_type:
        filters.append(WorkLink.target_type == target_type)
    rows = (
        (
            await session.execute(
                select(WorkLink)
                .where(*filters)
                .order_by(WorkLink.created_at.desc(), WorkLink.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(WorkLink).where(*filters))
        ).scalar_one()
    )
    return list(rows), total


async def get_link(session: AsyncSession, link_id: uuid.UUID) -> WorkLink:
    link = await session.get(WorkLink, link_id)
    if link is None:
        raise NotFoundError("work_link_not_found", f"引用不存在: {link_id}")
    return link


async def delete_link(session: AsyncSession, link: WorkLink, *, actor: str) -> None:
    await session.delete(link)
    audit.record(
        session,
        actor=actor,
        action="work.link.deleted",
        target_type="work_link",
        target_id=str(link.id),
        detail={"target_type": link.target_type, "target_id": str(link.target_id)},
    )
    await session.commit()


# ---------------------------------------------------------------------------
# 工作日志
# ---------------------------------------------------------------------------
async def get_log(session: AsyncSession, log_id: uuid.UUID) -> WorkLog:
    log = await session.get(WorkLog, log_id)
    if log is None:
        raise NotFoundError("work_log_not_found", f"工作日志不存在: {log_id}")
    return log


async def _check_item_belongs(
    session: AsyncSession, project_id: uuid.UUID, item_id: uuid.UUID | None
) -> None:
    if item_id is None:
        return
    item = await get_item(session, item_id)
    if item.project_id != project_id:
        raise BadRequestError(
            "invalid_params",
            "关联任务不属于该项目",
            details={"item_id": str(item_id), "project_id": str(project_id)},
        )


async def create_log(
    session: AsyncSession,
    *,
    project_id: uuid.UUID,
    item_id: uuid.UUID | None,
    log_date: date | None,
    summary: str,
    actor: str,
) -> WorkLog:
    await get_project(session, project_id)
    await _check_item_belongs(session, project_id, item_id)
    text = _ensure_chars(summary, MAX_LOG_CHARS, "日志内容")
    if not text:
        raise BadRequestError("invalid_params", "日志内容不能为空")
    log = WorkLog(
        project_id=project_id,
        item_id=item_id,
        log_date=log_date or local_today(),
        summary=text,
        source="manual",
    )
    session.add(log)
    await session.flush()
    audit.record(
        session,
        actor=actor,
        action="work.log.created",
        target_type="work_log",
        target_id=str(log.id),
        detail={"project_id": str(project_id), "log_date": log.log_date.isoformat()},
    )
    await session.commit()
    await session.refresh(log)
    return log


async def update_log(
    session: AsyncSession, log: WorkLog, changes: dict[str, Any], *, actor: str
) -> WorkLog:
    if "item_id" in changes:
        await _check_item_belongs(session, log.project_id, changes["item_id"])
        log.item_id = changes["item_id"]
    if "log_date" in changes and changes["log_date"] is not None:
        log.log_date = changes["log_date"]
    if "summary" in changes and changes["summary"] is not None:
        text = _ensure_chars(str(changes["summary"]), MAX_LOG_CHARS, "日志内容")
        if not text:
            raise BadRequestError("invalid_params", "日志内容不能为空")
        log.summary = text
    audit.record(
        session,
        actor=actor,
        action="work.log.updated",
        target_type="work_log",
        target_id=str(log.id),
        detail={"fields": sorted(changes)},
    )
    await session.commit()
    await session.refresh(log)
    return log


async def delete_log(session: AsyncSession, log: WorkLog, *, actor: str) -> None:
    await session.delete(log)
    audit.record(
        session,
        actor=actor,
        action="work.log.deleted",
        target_type="work_log",
        target_id=str(log.id),
    )
    await session.commit()


async def list_logs(
    session: AsyncSession,
    *,
    project_id: uuid.UUID | None,
    item_id: uuid.UUID | None,
    date_from: date | None,
    date_to: date | None,
    limit: int,
    offset: int,
) -> tuple[list[WorkLog], int]:
    filters: list[Any] = []
    if project_id:
        filters.append(WorkLog.project_id == project_id)
    if item_id:
        filters.append(WorkLog.item_id == item_id)
    if date_from:
        filters.append(WorkLog.log_date >= date_from)
    if date_to:
        filters.append(WorkLog.log_date <= date_to)
    rows = (
        (
            await session.execute(
                select(WorkLog)
                .where(*filters)
                .order_by(WorkLog.log_date.desc(), WorkLog.created_at.desc(), WorkLog.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await session.execute(select(func.count()).select_from(WorkLog).where(*filters))
        ).scalar_one()
    )
    return list(rows), total


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
async def summary(session: AsyncSession) -> dict[str, int]:
    today = local_today()
    start_of_week = week_start(today)

    async def _count(stmt: Any) -> int:
        return int((await session.execute(stmt)).scalar_one())

    active_projects = await _count(
        select(func.count()).select_from(WorkProject).where(WorkProject.status == "active")
    )
    items_total = await _count(select(func.count()).select_from(WorkItem))
    items_done = await _count(
        select(func.count()).select_from(WorkItem).where(WorkItem.status == "done")
    )
    items_doing = await _count(
        select(func.count()).select_from(WorkItem).where(WorkItem.status == "doing")
    )
    items_overdue = await _count(
        select(func.count())
        .select_from(WorkItem)
        .where(
            WorkItem.status != "done",
            WorkItem.due_on.is_not(None),
            WorkItem.due_on < today,
        )
    )
    links_total = await _count(select(func.count()).select_from(WorkLink))
    logs_this_week = await _count(
        select(func.count()).select_from(WorkLog).where(WorkLog.log_date >= start_of_week)
    )
    return {
        "active_projects": active_projects,
        "items_total": items_total,
        "items_done": items_done,
        "items_doing": items_doing,
        "items_overdue": items_overdue,
        "links_total": links_total,
        "logs_this_week": logs_this_week,
    }
