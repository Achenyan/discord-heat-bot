from __future__ import annotations

from datetime import timedelta

import pytest

from heatbot.config import load_settings
from heatbot.daily_carry import DailyCarryStore
from heatbot.models import PeriodData, PeriodRecord, SnapshotPoint
from heatbot.period import PERIODS, build_period_ranking
from tests.factories import NOW


def point(total: int, participants: int, *, at, reactions: int = 0) -> SnapshotPoint:
    return SnapshotPoint(
        captured_at=at,
        total_messages=total,
        participants=participants,
        window_reactions=reactions,
        heat=10.0,
    )


def record(
    thread_id: int,
    baseline: SnapshotPoint | None,
    latest: SnapshotPoint,
    *,
    channel_id: int = 2,
    created_at=None,
    last_activity=None,
    tags=(),
    estimated: bool = False,
) -> PeriodRecord:
    return PeriodRecord(
        thread_id=thread_id,
        channel_id=channel_id,
        title=f"帖子 {thread_id}",
        created_at=created_at or NOW - timedelta(days=30),
        last_activity=last_activity or NOW - timedelta(hours=1),
        tags=tuple(tags),
        earliest=baseline or latest,
        latest=latest,
        baseline=baseline,
        estimated=estimated,
    )


def make_data() -> PeriodData:
    return PeriodData(
        records=[
            record(1, point(100, 10, at=NOW - timedelta(days=2)), point(150, 15, at=NOW, reactions=7)),
            record(
                2,
                point(0, 0, at=NOW - timedelta(days=1)),
                point(20, 4, at=NOW, reactions=2),
                created_at=NOW - timedelta(days=1),
            ),
            record(3, point(10, 2, at=NOW - timedelta(days=1)), point(10, 2, at=NOW)),
        ],
        coverage_start=NOW - timedelta(days=30),
        coverage_end=NOW,
        snapshot_count=8,
    )


def test_day_ranking_applies_previous_day_carry(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    store = DailyCarryStore(tmp_path / "daily_carry.json").open()

    def day_data(at):
        baseline = point(0, 0, at=at - timedelta(days=1))
        latest = point(40, 5, at=at)
        return PeriodData(
            records=[
                PeriodRecord(
                    thread_id=1,
                    channel_id=2,
                    title="延续测试",
                    created_at=NOW - timedelta(days=10),
                    last_activity=at,
                    tags=(),
                    earliest=baseline,
                    latest=latest,
                    baseline=baseline,
                    estimated=False,
                )
            ],
            coverage_start=at - timedelta(days=30),
            coverage_end=at,
            snapshot_count=2,
        )

    first = build_period_ranking(
        day_data(NOW),
        PERIODS["day"],
        settings,
        guild_id=1,
        now=NOW,
        daily_carry=store,
    )
    base = first.posts[0].heat.total

    second = build_period_ranking(
        day_data(NOW + timedelta(days=1)),
        PERIODS["day"],
        settings,
        guild_id=1,
        now=NOW + timedelta(days=1),
        daily_carry=store,
    )
    assert second.posts[0].heat.carry_over == pytest.approx(round(base * 0.33, 1))
    assert second.posts[0].heat.total == pytest.approx(
        round(second.posts[0].heat.total - second.posts[0].heat.carry_over, 1)
        + round(base * 0.33, 1),
        abs=0.2,
    )


def test_day_ranking_uses_new_activity(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    ranking = build_period_ranking(make_data(), PERIODS["day"], settings, guild_id=1, now=NOW)

    assert [item.thread_id for item in ranking.posts] == [1, 2]
    first = ranking.posts[0]
    assert first.added_messages == 50
    assert first.added_participants == 5
    assert first.reactions == 7
    assert first.url == "https://discord.com/channels/1/1"
    assert ranking.total_candidates == 2
    assert ranking.estimated_count == 0
    assert ranking.partial is False
    assert ranking.coverage_days == pytest.approx(1.0)


def test_week_ranking_ignores_daily_reactions(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    ranking = build_period_ranking(make_data(), PERIODS["week"], settings, guild_id=1, now=NOW)
    assert all(item.reactions == 0 for item in ranking.posts)
    assert ranking.coverage_days == pytest.approx(7.0)


def test_ranking_limit_and_candidates(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    ranking = build_period_ranking(make_data(), PERIODS["day"], settings, guild_id=1, now=NOW, limit=1)
    assert len(ranking.posts) == 1
    assert ranking.total_candidates == 2


def test_ranking_channel_filter(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    data = make_data()
    data.records[1].channel_id = 3
    ranking = build_period_ranking(
        data, PERIODS["day"], settings, guild_id=1, now=NOW, channel_id=2
    )
    assert [item.thread_id for item in ranking.posts] == [1]


def test_ranking_allowed_channel_ids(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    data = make_data()
    data.records[1].channel_id = 3
    ranking = build_period_ranking(
        data,
        PERIODS["day"],
        settings,
        guild_id=1,
        now=NOW,
        allowed_channel_ids={2},
    )
    assert [item.thread_id for item in ranking.posts] == [1]


def test_partial_coverage(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    data = make_data()
    data.coverage_start = NOW - timedelta(hours=2)
    ranking = build_period_ranking(data, PERIODS["day"], settings, guild_id=1, now=NOW)
    assert ranking.partial is True
    assert ranking.coverage_days == pytest.approx(2 / 24)


def test_empty_data(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    ranking = build_period_ranking(
        PeriodData(), PERIODS["month"], settings, guild_id=1, now=NOW
    )
    assert ranking.posts == []
    assert ranking.total_candidates == 0
    assert ranking.partial is True
    assert ranking.coverage_days is None


def test_estimated_count(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    data = make_data()
    data.records[0].estimated = True
    ranking = build_period_ranking(data, PERIODS["day"], settings, guild_id=1, now=NOW)
    assert ranking.estimated_count == 1
