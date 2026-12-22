"""健康检查：liveness 恒快；readiness 检查 DB / 对象存储 / Redis。"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.schemas import HealthOut
from app.services.storage import get_storage

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    settings = get_settings()
    return HealthOut(status="ok", version=settings.version, checks={})


async def _ping_redis(url: str) -> bool:
    client = Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
    try:
        return bool(await client.ping())
    finally:
        await client.aclose()


@router.get("/health/ready", response_model=HealthOut)
async def readiness(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JSONResponse:
    settings = get_settings()
    checks: dict[str, str] = {}
    critical_ok = True

    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
        critical_ok = False

    if await get_storage().ready():
        checks["storage"] = "ok"
    else:
        checks["storage"] = "error"
        critical_ok = False

    try:
        redis_ok = await asyncio.wait_for(_ping_redis(settings.redis_url), timeout=2.0)
        checks["redis"] = "ok" if redis_ok else "unavailable"
    except Exception:
        # Redis 只承担事件广播，缺失时任务仍可执行（worker 轮询 DB）
        checks["redis"] = "unavailable"

    status = "ok" if critical_ok else "unavailable"
    body = HealthOut(status=status, version=settings.version, checks=checks)
    return JSONResponse(status_code=200 if critical_ok else 503, content=body.model_dump())
