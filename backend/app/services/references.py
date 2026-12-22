"""只读聚合：资料被哪些笔记与工作项引用（P2 §5.3）。"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WorkItem, WorkLink, WorkProject
from app.services import kb, library


async def asset_references(session: AsyncSession, asset_id: uuid.UUID) -> dict[str, Any]:
    # 资料不存在时直接 404，避免返回“空引用”误导
    await library.get_asset(session, asset_id)

    notes, _ = await kb.notes_for_asset(session, asset_id)

    rows = await session.execute(
        select(WorkLink, WorkProject.name, WorkItem.title, WorkItem.project_id)
        .outerjoin(WorkProject, WorkProject.id == WorkLink.project_id)
        .outerjoin(WorkItem, WorkItem.id == WorkLink.item_id)
        .where(WorkLink.target_type == "asset", WorkLink.target_id == asset_id)
        .order_by(WorkLink.created_at.desc(), WorkLink.id)
    )
    raw = list(rows.all())

    missing_project_ids = {
        item_project_id
        for _, project_name, _, item_project_id in raw
        if project_name is None and item_project_id is not None
    }
    project_names: dict[uuid.UUID, str] = {}
    if missing_project_ids:
        name_rows = await session.execute(
            select(WorkProject.id, WorkProject.name).where(WorkProject.id.in_(missing_project_ids))
        )
        project_names = {pid: name for pid, name in name_rows.all()}

    work_links = [
        {
            "id": link.id,
            "project_id": link.project_id or item_project_id,
            "project_name": project_name or project_names.get(item_project_id or link.project_id),
            "item_id": link.item_id,
            "item_title": item_title,
            "note": link.note,
        }
        for link, project_name, item_title, item_project_id in raw
    ]
    return {
        "notes": [{"id": note.id, "title": note.title} for note in notes],
        "work_links": work_links,
    }
