from __future__ import annotations

import asyncio

from heatbot.bot import HeatBot
from heatbot.cogs.findchicken import FindChickenCog
from heatbot.config import load_settings
from heatbot.findchicken import format_hits, parse_results

SAMPLE = {
    "header": {"status": 0},
    "results": [
        {
            "header": {"similarity": "92.3"},
            "data": {
                "index_id": 5,
                "title": "测试作品",
                "author_name": "测试画师",
                "pixiv_id": 123456,
            },
        },
        {
            "header": {"similarity": "18.0"},
            "data": {
                "index_id": 41,
                "title": "低相似度",
                "twitter_user_handle": "someone",
                "tweet_id": 999,
            },
        },
    ],
}


def test_parse_results_filters_threshold_and_builds_pixiv_url() -> None:
    hits = parse_results(SAMPLE, threshold=30, max_results=3)

    assert len(hits) == 1
    assert hits[0].platform == "Pixiv"
    assert hits[0].similarity == 92.3
    assert hits[0].url == "https://www.pixiv.net/artworks/123456"
    assert hits[0].author == "测试画师"


def test_parse_results_supports_twitter_and_danbooru() -> None:
    payload = {
        "header": {"status": 0},
        "results": [
            {
                "header": {"similarity": "80"},
                "data": {
                    "index_id": 41,
                    "title": "推文",
                    "twitter_user_handle": "@artist",
                    "tweet_id": 42,
                },
            },
            {
                "header": {"similarity": "70"},
                "data": {
                    "index_id": 9,
                    "title": "Danbooru 图",
                    "danbooru_id": 777,
                },
            },
        ],
    }

    hits = parse_results(payload, threshold=30, max_results=3)

    assert hits[0].url == "https://twitter.com/artist/status/42"
    assert hits[1].url == "https://danbooru.donmai.us/posts/777"


def test_parse_results_returns_empty_below_threshold() -> None:
    assert parse_results(SAMPLE, threshold=99, max_results=3) == []


def test_format_hits_empty_message() -> None:
    embed = format_hits([], threshold=30)
    assert embed.description is None
    assert [field.name for field in embed.fields] == ["SauceNAO结果："]
    assert "没有找到" in embed.fields[0].value
    assert "30%" in (embed.footer.text or "")


def test_sauce_section_contains_hits() -> None:
    hits = parse_results(SAMPLE, threshold=30, max_results=3)
    embed = format_hits(hits, threshold=30)

    assert [field.name for field in embed.fields] == ["SauceNAO结果："]
    assert "#1 Pixiv · 92.3%" in embed.fields[0].value
    assert "https://www.pixiv.net/artworks/123456" in embed.fields[0].value


def test_findchicken_command_name_is_chinese(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)

    async def scenario() -> list[str]:
        await bot.add_cog(FindChickenCog(bot))
        try:
            return [command.name for command in bot.tree.get_commands()]
        finally:
            await bot.close()

    names = asyncio.run(scenario())
    assert "找鸡" in names
