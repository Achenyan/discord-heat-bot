"""SauceNAO 图片搜索（「找鸡」功能）。

这里按 SauceNAO 公开 API 重新实现，不依赖 AstrBot 插件运行时：
- POST https://saucenao.com/search.php
- output_type=2 / db=999
- 支持上传图片字节或图片 URL
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

import aiohttp
import discord

log = logging.getLogger(__name__)

SAUCENAO_SEARCH_URL = "https://saucenao.com/search.php"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class SauceNAOError(RuntimeError):
    """SauceNAO 请求或响应错误。"""


@dataclass(slots=True)
class SauceHit:
    similarity: float
    platform: str
    title: str
    author: str
    url: str | None
    index_id: int


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _platform_name(data: dict[str, Any], index_id: int) -> str:
    names = {
        5: "Pixiv",
        6: "Pixiv",
        9: "Danbooru",
        41: "Twitter",
    }
    if index_id in names:
        return names[index_id]
    index_name = str(data.get("index_name") or "").strip()
    if index_name:
        # 常见格式："Index #41: Twitter"
        if ":" in index_name:
            return index_name.split(":", 1)[1].strip() or index_name
        return index_name
    return f"Index #{index_id}" if index_id else "未知来源"


def _source_url(data: dict[str, Any]) -> str | None:
    pixiv_id = _as_int(data.get("pixiv_id"))
    if pixiv_id:
        return f"https://www.pixiv.net/artworks/{pixiv_id}"

    tweet_id = _as_int(data.get("tweet_id"))
    handle = str(data.get("twitter_user_handle") or "").strip().lstrip("@")
    if tweet_id and handle:
        return f"https://twitter.com/{handle}/status/{tweet_id}"
    if tweet_id:
        return f"https://twitter.com/i/web/status/{tweet_id}"

    danbooru_id = _as_int(data.get("danbooru_id"))
    if danbooru_id:
        return f"https://danbooru.donmai.us/posts/{danbooru_id}"

    ext_urls = data.get("ext_urls")
    if isinstance(ext_urls, list):
        for url in ext_urls:
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url
    return None


def parse_results(
    payload: dict[str, Any],
    *,
    threshold: float = 30.0,
    max_results: int = 3,
) -> list[SauceHit]:
    """把 SauceNAO JSON 转成按相似度排序的结果。"""
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        return []

    hits: list[SauceHit] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        header = item.get("header")
        data = item.get("data")
        if not isinstance(header, dict) or not isinstance(data, dict):
            continue
        similarity = _as_float(header.get("similarity"))
        if similarity < threshold:
            continue
        index_id = _as_int(data.get("index_id"))
        title = str(data.get("title") or data.get("source") or "未命名作品").strip()
        author = str(
            data.get("author_name")
            or data.get("member_name")
            or data.get("twitter_user_handle")
            or "未知作者"
        ).strip()
        hits.append(
            SauceHit(
                similarity=similarity,
                platform=_platform_name(data, index_id),
                title=title,
                author=author,
                url=_source_url(data),
                index_id=index_id,
            )
        )

    hits.sort(key=lambda hit: hit.similarity, reverse=True)
    return hits[: max(1, max_results)]


def format_hits(
    hits: list[SauceHit],
    *,
    threshold: float = 30.0,
    sauce_error: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(title="🔎 找鸡结果", color=0x5865F2)

    if hits:
        lines: list[str] = []
        for index, hit in enumerate(hits, start=1):
            title = hit.title.replace("[", "［").replace("]", "］")
            lines.append(f"#{index} {hit.platform} · {hit.similarity:.1f}%")
            if hit.url:
                lines.append(f"[{title}]({hit.url})")
            else:
                lines.append(title)
            lines.append(f"作者：{hit.author}")
            if index != len(hits):
                lines.append("")
        sauce_value = "\n".join(lines)
    elif sauce_error:
        sauce_value = sauce_error
    else:
        sauce_value = f"没有找到相似度高于 **{threshold:.0f}%** 的结果。"

    embed.add_field(
        name="SauceNAO结果：",
        value=sauce_value[:1024],
        inline=False,
    )
    embed.set_footer(text=f"SauceNAO · 相似度阈值 {threshold:.0f}%")
    return embed


def format_iqdb_embed(hits, *, error: str | None = None) -> discord.Embed:
    """IQDB 结果：前几条匹配 + 下方一张缩略图。"""
    embed = discord.Embed(title="IQDB结果：", color=0x2E86DE)
    if not hits:
        embed.description = error or "没有找到相似度足够的匹配。"
        return embed

    lines: list[str] = []
    for index, hit in enumerate(hits, start=1):
        rating = f" · {hit.rating}" if hit.rating else ""
        lines.append(f"{index}. [{hit.service} · {hit.similarity}%]({hit.url}){rating}")
    embed.description = "\n".join(lines)[:4000]
    if hits[0].thumbnail:
        embed.set_image(url=hits[0].thumbnail)
    return embed


def format_tracemoe_embed(hits, *, error: str | None = None) -> discord.Embed:
    """TraceMoe 结果：番剧 + 集数 + 相似度 + 下方一张截图。"""
    embed = discord.Embed(title="TraceMoe结果：", color=0x9B59B6)
    if not hits:
        embed.description = error or "没有找到相似度足够的番剧。"
        return embed

    lines: list[str] = []
    for index, hit in enumerate(hits, start=1):
        episode = f" 第{hit.episode}集" if hit.episode not in (None, "") else ""
        label = f"{hit.title}{episode}"
        if hit.site_url:
            lines.append(f"{index}. [{label}]({hit.site_url}) · 相似度 {hit.similarity * 100:.0f}%")
        else:
            lines.append(f"{index}. {label} · 相似度 {hit.similarity * 100:.0f}%")
    embed.description = "\n".join(lines)[:4000]
    if hits[0].image:
        embed.set_image(url=hits[0].image)
    return embed


class SauceNAOClient:
    """用 bot 已有的 aiohttp 会话请求 SauceNAO，复用它的代理/连接器。"""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        api_key: str,
        proxy: str | None = None,
        timeout: float = 30.0,
        max_results: int = 3,
    ) -> None:
        self.session = session
        self.api_key = api_key
        self.proxy = proxy
        self.timeout = timeout
        self.max_results = max_results

    def _params(self) -> dict[str, str]:
        return {
            "output_type": "2",
            "db": "999",
            "numres": str(max(6, self.max_results * 3)),
            "hide": "0",
            "api_key": self.api_key,
        }

    async def search_bytes(self, image_bytes: bytes, filename: str = "image.jpg") -> dict[str, Any]:
        if not image_bytes:
            raise SauceNAOError("图片内容为空。")
        form = aiohttp.FormData()
        form.add_field(
            "file",
            image_bytes,
            filename=filename or "image.jpg",
            content_type=_guess_mime(filename),
        )
        return await self._post(data=form)

    async def search_url(self, image_url: str) -> dict[str, Any]:
        if not image_url.lower().startswith(("http://", "https://")):
            raise SauceNAOError("图片链接必须以 http:// 或 https:// 开头。")
        return await self._post(data={"url": image_url})

    async def _post(self, *, data: Any) -> dict[str, Any]:
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/json, text/plain, */*",
        }
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        try:
            async with self.session.post(
                SAUCENAO_SEARCH_URL,
                params=self._params(),
                data=data,
                headers=headers,
                proxy=self.proxy,
                timeout=timeout,
            ) as response:
                body = await response.text()
                status = response.status
        except asyncio.TimeoutError as exc:  # type: ignore[name-defined]
            raise SauceNAOError("请求 SauceNAO 超时。") from exc
        except aiohttp.ClientError as exc:
            raise SauceNAOError(f"SauceNAO 网络请求失败（{type(exc).__name__}）。") from exc

        text = (body or "").strip()
        if status == 429:
            raise SauceNAOError("SauceNAO 请求太频繁（HTTP 429），请稍后再试。")
        if status != 200:
            if "cloudflare" in text.lower() or "just a moment" in text.lower():
                raise SauceNAOError("SauceNAO 被 Cloudflare 拦截，请更换代理节点后重试。")
            raise SauceNAOError(f"SauceNAO 返回 HTTP {status}。")

        if not text.startswith("{"):
            if "cloudflare" in text.lower() or "just a moment" in text.lower():
                raise SauceNAOError("SauceNAO 被 Cloudflare 拦截，请更换代理节点后重试。")
            raise SauceNAOError("SauceNAO 返回了非 JSON 响应。")

        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SauceNAOError("SauceNAO 返回的 JSON 无法解析。") from exc
        if not isinstance(payload, dict):
            raise SauceNAOError("SauceNAO 返回的数据格式异常。")

        header = payload.get("header")
        header = header if isinstance(header, dict) else {}
        header_status = _as_int(header.get("status"))
        if header_status < 0:
            message = str(header.get("message") or "API Key 无效或请求被拒绝")
            raise SauceNAOError(f"SauceNAO 错误：{message}")
        return payload


def _guess_mime(filename: str) -> str:
    lower = (filename or "").lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".gif"):
        return "image/gif"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".bmp"):
        return "image/bmp"
    return "image/jpeg"
