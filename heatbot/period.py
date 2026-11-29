"""日 / 周 / 月榜单计算。

榜单衡量的是「这个周期内新增了多少活动」，而不是当前总热度：

    周期热度 = scale × [w_messages·ln(1+新增消息) + w_participants·ln(1+新增参与者)
                        + w_reactions·ln(1+近24h互动)] × (0.4 + 0.6×新鲜度)

日榜额外计入近 24 小时互动；周榜/月榜因为快照里没有累计表情数，只算新增消息和参与者。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .config import Settings
from .models import PeriodData, PeriodPost
from .scoring import compute_period_heat


@dataclass(frozen=True, slots=True)
class PeriodSpec:
    key: str
    label: str
    days: int
    window_text: str


PERIODS: dict[str, PeriodSpec] = {
    "day": PeriodSpec("day", "日榜", 1, "最近 24 小时"),
    "week": PeriodSpec("week", "周榜", 7, "最近 7 天"),
    "month": PeriodSpec("month", "月榜", 30, "最近 30 天"),
}


@dataclass(slots=True)
class PeriodRanking:
    spec: PeriodSpec
    posts: list[PeriodPost]
    total_candidates: int
    period_start: datetime
    coverage_start: datetime | None
    coverage_end: datetime | None
    estimated_count: int
    partial: bool

    @property
    def coverage_days(self) -> float | None:
        if self.coverage_start is None or self.coverage_end is None:
            return None
        start = max(self.coverage_start, self.period_start)
        return max(0.0, (self.coverage_end - start).total_seconds() / 86400)


def build_period_ranking(
    data: PeriodData,
    spec: PeriodSpec,
    settings: Settings,
    *,
    guild_id: int,
    now: datetime,
    channel_id: int | None = None,
    allowed_channel_ids: set[int] | frozenset[int] | None = None,
    limit: int = 10,
    daily_carry: Any | None = None,
) -> PeriodRanking:
    period_start = now - timedelta(days=spec.days)
    posts: list[PeriodPost] = []

    for record in data.records:
        if allowed_channel_ids is not None and record.channel_id not in allowed_channel_ids:
            continue
        if channel_id is not None and record.channel_id != channel_id:
            continue

        baseline = record.baseline
        baseline_messages = baseline.total_messages if baseline else 0
        baseline_participants = baseline.participants if baseline else 0
        added_messages = max(0, record.latest.total_messages - baseline_messages)
        added_participants = max(0, record.latest.participants - baseline_participants)

        # 只有日榜能可靠拿到“近 24 小时互动”；周/月榜不用这个数，避免误导。
        reactions = record.latest.window_reactions if spec.key == "day" else 0

        # 日榜延续状态里的帖子即使今天没有新增，也要参与结算；
        # 否则它的延续热度会在第二天直接消失。
        has_carry_state = (
            spec.key == "day"
            and daily_carry is not None
            and daily_carry.has_state(guild_id, record.thread_id)
        )
        if added_messages == 0 and added_participants == 0 and reactions == 0 and not has_carry_state:
            continue

        last_activity = record.last_activity or record.latest.captured_at
        heat = compute_period_heat(
            added_messages=added_messages,
            added_participants=added_participants,
            reactions=reactions,
            last_activity=last_activity,
            scoring=settings.scoring,
            now=now,
        )

        posts.append(
            PeriodPost(
                thread_id=record.thread_id,
                channel_id=record.channel_id,
                title=record.title,
                # 帖子是 Thread，Discord 的跳转链接是 /channels/{guild}/{thread}；
                # 加父分区 ID 会被当成消息链接，点击只能打开分区。
                url=f"https://discord.com/channels/{guild_id}/{record.thread_id}",
                created_at=record.created_at,
                last_activity=last_activity,
                added_messages=added_messages,
                added_participants=added_participants,
                reactions=reactions,
                tags=record.tags,
                heat=heat,
                estimated=record.estimated,
                baseline_at=baseline.captured_at if baseline else None,
                latest_at=record.latest.captured_at,
                image_url=record.image_url,
            )
        )

    posts.sort(
        key=lambda item: (
            -item.heat.total,
            -item.added_messages,
            -item.last_activity.timestamp(),
            item.title.casefold(),
        )
    )
    total_candidates = len(posts)

    if spec.key == "day" and daily_carry is not None:
        local_day = now.astimezone(ZoneInfo(settings.scheduled.timezone)).date().isoformat()
        posts = daily_carry.apply(
            guild_id,
            local_day,
            posts,
            top_n=limit,
            cap=settings.scoring.cap,
        )
    else:
        posts = posts[:limit]

    coverage_start = data.coverage_start
    coverage_end = data.coverage_end
    partial = coverage_start is None or coverage_start > period_start + timedelta(hours=1)

    return PeriodRanking(
        spec=spec,
        posts=posts,
        total_candidates=total_candidates,
        period_start=period_start,
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        estimated_count=sum(1 for item in posts if item.estimated),
        partial=partial,
    )
