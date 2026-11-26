"""读取论坛帖子最早消息中的第一张图片。

通过 Discord REST 读取消息；Discord 在未开启 Message Content Intent 时
会返回空的 attachments/content，因此读取首图必须同时开启该 intent。
图片不下载，直接返回 CDN / Embed 图片 URL，交给 Discord 渲染。
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from collections.abc import Iterable
from pathlib import Path

import discord

log = logging.getLogger(__name__)

PLACEHOLDER_FILENAME = "day_placeholder.png"
PLACEHOLDER_URL = f"attachment://{PLACEHOLDER_FILENAME}"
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
    for attachment in message.attachments:
        if _is_image_attachment(attachment):
            return attachment.url

    for embed in message.embeds:
        if embed.image and embed.image.url:
            return embed.image.url
        if embed.thumbnail and embed.thumbnail.url:
            return embed.thumbnail.url

    for match in _MARKDOWN_IMAGE.finditer(message.content or ""):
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
    path = placeholder_image_path()
    if path is None:
        log.warning("占位图不存在：assets/%s", PLACEHOLDER_FILENAME)
        return None
    return discord.File(path, filename=PLACEHOLDER_FILENAME)


def embeds_need_placeholder(embeds: Iterable[discord.Embed]) -> bool:
    """检查一组 Embed 是否有任何一条使用了占位图。"""
    return any(
        embed.image is not None and embed.image.url == PLACEHOLDER_URL
        for embed in embeds
    )
