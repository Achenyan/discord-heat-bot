"""对扫描结果做聚合统计。"""

from __future__ import annotations

from dataclasses import dataclass
from collections import Counter

from .models import ChannelHeat, ScoredPost


@dataclass(frozen=True, slots=True)
class ChannelSummary:
    channel_id: int
    name: str
    posts: int
    active: int
    messages: int
    average_heat: float
    hottest: ScoredPost | None
    tags: list[tuple[str, int]]


def top_tags(posts: list[ScoredPost], limit: int = 3) -> list[tuple[str, int]]:
    counter: Counter[str] = Counter()
    for item in posts:
        counter.update(item.post.tags)
    return counter.most_common(limit)


def summarize(channel: ChannelHeat) -> ChannelSummary:
    return ChannelSummary(
        channel_id=channel.channel_id,
        name=channel.channel_name,
        posts=len(channel.posts),
        active=channel.active_posts,
        messages=channel.total_messages,
        average_heat=channel.average_heat,
        hottest=channel.hottest,
        tags=top_tags(channel.posts),
    )


def filter_by_tag(posts: list[ScoredPost], tag: str) -> list[ScoredPost]:
    wanted = tag.strip().lstrip("#").casefold()
    if not wanted:
        return posts
    return [item for item in posts if any(name.casefold() == wanted for name in item.post.tags)]
