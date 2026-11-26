from __future__ import annotations

from datetime import datetime, timezone

from heatbot.analytics import filter_by_tag, summarize, top_tags
from heatbot.models import ChannelHeat
from tests.factories import NOW, make_scored


def make_channel() -> ChannelHeat:
    return ChannelHeat(
        guild_id=1,
        channel_id=2,
        channel_name="综合讨论",
        posts=[
            make_scored(1, 50.0, tags=("公告", "讨论"), window_messages=0, total_messages=10),
            make_scored(2, 30.0, tags=("讨论",), window_messages=5, total_messages=30),
            make_scored(3, 10.0, tags=(), window_messages=0, total_messages=5),
        ],
        scanned_at=NOW,
    )


def test_summarize() -> None:
    summary = summarize(make_channel())
    assert summary.posts == 3
    assert summary.active == 1
    assert summary.messages == 45
    assert summary.average_heat == 30.0
    assert summary.hottest is not None
    assert summary.hottest.post.thread_id == 1
    assert summary.tags == [("讨论", 2), ("公告", 1)]


def test_top_tags_limits() -> None:
    posts = make_channel().posts
    assert top_tags(posts, limit=1) == [("讨论", 2)]


def test_filter_by_tag_is_case_insensitive() -> None:
    posts = make_channel().posts
    assert [item.post.thread_id for item in filter_by_tag(posts, "讨论")] == [1, 2]
    assert [item.post.thread_id for item in filter_by_tag(posts, "#公告")] == [1]
    assert filter_by_tag(posts, "不存在") == []
    assert filter_by_tag(posts, "") == posts


def test_empty_channel_summary() -> None:
    channel = ChannelHeat(
        guild_id=1,
        channel_id=2,
        channel_name="空分区",
        posts=[],
        scanned_at=datetime.now(timezone.utc),
    )
    summary = summarize(channel)
    assert summary.posts == 0
    assert summary.average_heat == 0
    assert summary.hottest is None
