from __future__ import annotations

from datetime import datetime, timezone

from heatbot.daily_carry import DailyCarryStore
from heatbot.models import PeriodPost
from heatbot.scoring import PeriodHeat

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_post(thread_id: int, heat: float, *, added: int = 10) -> PeriodPost:
    return PeriodPost(
        thread_id=thread_id,
        channel_id=1,
        title=f"帖子 {thread_id}",
        url=f"https://discord.com/channels/1/{thread_id}",
        created_at=NOW,
        last_activity=NOW,
        added_messages=added,
        added_participants=1,
        reactions=0,
        tags=(),
        heat=PeriodHeat(
            total=heat,
            messages=1.0,
            participants=1.0,
            reactions=0.0,
            freshness=1.0,
            raw=1.0,
        ),
        estimated=False,
        baseline_at=NOW,
        latest_at=NOW,
    )


def test_daily_carry_adds_33_percent_next_day(tmp_path) -> None:
    store = DailyCarryStore(tmp_path / "daily_carry.json").open()

    day1 = [make_post(1, 10.0)]
    top1 = store.apply(1, "2026-01-01", day1, top_n=1, cap=100)
    assert top1[0].heat.total == 10.0

    day2 = [make_post(1, 5.0)]
    top2 = store.apply(1, "2026-01-02", day2, top_n=1, cap=100)
    assert top2[0].heat.total == 8.3  # 5 + 10 * 0.33
    assert top2[0].heat.carry_over == 3.3


def test_daily_carry_is_idempotent_for_same_day(tmp_path) -> None:
    store = DailyCarryStore(tmp_path / "daily_carry.json").open()
    store.apply(1, "2026-01-01", [make_post(1, 10.0)], top_n=1, cap=100)

    again = store.apply(1, "2026-01-01", [make_post(1, 100.0)], top_n=1, cap=100)
    assert again[0].heat.total == 10.0


def test_daily_carry_stops_after_three_on_days(tmp_path) -> None:
    store = DailyCarryStore(tmp_path / "daily_carry.json").open()
    store.apply(1, "2026-01-01", [make_post(1, 10.0)], top_n=1, cap=100)
    store.apply(1, "2026-01-02", [make_post(1, 0.0, added=0)], top_n=1, cap=100)
    store.apply(1, "2026-01-03", [make_post(1, 0.0, added=0)], top_n=1, cap=100)

    day4 = store.apply(1, "2026-01-04", [make_post(1, 0.0, added=0)], top_n=1, cap=100)
    assert day4[0].heat.carry_over == 0.0
    assert day4[0].heat.total == 0.0


def test_daily_carry_state_removed_after_three_off_days(tmp_path) -> None:
    store = DailyCarryStore(tmp_path / "daily_carry.json").open()
    store.apply(1, "2026-01-01", [make_post(1, 10.0)], top_n=1, cap=100)

    for day in ("2026-01-02", "2026-01-03", "2026-01-04"):
        store.apply(1, day, [make_post(1, 0.0, added=0), make_post(2, 100.0)], top_n=1, cap=100)

    assert not store.has_state(1, 1)
