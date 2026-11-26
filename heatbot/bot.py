"""Bot 入口类。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import discord
from discord.ext import commands

from .config import Settings
from .daily_carry import DailyCarryStore
from .runtime_settings import RuntimeSettingsStore
from .scanner import HeatScanner
from .storage import SnapshotStore

log = logging.getLogger(__name__)


class HeatBot(commands.Bot):
    def __init__(
        self,
        settings: Settings,
        *,
        connector: Any = None,
        proxy: str | None = None,
    ) -> None:
        intents = discord.Intents.default()
        if settings.features.post_images and not settings.features.post_images_placeholder:
            # 读取真实首图时需要；占位图测试模式不读消息附件，无需申请该 intent。
            intents.message_content = True
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions.none(),
            activity=discord.Activity(type=discord.ActivityType.watching, name="/heat top"),
            connector=connector,
            proxy=proxy,
        )
        self.settings = settings
        self.storage = SnapshotStore(settings.database_path, retention_days=settings.retention_days)
        self.runtime_settings = RuntimeSettingsStore(settings.database_path.parent / "settings.json")
        self.daily_carry = DailyCarryStore(settings.database_path.parent / "daily_carry.json")
        self.scanner = HeatScanner(settings, self.storage, bot=self)
        self._synced = False

    async def setup_hook(self) -> None:
        await asyncio.to_thread(self.storage.open)
        await asyncio.to_thread(self.runtime_settings.open)
        await asyncio.to_thread(self.runtime_settings.migrate_from, self.storage)
        await asyncio.to_thread(self.daily_carry.open)
        from .cogs.heat import HeatCog
        from .cogs.scheduler import SchedulerCog
        from .cogs.findchicken import FindChickenCog
        from .cogs.privacy import PrivacyCog

        await self.add_cog(HeatCog(self))
        await self.add_cog(SchedulerCog(self))
        await self.add_cog(FindChickenCog(self))
        await self.add_cog(PrivacyCog(self))

        try:
            await self._sync_commands()
        except discord.HTTPException:
            log.exception("同步斜杠命令失败，请检查 Bot 是否已加入服务器")

    async def _sync_commands(self) -> None:
        count = self._command_count()
        if self.settings.guild_id:
            guild = discord.Object(id=self.settings.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("已向服务器 %s 同步 %d 个斜杠命令", self.settings.guild_id, count)
        else:
            await self.tree.sync()
            log.info("已全局同步 %d 个斜杠命令（最多约 1 小时后生效，建议配置 guild_id）", count)

    def _command_count(self) -> int:
        """统计对用户可见的斜杠命令数（命令组按子命令计）。"""
        total = 0
        for command in self.tree.get_commands():
            subcommands = getattr(command, "commands", [])
            total += len(subcommands) if subcommands else 1
        return total

    async def on_ready(self) -> None:
        if not self._synced:
            log.info("已登录为 %s（ID: %s），当前在 %d 个服务器", self.user, getattr(self.user, "id", "?"), len(self.guilds))
            self._synced = True
        for guild in self.guilds:
            if not any(isinstance(channel, discord.ForumChannel) for channel in guild.channels):
                log.warning("服务器「%s」里没有论坛频道，机器人可能没有可统计的数据", guild.name)

    async def close(self) -> None:
        heat = self.get_cog("Heat")
        if heat is not None and hasattr(heat, "cancel_cache_task"):
            heat.cancel_cache_task()
        scheduler = self.get_cog("Scheduler")
        if scheduler is not None and hasattr(scheduler, "publish_loop"):
            scheduler.publish_loop.cancel()
        cancel_background = getattr(self.scanner, "cancel_background", None)
        if callable(cancel_background):
            cancel_background()
        try:
            await super().close()
        finally:
            await asyncio.to_thread(self.storage.close)
