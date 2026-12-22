"""任务 worker：从 jobs 表领取任务并编排一次性容器。

启动：python -m app.worker（与 API 同镜像、不同入口）
"""

import asyncio
import logging
import os
import signal
import socket

from app.bootstrap import bootstrap
from app.config import get_settings
from app.db import dispose_engine, get_session_factory
from app.log import configure_logging
from app.services import jobs as job_service
from app.services.events import get_event_bus
from app.services.storage import get_storage

logger = logging.getLogger(__name__)


def resolve_worker_id() -> str:
    settings = get_settings()
    return settings.worker_id or f"{socket.gethostname()}-{os.getpid()}"


async def run_once(worker_id: str | None = None) -> bool:
    """领取并执行一个任务；返回是否真的处理了任务（便于测试与脚本复用）。"""
    worker_id = worker_id or resolve_worker_id()
    async with get_session_factory()() as session:
        job = await job_service.claim_next_job(session, worker_id)
    if job is None:
        return False
    await job_service.execute_job(
        job.id,
        session_factory=get_session_factory(),
        storage=get_storage(),
        bus=get_event_bus(),
    )
    return True


async def run_forever(stop: asyncio.Event) -> None:
    settings = get_settings()
    worker_id = resolve_worker_id()
    await bootstrap()
    logger.info(
        "worker[%s] 启动，executor=%s，轮询间隔=%.1fs",
        worker_id,
        settings.executor,
        settings.worker_poll_seconds,
    )
    if settings.executor == "local":
        logger.warning("当前为 local 执行器：无容器隔离，仅可用于可信输入的本机开发")

    while not stop.is_set():
        try:
            processed = await run_once(worker_id)
        except Exception:
            logger.exception("worker 轮询任务时发生异常")
            processed = False
        if not processed:
            try:
                await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_seconds)
            except TimeoutError:
                continue
    logger.info("worker[%s] 已停止", worker_id)


def main() -> None:
    configure_logging()
    stop = asyncio.Event()

    async def _main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        try:
            await run_forever(stop)
        finally:
            await dispose_engine()

    asyncio.run(_main())


if __name__ == "__main__":
    main()
