from __future__ import annotations

import pytest

from heatbot.util import is_reset_text, parse_channel_tokens, parse_thread_ref, truncate


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("123456789012345678", 123456789012345678),
        ("<123456789012345678>", 123456789012345678),
        ("https://discord.com/channels/111111111111111111/222222222222222222", 222222222222222222),
        (
            "https://discord.com/channels/111111111111111111/222222222222222222/333333333333333333",
            333333333333333333,
        ),
        ("https://discord.com/channels/@me/222222222222222222/333333333333333333", 333333333333333333),
        ("看看这个 https://discord.com/channels/111/222/333 很好笑", 333),
    ],
)
def test_parse_thread_ref(value: str, expected: int) -> None:
    assert parse_thread_ref(value) == expected


@pytest.mark.parametrize("value", ["", "abc", "https://example.com/123", "12"])
def test_parse_thread_ref_rejects(value: str) -> None:
    assert parse_thread_ref(value) is None


def test_truncate() -> None:
    assert truncate("abc", 10) == "abc"
    assert truncate("abcdef", 4) == "abc…"
    assert truncate("", 10) == "（无标题）"


def test_parse_channel_tokens() -> None:
    assert parse_channel_tokens("c #123 c #456") == ["123", "456"]
    assert parse_channel_tokens("c <#123> c <#456>") == ["123", "456"]
    assert parse_channel_tokens("c#123,c#456") == ["123", "456"]
    assert parse_channel_tokens("#123 #456") == ["123", "456"]
    assert parse_channel_tokens("c 频道1 c 频道2") == ["频道1", "频道2"]
    assert parse_channel_tokens("") == []


def test_is_reset_text() -> None:
    for value in ("reset", "RESET", "clear", "全部", "清空"):
        assert is_reset_text(value) is True
    assert is_reset_text("c #123") is False
