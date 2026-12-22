"""本地日期与「今天」的统一口径（NOBADY_TIMEZONE）。"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.config import get_settings


def local_zone() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def local_today() -> date:
    return datetime.now(local_zone()).date()


def week_start(today: date) -> date:
    """本周一（含）作为统计起点。"""
    return today - timedelta(days=today.weekday())
