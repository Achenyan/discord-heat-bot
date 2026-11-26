"""帖子热度计算。

热度指数是一个 0~cap 的绝对值，公式：

    评论系数 = 0.5（评论 < 20）
              1.0（20 ≤ 评论 ≤ 30）
              1.5（评论 > 30）

    热度 = scale × (
        messages × 评论系数
        + participants
        + recent
        + reactions
    ) × (0.4 + 0.6 × 新鲜度)

指标包含：
    messages      帖子总消息数（规模），乘以评论系数
    participants  参与人数（帖子成员数）
    recent        统计窗口内的新消息数（近况）
    reactions     统计窗口内消息的表情回应数（互动）

``reactions`` 的默认权重已提高到 0.30，让表情回应多的帖子更容易上热榜。
新鲜度按“最后活跃时间”做指数衰减，半衰期由 ``half_life_hours`` 控制；
衰减值不会低于 ``floor``，避免老帖热度直接归零。

使用 ln(1+x) 是为了压缩头部：一个 10000 条消息的水楼不会比 1000 条的帖子
热度高 10 倍，排行榜不会被单个巨无霸帖长期霸占。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from .config import ScoringSettings
    from .models import PostSample


def comment_multiplier(comments: int) -> float:
    """评论数量对应的热度系数。

    边界按自然区间处理：20 和 30 归入 100% 档；
    只有严格大于 30 才进入 150% 档，严格小于 20 才是 50% 档。
    """
    count = max(0, int(comments))
    if count < 20:
        return 0.5
    if count <= 30:
        return 1.0
    return 1.5



@dataclass(frozen=True, slots=True)
class HeatBreakdown:
    """热度计算结果与各分项，便于在详情里解释分数来源。"""

    total: float
    messages: float
    participants: float
    recent: float
    reactions: float
    freshness: float
    raw: float
    comment_multiplier: float = 1.0

    def components(self) -> dict[str, float]:
        return {
            "messages": self.messages,
            "participants": self.participants,
            "recent": self.recent,
            "reactions": self.reactions,
        }


@dataclass(frozen=True, slots=True)
class PeriodHeat:
    """周期榜单的热度：只计算周期内新增的活动。"""

    total: float
    messages: float
    participants: float
    reactions: float
    freshness: float
    raw: float
    comment_multiplier: float = 1.0
    carry_over: float = 0.0


def freshness(
    last_activity: datetime,
    now: datetime,
    *,
    half_life_hours: float,
    floor: float,
) -> float:
    """最后活跃时间的指数衰减系数，范围 [floor, 1]。"""
    if half_life_hours <= 0:
        return 1.0
    age_hours = max(0.0, (now - last_activity).total_seconds() / 3600.0)
    value = 0.5 ** (age_hours / half_life_hours)
    return min(1.0, max(floor, value))


def compute_heat(post: "PostSample", scoring: "ScoringSettings", now: datetime) -> HeatBreakdown:
    """按配置权重计算一个帖子的热度。"""
    weights = scoring.weights
    factor = comment_multiplier(post.total_messages)
    messages = math.log1p(max(0, post.total_messages)) * weights.get("messages", 0.0) * factor
    participants = math.log1p(max(0, post.participants)) * weights.get("participants", 0.0)
    recent = math.log1p(max(0, post.window_messages)) * weights.get("recent", 0.0)
    reactions = math.log1p(max(0, post.window_reactions)) * weights.get("reactions", 0.0)

    fresh = freshness(
        post.last_activity,
        now,
        half_life_hours=scoring.half_life_hours,
        floor=scoring.floor,
    )
    raw = messages + participants + recent + reactions
    total = scoring.scale * raw * (0.4 + 0.6 * fresh)
    total = min(scoring.cap, max(0.0, total))

    return HeatBreakdown(
        total=round(total, 1),
        messages=round(messages, 2),
        participants=round(participants, 2),
        recent=round(recent, 2),
        reactions=round(reactions, 2),
        freshness=round(fresh, 3),
        raw=round(raw, 3),
        comment_multiplier=factor,
    )


def compute_period_heat(
    *,
    added_messages: int,
    added_participants: int,
    reactions: int,
    last_activity: datetime,
    scoring: "ScoringSettings",
    now: datetime,
) -> PeriodHeat:
    """按周期内新增消息 / 参与者计算榜单热度。"""
    weights = scoring.weights
    factor = comment_multiplier(added_messages)
    messages = math.log1p(max(0, added_messages)) * weights.get("messages", 0.0) * factor
    participants = math.log1p(max(0, added_participants)) * weights.get("participants", 0.0)
    reaction_score = math.log1p(max(0, reactions)) * weights.get("reactions", 0.0)

    fresh = freshness(
        last_activity,
        now,
        half_life_hours=scoring.half_life_hours,
        floor=scoring.floor,
    )
    raw = messages + participants + reaction_score
    total = scoring.scale * raw * (0.4 + 0.6 * fresh)
    total = min(scoring.cap, max(0.0, total))

    return PeriodHeat(
        total=round(total, 1),
        messages=round(messages, 2),
        participants=round(participants, 2),
        reactions=round(reaction_score, 2),
        freshness=round(fresh, 3),
        raw=round(raw, 3),
        comment_multiplier=factor,
    )


def tier_of(total: float, scoring: "ScoringSettings") -> str:
    """把热度映射为中文等级：爆 / 热 / 温 / 冷。"""
    if total >= scoring.tier_hot:
        return "爆"
    if total >= scoring.tier_warm:
        return "热"
    if total >= scoring.tier_cool:
        return "温"
    return "冷"


TIER_EMOJI = {"爆": "🔥🔥", "热": "🔥", "温": "🌤️", "冷": "❄️"}


def trend_pct(current: float, previous: float | None) -> float | None:
    """相对变化百分比；没有历史数据时返回 None。"""
    if previous is None or previous <= 0:
        return None
    return (current - previous) / previous * 100.0
