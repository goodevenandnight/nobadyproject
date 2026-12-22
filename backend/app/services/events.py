"""任务事件广播：Redis pub/sub 只用于加速 SSE 唤醒；Redis 不可用时退化为轮询。"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

from redis.asyncio import Redis

logger = logging.getLogger(__name__)

WaitFn = Callable[[float], Awaitable[None]]


class EventBus:
    def __init__(self, url: str) -> None:
        self._url = url
        self._client: Redis | None = None

    @staticmethod
    def channel(job_id: object) -> str:
        return f"nobady:jobs:{job_id}:events"

    def _redis(self) -> Redis:
        if self._client is None:
            self._client = Redis.from_url(self._url, socket_connect_timeout=2, socket_timeout=2)
        return self._client

    async def publish(self, job_id: object) -> None:
        try:
            await self._redis().publish(self.channel(job_id), "1")
        except Exception as exc:  # Redis 只是加速器，失败不影响任务正确性
            logger.debug("Redis 事件广播失败（降级为轮询）: %s", exc)
            if self._client is not None:
                with suppress(Exception):
                    await self._client.aclose()
                self._client = None

    @asynccontextmanager
    async def subscription(self, job_id: object) -> AsyncIterator[WaitFn]:
        pubsub = None
        try:
            pubsub = self._redis().pubsub(ignore_subscribe_messages=True)
            await pubsub.subscribe(self.channel(job_id))
        except Exception as exc:
            logger.debug("Redis 订阅失败（降级为轮询）: %s", exc)
            pubsub = None

        if pubsub is None:

            async def _sleep(timeout: float) -> None:
                await asyncio.sleep(timeout)

            yield _sleep
            return

        async def _wait(timeout: float) -> None:
            try:
                await pubsub.get_message(timeout=timeout)
            except Exception:
                await asyncio.sleep(timeout)

        try:
            yield _wait
        finally:
            with suppress(Exception):
                await pubsub.aclose()


_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    global _bus
    if _bus is None:
        from app.config import get_settings

        _bus = EventBus(get_settings().redis_url)
    return _bus
