from __future__ import annotations

import pytest

pytest.importorskip("matplotlib")

from heatbot.charts import ChartUnavailable, render_heat_chart, render_period_chart
from heatbot.models import PeriodPost
from heatbot.scoring import PeriodHeat
from tests.factories import NOW, make_scored


def test_render_chart_returns_png() -> None:
    posts = [make_scored(index, 50.0 - index * 5, title=f"测试帖子 {index}") for index in range(5)]
    buffer = render_heat_chart(posts, "综合讨论 · 热度 Top 5", top_n=5, font="Microsoft YaHei")
    data = buffer.getvalue()
    assert data.startswith(b"\x89PNG")
    assert len(data) > 1_000


def test_render_chart_handles_more_posts_than_top_n() -> None:
    posts = [make_scored(index, 10.0 + index) for index in range(12)]
    data = render_heat_chart(posts, "Top 3", top_n=3).getvalue()
    assert data.startswith(b"\x89PNG")


def test_render_chart_rejects_empty() -> None:
    with pytest.raises(ChartUnavailable):
        render_heat_chart([], "空")


def test_render_period_chart() -> None:
    posts = [
        PeriodPost(
            thread_id=index,
            channel_id=2,
            title=f"周期帖子 {index}",
            url=f"https://discord.com/channels/1/2/{index}",
            created_at=NOW,
            last_activity=NOW,
            added_messages=10,
            added_participants=1,
            reactions=0,
            tags=(),
            heat=PeriodHeat(
                total=30.0 - index * 3,
                messages=1.0,
                participants=0.5,
                reactions=0.0,
                freshness=0.9,
                raw=1.5,
            ),
            estimated=False,
            baseline_at=None,
            latest_at=NOW,
        )
        for index in range(4)
    ]
    data = render_period_chart(posts, "周榜 · 最近 7 天", top_n=4).getvalue()
    assert data.startswith(b"\x89PNG")
