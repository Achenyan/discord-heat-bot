"""通用小工具。"""

from __future__ import annotations

import re

_THREAD_LINK = re.compile(r"/channels/(?:\d+|@me)/(\d+)(?:/(\d+))?")
_ID_ONLY = re.compile(r"^\d{5,25}$")


def parse_thread_ref(value: str) -> int | None:
    """从帖子链接、频道链接或纯 ID 中解析出帖子（子区）ID。

    支持的输入：
        https://discord.com/channels/123456789/987654321
        https://discord.com/channels/123456789/987654321/987654321
        987654321
    """
    if not value:
        return None
    text = value.strip().strip("<>")
    match = _THREAD_LINK.search(text)
    if match:
        return int(match.group(2) or match.group(1))
    if _ID_ONLY.match(text):
        return int(text)
    return None


def truncate(text: str, limit: int, suffix: str = "…") -> str:
    """按字符数截断，避免超出 Discord Embed 的 256 字符限制。"""
    text = (text or "").strip() or "（无标题）"
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(suffix))].rstrip() + suffix


_RESET_WORDS = {"reset", "clear", "all", "off", "none", "全部", "清空", "重置", "取消", "无"}


def is_reset_text(value: str) -> bool:
    """``/limit`` 的清除写法。"""
    return (value or "").strip().casefold() in _RESET_WORDS


def parse_channel_tokens(value: str) -> list[str]:
    """解析 ``/limit`` 的频道列表。

    兼容这些写法：
        c #频道1 c #频道2
        c <#123> c <#456>
        <#123> <#456>
        c#123,c#456
    返回待解析的 ID / 频道名 token。
    """
    text = re.sub(r"<#(\d+)>", r" \1 ", value or "")
    tokens: list[str] = []
    for raw in re.split(r"[\s,，;；]+", text):
        token = raw.strip()
        if not token:
            continue
        lowered = token.casefold()
        if lowered in {"c", "channel", "channels", "频道", "and", "+"}:
            continue
        # 支持 c#123 / c123 这种紧凑写法
        if len(token) > 1 and token[0].casefold() == "c" and (token[1] == "#" or token[1].isdigit()):
            token = token[1:]
        token = token.lstrip("#").strip()
        if token:
            tokens.append(token)
    return tokens
