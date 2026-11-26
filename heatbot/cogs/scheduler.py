"""定时榜单：每天 0 点日榜、周一 0 点周榜、每月 1 日月榜。"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import aiohttp
import discord
from discord.ext import commands, tasks

from ..config import Settings
from ..embeds import period_embed, period_image_embeds
from ..period import PERIODS, build_period_ranking
from ..post_images import embeds_need_placeholder, fetch_first_images, placeholder_file
from ..scheduling import due_periods, period_key
from ..storage import utcnow

log = logging.getLogger(__name__)

# 可用于发布榜单的频道类型；测试里可以替换。
PUBLIC_CHANNEL_TYPES = (discord.TextChannel,)


class SchedulerCog(commands.Cog, name="Scheduler"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.settings: Settings = bot.settings  # type: ignore[attr-defined]
        self.storage = bot.storage  # type: ignore[attr-defined]
        self.runtime = getattr(bot, "runtime_settings", self.storage)  # type: ignore[attr-defined]
        self.scanner = bot.scanner  # type: ignore[attr-defined]
        self.timezone = ZoneInfo(self.settings.scheduled.timezone)

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if not self.publish_loop.is_running():
            self.publish_loop.start()
            log.info(
                "定时榜单已启动：时区 %s，补发窗口 %s 小时",
                self.settings.scheduled.timezone,
                self.settings.scheduled.catch_up_hours,
            )

    async def cog_unload(self) -> None:
        self.publish_loop.cancel()

    @tasks.loop(seconds=30)
    async def publish_loop(self) -> None:
        local = datetime.now(self.timezone)
        for guild in list(self.bot.guilds):
            try:
                await self._tick_guild(guild, local)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("处理 %s 的定时榜单失败", guild.name)

    @publish_loop.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    async def _tick_guild(self, guild: discord.Guild, local: datetime) -> None:
        scheduled = await asyncio.to_thread(self.runtime.get_scheduled_channel, guild.id)
        if scheduled is None:
            return

        due = due_periods(
            local,
            last_daily=scheduled.last_daily,
            last_weekly=scheduled.last_weekly,
            last_monthly=scheduled.last_monthly,
            catch_up_hours=self.settings.scheduled.catch_up_hours,
        )
        if not due:
            return

        channel = guild.get_channel(scheduled.channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(scheduled.channel_id)
            except discord.DiscordException:
                channel = None
        if not isinstance(channel, PUBLIC_CHANNEL_TYPES):
            log.warning("服务器 %s 的定时榜单频道不可用或不是文字频道", guild.name)
            await self._mark(guild.id, due, local)
            return

        me = guild.me
        if me is None:
            log.warning("服务器 %s 的机器人成员信息尚未就绪", guild.name)
            return
        permissions = channel.permissions_for(me)
        if not permissions.send_messages or not permissions.embed_links:
            log.warning("服务器 %s 的定时榜单频道缺少发送消息/嵌入权限", guild.name)
            await self._mark(guild.id, due, local)
            return

        # 0 点先扫一次，保证榜单包含到 23:59 的数据；失败则用现有快照。
        try:
            await asyncio.wait_for(
                self.scanner.get_guild_heat(guild, force=True, force_snapshot=True),
                timeout=300,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("定时榜单刷新 %s 失败，改用现有快照", guild.name)

        now = utcnow()
        for period in due:
            spec = PERIODS[period]
            content, embeds, file = await self.build_message(guild, spec, now=now)
            sent = False
            try:
                await channel.send(content=content, embeds=embeds, file=file)
                sent = True
            except discord.HTTPException:
                log.exception("向 %s 发送%s失败", channel.name, spec.label)
                sent = True
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                # 网络断开时不要标记已发送，下一轮 tick 还在补发窗口内会重试。
                log.exception("向 %s 发送%s时网络断开，稍后重试", channel.name, spec.label)
            if sent:
                await asyncio.to_thread(
                    self.runtime.mark_schedule_sent,
                    guild.id,
                    period,
                    period_key(local, period),
                )

    async def build_message(
        self,
        guild: discord.Guild,
        spec,
        *,
        now=None,
        apply_carry: bool = True,
    ) -> tuple[str | None, list[discord.Embed], discord.File | None]:
        """从快照构造周期榜单消息；开启占位图时附上占位图文件。"""
        moment = now or utcnow()
        data = await asyncio.to_thread(
            self.storage.period_activity,
            guild.id,
            start=moment - timedelta(days=spec.days),
            end=moment,
        )
        allowed = {item.id for item in await self.scanner.target_channels(guild)}
        daily_carry = (
            getattr(self.bot, "daily_carry", None)
            if spec.key == "day" and apply_carry
            else None
        )
        ranking = build_period_ranking(
            data,
            spec,
            self.settings,
            guild_id=guild.id,
            now=moment,
            allowed_channel_ids=allowed,
            limit=10,
            daily_carry=daily_carry,
        )
        if self.settings.features.post_images:
            if self.settings.features.post_images_placeholder:
                images: dict[int, str] = {}
                placeholder = True
            else:
                images = await fetch_first_images(
                    self.bot,
                    [item.thread_id for item in ranking.posts],
                )
                placeholder = False
            header, embeds = period_image_embeds(
                ranking,
                self.settings,
                images,
                placeholder=placeholder,
            )
            file = placeholder_file() if embeds_need_placeholder(embeds) else None
            return header, embeds, file
        return None, [period_embed(ranking, self.settings)], None

    async def build_embed(self, guild: discord.Guild, spec, *, now=None, apply_carry: bool = True):
        """兼容旧调用：返回周期榜单的第一条 Embed。"""
        _content, embeds, _file = await self.build_message(
            guild,
            spec,
            now=now,
            apply_carry=apply_carry,
        )
        return embeds[0]

    async def publish_test(self, guild: discord.Guild, channel: discord.TextChannel) -> None:
        """向指定频道发一条公开测试日榜，不写入正式发送状态。"""
        content, embeds, file = await self.build_message(
            guild,
            PERIODS["day"],
            apply_carry=False,
        )
        test_content = "🧪 测试 · 不会影响正式定时"
        if content:
            test_content = f"🧪 测试\n{content}\n{test_content}"
        if embeds:
            embeds[0].title = f"🧪 测试 · {embeds[0].title}"
        await channel.send(content=test_content, embeds=embeds, file=file)

    async def _mark(self, guild_id: int, due: list[str], local: datetime) -> None:
        for period in due:
            await asyncio.to_thread(
                self.runtime.mark_schedule_sent,
                guild_id,
                period,
                period_key(local, period),
            )
