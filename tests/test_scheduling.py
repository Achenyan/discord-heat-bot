from __future__ import annotations

from datetime import datetime, timezone

from heatbot.scheduling import due_periods, period_key


def test_monday_publishes_daily_and_weekly() -> None:
    local = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)  # Monday
    due = due_periods(
        local,
        last_daily=None,
        last_weekly=None,
        last_monthly="2025-12",
        catch_up_hours=3,
    )
    assert due == ["day", "week"]


def test_month_first_can_publish_all_three() -> None:
    local = datetime(2026, 6, 1, 0, 0, tzinfo=timezone.utc)  # Monday + 1st
    due = due_periods(
        local,
        last_daily=None,
        last_weekly=None,
        last_monthly=None,
        catch_up_hours=3,
    )
    assert due == ["day", "week", "month"]


def test_already_sent_is_skipped() -> None:
    local = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
    due = due_periods(
        local,
        last_daily="2026-01-05",
        last_weekly="2026-01-05",
        last_monthly="2026-01",
        catch_up_hours=3,
    )
    assert due == []


def test_after_catch_up_window() -> None:
    local = datetime(2026, 1, 5, 3, 0, tzinfo=timezone.utc)
    due = due_periods(
        local,
        last_daily=None,
        last_weekly=None,
        last_monthly=None,
        catch_up_hours=3,
    )
    assert due == []


def test_catch_up_zero_still_runs_at_midnight() -> None:
    local = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
    due = due_periods(
        local,
        last_daily=None,
        last_weekly=None,
        last_monthly="2026-01",
        catch_up_hours=0,
    )
    assert due == ["day", "week"]


def test_period_key() -> None:
    local = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
    assert period_key(local, "day") == "2026-01-05"
    assert period_key(local, "week") == "2026-01-05"
    assert period_key(local, "month") == "2026-01"
