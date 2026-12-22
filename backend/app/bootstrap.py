"""启动初始化：创建运行目录、播种单用户、同步 manifest 到 ext_tools。"""

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session_factory
from app.models import ExtTool, User
from app.security import hash_password
from app.services.manifest import load_manifests

logger = logging.getLogger(__name__)


async def ensure_admin(session: AsyncSession, settings: Settings) -> None:
    if not settings.admin_password:
        logger.warning("未设置 NOBADY_ADMIN_PASSWORD，跳过管理员初始化（详见 deploy/.env.example）")
        return
    existing = (
        await session.execute(select(User).where(User.username == settings.admin_username))
    ).scalar_one_or_none()
    if existing is not None:
        return
    session.add(
        User(
            username=settings.admin_username,
            password_hash=hash_password(settings.admin_password),
        )
    )
    logger.info("已创建单用户账号: %s", settings.admin_username)


async def sync_tools(session: AsyncSession, settings: Settings) -> list[str]:
    """以仓库 ext/ 目录为事实源，把 manifest 同步进 ext_tools 注册表。"""
    manifests = load_manifests(settings.tools_dir, settings.platform_version)
    for name, manifest in manifests.items():
        row = (
            await session.execute(select(ExtTool).where(ExtTool.name == name))
        ).scalar_one_or_none()
        payload = manifest.model_dump(mode="json")
        if row is None:
            session.add(
                ExtTool(
                    name=name,
                    title=manifest.title,
                    category=manifest.category,
                    schema_version=manifest.schema_version,
                    image=manifest.image,
                    enabled=True,
                    manifest=payload,
                    source_path=str(settings.tools_dir / name / "tool.yaml"),
                )
            )
        else:
            row.title = manifest.title
            row.category = manifest.category
            row.schema_version = manifest.schema_version
            row.image = manifest.image
            row.manifest = payload
            row.enabled = True
            row.source_path = str(settings.tools_dir / name / "tool.yaml")
    logger.info("已同步工具 manifest: %s", ", ".join(manifests) or "无")
    return list(manifests)


async def bootstrap() -> None:
    settings = get_settings()
    if settings.storage_backend == "local":
        settings.storage_local_root.mkdir(parents=True, exist_ok=True)
    settings.job_root.mkdir(parents=True, exist_ok=True)
    async with get_session_factory()() as session:
        await ensure_admin(session, settings)
        await sync_tools(session, settings)
        try:
            await session.commit()
        except IntegrityError:
            # API 与 worker 可能同时启动，管理员/工具已由另一进程写入
            await session.rollback()
            logger.warning("启动初始化发生并发冲突，已由其他进程完成，忽略本次写入")
