"""IQDB 二次元图库反向搜索（无需 API Key）。"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

import aiohttp

IQDB_URL = "https://iqdb.org/"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_HEADERS = {
    "User-Agent": DEFAULT_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en;q=0.8",
    "Referer": IQDB_URL,
}


class IQDBError(RuntimeError):
    """IQDB 请求或解析错误。"""


@dataclass(slots=True)
class IqdbHit:
    service: str
    similarity: int
    url: str
    thumbnail: str
    rating: str | None


def _absolute_thumb(src: str) -> str:
    src = src.strip()
    if src.startswith("//"):
        return f"https:{src}"
    if src.startswith("/"):
        return f"https://iqdb.org{src}"
    return src


def _absolute_link(href: str) -> str:
    href = href.strip()
    if href.startswith("//"):
        return f"https:{href}"
    return href


def parse_iqdb_html(
    html: str,
    *,
    min_similarity: int = 50,
    max_results: int = 3,
) -> list[IqdbHit]:
    """解析 IQDB 结果页里的 Best/Additional match 表格。"""
    hits: list[IqdbHit] = []
    for match in re.finditer(r"<table>(.*?)</table>", html, re.S | re.I):
        block = match.group(1)
        if "match</th>" not in block:
            continue
        similarity_match = re.search(r"(\d+)%\s*similarity", block)
        if similarity_match is None:
            continue
        similarity = int(similarity_match.group(1))
        if similarity < min_similarity:
            continue
        link = re.search(r"<a href=\"([^\"]+)\"", block)
        thumb = re.search(r"<img src='([^']+)'", block)
        if link is None or thumb is None:
            continue
        service = re.search(r'class="service-icon">([^<]+)</td>', block)
        rating = re.search(r"\[([A-Za-z]+)\]", block)
        hits.append(
            IqdbHit(
                service=service.group(1).strip() if service else "IQDB",
                similarity=similarity,
                url=_absolute_link(link.group(1)),
                thumbnail=_absolute_thumb(thumb.group(1)),
                rating=rating.group(1) if rating else None,
            )
        )
        if len(hits) >= max_results:
            break
    return hits


class IQDBClient:
    """复用 bot 的 aiohttp 会话请求 IQDB。"""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        proxy: str | None = None,
        timeout: float = 40.0,
        min_similarity: int = 50,
        max_results: int = 3,
    ) -> None:
        self.session = session
        self.proxy = proxy
        self.timeout = timeout
        self.min_similarity = min_similarity
        self.max_results = max_results

    async def search_bytes(self, image_bytes: bytes, filename: str = "image.jpg") -> list[IqdbHit]:
        if not image_bytes:
            raise IQDBError("图片内容为空。")
        form = aiohttp.FormData()
        form.add_field("file", image_bytes, filename=filename or "image.jpg", content_type="image/jpeg")
        return await self._post(form)

    async def search_url(self, image_url: str) -> list[IqdbHit]:
        if not image_url.lower().startswith(("http://", "https://")):
            raise IQDBError("图片链接必须以 http:// 或 https:// 开头。")
        form = aiohttp.FormData()
        form.add_field("url", image_url)
        return await self._post(form)

    async def _post(self, form: aiohttp.FormData) -> list[IqdbHit]:
        try:
            async with self.session.post(
                IQDB_URL,
                data=form,
                headers=_HEADERS,
                proxy=self.proxy,
                timeout=aiohttp.ClientTimeout(total=self.timeout),
                allow_redirects=True,
            ) as response:
                html = await response.text()
                status = response.status
        except asyncio.TimeoutError as exc:
            raise IQDBError("IQDB 请求超时，请稍后再试。") from exc
        except aiohttp.ClientError as exc:
            raise IQDBError(f"连接 IQDB 失败（{type(exc).__name__}）。") from exc

        if status != 200:
            raise IQDBError(f"IQDB 返回 HTTP {status}。")
        if "similarity" not in html and "queue(" in html:
            raise IQDBError("IQDB 正在排队，请稍后再试。")
        if "Just a moment" in html or "cf-browser-verification" in html:
            raise IQDBError("IQDB 被 Cloudflare 拦截，请更换代理节点。")
        return parse_iqdb_html(
            html,
            min_similarity=self.min_similarity,
            max_results=self.max_results,
        )
