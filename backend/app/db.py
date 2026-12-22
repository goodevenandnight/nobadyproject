"""数据库引擎与会话工厂（异步 SQLAlchemy 2.0）。"""

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _enable_sqlite_foreign_keys(engine: AsyncEngine) -> None:
    """sqlite 默认不执行外键动作，这里逐连接打开，与 PostgreSQL 行为对齐。"""

    @event.listens_for(engine.sync_engine, "connect")
    def _set_pragma(dbapi_connection: Any, _: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _engine_kwargs() -> dict[str, Any]:
    settings = get_settings()
    if settings.is_sqlite:
        return {"connect_args": {"timeout": 30}}
    return {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 5}


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        if settings.is_sqlite:
            # sqlite 连接串里的相对路径以进程 cwd 为准，这里统一建目录避免首次启动失败
            ensure_sqlite_dir(settings.database_url)
        _engine = create_async_engine(settings.database_url, future=True, **_engine_kwargs())
        if settings.is_sqlite:
            _enable_sqlite_foreign_keys(_engine)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


def ensure_sqlite_dir(url: str) -> None:
    """确保 sqlite 文件所在目录存在（alembic 与 API 共用）。"""
    from pathlib import Path

    raw = url.split("///", 1)[-1]
    path = Path(raw)
    if path.name and str(path) not in {"", ":memory:"}:
        path.parent.mkdir(parents=True, exist_ok=True)
