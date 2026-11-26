"""命令流程冒烟测试：用假 Interaction / Scanner 走一遍回调，不连接 Discord。"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from heatbot.bot import HeatBot
from heatbot.config import load_settings
from heatbot.cogs.heat import HeatCog, UserError
from heatbot.models import ChannelHeat, GuildHeat, PeriodData, PeriodRecord, ScheduledChannel, SnapshotPoint
from tests.factories import NOW, make_scored


class FakeResponse:
    def __init__(self) -> None:
        self.deferred = False
        self.defer_kwargs: dict = {}
        self.messages: list[dict] = []

    async def defer(self, *, thinking: bool = False, ephemeral: bool = False) -> None:
        self.deferred = True
        self.defer_kwargs = {"thinking": thinking, "ephemeral": ephemeral}

    def is_done(self) -> bool:
        return self.deferred

    async def send_message(self, **kwargs) -> None:
        self.messages.append(kwargs)


class FakeFollowup:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def send(self, **kwargs) -> None:
        self.calls.append(kwargs)


class FakeInteraction:
    def __init__(self, guild) -> None:
        self.guild = guild
        self.response = FakeResponse()
        self.followup = FakeFollowup()
        self.user = SimpleNamespace(id=1)


class FakeScanner:
    def __init__(self, guild_heat: GuildHeat) -> None:
        self.guild_heat = guild_heat
        self.forced = False
        self.force_snapshot = False
        self.refreshed = 0
        self.invalidated = 0

    async def get_guild_heat(self, guild, *, force: bool = False, force_snapshot: bool = False) -> GuildHeat:
        self.forced = force
        self.force_snapshot = force_snapshot
        return self.guild_heat

    def get_cached_heat(self, guild) -> GuildHeat:
        return self.guild_heat

    async def scan_thread(self, thread, *, record: bool = True):
        return make_scored(thread.id, 42.0)

    async def target_channels(self, guild):
        return [SimpleNamespace(id=2, name="综合讨论")]

    def request_refresh(self, guild) -> None:
        self.refreshed += 1

    def invalidate(self, guild_id=None) -> None:
        self.invalidated += 1


class FakeStorage:
    def __init__(self, data: PeriodData) -> None:
        self.data = data
        self.limit = None
        self.set_calls: list[tuple[int, ...]] = []
        self.scheduled: ScheduledChannel | None = None

    def period_activity(self, guild_id, *, start, end) -> PeriodData:
        return self.data

    def get_channel_limit(self, guild_id):
        return self.limit

    def set_channel_limit(self, guild_id, channel_ids, updated_by=None):
        self.limit = tuple(channel_ids)
        self.set_calls.append(self.limit)
        return self.limit

    def clear_channel_limit(self, guild_id) -> bool:
        self.limit = None
        return True

    def get_scheduled_channel(self, guild_id):
        return self.scheduled

    def set_scheduled_channel(self, guild_id, channel_id):
        self.scheduled = ScheduledChannel(channel_id=channel_id)
        return self.scheduled

    def clear_scheduled_channel(self, guild_id) -> bool:
        self.scheduled = None
        return True

    def mark_schedule_sent(self, guild_id, period, period_key) -> None:
        pass

    def close(self) -> None:
        pass


def build_guild_heat() -> GuildHeat:
    posts = [make_scored(index, 50.0 - index * 5, title=f"帖子 {index}") for index in range(3)]
    channel = ChannelHeat(guild_id=1, channel_id=2, channel_name="综合讨论", posts=posts, scanned_at=NOW)
    return GuildHeat(guild_id=1, guild_name="测试服务器", channels=[channel], scanned_at=NOW)


def command_by_name(bot: HeatBot, name: str):
    for command in bot.tree.get_commands():
        if command.name == name:
            return command
        for subcommand in getattr(command, "commands", []):
            if subcommand.name == name:
                return subcommand
    raise LookupError(name)


def test_top_command_sends_embed(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(SimpleNamespace(id=1, name="测试服务器", channels=[]))
        try:
            await command_by_name(bot, "top").callback(cog, interaction, None, None, 3, False)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    payload = interaction.followup.calls[0]
    assert "帖子热度排行" in payload["content"]
    assert len(payload["embeds"]) == 3
    assert payload["embeds"][0].title == "#1"
    assert "热度" in (payload["embeds"][0].description or "")
    assert payload["embeds"][0].image.url == "attachment://day_placeholder.png"
    assert payload["file"] is not None
    assert payload["ephemeral"] is True
    assert interaction.response.defer_kwargs["ephemeral"] is True


def test_top_command_filters_by_tag(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    heat = build_guild_heat()
    heat.channels[0].posts[1].post.tags = ("闲聊",)
    bot.scanner = FakeScanner(heat)
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(SimpleNamespace(id=1, name="测试服务器", channels=[]))
        try:
            await command_by_name(bot, "top").callback(cog, interaction, None, "闲聊", 10, False)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    payload = interaction.followup.calls[0]
    assert len(payload["embeds"]) == 1
    assert "标签" in payload["content"]


def test_overview_command_sends_embed(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(SimpleNamespace(id=1, name="测试服务器", channels=[]))
        try:
            await command_by_name(bot, "overview").callback(cog, interaction, None)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    embed = interaction.followup.calls[0]["embed"]
    assert "分区热度总览" in embed.title
    assert interaction.followup.calls[0]["ephemeral"] is True
    assert interaction.response.defer_kwargs["ephemeral"] is True


def test_post_command_uses_linked_thread(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    cog = HeatCog(bot)
    thread = SimpleNamespace(
        id=123456789012345678,
        parent_id=2,
        parent=SimpleNamespace(id=2, name="综合讨论"),
    )
    guild = SimpleNamespace(id=1, name="测试服务器", channels=[], get_thread=lambda tid: thread)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(guild)
        try:
            await command_by_name(bot, "post").callback(cog, interaction, str(thread.id))
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    embed = interaction.followup.calls[0]["embed"]
    assert "热度" in embed.description
    assert "综合讨论" in str(embed.to_dict())
    assert interaction.followup.calls[0]["ephemeral"] is True
    assert interaction.response.defer_kwargs["ephemeral"] is True


def test_post_command_rejects_invalid_input(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    cog = HeatCog(bot)

    async def scenario() -> None:
        await bot.add_cog(cog)
        try:
            guild = SimpleNamespace(id=1, name="测试服务器", channels=[], get_thread=lambda tid: None)
            with pytest.raises(UserError):
                await command_by_name(bot, "post").callback(cog, FakeInteraction(guild), "not-a-link")
        finally:
            await bot.close()

    asyncio.run(scenario())


def test_day_command_sends_embed(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    scanner = FakeScanner(build_guild_heat())
    bot.scanner = scanner
    baseline = SnapshotPoint(captured_at=NOW - timedelta(days=2), total_messages=10, participants=2, window_reactions=0, heat=5.0)
    latest = SnapshotPoint(captured_at=NOW, total_messages=40, participants=5, window_reactions=3, heat=12.0)
    data = PeriodData(
        records=[
            PeriodRecord(
                thread_id=1,
                channel_id=2,
                title="周期帖子",
                created_at=NOW - timedelta(days=10),
                last_activity=NOW,
                tags=(),
                earliest=baseline,
                latest=latest,
                baseline=baseline,
                estimated=False,
            )
        ],
        coverage_start=NOW - timedelta(days=30),
        coverage_end=NOW,
        snapshot_count=2,
    )
    bot.storage = FakeStorage(data)
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(SimpleNamespace(id=1, name="测试服务器", channels=[]))
        try:
            await command_by_name(bot, "day").callback(cog, interaction)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    call = interaction.followup.calls[0]
    assert "日榜" in call["content"]
    assert len(call["embeds"]) == 1
    assert "热度" in (call["embeds"][0].description or "")
    assert call["embeds"][0].image.url == "attachment://day_placeholder.png"
    assert call["file"] is not None
    assert scanner.forced is False
    assert scanner.force_snapshot is False
    assert call["ephemeral"] is True
    assert interaction.response.defer_kwargs["ephemeral"] is True


def test_limit_command_shows_current(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    storage = FakeStorage(PeriodData())
    bot.storage = storage
    bot.runtime_settings = storage
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(SimpleNamespace(id=1, name="测试服务器", channels=[]))
        try:
            await command_by_name(bot, "limit").callback(cog, interaction, None)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    embed = interaction.followup.calls[0]["embed"]
    assert "未限制" in (embed.description or "")


def test_limit_command_sets_channels(tmp_path, monkeypatch) -> None:
    import heatbot.cogs.heat as heat_module

    class FakeChannel:
        def __init__(self, channel_id: int, name: str) -> None:
            self.id = channel_id
            self.name = name

    channel_a = FakeChannel(10, "频道A")
    channel_b = FakeChannel(11, "频道B")
    channels = {10: channel_a, 11: channel_b}
    guild = SimpleNamespace(
        id=1,
        name="测试服务器",
        channels=[channel_a, channel_b],
        get_channel=lambda channel_id: channels.get(channel_id),
    )
    monkeypatch.setattr(heat_module, "THREAD_PARENT_TYPES", (FakeChannel,))

    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    scanner = FakeScanner(build_guild_heat())
    storage = FakeStorage(PeriodData())
    bot.scanner = scanner
    bot.storage = storage
    bot.runtime_settings = storage
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(guild)
        try:
            await command_by_name(bot, "limit").callback(cog, interaction, "c 10 c 频道B")
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    assert storage.set_calls == [(10, 11)]
    assert scanner.invalidated == 1
    embed = interaction.followup.calls[0]["embed"]
    assert "已设置" in embed.title


def test_limit_command_reset(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    scanner = FakeScanner(build_guild_heat())
    storage = FakeStorage(PeriodData())
    storage.limit = (10, 11)
    bot.scanner = scanner
    bot.storage = storage
    bot.runtime_settings = storage
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(SimpleNamespace(id=1, name="测试服务器", channels=[]))
        try:
            await command_by_name(bot, "limit").callback(cog, interaction, "reset")
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    assert storage.limit is None
    assert scanner.invalidated == 1
    embed = interaction.followup.calls[0]["embed"]
    assert "清除" in embed.title


class FakeScheduleChannel:
    id = 20
    name = "榜单频道"
    mention = "<#20>"

    def permissions_for(self, me):
        return SimpleNamespace(send_messages=True, embed_links=True)


def test_schedule_status_is_ephemeral(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    storage = FakeStorage(PeriodData())
    bot.storage = storage
    bot.runtime_settings = storage
    cog = HeatCog(bot)

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(SimpleNamespace(id=1, name="测试服务器", channels=[], me=SimpleNamespace()))
        try:
            await command_by_name(bot, "schedule").callback(cog, interaction, None, False)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    embed = interaction.followup.calls[0]["embed"]
    assert "定时榜单" in embed.title
    assert "未设置" in (embed.description or "")
    assert interaction.followup.calls[0]["ephemeral"] is True


def test_schedule_set_and_reset(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    storage = FakeStorage(PeriodData())
    bot.storage = storage
    bot.runtime_settings = storage
    cog = HeatCog(bot)
    channel = FakeScheduleChannel()
    guild = SimpleNamespace(
        id=1,
        name="测试服务器",
        channels=[],
        me=SimpleNamespace(),
        get_channel=lambda channel_id: channel if channel_id == 20 else None,
    )

    async def set_scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(guild)
        try:
            await command_by_name(bot, "schedule").callback(cog, interaction, channel, False)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(set_scenario())
    assert storage.scheduled is not None
    assert storage.scheduled.channel_id == 20
    assert "已设置" in interaction.followup.calls[0]["embed"].title

    bot2 = HeatBot(settings)
    bot2.scanner = FakeScanner(build_guild_heat())
    storage2 = FakeStorage(PeriodData())
    storage2.scheduled = ScheduledChannel(channel_id=20)
    bot2.storage = storage2
    bot2.runtime_settings = storage2
    cog2 = HeatCog(bot2)

    async def reset_scenario() -> FakeInteraction:
        await bot2.add_cog(cog2)
        reset_interaction = FakeInteraction(guild)
        try:
            await command_by_name(bot2, "schedule").callback(cog2, reset_interaction, None, True)
        finally:
            await bot2.close()
        return reset_interaction

    reset_interaction = asyncio.run(reset_scenario())
    assert storage2.scheduled is None
    assert "关闭" in reset_interaction.followup.calls[0]["embed"].title


def test_schedule_test_sends_public_message(tmp_path, monkeypatch) -> None:
    import heatbot.cogs.heat as heat_module

    class FakeTextChannel:
        id = 20
        name = "榜单频道"
        mention = "<#20>"

    class FakeScheduler:
        def __init__(self) -> None:
            self.calls = 0

        async def publish_test(self, guild, channel):
            self.calls += 1

    monkeypatch.setattr(heat_module.discord, "TextChannel", FakeTextChannel)
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)
    bot.scanner = FakeScanner(build_guild_heat())
    storage = FakeStorage(PeriodData())
    storage.scheduled = ScheduledChannel(channel_id=20)
    bot.storage = storage
    bot.runtime_settings = storage
    scheduler = FakeScheduler()
    monkeypatch.setattr(bot, "get_cog", lambda name: scheduler)
    cog = HeatCog(bot)
    channel = FakeTextChannel()
    guild = SimpleNamespace(
        id=1,
        name="测试服务器",
        channels=[],
        me=SimpleNamespace(),
        get_channel=lambda channel_id: channel,
    )

    async def scenario() -> FakeInteraction:
        await bot.add_cog(cog)
        interaction = FakeInteraction(guild)
        try:
            await command_by_name(bot, "schedule").callback(cog, interaction, None, False, True)
        finally:
            await bot.close()
        return interaction

    interaction = asyncio.run(scenario())
    assert scheduler.calls == 1
    assert "公开" in interaction.followup.calls[0]["content"]
    assert interaction.followup.calls[0]["ephemeral"] is True
