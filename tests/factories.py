"""测试用数据工厂。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from heatbot.models import PostSample, ScoredPost
from heatbot.scoring import HeatBreakdown

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def make_post(**overrides: object) -> PostSample:
    data: dict[str, object] = {
        "thread_id": 1001,
        "channel_id": 2002,
        "guild_id": 3003,
        "title": "测试帖子",
        "url": "https://discord.com/channels/3003/1001",
        "created_at": NOW - timedelta(days=3),
        "last_activity": NOW - timedelta(hours=1),
        "total_messages": 100,
        "participants": 20,
        "window_messages": 10,
        "window_reactions": 5,
        "window_authors": 8,
        "tags": ("讨论",),
        "archived": False,
        "message_count_estimated": False,
        "sample_size": 60,
    }
    data.update(overrides)
    return PostSample(**data)  # type: ignore[arg-type]


def make_scored(thread_id: int, heat: float, **overrides: object) -> ScoredPost:
    post = make_post(thread_id=thread_id, channel_id=overrides.pop("channel_id", 2002), **overrides)
    breakdown = HeatBreakdown(
        total=heat,
        messages=1.0,
        participants=0.5,
        recent=0.4,
        reactions=0.2,
        freshness=0.9,
        raw=2.1,
    )
    return ScoredPost(post=post, heat=breakdown)
