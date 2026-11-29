"""把榜单首图以附件形式随消息上传，避免 Discord CDN 临时 URL 过期。

流程：下载快照里的图片 URL → 按每页预算挑选（超限时优先剔除最大的图，
用「图片太大」占位图替代）→ 发送时用 discord.File 上传，
Embed 用 attachment:// 引用。
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterable

import discord

from .post_images import OVERSIZE_URL, PLACEHOLDER_URL, download_images

log = logging.getLogger(__name__)

_MB = 1024 * 1024


def select_refs(
    pairs: list[tuple[int, str | None]],
    blobs: dict[int, bytes],
    *,
    page_size: int = 10,
    page_budget_bytes: int = 24 * _MB,
) -> dict[int, str]:
    """按每页总大小预算挑选可作为附件的图片。

    若一页附件总大小超过预算，反复把当前最大的一张替换成「图片太大」占位图，
    直到不超预算（或本页没有可替换的图）。返回 thread_id → 引用：
    - ``attachment://p{tid}.png``：正常首图附件
    - ``attachment://oversize_placeholder.png``：图片太大被省略
    下载失败/无图的帖子不出现在结果里，由 Embed 回退到普通占位图。
    """
    refs: dict[int, str] = {}
    for start in range(0, len(pairs), page_size):
        page = pairs[start : start + page_size]
        candidates = [(tid, len(blobs[tid])) for tid, _url in page if tid in blobs]
        total = sum(size for _tid, size in candidates)
        remaining = list(candidates)
        dropped: set[int] = set()
        while total > page_budget_bytes and remaining:
            biggest = max(remaining, key=lambda item: item[1])
            remaining.remove(biggest)
            dropped.add(biggest[0])
            total -= biggest[1]

        for tid, _url in page:
            if tid not in blobs:
                continue
            if tid in dropped:
                refs[tid] = OVERSIZE_URL
            else:
                refs[tid] = f"attachment://p{tid}.png"
    return refs


def page_files(
    page_tids: Iterable[int],
    blobs: dict[int, bytes],
    refs: dict[int, str],
) -> list[discord.File]:
    """为当前页生成需要上传的首图附件（只包含正常首图，不含占位图）。"""
    files: list[discord.File] = []
    for thread_id in page_tids:
        data = blobs.get(thread_id)
        if data and refs.get(thread_id) == f"attachment://p{thread_id}.png":
            files.append(discord.File(io.BytesIO(data), filename=f"p{thread_id}.png"))
    return files


async def resolve_attachment_refs(
    session,
    proxy: str | None,
    pairs: list[tuple[int, str | None]],
    *,
    page_size: int = 10,
    max_bytes: int = 8 * _MB,
    page_budget_bytes: int = 24 * _MB,
) -> tuple[dict[int, str], dict[int, bytes], dict[int, str]]:
    """下载图片并选出可作为附件的部分，返回 (refs, blobs, failed)。

    failed: thread_id → 失败原因（有 URL 但下载未成功）。
    """
    urls = {tid: url for tid, url in pairs if url}
    if not urls:
        return {}, {}, {}
    if session is None:
        # 会话未就绪：有图但没能下载，全部标记为未完成
        return {}, {}, {tid: "no_session" for tid in urls}
    blobs, failed = await download_images(session, urls, proxy=proxy, max_bytes=max_bytes)
    refs = select_refs(
        pairs,
        blobs,
        page_size=page_size,
        page_budget_bytes=page_budget_bytes,
    )
    return refs, blobs, failed


__all__ = ["select_refs", "page_files", "resolve_attachment_refs", "PLACEHOLDER_URL", "OVERSIZE_URL"]
