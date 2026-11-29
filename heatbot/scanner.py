"""扫描论坛频道 / 子区，采集帖子活跃数据并计算热度。"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import aiohttp
import discord

from .post_images import first_image_url

from .config import Settings
from .models import ChannelHeat, GuildHeat, PostSample, ScoredPost
from .scoring import compute_heat
from .storage import SnapshotStore, utcnow

log = logging.getLogger(__name__)

# 允许作为“帖子父频道”的类型：论坛频道、文字频道（公告频道在 discord.py 2.x 里也是 TextChannel）。
# 放在模块级，避免函数里引用不存在的 discord 属性。
THREAD_PARENT_TYPES = (discord.ForumChannel, discord.TextChannel)


class ScanError(RuntimeError):
    """单个帖子 / 频道抓取失败。"""


def ensure_aware(value: datetime) -> datetime:
    """discord.py 2.x 返回带时区的 UTC 时间，这里兼容第三方数据。"""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class HeatScanner:
    """负责“抓什么、怎么抓、缓存多久”，并把结果交给打分函数。"""

    def __init__(self, settings: Settings, storage: SnapshotStore, bot: discord.Client | None = None) -> None:
        self.settings = settings
        self.storage = storage
        self.bot = bot
        self.runtime = getattr(bot, "runtime_settings", storage)
        self._cache: dict[int, tuple[datetime, GuildHeat]] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._refresh_tasks: dict[int, asyncio.Task[None]] = {}

    # -- 目标频道 ---------------------------------------------------------
    async def target_channels(self, guild: discord.Guild) -> list[discord.abc.GuildChannel]:
        """按配置挑出要扫描的频道（论坛频道，或额外指定的文字频道）。

        ``/limit`` 设置的频道白名单优先级最高；没有白名单时才使用 config.yaml。
        """
        limit = await asyncio.to_thread(self.runtime.get_channel_limit, guild.id)
        if limit:
            channels: list[discord.abc.GuildChannel] = []
            for channel_id in limit:
                channel = guild.get_channel(channel_id)
                if channel is None and self.bot is not None:
                    try:
                        channel = await self.bot.fetch_channel(channel_id)
                    except discord.DiscordException as exc:
                        log.warning("无法获取白名单频道 %s：%s", channel_id, exc)
                        continue
                if isinstance(channel, THREAD_PARENT_TYPES):
                    channels.append(channel)
                else:
                    log.warning("白名单频道 %s 不是论坛/文字频道，已跳过", channel_id)
            return channels

        cfg = self.settings
        channels = []

        if cfg.channels:
            for channel_id in cfg.channels:
                channel = guild.get_channel(channel_id)
                if channel is None and self.bot is not None:
                    try:
                        channel = await self.bot.fetch_channel(channel_id)
                    except discord.DiscordException as exc:
                        log.warning("无法获取频道 %s：%s", channel_id, exc)
                        continue
                if isinstance(channel, discord.ForumChannel):
                    channels.append(channel)
                else:
                    log.warning("频道 %s 不是论坛频道，已跳过", channel_id)
        else:
            channels = [channel for channel in guild.channels if isinstance(channel, discord.ForumChannel)]
            if cfg.category_ids:
                channels = [channel for channel in channels if channel.category_id in cfg.category_ids]

        for channel_id in cfg.extra_thread_channels:
            channel = guild.get_channel(channel_id)
            if channel is None and self.bot is not None:
                try:
                    channel = await self.bot.fetch_channel(channel_id)
                except discord.DiscordException as exc:
                    log.warning("无法获取频道 %s：%s", channel_id, exc)
                    continue
            if isinstance(channel, THREAD_PARENT_TYPES) and channel not in channels:
                channels.append(channel)

        return channels

    # -- 对外接口 ---------------------------------------------------------
    async def get_guild_heat(
        self,
        guild: discord.Guild,
        *,
        force: bool = False,
        force_snapshot: bool = False,
    ) -> GuildHeat:
        """返回服务器热度结果。

        - 缓存有效：立即返回；
        - 缓存过期：立即返回旧数据，同时在后台刷新（stale-while-revalidate）；
        - 没有缓存：同步扫描一次。

        这样用户命令不会一直卡在“重新扫全服”上。
        """
        now = utcnow()
        entry = self._cache.get(guild.id)
        if not force and entry is not None:
            if entry[0] > now:
                return replace(entry[1], from_cache=True, stale=False)
            self._schedule_refresh(guild)
            return replace(entry[1], from_cache=True, stale=True)

        lock = self._locks.setdefault(guild.id, asyncio.Lock())
        async with lock:
            entry = self._cache.get(guild.id)
            if not force and entry and entry[0] > utcnow():
                return replace(entry[1], from_cache=True, stale=False)

            result = await self._scan_guild(guild, force_snapshot=force_snapshot)
            self._store(guild.id, result)
            return result

    def get_cached_heat(self, guild: discord.Guild) -> GuildHeat | None:
        """返回最近一次缓存结果，不触发扫描。"""
        entry = self._cache.get(guild.id)
        if entry is None:
            return None
        return replace(entry[1], from_cache=True, stale=entry[0] <= utcnow())

    def _store(self, guild_id: int, result: GuildHeat) -> None:
        ttl = self.settings.scan.cache_ttl_seconds
        self._cache[guild_id] = (utcnow() + timedelta(seconds=ttl), result)

    def _schedule_refresh(self, guild: discord.Guild) -> None:
        task = self._refresh_tasks.get(guild.id)
        if task is not None and not task.done():
            return
        try:
            self._refresh_tasks[guild.id] = asyncio.create_task(self._refresh(guild))
        except RuntimeError:
            log.debug("没有运行中的事件循环，跳过后台刷新")

    async def _refresh(self, guild: discord.Guild) -> None:
        try:
            lock = self._locks.setdefault(guild.id, asyncio.Lock())
            async with lock:
                result = await self._scan_guild(guild)
                self._store(guild.id, result)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("后台刷新 %s 失败", guild.name)
        finally:
            current = asyncio.current_task()
            if self._refresh_tasks.get(guild.id) is current:
                self._refresh_tasks.pop(guild.id, None)

    def cancel_background(self) -> None:
        for task in list(self._refresh_tasks.values()):
            task.cancel()
        self._refresh_tasks.clear()

    def request_refresh(self, guild: discord.Guild) -> None:
        """不阻塞地请求一次刷新（缓存有效时跳过）。"""
        entry = self._cache.get(guild.id)
        if entry is not None and entry[0] > utcnow():
            return
        self._schedule_refresh(guild)

    async def warm(self, guilds: list[discord.Guild]) -> None:
        """启动后在后台预热缓存，让用户的第一条命令也走缓存。"""
        log.info("开始预热 %d 个服务器的热度缓存", len(guilds))
        for guild in guilds:
            try:
                result = await self.get_guild_heat(guild)
                log.info(
                    "预热完成：%s（%d 个帖子，耗时 %.1f 秒）",
                    guild.name,
                    result.post_count,
                    result.duration,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("预热 %s 失败", guild.name)

    async def scan_thread(self, thread: discord.Thread, *, record: bool = True) -> ScoredPost:
        """单独扫描一个帖子，供 ``/heat post`` 使用。"""
        now = utcnow()
        sample = await self._collect(thread)
        previous = await asyncio.to_thread(
            self.storage.previous_heats,
            thread.guild.id,
            before=now - timedelta(hours=self.settings.scan.window_hours),
            since=now - timedelta(hours=self.settings.scan.window_hours * 2),
        )
        scored = ScoredPost(
            post=sample,
            heat=compute_heat(sample, self.settings.scoring, now),
            previous_heat=previous.get(sample.thread_id),
        )
        if record:
            await asyncio.to_thread(
                self.storage.record_channel,
                thread.guild.id,
                sample.channel_id,
                [scored],
                now,
                min_interval_seconds=self.settings.scan.snapshot_min_interval_seconds,
            )
        return scored

    def invalidate(self, guild_id: int | None = None) -> None:
        if guild_id is None:
            self._cache.clear()
            for task in self._refresh_tasks.values():
                task.cancel()
            self._refresh_tasks.clear()
        else:
            self._cache.pop(guild_id, None)
            task = self._refresh_tasks.pop(guild_id, None)
            if task is not None:
                task.cancel()

    # -- 内部实现 ---------------------------------------------------------
    async def _scan_guild(self, guild: discord.Guild, *, force_snapshot: bool = False) -> GuildHeat:
        started = time.perf_counter()
        channels = await self.target_channels(guild)
        now = utcnow()

        # 活跃帖子每个服务器只拉一次，而不是每个分区拉一次。
        active_threads: list[discord.Thread] | None = None
        try:
            active_threads = await guild.active_threads()
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("读取 %s 的活跃帖子失败：%s", guild.name, exc)

        active_by_parent: dict[int, list[discord.Thread]] | None = None
        if active_threads is not None:
            active_by_parent = {}
            for thread in active_threads:
                active_by_parent.setdefault(thread.parent_id, []).append(thread)

        semaphore = asyncio.Semaphore(max(1, self.settings.scan.concurrency))
        results = await asyncio.gather(
            *(
                self._scan_channel(
                    guild.id,
                    channel,
                    semaphore,
                    now,
                    None if active_by_parent is None else active_by_parent.get(channel.id, []),
                    force_snapshot=force_snapshot,
                )
                for channel in channels
            )
        )
        ordered = sorted(results, key=lambda item: (-len(item.posts), item.channel_name.casefold()))
        duration = time.perf_counter() - started
        log.info(
            "扫描 %s 完成：%d 个分区 / %d 个帖子，用时 %.1f 秒",
            guild.name,
            len(ordered),
            sum(len(item.posts) for item in ordered),
            duration,
        )
        return GuildHeat(
            guild_id=guild.id,
            guild_name=guild.name,
            channels=ordered,
            scanned_at=now,
            duration=duration,
        )

    async def _scan_channel(
        self,
        guild_id: int,
        channel: discord.abc.GuildChannel,
        semaphore: asyncio.Semaphore,
        now: datetime,
        active_threads: list[discord.Thread] | None = None,
        *,
        force_snapshot: bool = False,
    ) -> ChannelHeat:
        errors: list[str] = []
        try:
            async with semaphore:
                threads = await self._threads_for(channel, active_threads)
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.warning("列出 %s 的帖子失败：%s", channel.name, exc)
            return ChannelHeat(
                guild_id=guild_id,
                channel_id=channel.id,
                channel_name=channel.name,
                posts=[],
                scanned_at=now,
                errors=[f"无法读取帖子列表（{exc}）"],
            )

        outcomes = await asyncio.gather(
            *(self._collect_thread(thread, semaphore) for thread in threads),
            return_exceptions=True,
        )

        samples: list[PostSample] = []
        for thread, outcome in zip(threads, outcomes):
            if isinstance(outcome, PostSample):
                if outcome.sample_size == 0 and outcome.total_messages == 0:
                    continue  # 首楼已删除的空壳帖子
                samples.append(outcome)
            elif isinstance(outcome, ScanError):
                errors.append(f"{thread.name}：{outcome}")
            elif isinstance(outcome, asyncio.CancelledError):
                raise outcome
            elif isinstance(outcome, BaseException):
                log.exception("扫描帖子 %s 时出现未预期错误", thread.id, exc_info=outcome)
                errors.append(f"{thread.name}：{type(outcome).__name__}")

        if not samples:
            return ChannelHeat(
                guild_id=guild_id,
                channel_id=channel.id,
                channel_name=channel.name,
                posts=[],
                scanned_at=now,
                errors=errors,
            )

        window = timedelta(hours=self.settings.scan.window_hours)
        previous = await asyncio.to_thread(
            self.storage.previous_heats,
            guild_id,
            before=now - window,
            since=now - window * 2,
        )

        scored: list[ScoredPost] = []
        for sample in samples:
            scored.append(
                ScoredPost(
                    post=sample,
                    heat=compute_heat(sample, self.settings.scoring, now),
                    previous_heat=previous.get(sample.thread_id),
                )
            )
        scored.sort(key=lambda item: (-item.heat.total, item.post.title.casefold()))

        await asyncio.to_thread(
            self.storage.record_channel,
            guild_id,
            channel.id,
            scored,
            now,
            min_interval_seconds=0 if force_snapshot else self.settings.scan.snapshot_min_interval_seconds,
        )

        return ChannelHeat(
            guild_id=guild_id,
            channel_id=channel.id,
            channel_name=channel.name,
            posts=scored,
            scanned_at=now,
            errors=errors,
        )

    async def _threads_for(
        self,
        channel: discord.abc.GuildChannel,
        active_threads: list[discord.Thread] | None = None,
    ) -> list[discord.Thread]:
        cfg = self.settings.scan
        seen: dict[int, discord.Thread] = {}

        if isinstance(channel, THREAD_PARENT_TYPES):
            if active_threads is None:
                try:
                    active = await channel.guild.active_threads()
                except (discord.Forbidden, discord.HTTPException) as exc:
                    log.warning("读取 %s 的活跃帖子失败：%s", channel.name, exc)
                    active = []
            else:
                active = active_threads
            for thread in sorted(
                (item for item in active if item.parent_id == channel.id),
                key=self._thread_sort_key,
                reverse=True,
            ):
                seen[thread.id] = thread

            if cfg.include_archived:
                try:
                    async for thread in channel.archived_threads(limit=cfg.max_threads_per_channel):
                        seen.setdefault(thread.id, thread)
                except discord.Forbidden:
                    log.info("没有权限读取 %s 的归档帖子", channel.name)
                except discord.HTTPException as exc:
                    log.warning("读取 %s 的归档帖子失败：%s", channel.name, exc)

        return list(seen.values())[: cfg.max_threads_per_channel]

    @staticmethod
    def _thread_sort_key(thread: discord.Thread) -> int:
        if thread.last_message_id:
            return int(thread.last_message_id)
        created = ensure_aware(thread.created_at)
        return int(created.timestamp() * 1000)

    async def _collect_thread(self, thread: discord.Thread, semaphore: asyncio.Semaphore) -> PostSample:
        async with semaphore:
            try:
                return await asyncio.wait_for(
                    self._collect(thread), timeout=self.settings.scan.request_timeout
                )
            except asyncio.TimeoutError as exc:
                raise ScanError("抓取超时") from exc
            except (discord.Forbidden, discord.NotFound) as exc:
                raise ScanError(f"无权访问（{exc}）") from exc
            except discord.HTTPException as exc:
                raise ScanError(f"Discord 接口错误（{exc.status}）") from exc
            except (aiohttp.ClientError, OSError) as exc:
                # 代理断开 / TLS 被重置等网络层错误，按单帖失败处理，避免刷整段堆栈。
                raise ScanError(f"网络连接中断（{type(exc).__name__}）") from exc

    async def _collect(self, thread: discord.Thread) -> PostSample:
        cfg = self.settings.scan
        now = utcnow()
        cutoff = now - timedelta(hours=cfg.window_hours)

        created_at = ensure_aware(thread.created_at)
        last_activity = created_at
        last_message_id = getattr(thread, "last_message_id", None)
        if last_message_id:
            try:
                last_activity = max(
                    last_activity,
                    ensure_aware(discord.utils.snowflake_time(int(last_message_id))),
                )
            except (TypeError, ValueError, OverflowError):
                pass

        tags = tuple(tag.name for tag in thread.applied_tags)
        estimated = thread.message_count is None
        total_messages = 0 if estimated else int(thread.message_count or 0)
        participants = int(thread.member_count or 0)
        common = {
            "thread_id": thread.id,
            "channel_id": thread.parent_id or thread.id,
            "guild_id": thread.guild.id,
            "title": thread.name,
            "url": thread.jump_url,
            "created_at": created_at,
            "tags": tags,
            "archived": bool(thread.archived),
            "message_count_estimated": estimated,
        }

        # 最后一条消息早于统计窗口：窗口内不可能有新消息/新互动，
        # 直接用帖子元数据算热度，省掉一次消息历史 API 请求。
        if cfg.skip_inactive_threads and last_activity < cutoff:
            return PostSample(
                **common,
                last_activity=last_activity,
                total_messages=total_messages,
                participants=participants,
                window_messages=0,
                window_reactions=0,
                window_authors=0,
                sample_size=0,
            )

        sample_size = 0
        window_messages = 0
        window_reactions = 0
        authors: set[int] = set()
        saw_starter = False
        image_url: str | None = None
        image_at: datetime | None = None

        async for message in thread.history(limit=cfg.sample_messages):
            sample_size += 1
            created = ensure_aware(message.created_at)
            if created > last_activity:
                last_activity = created
            if message.id == thread.id:
                saw_starter = True
            if created >= cutoff:
                window_messages += 1
                window_reactions += sum(reaction.count for reaction in message.reactions)
                if not message.author.bot:
                    authors.add(message.author.id)
            # 首图不受统计窗口限制：遍历整页消息，取时间最早的一张，
            # 否则窗口外首楼的图会被漏掉，导致有图的帖子显示占位图。
            candidate_image = first_image_url(message)
            if candidate_image and (image_at is None or created < image_at):
                image_url = candidate_image
                image_at = created

        if cfg.include_starter_message and not saw_starter:
            starter = thread.starter_message
            if starter is None:
                try:
                    starter = await thread.fetch_message(thread.id)
                except (discord.NotFound, discord.Forbidden):
                    starter = None
                except discord.HTTPException as exc:
                    log.debug("获取帖子 %s 首楼失败：%s", thread.id, exc)
            if starter is not None:
                # 首楼图片不受统计窗口限制，否则窗口外首楼的图会丢失
                starter_image = first_image_url(starter)
                if starter_image:
                    image_url = starter_image
                if ensure_aware(starter.created_at) >= cutoff:
                    window_reactions += sum(reaction.count for reaction in starter.reactions)
                    if not starter.author.bot:
                        authors.add(starter.author.id)

        if estimated:
            total_messages = sample_size
        if participants == 0:
            participants = len(authors)

        return PostSample(
            **common,
            last_activity=last_activity,
            total_messages=total_messages,
            participants=participants,
            window_messages=window_messages,
            window_reactions=window_reactions,
            window_authors=len(authors),
            sample_size=sample_size,
            image_url=image_url,
        )
