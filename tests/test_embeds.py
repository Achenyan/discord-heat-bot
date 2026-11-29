from __future__ import annotations

from pathlib import Path
from datetime import timedelta

import discord

from heatbot.config import load_settings
from heatbot.embeds import (
    error_embed,
    overview_embed,
    period_embed,
    period_image_embeds,
    post_embed,
    ranking_embed,
    ranking_image_embeds,
    settings_embed,
)
from heatbot.models import ChannelHeat, GuildHeat, PeriodPost
from heatbot.period import PERIODS, PeriodRanking
from heatbot.scoring import PeriodHeat
from tests.factories import NOW, make_scored


def make_settings(tmp_path: Path):
    return load_settings(tmp_path / "config.yaml")


def make_guild_heat(channels: int = 3, posts: int = 2) -> GuildHeat:
    channel_heats = []
    for channel_index in range(channels):
        channel_heats.append(
            ChannelHeat(
                guild_id=1,
                channel_id=1000 + channel_index,
                channel_name=f"分区-{channel_index}",
                posts=[
                    make_scored(
                        thread_id=channel_index * 100 + post_index,
                        heat=50.0 - post_index,
                        tags=("讨论",) if post_index == 0 else (),
                        window_messages=post_index,
                    )
                    for post_index in range(posts)
                ],
                scanned_at=NOW,
            )
        )
    return GuildHeat(guild_id=1, guild_name="测试服务器", channels=channel_heats, scanned_at=NOW)


def test_overview_embed_fits_discord_limits(tmp_path: Path) -> None:
    embed = overview_embed(make_guild_heat(channels=30), make_settings(tmp_path))
    assert len(embed.fields) <= 25
    assert len(embed) <= 6000
    assert "测试服务器" in embed.title


def test_overview_embed_field_budget_with_notes(tmp_path: Path) -> None:
    guild_heat = make_guild_heat(channels=30)
    guild_heat.channels.append(
        ChannelHeat(
            guild_id=1,
            channel_id=9999,
            channel_name="空分区",
            posts=[],
            scanned_at=NOW,
            errors=["无法读取帖子列表"],
        )
    )
    embed = overview_embed(guild_heat, make_settings(tmp_path))
    assert len(embed.fields) <= 25
    assert len(embed) <= 6000
    assert any("部分数据缺失" in field.name for field in embed.fields)


def test_ranking_embed_fits_discord_limits(tmp_path: Path) -> None:
    guild_heat = make_guild_heat(channels=2, posts=10)
    settings = make_settings(tmp_path)
    embed = ranking_embed("全部分区", guild_heat.posts, settings, total=20, cached=True)
    assert len(embed.fields) <= 20
    assert len(embed) <= 6000
    assert "缓存命中" in embed.footer.text


def test_ranking_embed_handles_empty(tmp_path: Path) -> None:
    embed = ranking_embed("全部分区", [], make_settings(tmp_path), total=0, cached=False)
    assert "暂无数据" in embed.fields[0].name


def test_post_embed(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    scored = make_scored(1, 62.4)
    scored.previous_heat = 50.0
    embed = post_embed(scored, settings, channel_name="综合讨论")
    assert embed.url == scored.post.url
    assert "62.4" in embed.description
    assert len(embed.fields) >= 5


def test_settings_embed(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    embed = settings_embed(settings, {"snapshots": 12, "oldest": "2026-01-01", "newest": "2026-01-02"})
    assert len(embed) <= 6000


def test_error_embed_is_red() -> None:
    embed = error_embed("失败")
    assert embed.color == discord.Color(0xED4245)


def make_period_post(thread_id: int, heat: float) -> PeriodPost:
    return PeriodPost(
        thread_id=thread_id,
        channel_id=2,
        title=f"周期帖子 {thread_id}",
        url=f"https://discord.com/channels/1/{thread_id}",
        created_at=NOW - timedelta(days=2),
        last_activity=NOW - timedelta(hours=1),
        added_messages=42,
        added_participants=3,
        reactions=7,
        tags=("讨论",),
        heat=PeriodHeat(
            total=heat,
            messages=1.5,
            participants=0.6,
            reactions=0.2,
            freshness=0.9,
            raw=2.3,
        ),
        estimated=False,
        baseline_at=NOW - timedelta(days=1),
        latest_at=NOW,
    )


def test_period_embed_fits_discord_limits(tmp_path: Path) -> None:
    ranking = PeriodRanking(
        spec=PERIODS["day"],
        posts=[make_period_post(1, 40.0), make_period_post(2, 20.0)],
        total_candidates=2,
        period_start=NOW - timedelta(days=1),
        coverage_start=NOW - timedelta(days=30),
        coverage_end=NOW,
        estimated_count=0,
        partial=False,
    )
    embed = period_embed(ranking, make_settings(tmp_path))
    assert "日榜" in embed.title
    assert len(embed.fields) == 2
    assert len(embed) <= 6000
    assert embed.fields[0].name == "#1"
    assert "热度" in embed.fields[0].value
    assert "新增消息" not in embed.fields[0].value


def test_period_embed_empty(tmp_path: Path) -> None:
    ranking = PeriodRanking(
        spec=PERIODS["week"],
        posts=[],
        total_candidates=0,
        period_start=NOW - timedelta(days=7),
        coverage_start=None,
        coverage_end=None,
        estimated_count=0,
        partial=True,
    )
    embed = period_embed(ranking, make_settings(tmp_path))
    assert "暂无数据" in (embed.description or "")


def test_period_embed_twenty_posts_fits(tmp_path: Path) -> None:
    ranking = PeriodRanking(
        spec=PERIODS["month"],
        posts=[make_period_post(index, 50.0 - index) for index in range(1, 21)],
        total_candidates=20,
        period_start=NOW - timedelta(days=30),
        coverage_start=NOW - timedelta(days=40),
        coverage_end=NOW,
        estimated_count=0,
        partial=False,
    )
    embed = period_embed(ranking, make_settings(tmp_path))
    assert len(embed.fields) == 20
    assert len(embed) <= 6000


def test_period_image_embeds_puts_image_under_each_post(tmp_path: Path) -> None:
    ranking = PeriodRanking(
        spec=PERIODS["day"],
        posts=[make_period_post(1, 40.0), make_period_post(2, 20.0)],
        total_candidates=2,
        period_start=NOW - timedelta(days=1),
        coverage_start=NOW - timedelta(days=30),
        coverage_end=NOW,
        estimated_count=0,
        partial=False,
    )
    header, embeds = period_image_embeds(
        ranking,
        make_settings(tmp_path),
        {1: "https://cdn.example/1.png", 2: "https://cdn.example/2.png"},
    )

    assert "日榜" in header
    assert len(embeds) == 2
    assert embeds[0].image.url == "https://cdn.example/1.png"
    assert embeds[1].image.url == "https://cdn.example/2.png"
    assert "热度" in (embeds[0].description or "")


def test_ranking_image_embeds_uses_first_image(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    posts = [make_scored(1, 62.4), make_scored(2, 40.0)]
    header, embeds = ranking_image_embeds(
        "全部分区",
        posts,
        settings,
        {1: "https://cdn.example/1.png"},
        total=2,
    )

    assert "帖子热度排行" in header
    assert len(embeds) == 2
    assert embeds[0].image.url == "https://cdn.example/1.png"
    assert embeds[1].image.url == "attachment://day_placeholder.png"


def test_period_image_embeds_marks_failed_download(tmp_path: Path) -> None:
    ranking = PeriodRanking(
        spec=PERIODS["day"],
        posts=[make_period_post(1, 40.0), make_period_post(2, 20.0)],
        total_candidates=2,
        period_start=NOW - timedelta(days=1),
        coverage_start=NOW - timedelta(days=30),
        coverage_end=NOW,
        estimated_count=0,
        partial=False,
    )
    _header, embeds = period_image_embeds(
        ranking,
        make_settings(tmp_path),
        {},
        failed_tids={1},
    )

    assert "本贴图片下载未完成" in (embeds[0].description or "")
    assert "本贴图片下载未完成" not in (embeds[1].description or "")


def test_period_placeholder_uses_placeholder_for_every_post(tmp_path: Path) -> None:
    ranking = PeriodRanking(
        spec=PERIODS["day"],
        posts=[make_period_post(1, 40.0), make_period_post(2, 20.0)],
        total_candidates=2,
        period_start=NOW - timedelta(days=1),
        coverage_start=NOW - timedelta(days=30),
        coverage_end=NOW,
        estimated_count=0,
        partial=False,
    )
    _header, embeds = period_image_embeds(
        ranking,
        make_settings(tmp_path),
        {},
        placeholder=True,
    )

    assert len(embeds) == 2
    assert all(embed.image.url == "attachment://day_placeholder.png" for embed in embeds)
