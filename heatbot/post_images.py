"""读取论坛帖子最早消息中的第一张图片。

通过 Discord REST 读取消息；Discord 在未开启 Message Content Intent 时
会返回空的 attachments/content，因此读取首图必须同时开启该 intent。
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from collections.abc import Iterable
from pathlib import Path

import aiohttp
import discord

log = logging.getLogger(__name__)

PLACEHOLDER_FILENAME = "day_placeholder.png"
PLACEHOLDER_URL = f"attachment://{PLACEHOLDER_FILENAME}"
OVERSIZE_FILENAME = "oversize_placeholder.png"
OVERSIZE_URL = f"attachment://{OVERSIZE_FILENAME}"
_MAX_ATTACH_BYTES = 8 * 1024 * 1024
_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
_MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\((https?://[^)\s]+)\)")
_CACHE_TTL_SECONDS = 600.0
_CACHE: dict[int, tuple[float, str | None]] = {}
_HISTORY_LIMIT = 20


def _is_image_attachment(attachment: discord.Attachment) -> bool:
    content_type = (attachment.content_type or "").lower()
    if content_type.startswith("image/"):
        return True
    return attachment.filename.lower().endswith(_IMAGE_EXTENSIONS)


def first_image_url(message: discord.Message) -> str | None:
    """按附件 → Embed 图片 → 正文 Markdown 的顺序取第一张图。"""
    for attachment in getattr(message, "attachments", ()) or ():
        if _is_image_attachment(attachment):
            return attachment.url

    for embed in getattr(message, "embeds", ()) or ():
        image = getattr(embed, "image", None)
        if image is not None and getattr(image, "url", None):
            return image.url
        thumbnail = getattr(embed, "thumbnail", None)
        if thumbnail is not None and getattr(thumbnail, "url", None):
            return thumbnail.url

    content = getattr(message, "content", "") or ""
    for match in _MARKDOWN_IMAGE.finditer(content):
        return html.unescape(match.group(1))
    return None


async def _fetch_one(
    bot: discord.Client,
    thread_id: int,
) -> tuple[int, str | None]:
    now = time.monotonic()
    cached = _CACHE.get(thread_id)
    if cached is not None and now - cached[0] < _CACHE_TTL_SECONDS:
        return thread_id, cached[1]

    thread = None
    get_channel = getattr(bot, "get_channel", None)
    if callable(get_channel):
        thread = get_channel(thread_id)
    if thread is None:
        fetch_channel = getattr(bot, "fetch_channel", None)
        ready = getattr(bot, "is_ready", None)
        if not callable(fetch_channel) or (callable(ready) and not ready()):
            _CACHE[thread_id] = (now, None)
            return thread_id, None
        try:
            thread = await fetch_channel(thread_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            _CACHE[thread_id] = (now, None)
            return thread_id, None

    if not isinstance(thread, discord.Thread):
        _CACHE[thread_id] = (now, None)
        return thread_id, None

    url: str | None = None
    try:
        # 从最早的消息往后找，第一张图片出现在首楼或前几条回复都可以拿到。
        # 不依赖 thread.id == starter_message.id，兼容论坛帖/普通线程。
        async for candidate in thread.history(limit=_HISTORY_LIMIT, oldest_first=True):
            url = first_image_url(candidate)
            if url:
                break
    except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
        log.debug("读取帖子 %s 历史失败：%s", thread_id, exc)

    if not url:
        # 有些帖子首楼不会出现在 history 的第一页，单独取一次首楼兜底。
        try:
            starter = await thread.fetch_message(thread.id)
            url = first_image_url(starter)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            starter = thread.starter_message
            if starter is not None:
                url = first_image_url(starter)

    _CACHE[thread_id] = (now, url)
    return thread_id, url


async def fetch_first_images(
    bot: discord.Client,
    thread_ids: Iterable[int],
    *,
    concurrency: int = 4,
) -> dict[int, str]:
    """并发读取多个帖子首图；没有图片的帖子不出现在结果里。"""
    ids = list(dict.fromkeys(thread_ids))
    if not ids:
        return {}

    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def limited(thread_id: int) -> tuple[int, str | None]:
        async with semaphore:
            return await _fetch_one(bot, thread_id)

    results = await asyncio.gather(*(limited(thread_id) for thread_id in ids))
    return {thread_id: url for thread_id, url in results if url}


def clear_image_cache() -> None:
    """测试/诊断用：清空首图缓存。"""
    _CACHE.clear()


def _asset_file(filename: str) -> discord.File | None:
    """从 assets/ 读取图片并构造 Discord 文件。"""
    candidates = [
        Path(__file__).resolve().parents[1] / "assets" / filename,
        Path.cwd() / "assets" / filename,
    ]
    for path in candidates:
        if path.is_file():
            return discord.File(path, filename=filename)
    log.warning("图片素材不存在：assets/%s", filename)
    return None


def placeholder_image_path() -> Path | None:
    """占位图文件路径；打包后位于项目根目录 assets/。"""
    candidates = [
        Path(__file__).resolve().parents[1] / "assets" / PLACEHOLDER_FILENAME,
        Path.cwd() / "assets" / PLACEHOLDER_FILENAME,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def placeholder_file() -> discord.File | None:
    """为带占位图的 Embed 创建 Discord 文件。"""
    return _asset_file(PLACEHOLDER_FILENAME)


def oversize_file() -> discord.File | None:
    """为「图片太大被省略」的占位图创建 Discord 文件。"""
    return _asset_file(OVERSIZE_FILENAME)


def embeds_need_placeholder(embeds: Iterable[discord.Embed]) -> bool:
    """检查一组 Embed 是否有任何一条使用了占位图。"""
    return any(
        embed.image is not None and embed.image.url == PLACEHOLDER_URL
        for embed in embeds
    )


def embeds_need_oversize(embeds: Iterable[discord.Embed]) -> bool:
    """检查一组 Embed 是否有任何一条使用了「图片太大」占位图。"""
    return any(
        embed.image is not None and embed.image.url == OVERSIZE_URL
        for embed in embeds
    )


async def download_image_bytes(
    session: aiohttp.ClientSession,
    url: str,
    *,
    proxy: str | None = None,
    max_bytes: int = _MAX_ATTACH_BYTES,
    timeout: float = 20.0,
    retries: int = 3,
    retry_delay: float = 1.0,
) -> tuple[bytes | None, str | None]:
    """下载一张图片，失败自动重试。

    返回 (data, reason)：成功为 (bytes, None)；失败为 (None, 失败原因)。
    """
    if not url or not url.startswith(("http://", "https://")):
        return None, "invalid_url"

    attempt = 0
    last_reason = "unknown"
    while attempt <= retries:
        try:
            async with session.get(
                url,
                proxy=proxy,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as response:
                status = response.status
                if status in (403, 404):
                    return None, f"http {status}"  # 过期/被删，重试无意义
                if status == 429:
                    last_reason = "http 429"
                elif status >= 400:
                    last_reason = f"http {status}"
                else:
                    data = await response.read()
                    if not data:
                        last_reason = "empty"
                    elif len(data) > max_bytes:
                        return None, "too_large"
                    else:
                        return data, None
        except asyncio.TimeoutError:
            last_reason = "timeout"
        except aiohttp.ClientError as exc:
            last_reason = f"net {type(exc).__name__}"
        except Exception as exc:  # noqa: BLE001 - 记录任意下载异常
            last_reason = type(exc).__name__
        attempt += 1
        if attempt <= retries:
            await asyncio.sleep(retry_delay)
    return None, last_reason


async def download_images(
    session: aiohttp.ClientSession,
    urls: dict[int, str],
    *,
    proxy: str | None = None,
    max_bytes: int = _MAX_ATTACH_BYTES,
    concurrency: int = 5,
    timeout: float = 20.0,
    retries: int = 3,
) -> tuple[dict[int, bytes], dict[int, str]]:
    """并发下载多张图片，返回 (成功映射, 失败映射)。

    成功映射 thread_id → 字节；失败映射 thread_id → 失败原因。
    """
    if not urls:
        return {}, {}
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(thread_id: int, url: str) -> tuple[int, bytes | None, str | None]:
        async with semaphore:
            data, reason = await download_image_bytes(
                session,
                url,
                proxy=proxy,
                max_bytes=max_bytes,
                timeout=timeout,
                retries=retries,
            )
            return thread_id, data, reason

    results = await asyncio.gather(*(one(tid, url) for tid, url in urls.items()))
    success = {tid: data for tid, data, _reason in results if data}
    failed = {tid: reason for tid, data, reason in results if not data}
    return success, failed
