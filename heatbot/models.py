"""数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - 仅用于类型检查，避免循环导入
    from .scoring import HeatBreakdown, PeriodHeat


@dataclass(slots=True)
class PostSample:
    """单个帖子（论坛帖子 / 子区）在一次扫描中采集到的原始指标。"""

    thread_id: int
    channel_id: int
    guild_id: int
    title: str
    url: str
    created_at: datetime
    last_activity: datetime
    total_messages: int
    participants: int
    window_messages: int
    window_reactions: int
    window_authors: int
    tags: tuple[str, ...] = ()
    archived: bool = False
    message_count_estimated: bool = False
    sample_size: int = 0
    image_url: str | None = None


@dataclass(slots=True)
class ScoredPost:
    """帖子 + 热度明细 + 与上一个统计窗口相比的变化。"""

    post: PostSample
    heat: "HeatBreakdown"
    previous_heat: float | None = None

    @property
    def trend_pct(self) -> float | None:
        if self.previous_heat is None or self.previous_heat <= 0:
            return None
        return (self.heat.total - self.previous_heat) / self.previous_heat * 100.0


@dataclass(slots=True)
class ChannelHeat:
    """一个分区（论坛频道）的扫描结果。"""

    guild_id: int
    channel_id: int
    channel_name: str
    posts: list[ScoredPost] = field(default_factory=list)
    scanned_at: datetime | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def total_messages(self) -> int:
        return sum(item.post.total_messages for item in self.posts)

    @property
    def active_posts(self) -> int:
        return sum(1 for item in self.posts if item.post.window_messages > 0)

    @property
    def average_heat(self) -> float:
        if not self.posts:
            return 0.0
        return sum(item.heat.total for item in self.posts) / len(self.posts)

    @property
    def hottest(self) -> ScoredPost | None:
        return self.posts[0] if self.posts else None


@dataclass(slots=True)
class GuildHeat:
    """一次服务器级扫描的结果。"""

    guild_id: int
    guild_name: str
    channels: list[ChannelHeat] = field(default_factory=list)
    scanned_at: datetime | None = None
    from_cache: bool = False
    stale: bool = False
    duration: float = 0.0

    @property
    def posts(self) -> list[ScoredPost]:
        merged: list[ScoredPost] = []
        for channel in self.channels:
            merged.extend(channel.posts)
        return merged

    @property
    def post_count(self) -> int:
        return sum(len(channel.posts) for channel in self.channels)

    @property
    def total_messages(self) -> int:
        return sum(channel.total_messages for channel in self.channels)

    @property
    def errors(self) -> list[str]:
        return [f"{channel.channel_name}：{message}" for channel in self.channels for message in channel.errors]


@dataclass(frozen=True, slots=True)
class SnapshotPoint:
    """某次扫描时一个帖子的累计指标。"""

    captured_at: datetime
    total_messages: int
    participants: int
    window_reactions: int
    heat: float


@dataclass(slots=True)
class PeriodRecord:
    """数据库里一个帖子在某个周期内的快照对比结果。"""

    thread_id: int
    channel_id: int
    title: str
    created_at: datetime | None
    last_activity: datetime | None
    tags: tuple[str, ...]
    earliest: SnapshotPoint
    latest: SnapshotPoint
    baseline: SnapshotPoint | None
    estimated: bool
    image_url: str | None = None


@dataclass(slots=True)
class PeriodData:
    """一次周期查询的结果与数据覆盖范围。"""

    records: list[PeriodRecord] = field(default_factory=list)
    coverage_start: datetime | None = None
    coverage_end: datetime | None = None
    snapshot_count: int = 0


@dataclass(frozen=True, slots=True)
class ScheduledChannel:
    """某个服务器的定时榜单发布频道与最近发送标记。"""

    channel_id: int
    last_daily: str | None = None
    last_weekly: str | None = None
    last_monthly: str | None = None


@dataclass(slots=True)
class PeriodPost:
    """周期榜单里的一条帖子。"""

    thread_id: int
    channel_id: int
    title: str
    url: str
    created_at: datetime | None
    last_activity: datetime
    added_messages: int
    added_participants: int
    reactions: int
    tags: tuple[str, ...]
    heat: "PeriodHeat"
    estimated: bool
    baseline_at: datetime | None
    latest_at: datetime
    image_url: str | None = None
