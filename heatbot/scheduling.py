"""定时榜单的到期判断（纯函数，方便测试）。"""

from __future__ import annotations

from datetime import datetime

PERIOD_ORDER = ("day", "week", "month")


def due_periods(
    local: datetime,
    *,
    last_daily: str | None,
    last_weekly: str | None,
    last_monthly: str | None,
    catch_up_hours: int,
) -> list[str]:
    """返回当前时刻应该发布的榜单周期。

    只在本地时间 0 点后的补发窗口内触发；已经发过的周期不会重复。
    ``catch_up_hours=0`` 时仍然只在 0 点这一小时发。
    """
    grace_hours = max(1, catch_up_hours)
    if local.hour >= grace_hours:
        return []

    today = local.date().isoformat()
    due: list[str] = []
    if last_daily != today:
        due.append("day")
    if local.weekday() == 0 and last_weekly != today:
        due.append("week")
    if local.day == 1 and last_monthly != local.strftime("%Y-%m"):
        due.append("month")
    return due


def period_key(local: datetime, period: str) -> str:
    """用于去重的周期 key：日/周用日期，月用 YYYY-MM。"""
    if period == "month":
        return local.strftime("%Y-%m")
    return local.date().isoformat()
