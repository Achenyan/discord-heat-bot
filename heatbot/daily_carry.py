"""日榜热度延续状态。

规则：
- 帖子第一次上榜时，记录当日结算热度；
- 之后每天把上一次结算热度 × 33% 加到当天基础热度上；
- 连续上榜 3 天后停止延续；
- 连续未上榜 3 天后清除状态；
- 每天只结算一次，同一天重复查询不会重复乘 33%。

状态保存在 ``data/daily_carry.json``，和快照数据库分离。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .models import PeriodPost

log = logging.getLogger(__name__)
_SCHEMA_VERSION = 1
_CARRY_RATE = 0.33
_MAX_ON_DAYS = 3
_MAX_OFF_DAYS = 3


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sort_key(post: PeriodPost) -> tuple[float, int, float, str]:
    return (
        -post.heat.total,
        -post.added_messages,
        -post.last_activity.timestamp(),
        post.title.casefold(),
    )


class DailyCarryStore:
    """按服务器保存日榜帖子的延续热度状态。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._loaded = False
        self._data: dict[str, Any] = {"version": _SCHEMA_VERSION, "guilds": {}}

    # -- 生命周期 ---------------------------------------------------------
    def open(self) -> "DailyCarryStore":
        with self._lock:
            self._load_locked()
        return self

    def close(self) -> None:
        return None

    def _load_locked(self) -> None:
        if self._loaded:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._loaded = True
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            broken = self.path.with_name(f"{self.path.name}.corrupt-{stamp}")
            try:
                self.path.replace(broken)
                log.error("日榜延续状态损坏，已隔离到 %s：%s", broken, exc)
            except OSError:
                log.exception("日榜延续状态损坏且无法隔离：%s", self.path)
            self._data = {"version": _SCHEMA_VERSION, "guilds": {}}
            self._loaded = True
            return
        if not isinstance(raw, dict):
            self._data = {"version": _SCHEMA_VERSION, "guilds": {}}
        else:
            guilds = raw.get("guilds")
            self._data = {
                "version": int(raw.get("version") or _SCHEMA_VERSION),
                "guilds": guilds if isinstance(guilds, dict) else {},
            }
        self._loaded = True

    def _ensure_loaded_locked(self) -> None:
        if not self._loaded:
            self._load_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.tmp")
        temporary.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, self.path)

    def _guild_entry(self, guild_id: int) -> dict[str, Any]:
        guilds = self._data.setdefault("guilds", {})
        entry = guilds.setdefault(str(guild_id), {})
        if not isinstance(entry, dict):
            return {}
        return entry

    def has_state(self, guild_id: int, thread_id: int) -> bool:
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._data.get("guilds", {}).get(str(guild_id), {})
            posts = entry.get("posts") if isinstance(entry, dict) else None
            return isinstance(posts, dict) and str(thread_id) in posts

    # -- 结算 -------------------------------------------------------------
    def apply(
        self,
        guild_id: int,
        day: str,
        posts: list[PeriodPost],
        *,
        top_n: int,
        cap: float,
    ) -> list[PeriodPost]:
        """对全部候选帖子应用延续热度，返回排序后的前 top_n。"""
        if not posts:
            return []

        today = date.fromisoformat(day)
        yesterday = (today - timedelta(days=1)).isoformat()

        with self._lock:
            self._ensure_loaded_locked()
            guild = self._guild_entry(guild_id)
            previous = guild.get("posts")
            previous = previous if isinstance(previous, dict) else {}

            prepared: list[tuple[PeriodPost, dict[str, Any] | None, bool]] = []
            for post in posts:
                key = str(post.thread_id)
                old = previous.get(key)
                old = old if isinstance(old, dict) else None
                if old is not None and old.get("last_day") == day:
                    total = float(old.get("settled") or 0.0)
                    carry = float(old.get("carry_over") or 0.0)
                    post_same_day = True
                else:
                    total = float(post.heat.total)
                    carry = 0.0
                    if (
                        old is not None
                        and old.get("last_day") == yesterday
                        and not bool(old.get("stopped"))
                    ):
                        carry = float(old.get("settled") or 0.0) * _CARRY_RATE
                    total = min(float(cap), total + carry)
                    post_same_day = False

                carry = min(carry, total)
                post.heat = replace(
                    post.heat,
                    total=round(total, 1),
                    carry_over=round(carry, 1),
                )
                prepared.append((post, old, post_same_day))

            ordered = sorted(posts, key=_sort_key)
            top = ordered[: max(1, top_n)]
            top_ids = {post.thread_id for post in top}

            next_posts: dict[str, Any] = {}
            for post, old, post_same_day in prepared:
                key = str(post.thread_id)
                on_ranking = post.thread_id in top_ids

                if post_same_day:
                    if old is not None:
                        old["on_ranking"] = on_ranking
                        old["settled"] = post.heat.total
                        old["carry_over"] = post.heat.carry_over
                        next_posts[key] = old
                    elif on_ranking:
                        next_posts[key] = {
                            "settled": post.heat.total,
                            "carry_over": post.heat.carry_over,
                            "last_day": day,
                            "on_streak": 1,
                            "off_streak": 0,
                            "on_ranking": True,
                            "stopped": False,
                        }
                    continue

                if old is not None and old.get("last_day") == yesterday:
                    on_streak = int(old.get("on_streak") or 0) + 1 if on_ranking else 0
                    off_streak = int(old.get("off_streak") or 0) + 1 if not on_ranking else 0
                else:
                    on_streak = 1 if on_ranking else 0
                    off_streak = 1 if not on_ranking else 0

                stopped = bool(old.get("stopped")) if old is not None else False
                if on_ranking and on_streak >= _MAX_ON_DAYS:
                    stopped = True

                if not on_ranking and off_streak >= _MAX_OFF_DAYS:
                    continue

                next_posts[key] = {
                    "settled": post.heat.total,
                    "carry_over": post.heat.carry_over,
                    "last_day": day,
                    "on_streak": on_streak,
                    "off_streak": off_streak,
                    "on_ranking": on_ranking,
                    "stopped": stopped,
                }

            guild["day"] = day
            guild["posts"] = next_posts
            guild["updated_at"] = _now_iso()
            self._save_locked()
            return top

    def debug_state(self, guild_id: int) -> dict[str, Any]:
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._data.get("guilds", {}).get(str(guild_id), {})
            return entry if isinstance(entry, dict) else {}
