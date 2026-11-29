from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import aiohttp

from heatbot.cogs import scheduler as scheduler_module
from heatbot.cogs.scheduler import SchedulerCog
from heatbot.config import load_settings
from heatbot.models import PeriodData, PeriodRecord, ScheduledChannel, SnapshotPoint
from heatbot.storage import utcnow


class FakeStorage:
    def __init__(self) -> None:
        self.scheduled = ScheduledChannel(channel_id=20)
        self.marks: list[tuple[str, str]] = []
        now = utcnow()
        baseline = SnapshotPoint(now - timedelta(days=2), 10, 2, 0, 5.0)
        latest = SnapshotPoint(now, 30, 4, 2, 10.0)
        self.data = PeriodData(
            records=[
                PeriodRecord(
                    thread_id=1,
                    channel_id=2,
                    title="定时榜单帖子",
                    created_at=now - timedelta(days=10),
                    last_activity=now,
                    tags=(),
                    earliest=baseline,
                    latest=latest,
                    baseline=baseline,
                    estimated=False,
                )
            ],
            coverage_start=now - timedelta(days=30),
            coverage_end=now,
            snapshot_count=2,
        )

    def get_scheduled_channel(self, guild_id):
        return self.scheduled

    def period_activity(self, guild_id, *, start, end):
        return self.data

    def mark_schedule_sent(self, guild_id, period, period_key) -> None:
        self.marks.append((period, period_key))
        field = {"day": "last_daily", "week": "last_weekly", "month": "last_monthly"}[period]
        self.scheduled = replace(self.scheduled, **{field: period_key})


class FakeScanner:
    def __init__(self) -> None:
        self.force_calls = 0

    async def get_guild_heat(self, guild, *, force: bool = False, force_snapshot: bool = False):
        self.force_calls += 1
        return None

    async def target_channels(self, guild):
        return [SimpleNamespace(id=2)]


class FakeChannel:
    id = 20
    name = "榜单频道"

    def __init__(self) -> None:
        self.sent: list = []

    def permissions_for(self, me):
        return SimpleNamespace(send_messages=True, embed_links=True)

    async def send(self, *, embed=None, embeds=None, content=None, file=None, files=None):
        self.sent.append((content, embeds if embeds is not None else [embed]))


def make_cog(tmp_path):
    settings = load_settings(tmp_path / "config.yaml")
    storage = FakeStorage()
    scanner = FakeScanner()
    bot = SimpleNamespace(settings=settings, storage=storage, scanner=scanner)
    cog = SchedulerCog(bot)
    return cog, storage, scanner


def test_scheduler_posts_daily_and_weekly(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "PUBLIC_CHANNEL_TYPES", (FakeChannel,))
    cog, storage, scanner = make_cog(tmp_path)
    channel = FakeChannel()
    guild = SimpleNamespace(
        id=1,
        name="测试服务器",
        me=SimpleNamespace(),
        get_channel=lambda channel_id: channel if channel_id == 20 else None,
    )
    local = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)  # Monday

    asyncio.run(cog._tick_guild(guild, local))

    assert scanner.force_calls == 1
    assert len(channel.sent) == 2
    assert storage.marks == [("day", "2026-01-05"), ("week", "2026-01-05")]

    # 标记已写回，下一轮不会重复发
    asyncio.run(cog._tick_guild(guild, local))
    assert len(channel.sent) == 2


def test_scheduler_skips_outside_window(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "PUBLIC_CHANNEL_TYPES", (FakeChannel,))
    cog, storage, scanner = make_cog(tmp_path)
    channel = FakeChannel()
    guild = SimpleNamespace(
        id=1,
        name="测试服务器",
        me=SimpleNamespace(),
        get_channel=lambda channel_id: channel,
    )
    local = datetime(2026, 1, 5, 3, 0, tzinfo=timezone.utc)

    asyncio.run(cog._tick_guild(guild, local))

    assert scanner.force_calls == 0
    assert channel.sent == []
    assert storage.marks == []


def test_scheduler_network_error_does_not_mark_sent(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "PUBLIC_CHANNEL_TYPES", (FakeChannel,))
    cog, storage, scanner = make_cog(tmp_path)

    class FailingChannel(FakeChannel):
        async def send(self, *, embed=None, embeds=None, content=None, file=None, files=None):
            raise aiohttp.ServerDisconnectedError()

    channel = FailingChannel()
    guild = SimpleNamespace(
        id=1,
        name="测试服务器",
        me=SimpleNamespace(),
        get_channel=lambda channel_id: channel,
    )
    local = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)

    asyncio.run(cog._tick_guild(guild, local))

    assert storage.marks == []


def test_scheduler_skips_when_no_channel_configured(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "PUBLIC_CHANNEL_TYPES", (FakeChannel,))
    cog, storage, scanner = make_cog(tmp_path)
    storage.scheduled = None
    guild = SimpleNamespace(id=1, name="测试服务器", me=SimpleNamespace(), get_channel=lambda cid: None)
    local = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)

    asyncio.run(cog._tick_guild(guild, local))
    assert scanner.force_calls == 0


def test_publish_test_is_public_and_does_not_mark(tmp_path) -> None:
    cog, storage, scanner = make_cog(tmp_path)
    channel = FakeChannel()
    guild = SimpleNamespace(id=1, name="测试服务器", me=SimpleNamespace())

    asyncio.run(cog.publish_test(guild, channel))

    assert len(channel.sent) == 1
    content, embeds = channel.sent[0]
    assert content.startswith("🧪 测试")
    assert embeds[0].title.startswith("🧪 测试")
    assert storage.marks == []
    assert scanner.force_calls == 0
