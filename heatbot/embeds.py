"""Discord Embed 展示层。"""

from __future__ import annotations

import discord

from .analytics import summarize
from .config import Settings
from .models import GuildHeat, ScoredPost
from .period import PeriodRanking
from .post_images import PLACEHOLDER_URL
from .scoring import TIER_EMOJI, tier_of
from .util import truncate

COLOR_HOT = 0xED4245
COLOR_WARM = 0xE67E22
COLOR_COOL = 0xFEE75C
COLOR_COLD = 0x95A5A6
COLOR_BRAND = 0x5865F2

MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def format_int(value: float | int) -> str:
    number = int(value)
    if number >= 100_000_000:
        return f"{number / 100_000_000:.1f}亿".replace(".0亿", "亿")
    if number >= 10_000:
        return f"{number / 10_000:.1f}万".replace(".0万", "万")
    if number >= 1_000:
        return f"{number:,}"
    return str(number)


def heat_bar(value: float, maximum: float = 100.0, width: int = 10) -> str:
    ratio = 0.0 if maximum <= 0 else max(0.0, min(1.0, value / maximum))
    filled = int(round(ratio * width))
    return "█" * filled + "░" * (width - filled)


def trend_text(pct: float | None) -> str:
    if pct is None:
        return "🆕 暂无对比"
    if pct >= 5:
        return f"📈 +{pct:.0f}%"
    if pct <= -5:
        return f"📉 {pct:.0f}%"
    return "➡️ 持平"


def tier_text(value: float, settings: Settings) -> str:
    tier = tier_of(value, settings.scoring)
    return f"{TIER_EMOJI.get(tier, '')} {tier}".strip()


def color_for(value: float, settings: Settings) -> int:
    if value >= settings.scoring.tier_hot:
        return COLOR_HOT
    if value >= settings.scoring.tier_warm:
        return COLOR_WARM
    if value >= settings.scoring.tier_cool:
        return COLOR_COOL
    return COLOR_COLD


def error_embed(message: str) -> discord.Embed:
    return discord.Embed(title="⚠️ 出错了", description=message[:4000], color=COLOR_HOT)


def _footer(
    embed: discord.Embed,
    settings: Settings,
    cached: bool,
    total: int,
    *,
    stale: bool = False,
    duration: float = 0.0,
) -> None:
    parts = [
        f"共 {total} 帖",
        f"窗口 {settings.scan.window_hours}h",
        "后台刷新中" if stale else ("缓存命中" if cached else "实时扫描"),
        f"缓存 {settings.scan.cache_ttl_seconds}s",
    ]
    if duration > 0:
        parts.append(f"扫描 {duration:.1f}s")
    embed.set_footer(text=" · ".join(parts))


def overview_embed(guild_heat: GuildHeat, settings: Settings) -> discord.Embed:
    channels = [channel for channel in guild_heat.channels if channel.posts]
    empty = [channel for channel in guild_heat.channels if not channel.posts]
    hottest = max((item.heat.total for item in guild_heat.posts), default=0.0)

    embed = discord.Embed(
        title=f"📊 {truncate(guild_heat.guild_name, 80)} · 分区热度总览",
        color=color_for(hottest, settings) if guild_heat.posts else COLOR_BRAND,
    )
    scanned = (
        discord.utils.format_dt(guild_heat.scanned_at, "R") if guild_heat.scanned_at else "未知"
    )
    scan_note = f"扫描时间 {scanned}"
    if guild_heat.duration > 0:
        scan_note += f" · 耗时 {guild_heat.duration:.1f} 秒"
    if guild_heat.stale:
        scan_note += " · 后台刷新中"
    embed.description = (
        f"统计窗口 **{settings.scan.window_hours} 小时** · "
        f"**{len(channels)}** 个分区 · **{guild_heat.post_count}** 个帖子\n"
        f"{scan_note}"
    )

    # Discord 单条消息最多 25 个 Embed 字段，先预留“还有 N 个分区”和提示字段的位置
    notes: list[tuple[str, str]] = []
    if guild_heat.errors:
        notes.append(("⚠️ 部分数据缺失", "\n".join(guild_heat.errors[:5])[:1024]))
    if empty:
        names = "、".join(f"#{channel.channel_name}" for channel in empty[:10])
        notes.append(("📭 暂无帖子", truncate(names, 1000)))

    channel_budget = max(0, 25 - len(notes) - 1)
    shown = channels[:channel_budget]
    for channel in shown:
        summary = summarize(channel)
        lines = [
            f"`{summary.posts}` 帖 · 活跃 `{summary.active}` · 消息 `{format_int(summary.messages)}`",
            f"均热 **{summary.average_heat:.1f}** · 最高 **{summary.hottest.heat.total if summary.hottest else 0:.1f}**",
        ]
        if summary.hottest is not None:
            lines.append(f"最热 [{truncate(summary.hottest.post.title, 60)}]({summary.hottest.post.url})")
        if summary.tags:
            lines.append("🏷️ " + " · ".join(f"`{name}`×{count}" for name, count in summary.tags))
        if channel.errors:
            lines.append(f"⚠️ {len(channel.errors)} 个帖子读取失败")
        embed.add_field(
            name=truncate(f"📁 #{channel.channel_name}", 250),
            value="\n".join(lines)[:1024],
            inline=False,
        )

    remaining = len(channels) - len(shown)
    if remaining > 0:
        embed.add_field(
            name="…",
            value=f"还有 {remaining} 个分区未显示，可用 `/heat top channel:<分区>` 单独查看。",
            inline=False,
        )
    for name, value in notes:
        embed.add_field(name=name, value=value, inline=False)

    embed.set_footer(text="用 /heat top 看当前排行 · /day /week /moon 看周期榜 · /heat post 看单帖详情")
    return embed


def ranking_embed(
    scope: str,
    posts: list[ScoredPost],
    settings: Settings,
    *,
    total: int,
    cached: bool,
    note: str | None = None,
    stale: bool = False,
    duration: float = 0.0,
) -> discord.Embed:
    top_heat = posts[0].heat.total if posts else 0.0
    embed = discord.Embed(
        title=f"🔥 {truncate(scope, 80)} · 帖子热度排行",
        color=color_for(top_heat, settings) if posts else COLOR_BRAND,
    )
    description = (
        f"统计窗口 **{settings.scan.window_hours} 小时** · 共 **{total}** 个帖子"
    )
    if note:
        description += f"\n{note}"
    embed.description = description

    for rank, item in enumerate(posts, start=1):
        medal = MEDALS.get(rank, "")
        name = f"#{rank} {medal} {truncate(item.post.title, 80)}".strip()
        tags = ""
        if item.post.tags:
            tags = " · " + " ".join(f"`{tag}`" for tag in item.post.tags[:3])
        value = (
            f"热度 **{item.heat.total:.1f}** {tier_text(item.heat.total, settings)} · {trend_text(item.trend_pct)}\n"
            f"消息 `{format_int(item.post.total_messages)}` · 参与者 `{format_int(item.post.participants)}` · "
            f"近 {settings.scan.window_hours}h 新消息 `{format_int(item.post.window_messages)}` · "
            f"互动 `{format_int(item.post.window_reactions)}`{tags}\n"
            f"[查看帖子]({item.post.url}) · 最后活跃 {discord.utils.format_dt(item.post.last_activity, 'R')}"
        )
        embed.add_field(name=name[:256], value=value[:1024], inline=False)

    if not posts:
        embed.add_field(name="暂无数据", value="没有找到符合条件的帖子。", inline=False)

    _footer(embed, settings, cached, total, stale=stale, duration=duration)
    return embed


def post_embed(item: ScoredPost, settings: Settings, *, channel_name: str, cached: bool = False) -> discord.Embed:
    post = item.post
    embed = discord.Embed(
        title=truncate(f"🔥 {post.title}", 240),
        url=post.url,
        color=color_for(item.heat.total, settings),
    )
    embed.description = (
        f"**热度 {item.heat.total:.1f} / {settings.scoring.cap:g}** {tier_text(item.heat.total, settings)}\n"
        f"`{heat_bar(item.heat.total, settings.scoring.cap)}`"
    )
    embed.add_field(
        name="📨 规模",
        value=(
            f"消息 `{format_int(post.total_messages)}`{'（估算）' if post.message_count_estimated else ''}\n"
            f"参与者 `{format_int(post.participants)}` · 样本 `{post.sample_size}` 条"
        ),
        inline=True,
    )
    embed.add_field(
        name=f"⏱️ 近 {settings.scan.window_hours} 小时",
        value=(
            f"新消息 `{format_int(post.window_messages)}`\n"
            f"表情互动 `{format_int(post.window_reactions)}` · 发言者 `{format_int(post.window_authors)}`"
        ),
        inline=True,
    )
    embed.add_field(
        name="📈 趋势",
        value=trend_text(item.trend_pct),
        inline=True,
    )
    embed.add_field(
        name="🕒 时间",
        value=(
            f"发布 {discord.utils.format_dt(post.created_at, 'R')}\n"
            f"最后活跃 {discord.utils.format_dt(post.last_activity, 'R')}"
        ),
        inline=True,
    )
    embed.add_field(
        name="📁 分区",
        value=f"#{truncate(channel_name, 80)}" + (" · 已归档" if post.archived else ""),
        inline=True,
    )
    if post.tags:
        embed.add_field(name="🏷️ 标签", value=" ".join(f"`{tag}`" for tag in post.tags)[:1024], inline=True)

    breakdown = item.heat
    embed.add_field(
        name="🧮 分数构成",
        value=(
            f"规模 `{breakdown.messages:.2f}` · 参与 `{breakdown.participants:.2f}`\n"
            f"近况 `{breakdown.recent:.2f}` · 互动 `{breakdown.reactions:.2f}`\n"
            f"评论倍率 `x{breakdown.comment_multiplier:g}`\n"
            f"新鲜度 `{breakdown.freshness:.2f}`"
        ),
        inline=False,
    )
    embed.set_footer(text=f"统计窗口 {settings.scan.window_hours}h · {'缓存' if cached else '实时扫描'}")
    return embed


def period_embed(ranking: PeriodRanking, settings: Settings) -> discord.Embed:
    """日 / 周 / 月榜：只展示帖子名、热度和跳转链接。"""
    spec = ranking.spec
    embed = discord.Embed(
        title=f"📅 {spec.label} · {spec.window_text}",
        color=COLOR_BRAND,
    )

    lines: list[str] = []
    if ranking.partial:
        lines.append("⚠️ 历史数据不足一个完整周期，榜单可能偏低")
    if not ranking.posts:
        lines.append(
            "暂无数据。日/周/月榜依赖至少两次快照；查询或 `/heat refresh` 会现场记录一次，"
            "持续使用一段时间后才会积累出周期数据。"
        )
    embed.description = "\n".join(lines) or None

    for rank, item in enumerate(ranking.posts, start=1):
        value = f"[{truncate(item.title, 80)}]({item.url}) · 热度 **{item.heat.total:.1f}**"
        if item.heat.carry_over > 0:
            value += f"（含延续 {item.heat.carry_over:.1f}）"
        embed.add_field(
            name=f"#{rank}",
            value=value,
            inline=False,
        )

    if ranking.coverage_end is not None:
        embed.set_footer(text=f"数据截至 {discord.utils.format_dt(ranking.coverage_end, 'R')}")
    return embed


def settings_embed(settings: Settings, stats: dict[str, object]) -> discord.Embed:
    embed = discord.Embed(title="⚙️ 热度机器人配置", color=COLOR_BRAND)
    rows = settings.summary_rows()
    midpoint = (len(rows) + 1) // 2
    for chunk in (rows[:midpoint], rows[midpoint:]):
        embed.add_field(
            name="\u200b",
            value="\n".join(f"**{label}**：{value}" for label, value in chunk)[:1024],
            inline=True,
        )
    oldest = stats.get("oldest")
    newest = stats.get("newest")
    embed.add_field(
        name="🗄️ 快照数据",
        value=(
            f"记录 `{int(stats.get('snapshots') or 0)}` 条 · 保留 {settings.retention_days} 天\n"
            f"最早 `{oldest or '—'}`\n最新 `{newest or '—'}`"
        ),
        inline=False,
    )
    embed.set_footer(text=f"配置文件：{settings.config_path.name}")
    return embed


def period_image_embeds(
    ranking: PeriodRanking,
    settings: Settings,
    images: dict[int, str],
    *,
    placeholder: bool = False,
) -> tuple[str, list[discord.Embed]]:
    """周期榜单：每个作品一个 Embed，图片显示在作品信息下面。"""
    spec = ranking.spec
    header_lines = [
        f"📅 **{spec.label}** · {spec.window_text}",
        f"候选 **{ranking.total_candidates}** 个帖子",
    ]
    if ranking.partial:
        header_lines.append("⚠️ 历史数据不足一个完整周期，榜单可能偏低")
    header = "\n".join(header_lines)

    if not ranking.posts:
        return header, [period_embed(ranking, settings)]

    embeds: list[discord.Embed] = []
    for rank, item in enumerate(ranking.posts, start=1):
        medal = MEDALS.get(rank, "")
        embed = discord.Embed(
            title=truncate(f"#{rank} {medal} {item.title}".strip(), 240),
            url=item.url,
            color=color_for(item.heat.total, settings),
        )
        lines = [
            f"**热度 {item.heat.total:.1f}** {tier_text(item.heat.total, settings)}",
            f"新增消息 `{format_int(item.added_messages)}` · 新增参与者 `{format_int(item.added_participants)}`",
        ]
        if item.heat.carry_over > 0:
            lines.append(f"含延续 `{item.heat.carry_over:.1f}`")
        lines.append(
            f"[查看帖子]({item.url}) · 最后活跃 {discord.utils.format_dt(item.last_activity, 'R')}"
        )
        embed.description = "\n".join(lines)
        image = PLACEHOLDER_URL if placeholder else images.get(item.thread_id)
        if image:
            embed.set_image(url=image)
        embeds.append(embed)
    return header, embeds


def ranking_image_embeds(
    scope: str,
    posts: list[ScoredPost],
    settings: Settings,
    images: dict[int, str],
    *,
    total: int,
    note: str | None = None,
    cached: bool = False,
    stale: bool = False,
    placeholder: bool = False,
) -> tuple[str, list[discord.Embed]]:
    """当前排行：每个作品一个带首图的 Embed。"""
    header_lines = [
        f"🔥 **{truncate(scope, 80)} · 帖子热度排行**",
        f"统计窗口 **{settings.scan.window_hours} 小时** · 共 **{total}** 个帖子",
    ]
    if note:
        header_lines.append(note)
    if stale:
        header_lines.append("⚠️ 数据可能过期，正在后台刷新")
    if cached:
        header_lines.append("📦 使用缓存")
    header = "\n".join(header_lines)

    if not posts:
        return header, [
            ranking_embed(
                scope,
                posts,
                settings,
                total=total,
                cached=cached,
                note=note,
                stale=stale,
            )
        ]

    embeds: list[discord.Embed] = []
    for rank, item in enumerate(posts, start=1):
        medal = MEDALS.get(rank, "")
        embed = discord.Embed(
            title=truncate(f"#{rank} {medal} {item.post.title}".strip(), 240),
            url=item.post.url,
            color=color_for(item.heat.total, settings),
        )
        tags = ""
        if item.post.tags:
            tags = " · " + " ".join(f"`{tag}`" for tag in item.post.tags[:3])
        lines = [
            f"**热度 {item.heat.total:.1f}** {tier_text(item.heat.total, settings)} · {trend_text(item.trend_pct)}",
            f"消息 `{format_int(item.post.total_messages)}` · 参与者 `{format_int(item.post.participants)}` · "
            f"近 {settings.scan.window_hours}h 新消息 `{format_int(item.post.window_messages)}` · "
            f"互动 `{format_int(item.post.window_reactions)}`{tags}",
            f"[查看帖子]({item.post.url}) · 最后活跃 {discord.utils.format_dt(item.post.last_activity, 'R')}",
        ]
        embed.description = "\n".join(lines)
        image = PLACEHOLDER_URL if placeholder else images.get(item.post.thread_id)
        if image:
            embed.set_image(url=image)
        embeds.append(embed)
    return header, embeds
