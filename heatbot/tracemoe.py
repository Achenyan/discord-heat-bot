"""TraceMoe 动漫截图检索（无需 API Key）。

官方接口：https://api.trace.moe/search
返回 JSON，包含番剧名、集数、相似度、截图等。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import aiohttp

TRACEMOE_URL = "https://api.trace.moe/search"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


class TraceMoeError(RuntimeError):
    """TraceMoe 请求或解析错误。"""


@dataclass(slots=True)
class TraceMoeHit:
    title: str
    episode: int | str | None
    similarity: float
    image: str | None
    site_url: str | None
    is_adult: bool


def _pick_title(anilist: dict[str, Any]) -> str:
    titles = anilist.get("title")
    if isinstance(titles, dict):
        for key in ("chinese", "romaji", "english", "native"):
            value = titles.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return "未知番剧"


def parse_tracemoe(
    payload: dict[str, Any],
    *,
    min_similarity: float = 0.8,
    max_results: int = 3,
) -> list[TraceMoeHit]:
    results = payload.get("result")
    if not isinstance(results, list):
        return []

    hits: list[TraceMoeHit] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        try:
            similarity = float(item.get("similarity") or 0.0)
        except (TypeError, ValueError):
            similarity = 0.0
        if similarity < min_similarity:
            continue
        anilist = item.get("anilist") if isinstance(item.get("anilist"), dict) else {}
        anime_id = anilist.get("id")
        site_url = anilist.get("siteUrl") or (
            f"https://anilist.co/anime/{anime_id}" if anime_id else None
        )
        image = item.get("image")
        hits.append(
            TraceMoeHit(
                title=_pick_title(anilist),
                episode=item.get("episode"),
                similarity=similarity,
                image=image if isinstance(image, str) and image.startswith("http") else None,
                site_url=site_url,
                is_adult=bool(anilist.get("isAdult")),
            )
        )
        if len(hits) >= max_results:
            break
    return hits


class TraceMoeClient:
    """复用 bot 的 aiohttp 会话调用 TraceMoe。"""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        proxy: str | None = None,
        timeout: float = 40.0,
        min_similarity: float = 0.8,
        max_results: int = 3,
    ) -> None:
        self.session = session
        self.proxy = proxy
        self.timeout = timeout
        self.min_similarity = min_similarity
        self.max_results = max_results

    async def search_bytes(self, image_bytes: bytes, filename: str = "image.jpg") -> list[TraceMoeHit]:
        if not image_bytes:
            raise TraceMoeError("图片内容为空。")
        form = aiohttp.FormData()
        form.add_field("file", image_bytes, filename=filename or "image.jpg", content_type="image/jpeg")
        return await self._request(method="post", params={"anilistInfo": "true"}, data=form)

    async def search_url(self, image_url: str) -> list[TraceMoeHit]:
        if not image_url.lower().startswith(("http://", "https://")):
            raise TraceMoeError("图片链接必须以 http:// 或 https:// 开头。")
        return await self._request(
            method="get",
            params={"url": image_url, "anilistInfo": "true"},
        )

    async def _request(self, *, method: str, params: dict[str, str], data: Any = None) -> list[TraceMoeHit]:
        headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
        try:
            async with self.session.request(
                method.upper(),
                TRACEMOE_URL,
                params=params,
                data=data,
                headers=headers,
                proxy=self.proxy,
                timeout=aiohttp.ClientTimeout(total=self.timeout),
            ) as response:
                status = response.status
                if status == 429:
                    raise TraceMoeError("TraceMoe 请求太频繁（429），请稍后再试。")
                if status >= 400:
                    raise TraceMoeError(f"TraceMoe 返回 HTTP {status}。")
                payload = await response.json(content_type=None)
        except asyncio.TimeoutError as exc:
            raise TraceMoeError("TraceMoe 请求超时，请稍后再试。") from exc
        except aiohttp.ClientError as exc:
            raise TraceMoeError(f"连接 TraceMoe 失败（{type(exc).__name__}）。") from exc
        except ValueError as exc:
            raise TraceMoeError("TraceMoe 返回的 JSON 无法解析。") from exc

        if not isinstance(payload, dict):
            raise TraceMoeError("TraceMoe 返回的数据格式异常。")
        error = payload.get("error")
        if isinstance(error, str) and error.strip():
            raise TraceMoeError(f"TraceMoe 错误：{error}")
        return parse_tracemoe(
            payload,
            min_similarity=self.min_similarity,
            max_results=self.max_results,
        )
