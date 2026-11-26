from __future__ import annotations

from datetime import timedelta

import pytest

from heatbot.config import ScoringSettings
from heatbot.scoring import (
    comment_multiplier,
    compute_heat,
    compute_period_heat,
    freshness,
    tier_of,
    trend_pct,
)
from tests.factories import NOW, make_post


@pytest.mark.parametrize(
    ("comments", "expected"),
    [(0, 0.5), (19, 0.5), (20, 1.0), (30, 1.0), (31, 1.5), (100, 1.5)],
)
def test_comment_multiplier_thresholds(comments: int, expected: float) -> None:
    assert comment_multiplier(comments) == pytest.approx(expected)


def test_comment_multiplier_changes_message_component() -> None:
    low = compute_heat(make_post(total_messages=19), ScoringSettings(), NOW)
    normal = compute_heat(make_post(total_messages=20), ScoringSettings(), NOW)
    high = compute_heat(make_post(total_messages=31), ScoringSettings(), NOW)

    assert low.comment_multiplier == pytest.approx(0.5)
    assert normal.comment_multiplier == pytest.approx(1.0)
    assert high.comment_multiplier == pytest.approx(1.5)
    assert high.messages > normal.messages > low.messages


def test_more_reactions_means_higher_heat() -> None:
    quiet = compute_heat(make_post(window_reactions=0), ScoringSettings(), NOW)
    reactive = compute_heat(make_post(window_reactions=200), ScoringSettings(), NOW)
    assert reactive.total > quiet.total
    assert reactive.reactions > quiet.reactions


def test_more_messages_means_higher_heat() -> None:
    quiet = compute_heat(make_post(total_messages=5), ScoringSettings(), NOW)
    busy = compute_heat(make_post(total_messages=5000), ScoringSettings(), NOW)
    assert busy.total > quiet.total


def test_each_positive_metric_increases_heat() -> None:
    base = compute_heat(make_post(), ScoringSettings(), NOW).total
    assert compute_heat(make_post(participants=500), ScoringSettings(), NOW).total > base
    assert compute_heat(make_post(window_messages=500), ScoringSettings(), NOW).total > base
    assert compute_heat(make_post(window_reactions=500), ScoringSettings(), NOW).total > base


def test_stale_post_scores_lower() -> None:
    fresh = compute_heat(make_post(last_activity=NOW - timedelta(hours=1)), ScoringSettings(), NOW)
    stale = compute_heat(make_post(last_activity=NOW - timedelta(days=90)), ScoringSettings(), NOW)
    assert fresh.total > stale.total
    assert stale.total > 0


def test_heat_is_capped() -> None:
    scoring = ScoringSettings(cap=50)
    huge = compute_heat(
        make_post(total_messages=10_000_000, participants=1_000_000, window_messages=1_000_000),
        scoring,
        NOW,
    )
    assert huge.total == pytest.approx(50.0)


def test_scale_is_linear() -> None:
    base = compute_heat(make_post(), ScoringSettings(scale=10), NOW).total
    doubled = compute_heat(make_post(), ScoringSettings(scale=20), NOW).total
    assert doubled == pytest.approx(min(100.0, base * 2), abs=0.2)


def test_freshness_half_life_and_floor() -> None:
    assert freshness(NOW - timedelta(hours=72), NOW, half_life_hours=72, floor=0.15) == pytest.approx(0.5)
    assert freshness(NOW, NOW, half_life_hours=72, floor=0.15) == pytest.approx(1.0)
    assert freshness(NOW - timedelta(days=3650), NOW, half_life_hours=72, floor=0.15) == pytest.approx(0.15)


def test_weights_only_apply_to_their_metric() -> None:
    only_messages = ScoringSettings(weights={"messages": 1.0, "participants": 0, "recent": 0, "reactions": 0})
    result = compute_heat(make_post(participants=999, window_messages=999), only_messages, NOW)
    assert result.participants == 0
    assert result.recent == 0
    assert result.messages > 0


def test_zero_activity_scores_zero() -> None:
    empty = make_post(
        total_messages=0,
        participants=0,
        window_messages=0,
        window_reactions=0,
        window_authors=0,
        last_activity=NOW,
    )
    assert compute_heat(empty, ScoringSettings(), NOW).total == 0


@pytest.mark.parametrize(
    ("value", "expected"),
    [(60.0, "爆"), (59.9, "热"), (35.0, "热"), (34.9, "温"), (15.0, "温"), (14.9, "冷")],
)
def test_tiers(value: float, expected: str) -> None:
    assert tier_of(value, ScoringSettings()) == expected


def test_trend_pct() -> None:
    assert trend_pct(30, 20) == pytest.approx(50.0)
    assert trend_pct(10, 20) == pytest.approx(-50.0)
    assert trend_pct(10, None) is None
    assert trend_pct(10, 0) is None


def test_period_heat_rewards_added_activity() -> None:
    low = compute_period_heat(
        added_messages=1,
        added_participants=0,
        reactions=0,
        last_activity=NOW - timedelta(hours=1),
        scoring=ScoringSettings(),
        now=NOW,
    )
    high = compute_period_heat(
        added_messages=200,
        added_participants=20,
        reactions=10,
        last_activity=NOW - timedelta(hours=1),
        scoring=ScoringSettings(),
        now=NOW,
    )
    assert high.total > low.total
    assert high.messages > low.messages
    assert high.participants > low.participants
    assert high.reactions > low.reactions


def test_period_heat_zero_activity_is_zero() -> None:
    result = compute_period_heat(
        added_messages=0,
        added_participants=0,
        reactions=0,
        last_activity=NOW,
        scoring=ScoringSettings(),
        now=NOW,
    )
    assert result.total == 0


def test_period_heat_is_capped() -> None:
    result = compute_period_heat(
        added_messages=10_000_000,
        added_participants=1_000_000,
        reactions=1_000_000,
        last_activity=NOW,
        scoring=ScoringSettings(cap=50),
        now=NOW,
    )
    assert result.total == pytest.approx(50.0)
