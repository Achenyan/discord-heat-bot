from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord
import pytest

from heatbot.config import load_settings
from heatbot.models import ChannelHeat, GuildHeat
from heatbot.scanner import HeatScanner, ScanError, ensure_aware
from heatbot.storage import SnapshotStore, utcnow
from tests.factories import make_scored


@dataclass
class FakeAuthor:
    id: int
    bot: bool = False


@dataclass
class FakeReaction:
    count: int


@dataclass
class FakeMessage:
    id: int
    created_at: datetime
    author: FakeAuthor
    reactions: tuple[FakeReaction, ...] = ()
    attachments: tuple = ()
    embeds: tuple = ()
    content: str = ""


@dataclass
class FakeTag:
    name: str


class FakeThread:
    def __init__(self, **overrides: object) -> None:
        now = utcnow()
        self.id = 1001
        self.name = "测试帖子"
        self.parent_id = 2002
        self.jump_url = "https://discord.com/channels/1/1001"
        self.created_at = now - timedelta(days=2)
        self.message_count = 3
        self.member_count = 4
        self.applied_tags = [FakeTag("讨论")]
        self.archived = False
        self.messages: list[FakeMessage] = [
            FakeMessage(3, now - timedelta(hours=1), FakeAuthor(1), (FakeReaction(3),)),
            FakeMessage(2, now - timedelta(hours=2), FakeAuthor(2), (FakeReaction(2), FakeReaction(1))),
            FakeMessage(1, now - timedelta(hours=25), FakeAuthor(3), (FakeReaction(100),)),
        ]
        self.last_message_id = (
            discord.utils.time_snowflake(self.messages[0].created_at) if self.messages else None
        )
        self.guild = type("Guild", (), {"id": 3003})()
        self.starter_message = None
        for key, value in overrides.items():
            setattr(self, key, value)

    async def history(self, limit: int | None = None):
        for message in self.messages[: limit or None]:
            yield message


def make_scanner(tmp_path) -> HeatScanner:
    settings = load_settings(tmp_path / "config.yaml")
    storage = SnapshotStore(tmp_path / "heat.db").open()
    return HeatScanner(settings, storage)


def run(coro):
    return asyncio.run(coro)


def test_thread_parent_types_exist() -> None:
    import discord

    from heatbot.scanner import THREAD_PARENT_TYPES

    assert THREAD_PARENT_TYPES
    assert all(isinstance(item, type) and issubclass(item, discord.abc.GuildChannel) for item in THREAD_PARENT_TYPES)


def test_collect_counts_only_window(tmp_path) -> None:
    scanner = make_scanner(tmp_path)
    sample = run(scanner._collect(FakeThread()))

    assert sample.window_messages == 2
    assert sample.window_reactions == 6  # 3 + 2 + 1，25 小时前那条不计
    assert sample.window_authors == 2
    assert sample.total_messages == 3
    assert sample.participants == 4
    assert sample.tags == ("讨论",)
    assert sample.last_activity > utcnow() - timedelta(hours=2)


def test_collect_estimates_missing_message_count(tmp_path) -> None:
    scanner = make_scanner(tmp_path)
    sample = run(scanner._collect(FakeThread(message_count=None)))
    assert sample.message_count_estimated is True
    assert sample.total_messages == sample.sample_size == 3


def test_collect_skips_bots_for_authors(tmp_path) -> None:
    thread = FakeThread()
    thread.messages = [
        FakeMessage(2, utcnow() - timedelta(minutes=5), FakeAuthor(1, bot=True)),
        FakeMessage(1, utcnow() - timedelta(hours=1), FakeAuthor(2)),
    ]
    scanner = make_scanner(tmp_path)
    sample = run(scanner._collect(thread))
    assert sample.window_messages == 2
    assert sample.window_authors == 1


def test_collect_counts_only_in_window_messages(tmp_path) -> None:
    now = utcnow()
    thread = FakeThread()
    thread.messages = [
        FakeMessage(3, now - timedelta(hours=1), FakeAuthor(1)),
        FakeMessage(2, now - timedelta(hours=30), FakeAuthor(2)),
        FakeMessage(1, now - timedelta(minutes=5), FakeAuthor(3)),
    ]
    scanner = make_scanner(tmp_path)
    sample = run(scanner._collect(thread))
    # 只有窗口内（<=24h）的消息计入：1h 前 + 5min 前 = 2
    assert sample.window_messages == 2


def test_collect_captures_image_outside_window(tmp_path) -> None:
    now = utcnow()
    thread = FakeThread()
    image = SimpleNamespace(filename="cover.png", content_type="image/png", url="https://cdn.example/cover.png")
    thread.messages = [
        FakeMessage(3, now - timedelta(hours=1), FakeAuthor(1)),
        # 首楼在统计窗口外，但有图，仍应采集到
        FakeMessage(2, now - timedelta(hours=40), FakeAuthor(2), attachments=(image,)),
    ]
    scanner = make_scanner(tmp_path)
    sample = run(scanner._collect(thread))
    assert sample.window_messages == 1
    assert sample.image_url == "https://cdn.example/cover.png"


def test_scan_channel_scores_and_records(tmp_path, monkeypatch) -> None:
    scanner = make_scanner(tmp_path)
    now = utcnow()
    hot = FakeThread()
    cold = FakeThread(id=1002, name="冷帖", message_count=0, member_count=0)
    cold.messages = []

    async def fake_threads_for(channel, active_threads=None):
        return [hot, cold]

    monkeypatch.setattr(scanner, "_threads_for", fake_threads_for)
    channel = type("Channel", (), {"id": 2002, "name": "综合讨论"})()

    # 25 小时前的一条快照，用于趋势对比
    scanner.storage.record_channel(1, 2002, [make_scored(1001, 10.0)], captured_at=now - timedelta(hours=25))

    heat = run(scanner._scan_channel(1, channel, asyncio.Semaphore(2), now))

    assert len(heat.posts) == 1
    assert heat.posts[0].post.thread_id == 1001
    assert heat.posts[0].previous_heat == pytest.approx(10.0)
    assert heat.posts[0].heat.total > 0
    assert scanner.storage.stats()["snapshots"] == 2


def test_scan_channel_reports_thread_errors(tmp_path, monkeypatch) -> None:
    scanner = make_scanner(tmp_path)
    now = utcnow()

    class Broken(FakeThread):
        async def history(self, limit=None):
            raise ScanError("抓取超时")
            yield  # pragma: no cover

    async def fake_threads_for(channel, active_threads=None):
        return [FakeThread(), Broken()]

    monkeypatch.setattr(scanner, "_threads_for", fake_threads_for)
    channel = type("Channel", (), {"id": 2002, "name": "综合讨论"})()

    heat = run(scanner._scan_channel(1, channel, asyncio.Semaphore(2), now))
    assert len(heat.posts) == 1
    assert len(heat.errors) == 1
    assert "超时" in heat.errors[0]


def test_include_starter_message_reactions(tmp_path) -> None:
    scanner = make_scanner(tmp_path)
    scanner.settings = load_settings_with_starter(tmp_path)
    now = utcnow()
    starter = FakeMessage(1001, now - timedelta(hours=3), FakeAuthor(1), (FakeReaction(7),))
    thread = FakeThread(starter_message=starter)
    thread.messages = [FakeMessage(1002, now - timedelta(hours=1), FakeAuthor(2))]

    sample = run(scanner._collect(thread))
    assert sample.window_reactions == 7


def load_settings_with_starter(tmp_path):
    from heatbot.config import _build_settings, _deep_merge, DEFAULT_CONFIG

    merged = _deep_merge(DEFAULT_CONFIG, {"scan": {"include_starter_message": True}})
    return _build_settings(merged, tmp_path / "config.yaml")


def test_ensure_aware_handles_naive() -> None:
    naive = datetime(2026, 1, 1, 12, 0)
    aware = ensure_aware(naive)
    assert aware.tzinfo == timezone.utc


def test_inactive_thread_skips_history(tmp_path) -> None:
    scanner = make_scanner(tmp_path)
    now = utcnow()
    thread = FakeThread()
    thread.created_at = now - timedelta(days=10)
    thread.last_message_id = discord.utils.time_snowflake(now - timedelta(days=5))

    async def must_not_be_called(limit=None):
        raise AssertionError("inactive thread should not fetch history")
        yield  # pragma: no cover

    thread.history = must_not_be_called  # type: ignore[method-assign]

    sample = run(scanner._collect(thread))
    assert sample.window_messages == 0
    assert sample.window_reactions == 0
    assert sample.sample_size == 0
    assert sample.total_messages == 3  # 仍保留帖子元数据


def test_stale_cache_returns_immediately_and_refreshes(tmp_path, monkeypatch) -> None:
    scanner = make_scanner(tmp_path)
    guild = SimpleNamespace(id=1, name="测试服务器")
    stale = GuildHeat(
        guild_id=1,
        guild_name="测试服务器",
        channels=[],
        scanned_at=utcnow() - timedelta(hours=1),
        duration=1.5,
    )
    scanner._cache[1] = (utcnow() - timedelta(seconds=1), stale)
    calls: list[int] = []

    async def fake_scan(target) -> GuildHeat:
        calls.append(target.id)
        await asyncio.sleep(0)
        return GuildHeat(guild_id=1, guild_name="测试服务器", channels=[], scanned_at=utcnow())

    monkeypatch.setattr(scanner, "_scan_guild", fake_scan)

    async def scenario() -> None:
        result = await scanner.get_guild_heat(guild)
        assert result.from_cache is True
        assert result.stale is True
        await asyncio.sleep(0.05)
        assert calls == [1]
        assert scanner._cache[1][0] > utcnow()
        assert scanner._refresh_tasks == {}

    asyncio.run(scenario())


def test_scan_guild_fetches_active_threads_once(tmp_path, monkeypatch) -> None:
    scanner = make_scanner(tmp_path)
    calls: list[int] = []

    class Guild:
        id = 1
        name = "测试服务器"

        async def active_threads(self):
            calls.append(1)
            return []

    channels = [
        SimpleNamespace(id=10, name="分区A"),
        SimpleNamespace(id=11, name="分区B"),
        SimpleNamespace(id=12, name="分区C"),
    ]

    async def fake_target_channels(guild):
        return channels

    async def fake_scan_channel(guild_id, channel, semaphore, now, active_threads=None, *, force_snapshot=False):
        return ChannelHeat(
            guild_id=guild_id,
            channel_id=channel.id,
            channel_name=channel.name,
            posts=[],
            scanned_at=now,
        )

    monkeypatch.setattr(scanner, "target_channels", fake_target_channels)
    monkeypatch.setattr(scanner, "_scan_channel", fake_scan_channel)

    result = run(scanner._scan_guild(Guild()))
    assert len(result.channels) == 3
    assert calls == [1]  # 三个分区只拉一次活跃帖子
