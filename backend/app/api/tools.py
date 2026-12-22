"""工具列表：直接对外暴露 manifest 中的 JSON Schema，前端据此自渲染表单。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import Principal, get_current_principal
from app.models import ExtTool
from app.schemas import ToolOut

router = APIRouter(prefix="/tools", tags=["tools"])


def _to_out(row: ExtTool) -> ToolOut:
    manifest = row.manifest
    return ToolOut(
        name=row.name,
        title=row.title,
        description=str(manifest.get("description", "")),
        category=row.category,
        schema_version=row.schema_version,
        image=row.image,
        network=str(manifest.get("network", "none")),
        resources=dict(manifest.get("resources", {})),
        inputs=list(manifest.get("inputs", [])),
        params=dict(manifest.get("params", {})),
        outputs=list(manifest.get("outputs", [])),
    )


@router.get("", response_model=list[ToolOut])
async def list_tools(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    category: Annotated[str | None, Query(pattern="^(toolbox|extension)$")] = None,
) -> list[ToolOut]:
    stmt = select(ExtTool).where(ExtTool.enabled.is_(True)).order_by(ExtTool.category, ExtTool.name)
    if category:
        stmt = stmt.where(ExtTool.category == category)
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_out(row) for row in rows]
