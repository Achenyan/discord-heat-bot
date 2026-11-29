from __future__ import annotations

from heatbot.findchicken import format_iqdb_embed, format_tracemoe_embed
from heatbot.iqdb import parse_iqdb_html
from heatbot.tracemoe import parse_tracemoe

IQDB_HTML = """
<html><body>
<div><table><tr><th>Best match</th></tr>
<tr><td class='image'><a href="http://www.zerochan.net/3420037"><img src='/zerochan/d/7/8/a.jpg' width='104'></a></td></tr>
<tr><td><img alt="icon" src="/icon/zerochan.ico" class="service-icon">Zerochan</td></tr>
<tr><td>1220×1748 [Safe]</td></tr>
<tr><td>59% similarity</td></tr></table></div>
<div><table><tr><th>Additional match</th></tr>
<tr><td class='image'><a href="//gelbooru.com/index.php?page=post&id=1"><img src='//gelbooru/d/1/0/b.jpg'></a></td></tr>
<tr><td><img alt="icon" src="/icon/gelbooru.png" class="service-icon">Gelbooru</td></tr>
<tr><td>1200×900 [Explicit]</td></tr>
<tr><td>41% similarity</td></tr></table></div>
</body></html>
"""


def test_parse_iqdb_extracts_hits() -> None:
    hits = parse_iqdb_html(IQDB_HTML, min_similarity=40, max_results=3)

    assert len(hits) == 2
    assert hits[0].service == "Zerochan"
    assert hits[0].similarity == 59
    assert hits[0].url == "http://www.zerochan.net/3420037"
    assert hits[0].thumbnail == "https://iqdb.org/zerochan/d/7/8/a.jpg"
    assert hits[1].url.startswith("https://gelbooru.com")
    assert hits[1].thumbnail.startswith("https://gelbooru")


def test_parse_iqdb_filters_similarity() -> None:
    assert parse_iqdb_html(IQDB_HTML, min_similarity=55) and len(
        parse_iqdb_html(IQDB_HTML, min_similarity=55)
    ) == 1


def test_format_iqdb_embed_sets_first_thumbnail() -> None:
    hits = parse_iqdb_html(IQDB_HTML, min_similarity=40, max_results=3)
    embed = format_iqdb_embed(hits)
    assert embed.title == "IQDB结果："
    assert embed.image.url == "https://iqdb.org/zerochan/d/7/8/a.jpg"
    assert "Zerochan" in embed.description


TRACEMOE_PAYLOAD = {
    "error": "",
    "result": [
        {
            "similarity": 0.91,
            "episode": 57,
            "image": "https://api.trace.moe/image/abc",
            "anilist": {
                "id": 20552,
                "isAdult": False,
                "siteUrl": "https://anilist.co/anime/20552",
                "title": {"chinese": "游戏王ARC-V", "romaji": "Yu-Gi-Oh! ARC-V"},
            },
        },
        {
            "similarity": 0.5,
            "episode": 1,
            "image": "https://api.trace.moe/image/low",
            "anilist": {"id": 1, "title": {"romaji": "Low Match"}},
        },
    ],
}


def test_parse_tracemoe_filters_and_maps() -> None:
    hits = parse_tracemoe(TRACEMOE_PAYLOAD, min_similarity=0.8, max_results=3)
    assert len(hits) == 1
    assert hits[0].title == "游戏王ARC-V"
    assert hits[0].episode == 57
    assert hits[0].site_url == "https://anilist.co/anime/20552"


def test_format_tracemoe_embed_sets_image() -> None:
    hits = parse_tracemoe(TRACEMOE_PAYLOAD, min_similarity=0.8, max_results=3)
    embed = format_tracemoe_embed(hits)
    assert embed.title == "TraceMoe结果："
    assert embed.image.url == "https://api.trace.moe/image/abc"
    assert "第57集" in embed.description
    assert "91%" in embed.description


def test_embeds_show_error_when_empty() -> None:
    assert "超时" in format_iqdb_embed([], error="IQDB 请求超时").description
    assert "没有找到" in format_tracemoe_embed([]).description
