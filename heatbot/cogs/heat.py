"""斜杠命令：/heat overview | top | post | refresh | settings。"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from ..analytics import filter_by_tag
from ..charts import ChartUnavailable, render_heat_chart
from ..config import Settings
from ..embeds import (
    error_embed,
    overview_embed,
    period_embed,
    period_image_embeds,
    post_embed,
    ranking_embed,
    ranking_image_embeds,
    settings_embed,
)
from ..models import GuildHeat, ScheduledChannel
from ..period import PERIODS, build_period_ranking
from ..image_attach import page_files
from ..post_images import (
    embeds_need_oversize,
    embeds_need_placeholder,
    oversize_file,
    placeholder_file,
)
from ..scanner import THREAD_PARENT_TYPES
from ..util import is_reset_text, parse_channel_tokens, parse_thread_ref

log = logging.getLogger(__name__)


class UserError(Exception):
    """可以直接展示给用户的错误。"""


def guild_only_check(func):
    """把命令限制在服务器内使用。"""

    async def predicate(interaction: discord.Interaction) -> bool:
        return interaction.guild is not None

    return app_commands.check(predicate)(func)


def _cog(interaction: discord.Interaction) -> "HeatCog | None":
    return interaction.client.get_cog("Heat")  # type: ignore[return-value]


async def channel_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    cog = _cog(interaction)
    if cog is None or interaction.guild is None:
        return []
    query = current.casefold().lstrip("#")
    choices = [app_commands.Choice(name="全部分区", value="all")]
    try:
        channels = await cog.scanner.target_channels(interaction.guild)
    except Exception:  # 自动补全不应因权限问题报错
        log.debug("自动补全分区失败", exc_info=True)
        return choices
    for channel in channels:
        if query and query not in channel.name.casefold():
            continue
        choices.append(app_commands.Choice(name=f"#{channel.name}"[:100], value=str(channel.id)))
        if len(choices) >= 25:
            break
    return choices


async def tag_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    cog = _cog(interaction)
    if cog is None or interaction.guild is None:
        return []
    selected = getattr(interaction.namespace, "channel", None)
    try:
        channels = await cog.scanner.target_channels(interaction.guild)
    except Exception:
        return [app_commands.Choice(name="全部标签", value="all")]
    if selected and selected != "all":
        try:
            channel_id = int(selected)
        except (TypeError, ValueError):
            channel_id = 0
        channels = [channel for channel in channels if channel.id == channel_id] or channels

    query = current.casefold().lstrip("#")
    names: set[str] = set()
    for channel in channels:
        for tag in getattr(channel, "available_tags", []) or []:
            names.add(tag.name)

    choices = [app_commands.Choice(name="全部标签", value="all")]
    for name in sorted(names):
        if query and query not in name.casefold():
            continue
        choices.append(app_commands.Choice(name=name[:100], value=name[:100]))
        if len(choices) >= 25:
            break
    return choices


class HeatCog(commands.Cog, name="Heat"):
    """帖子热度查询。"""

    heat = app_commands.Group(name="heat", description="🔥 查询服务器内各分区帖子的热度")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.settings: Settings = bot.settings  # type: ignore[attr-defined]
        self.scanner = bot.scanner  # type: ignore[attr-defined]
        self.runtime = getattr(bot, "runtime_settings", bot.storage)  # type: ignore[attr-defined]
        self._cache_task: asyncio.Task[None] | None = None

    # -- 后台缓存 ---------------------------------------------------------
    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self._cache_task is not None and not self._cache_task.done():
            return
        self._cache_task = asyncio.create_task(self._cache_loop())
        log.info("已启动缓存刷新：每 %s 小时", self.settings.scan.cache_refresh_hours)

    async def cog_unload(self) -> None:
        self.cancel_cache_task()

    def cancel_cache_task(self) -> None:
        if self._cache_task is not None and not self._cache_task.done():
            self._cache_task.cancel()

    async def _cache_loop(self) -> None:
        await self.bot.wait_until_ready()
        interval = self.settings.scan.cache_refresh_hours * 3600
        while True:
            await self._refresh_cache_once()
            await asyncio.sleep(interval)

    async def _refresh_cache_once(self) -> None:
        for guild in list(self.bot.guilds):
            try:
                await self.scanner.get_guild_heat(guild, force=True, force_snapshot=True)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("缓存刷新 %s 失败", guild.name)

    async def _ack(self, interaction: discord.Interaction) -> bool:
        """尽早 ACK 交互；交互已过期（10062）时返回 False，避免整段报错。"""
        try:
            await interaction.response.defer(thinking=True, ephemeral=True)
            return True
        except discord.NotFound:
            log.info("交互已过期（可能是网络抖动导致 ACK 超时），忽略本次命令")
            return False

    def _http_session(self):
        http = getattr(self.bot, "http", None)
        session = getattr(http, "_HTTPClient__session", None)
        if session is None or getattr(session, "closed", True):
            return None
        return session

    async def _resolve_images(self, pairs: list[tuple[int, str | None]]):
        """手动查询用 URL 直链，不下载图片（临时回复，省流量）。

        定时榜单才走附件上传；这里始终返回 URL 引用或占位图。
        """
        feats = self.settings.features
        if feats.post_images_placeholder:
            return {}, {}, True
        return {tid: url for tid, url in pairs if url}, {}, False

    async def _send_image_pages(self, interaction, header, embeds, pairs, refs, blobs) -> None:
        for index in range(0, len(embeds), 10):
            page = embeds[index : index + 10]
            page_tids = [tid for tid, _ in pairs[index : index + 10]]
            files = page_files(page_tids, blobs, refs) if blobs else []
            if embeds_need_oversize(page):
                oversize = oversize_file()
                if oversize is not None:
                    files.append(oversize)
            if embeds_need_placeholder(page):
                placeholder = placeholder_file()
                if placeholder is not None:
                    files.append(placeholder)
            kwargs: dict = {
                "content": header if index == 0 else None,
                "embeds": page,
                "ephemeral": True,
            }
            if files:
                kwargs["files"] = files
            await interaction.followup.send(**kwargs)

    async def _cached_or_scan(self, guild: discord.Guild):
        """手动查询优先用最近一次缓存；没有缓存时才扫描一次。"""
        result = self.scanner.get_cached_heat(guild)
        if result is not None:
            return result
        return await self.scanner.get_guild_heat(guild, force=True)

    # -- 命令 -------------------------------------------------------------
    @heat.command(name="overview", description="查看各分区（论坛频道）的帖子热度总览")
    @app_commands.describe(channel="只看某个分区，留空表示全部分区")
    @app_commands.autocomplete(channel=channel_autocomplete)
    @guild_only_check
    @app_commands.checks.cooldown(3, 20.0)
    async def overview(self, interaction: discord.Interaction, channel: str | None = None) -> None:
        guild = interaction.guild
        assert guild is not None
        target = self._resolve_channel(interaction, channel)
        if channel and channel.strip().casefold() not in {"all", "全部", "全部分区"} and target is None:
            raise UserError(f"找不到分区 `{channel}`，请从自动补全里选择。")

        if not await self._ack(interaction):
            return
        result = await self._cached_or_scan(guild)
        if target is not None:
            result = GuildHeat(
                guild_id=result.guild_id,
                guild_name=result.guild_name,
                channels=[item for item in result.channels if item.channel_id == target.id],
                scanned_at=result.scanned_at,
                from_cache=result.from_cache,
                stale=result.stale,
                duration=result.duration,
            )
            if not result.channels:
                raise UserError(
                    f"分区 #{target.name} 不在统计范围内。\n"
                    "请检查 `config.yaml` 的 `channels` / `category_ids` 配置，"
                    "以及机器人是否有该频道的访问权限。"
                )

        if not result.channels:
            raise UserError(
                "没有找到可统计的论坛频道。\n"
                "请在 `config.yaml` 的 `channels` 里填写论坛频道 ID，"
                "并确认机器人拥有「查看频道」「读取消息历史」权限。"
            )

        await interaction.followup.send(embed=overview_embed(result, self.settings), ephemeral=True)

    @heat.command(name="top", description="查看帖子热度排行榜，每个作品可带首图")
    @app_commands.describe(
        channel="论坛分区，留空表示全部分区",
        tag="只看某个论坛标签下的帖子",
        limit="显示数量（1-20）",
        chart="是否附带热度图表（开启首图时忽略此项）",
    )
    @app_commands.autocomplete(channel=channel_autocomplete, tag=tag_autocomplete)
    @guild_only_check
    @app_commands.checks.cooldown(3, 20.0)
    async def top(
        self,
        interaction: discord.Interaction,
        channel: str | None = None,
        tag: str | None = None,
        limit: app_commands.Range[int, 1, 20] = 10,
        chart: bool | None = None,
    ) -> None:
        guild = interaction.guild
        assert guild is not None
        target = self._resolve_channel(interaction, channel)
        if channel and channel.strip().casefold() not in {"all", "全部", "全部分区"} and target is None:
            raise UserError(f"找不到分区 `{channel}`，请从自动补全里选择。")

        if not await self._ack(interaction):
            return
        result = await self._cached_or_scan(guild)

        pool = [
            item
            for channel_heat in result.channels
            if target is None or channel_heat.channel_id == target.id
            for item in channel_heat.posts
        ]
        total = len(pool)
        note = None
        if tag and tag.strip().casefold() not in {"all", "全部", "全部标签"}:
            before_filter = len(pool)
            pool = filter_by_tag(pool, tag)
            if not pool:
                note = f"没有帖子使用标签 `{tag}`。"
            elif len(pool) != before_filter:
                note = f"标签 `{tag}`：{len(pool)} / {before_filter} 个帖子"
        pool.sort(key=lambda item: item.heat.total, reverse=True)
        selected = pool[:limit]

        scope = f"#{target.name}" if target is not None else "全部分区"
        if tag and tag.strip().casefold() not in {"all", "全部", "全部标签"}:
            scope += f" · 标签 {tag}"

        embed = ranking_embed(
            scope,
            selected,
            self.settings,
            total=total,
            cached=result.from_cache,
            note=note,
            stale=result.stale,
            duration=result.duration,
        )

        if self.settings.features.post_images:
            pairs = [(item.post.thread_id, item.post.image_url) for item in selected]
            refs, blobs, placeholder = await self._resolve_images(pairs)
            header, embeds = ranking_image_embeds(
                scope,
                selected,
                self.settings,
                refs,
                total=total,
                note=note,
                cached=result.from_cache,
                stale=result.stale,
                placeholder=placeholder,
            )
            await self._send_image_pages(interaction, header, embeds, pairs, refs, blobs)
            return

        require_chart = self.settings.features.charts if chart is None else chart
        file: discord.File | None = None
        if require_chart and selected:
            try:
                buffer = await asyncio.to_thread(
                    render_heat_chart,
                    selected,
                    f"{scope} · 热度 Top {min(len(selected), self.settings.features.chart_top_n)}",
                    top_n=self.settings.features.chart_top_n,
                    font=self.settings.features.chart_font,
                )
                file = discord.File(buffer, filename="heat.png")
                embed.set_image(url="attachment://heat.png")
            except ChartUnavailable as exc:
                log.info("图表不可用：%s", exc)
            except Exception:
                log.exception("生成图表失败")

        chart_kwargs: dict = {"embed": embed, "ephemeral": True}
        if file is not None:
            chart_kwargs["file"] = file
        await interaction.followup.send(**chart_kwargs)

    # -- 顶层榜单命令 -----------------------------------------------------
    async def _send_period(self, interaction: discord.Interaction, key: str) -> None:
        guild = interaction.guild
        assert guild is not None
        spec = PERIODS[key]

        if not await self._ack(interaction):
            return
        now = discord.utils.utcnow()
        data = await asyncio.to_thread(
            self.bot.storage.period_activity,
            guild.id,
            start=now - timedelta(days=spec.days),
            end=now,
        )
        allowed = {channel.id for channel in await self.scanner.target_channels(guild)}
        daily_carry = getattr(self.bot, "daily_carry", None) if spec.key == "day" else None
        ranking = build_period_ranking(
            data,
            spec,
            self.settings,
            guild_id=guild.id,
            now=now,
            allowed_channel_ids=allowed,
            limit=10,
            daily_carry=daily_carry,
        )
        if self.settings.features.post_images:
            pairs = [(p.thread_id, p.image_url) for p in ranking.posts]
            refs, blobs, placeholder = await self._resolve_images(pairs)
            header, embeds = period_image_embeds(
                ranking,
                self.settings,
                refs,
                placeholder=placeholder,
            )
            await self._send_image_pages(interaction, header, embeds, pairs, refs, blobs)
            return
        await interaction.followup.send(embed=period_embed(ranking, self.settings), ephemeral=True)
    @app_commands.command(name="day", description="日榜：最近 24 小时热度最高的 10 个帖子")
    @guild_only_check
    @app_commands.checks.cooldown(3, 20.0)
    async def day(self, interaction: discord.Interaction) -> None:
        await self._send_period(interaction, "day")

    @app_commands.command(name="week", description="周榜：最近 7 天热度最高的 10 个帖子")
    @guild_only_check
    @app_commands.checks.cooldown(3, 20.0)
    async def week(self, interaction: discord.Interaction) -> None:
        await self._send_period(interaction, "week")

    @app_commands.command(name="moon", description="月榜：最近 30 天热度最高的 10 个帖子")
    @guild_only_check
    @app_commands.checks.cooldown(3, 20.0)
    async def moon(self, interaction: discord.Interaction) -> None:
        await self._send_period(interaction, "month")

    @app_commands.command(name="limit", description="限定机器人只读取指定频道（管理员）")
    @app_commands.describe(
        channels="例如：c #频道1 c #频道2；输入 reset 清除限制；留空查看当前限制"
    )
    @guild_only_check
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.cooldown(1, 10.0)
    async def limit(self, interaction: discord.Interaction, channels: str | None = None) -> None:
        guild = interaction.guild
        assert guild is not None
        if not await self._ack(interaction):
            return

        if channels is None:
            current = await asyncio.to_thread(self.runtime.get_channel_limit, guild.id)
            embed = self._limit_status_embed(guild, current)
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        if is_reset_text(channels):
            await asyncio.to_thread(self.runtime.clear_channel_limit, guild.id)
            self.scanner.invalidate(guild.id)
            embed = discord.Embed(
                title="✅ 已清除频道限制",
                description="机器人恢复按 `config.yaml` 的 `channels` / `category_ids` 规则扫描。",
                color=0x57F287,
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        selected = self._resolve_limit_channels(guild, channels)
        ids = [channel.id for channel in selected]
        await asyncio.to_thread(
            self.runtime.set_channel_limit,
            guild.id,
            ids,
            interaction.user.id,
        )
        self.scanner.invalidate(guild.id)

        embed = discord.Embed(
            title="✅ 已设置频道限制",
            description="机器人现在只读取：\n" + "\n".join(f"<#{channel_id}>" for channel_id in ids),
            color=0x57F287,
        )
        embed.set_footer(text="用 /limit channels:reset 清除限制")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="schedule", description="设置日/周/月榜自动发布频道（管理员）")
    @app_commands.describe(
        channel="发布频道；留空查看当前设置",
        reset="关闭自动发布",
        test="立即向当前发布频道发一条公开测试日榜（不影响正式定时）",
    )
    @guild_only_check
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.cooldown(1, 10.0)
    async def schedule(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        reset: bool = False,
        test: bool = False,
    ) -> None:
        guild = interaction.guild
        assert guild is not None
        if reset and channel is not None:
            raise UserError("`channel` 和 `reset` 不能同时使用。")
        if test and (reset or channel is not None):
            raise UserError("`test` 不能和 `channel` / `reset` 同时使用。")

        if not await self._ack(interaction):
            return

        if test:
            scheduled = await asyncio.to_thread(self.runtime.get_scheduled_channel, guild.id)
            if scheduled is None:
                raise UserError("还没有设置发布频道，请先执行 `/schedule channel:#频道`。")
            target = guild.get_channel(scheduled.channel_id)
            if not isinstance(target, discord.TextChannel):
                raise UserError("当前设置的发布频道不可用或不是文字频道，请重新设置。")
            scheduler = self.bot.get_cog("Scheduler")
            if scheduler is None:
                raise UserError("定时榜单模块未加载，请重启机器人。")
            try:
                await scheduler.publish_test(guild, target)
            except discord.Forbidden as exc:
                raise UserError("机器人没有该频道的「发送消息」或「嵌入链接」权限。") from exc
            except (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                raise UserError(
                    "发送测试榜单时连接 Discord 断开了，消息可能没有发出。\n"
                    "请稍后重试；如果反复出现，检查本机代理和网络。"
                ) from exc
            await interaction.followup.send(
                content=(
                    f"✅ 已向 {target.mention} 发送**公开**测试日榜。\n"
                    "请用其他账号确认能否看到；如果只有你能看到，检查该频道 `@everyone` 的「查看频道」权限。"
                ),
                ephemeral=True,
            )
            return

        if reset:
            await asyncio.to_thread(self.runtime.clear_scheduled_channel, guild.id)
            embed = discord.Embed(
                title="✅ 已关闭定时榜单",
                description="机器人不会再自动发布日/周/月榜。",
                color=0x57F287,
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        if channel is None:
            scheduled = await asyncio.to_thread(self.runtime.get_scheduled_channel, guild.id)
            await interaction.followup.send(
                embed=self._schedule_status_embed(scheduled),
                ephemeral=True,
            )
            return

        me = guild.me
        if me is None:
            raise UserError("机器人还没有就绪，请稍后再试。")
        permissions = channel.permissions_for(me)
        if not permissions.send_messages or not permissions.embed_links:
            raise UserError("机器人在该频道没有「发送消息」或「嵌入链接」权限。")

        await asyncio.to_thread(self.runtime.set_scheduled_channel, guild.id, channel.id)
        embed = discord.Embed(
            title="✅ 已设置定时榜单频道",
            description=(
                f"发布频道：{channel.mention}\n\n"
                "每天 **00:00** 日榜\n"
                "每周一 **00:00** 周榜\n"
                "每月 1 日 **00:00** 月榜\n\n"
                f"时区：**{self.settings.scheduled.timezone}**"
            ),
            color=0x57F287,
        )
        embed.set_footer(
            text=f"补发窗口 {self.settings.scheduled.catch_up_hours} 小时 · 查询命令仍然仅自己可见"
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @heat.command(name="post", description="查看单个帖子的热度详情")
    @app_commands.describe(post="帖子 ID 或帖子链接（右键帖子 → 复制链接）")
    @guild_only_check
    @app_commands.checks.cooldown(5, 20.0)
    async def post(self, interaction: discord.Interaction, post: str) -> None:
        guild = interaction.guild
        assert guild is not None
        thread_id = parse_thread_ref(post)
        if thread_id is None:
            raise UserError("无法识别这个帖子。请粘贴帖子链接，或帖子 ID（纯数字）。")

        thread = await self._fetch_thread(interaction, thread_id)
        allowed = {channel.id for channel in await self.scanner.target_channels(guild)}
        parent_id = getattr(thread, "parent_id", None)
        if parent_id is None:
            parent_id = getattr(getattr(thread, "parent", None), "id", None)
        if parent_id not in allowed:
            raise UserError("该帖子所在频道不在机器人读取范围内（管理员可用 `/limit` 调整）。")

        if not await self._ack(interaction):
            return

        scored = await self.scanner.scan_thread(thread)
        channel_name = thread.parent.name if thread.parent else "未知分区"
        embed = post_embed(scored, self.settings, channel_name=channel_name)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @heat.command(name="refresh", description="立即重新扫描服务器（需要管理服务器权限）")
    @guild_only_check
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.checks.cooldown(1, 60.0)
    async def refresh(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        assert guild is not None
        if not await self._ack(interaction):
            return

        started = time.perf_counter()
        self.scanner.invalidate(guild.id)
        result = await self.scanner.get_guild_heat(guild, force=True, force_snapshot=True)
        elapsed = time.perf_counter() - started

        embed = discord.Embed(
            title="✅ 刷新完成",
            description=(
                f"分区 **{len(result.channels)}** 个 · 帖子 **{result.post_count}** 个\n"
                f"耗时 **{elapsed:.1f}** 秒"
            ),
            color=0x57F287,
        )
        if result.errors:
            embed.add_field(
                name="⚠️ 部分数据缺失",
                value="\n".join(result.errors[:5])[:1024],
                inline=False,
            )
        embed.set_footer(text=f"缓存已更新，{self.settings.scan.cache_ttl_seconds} 秒内直接复用")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @heat.command(name="settings", description="查看当前热度算法参数（需要管理服务器权限）")
    @guild_only_check
    @app_commands.checks.has_permissions(manage_guild=True)
    async def settings_cmd(self, interaction: discord.Interaction) -> None:
        if not await self._ack(interaction):
            return
        stats = await asyncio.to_thread(self.bot.storage.stats)  # type: ignore[attr-defined]
        await interaction.followup.send(
            embed=settings_embed(self.settings, stats),
            ephemeral=True,
        )

    # -- 辅助 -------------------------------------------------------------
    def _schedule_status_embed(self, scheduled: ScheduledChannel | None) -> discord.Embed:
        embed = discord.Embed(title="⏰ 定时榜单", color=0x5865F2)
        if scheduled is None:
            embed.description = (
                "当前**未设置**自动发布频道。\n\n"
                "设置：`/schedule channel:#频道`\n"
                "时间：每天 **00:00** / 每周一 **00:00** / 每月 1 日 **00:00**\n"
                f"时区：**{self.settings.scheduled.timezone}**"
            )
            embed.set_footer(text="查询命令仍然仅使用者自己可见")
            return embed

        lines = [
            f"发布频道：<#{scheduled.channel_id}>",
            f"时区：**{self.settings.scheduled.timezone}**",
            "时间：每天 **00:00** · 每周一 **00:00** · 每月 1 日 **00:00**",
            f"补发窗口：**{self.settings.scheduled.catch_up_hours}** 小时",
        ]
        if scheduled.last_daily or scheduled.last_weekly or scheduled.last_monthly:
            lines.append(
                "最近发送："
                f"日 `{scheduled.last_daily or '—'}` · "
                f"周 `{scheduled.last_weekly or '—'}` · "
                f"月 `{scheduled.last_monthly or '—'}`"
            )
        embed.description = "\n".join(lines)
        embed.set_footer(text="用 /schedule test:true 发公开测试 · /schedule reset:true 关闭")
        return embed

    def _limit_status_embed(
        self, guild: discord.Guild, limit: tuple[int, ...] | None
    ) -> discord.Embed:
        embed = discord.Embed(title="📡 频道限制", color=0x5865F2)
        if not limit:
            embed.description = (
                "当前**未限制**，机器人按 `config.yaml` 的 `channels` / `category_ids` 选择频道；"
                "两者都为空时扫描全部论坛频道。\n\n"
                "设置：`/limit channels:c #频道1 c #频道2`\n"
                "清除：`/limit channels:reset`"
            )
            return embed

        lines = ["当前只读取："]
        for channel_id in limit:
            channel = guild.get_channel(channel_id)
            lines.append(f"<#{channel_id}>" + ("" if channel is not None else "（已删除或不可见）"))
        embed.description = "\n".join(lines)
        embed.set_footer(text="用 /limit channels:reset 清除限制")
        return embed

    def _resolve_limit_channels(
        self, guild: discord.Guild, text: str
    ) -> list[discord.abc.GuildChannel]:
        tokens = parse_channel_tokens(text)
        if not tokens:
            raise UserError(
                "没有识别到频道。写法示例：`/limit channels:c #频道1 c #频道2`，"
                "也可以直接粘贴频道 ID 或频道 mention。"
            )

        found: dict[int, discord.abc.GuildChannel] = {}
        unknown: list[str] = []
        for token in tokens:
            channel = None
            if token.isdigit():
                channel = guild.get_channel(int(token))
            else:
                lowered = token.casefold()
                channel = next(
                    (item for item in guild.channels if item.name.casefold() == lowered),
                    None,
                )
            if channel is None or not isinstance(channel, THREAD_PARENT_TYPES):
                unknown.append(token)
                continue
            found[channel.id] = channel

        if unknown:
            raise UserError(
                "找不到这些频道（或不是论坛/文字频道）："
                + "、".join(f"`{item}`" for item in unknown[:5])
                + "。建议直接选频道 mention 或填频道 ID。"
            )
        if not found:
            raise UserError("没有找到可用的频道。")
        if len(found) > 25:
            raise UserError("一次最多设置 25 个频道。")
        return list(found.values())

    def _resolve_channel(
        self, interaction: discord.Interaction, value: str | None
    ) -> discord.ForumChannel | None:
        """把用户输入解析成论坛频道；``all``/空 表示全部分区。"""
        if not value:
            return None
        text = value.strip()
        if text.casefold() in {"all", "全部", "全部分区"}:
            return None
        guild = interaction.guild
        if guild is None:
            return None
        if text.isdigit():
            channel = guild.get_channel(int(text))
            return channel if isinstance(channel, discord.ForumChannel) else None
        for channel in guild.channels:
            if isinstance(channel, discord.ForumChannel) and channel.name.casefold() == text.casefold():
                return channel
        return None

    async def _fetch_thread(self, interaction: discord.Interaction, thread_id: int) -> discord.Thread:
        guild = interaction.guild
        assert guild is not None
        thread = guild.get_thread(thread_id)
        if thread is not None:
            return thread
        try:
            fetched = await self.bot.fetch_channel(thread_id)
        except discord.DiscordException as exc:
            raise UserError("找不到这个帖子，请检查链接是否正确，以及机器人是否有该频道的访问权限。") from exc
        if isinstance(fetched, discord.Thread):
            if fetched.guild.id != guild.id:
                raise UserError("只能查询本服务器的帖子。")
            return fetched
        raise UserError("这个 ID 对应的是频道而不是帖子。")

    # -- 错误处理 ---------------------------------------------------------
    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        message: str
        if isinstance(error, UserError):
            message = str(error)
        elif isinstance(error, app_commands.CommandOnCooldown):
            message = f"操作太频繁，请 **{error.retry_after:.0f}** 秒后再试。"
        elif isinstance(error, app_commands.MissingPermissions):
            message = "需要「管理服务器」权限才能使用该命令。"
        elif isinstance(error, app_commands.CheckFailure):
            message = "该命令只能在服务器内使用。"
        elif isinstance(error, app_commands.CommandInvokeError) and isinstance(
            error.original, discord.Forbidden
        ):
            message = "机器人权限不足：需要「查看频道」与「读取消息历史」。"
        else:
            log.exception("处理 /heat 命令时出错", exc_info=error)
            message = "执行时出现错误，请稍后再试；管理员可查看机器人日志。"

        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=error_embed(message), ephemeral=True)
            else:
                await interaction.response.send_message(embed=error_embed(message), ephemeral=True)
        except discord.HTTPException:
            log.debug("发送错误提示失败", exc_info=True)
