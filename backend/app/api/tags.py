"""标签接口：资料库 / 知识库 / 博客标签及使用计数（scope 见 P2 设计 §5.5）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import Principal, get_current_principal
from app.schemas import TagOut
from app.services import library

router = APIRouter(prefix="/tags", tags=["tags"])


@router.get("", response_model=list[TagOut])
async def list_tags(
    _: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
    scope: Annotated[str, Query(pattern="^(asset|note|blog|all)$")] = "asset",
) -> list[TagOut]:
    rows = await library.list_tags(session, scope)
    return [TagOut(name=name, count=count) for name, count in rows]
