"""登录失败限流：进程内滑动窗口，足够覆盖单实例私用平台。"""

import time
from collections import defaultdict, deque
from collections.abc import Callable


class LoginThrottle:
    def __init__(
        self, max_attempts: int, window_seconds: int, clock: Callable[[], float] = time.monotonic
    ):
        self._max_attempts = max_attempts
        self._window = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> deque[float]:
        bucket = self._failures[key]
        threshold = self._clock() - self._window
        while bucket and bucket[0] < threshold:
            bucket.popleft()
        return bucket

    def allow(self, key: str) -> bool:
        return len(self._prune(key)) < self._max_attempts

    def register_failure(self, key: str) -> None:
        self._prune(key).append(self._clock())

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


_throttle: LoginThrottle | None = None


def get_login_throttle() -> LoginThrottle:
    global _throttle
    if _throttle is None:
        from app.config import get_settings

        settings = get_settings()
        _throttle = LoginThrottle(settings.login_max_attempts, settings.login_window_seconds)
    return _throttle
