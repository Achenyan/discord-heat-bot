"""运行时设置：发布频道、扫描频道限制、定时发送标记。

这些设置和快照历史分开保存到 ``data/settings.json``，
这样升级、重建数据库、数据库损坏隔离时都不会丢。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .models import ScheduledChannel

log = logging.getLogger(__name__)
_SCHEMA_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_ids(values: Iterable[Any]) -> tuple[int, ...]:
    ids: list[int] = []
    for value in values:
        try:
            channel_id = int(value)
        except (TypeError, ValueError):
            continue
        if channel_id > 0:
            ids.append(channel_id)
    return tuple(dict.fromkeys(ids))


class RuntimeSettingsStore:
    """原子写入的 JSON 设置存储；所有公开方法都是同步的，调用方用 to_thread。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._loaded = False
        self._data: dict[str, Any] = {
            "version": _SCHEMA_VERSION,
            "guilds": {},
            "legacy_migrated": False,
        }

    # -- 生命周期 ---------------------------------------------------------
    def open(self) -> "RuntimeSettingsStore":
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
                log.error("设置文件损坏，已隔离到 %s：%s", broken, exc)
            except OSError:
                log.exception("设置文件损坏且无法隔离：%s", self.path)
            self._data = {"version": _SCHEMA_VERSION, "guilds": {}}
            self._loaded = True
            return

        if not isinstance(raw, dict):
            log.error("设置文件格式异常，将使用空设置：%s", self.path)
            self._data = {"version": _SCHEMA_VERSION, "guilds": {}}
        else:
            guilds = raw.get("guilds")
            self._data = {
                "version": int(raw.get("version") or _SCHEMA_VERSION),
                "guilds": guilds if isinstance(guilds, dict) else {},
                "legacy_migrated": bool(raw.get("legacy_migrated")),
            }
        self._loaded = True

    def _ensure_loaded_locked(self) -> None:
        if not self._loaded:
            self._load_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.tmp")
        payload = json.dumps(self._data, ensure_ascii=False, indent=2)
        temporary.write_text(payload + "\n", encoding="utf-8")
        os.replace(temporary, self.path)

    def _entry(self, guild_id: int) -> dict[str, Any]:
        guilds = self._data.setdefault("guilds", {})
        entry = guilds.setdefault(str(guild_id), {})
        return entry if isinstance(entry, dict) else {}

    # -- 扫描频道限制 -----------------------------------------------------
    def get_channel_limit(self, guild_id: int) -> tuple[int, ...] | None:
        with self._lock:
            self._ensure_loaded_locked()
            raw = self._data.get("guilds", {}).get(str(guild_id), {})
            data = raw.get("channel_limit") if isinstance(raw, dict) else None
            if not isinstance(data, dict):
                return None
            ids = _clean_ids(data.get("channel_ids") or ())
            return ids or None

    def set_channel_limit(
        self,
        guild_id: int,
        channel_ids: Iterable[int],
        updated_by: int | None = None,
    ) -> tuple[int, ...]:
        ids = _clean_ids(channel_ids)
        if not ids:
            self.clear_channel_limit(guild_id)
            return ()
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._entry(guild_id)
            entry["channel_limit"] = {
                "channel_ids": list(ids),
                "updated_at": _now_iso(),
                "updated_by": updated_by,
            }
            self._save_locked()
        return ids

    def clear_channel_limit(self, guild_id: int) -> bool:
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._data.get("guilds", {}).get(str(guild_id))
            if not isinstance(entry, dict) or "channel_limit" not in entry:
                return False
            entry.pop("channel_limit", None)
            if not entry:
                self._data["guilds"].pop(str(guild_id), None)
            self._save_locked()
            return True

    # -- 定时榜单 ---------------------------------------------------------
    def get_scheduled_channel(self, guild_id: int) -> ScheduledChannel | None:
        with self._lock:
            self._ensure_loaded_locked()
            raw = self._data.get("guilds", {}).get(str(guild_id), {})
            data = raw.get("scheduled_channel") if isinstance(raw, dict) else None
            if not isinstance(data, dict):
                return None
            try:
                channel_id = int(data.get("channel_id"))
            except (TypeError, ValueError):
                return None
            if channel_id <= 0:
                return None
            return ScheduledChannel(
                channel_id=channel_id,
                last_daily=data.get("last_daily"),
                last_weekly=data.get("last_weekly"),
                last_monthly=data.get("last_monthly"),
            )

    def set_scheduled_channel(self, guild_id: int, channel_id: int) -> ScheduledChannel:
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._entry(guild_id)
            previous = entry.get("scheduled_channel")
            previous = previous if isinstance(previous, dict) else {}
            if int(previous.get("channel_id") or 0) == int(channel_id):
                data = {
                    "channel_id": int(channel_id),
                    "last_daily": previous.get("last_daily"),
                    "last_weekly": previous.get("last_weekly"),
                    "last_monthly": previous.get("last_monthly"),
                    "updated_at": _now_iso(),
                }
            else:
                data = {
                    "channel_id": int(channel_id),
                    "last_daily": None,
                    "last_weekly": None,
                    "last_monthly": None,
                    "updated_at": _now_iso(),
                }
            entry["scheduled_channel"] = data
            self._save_locked()
            return ScheduledChannel(
                channel_id=int(channel_id),
                last_daily=data["last_daily"],
                last_weekly=data["last_weekly"],
                last_monthly=data["last_monthly"],
            )

    def clear_scheduled_channel(self, guild_id: int) -> bool:
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._data.get("guilds", {}).get(str(guild_id))
            if not isinstance(entry, dict) or "scheduled_channel" not in entry:
                return False
            entry.pop("scheduled_channel", None)
            if not entry:
                self._data["guilds"].pop(str(guild_id), None)
            self._save_locked()
            return True

    def mark_schedule_sent(self, guild_id: int, period: str, period_key: str) -> None:
        field = {"day": "last_daily", "week": "last_weekly", "month": "last_monthly"}.get(period)
        if field is None:
            raise ValueError(f"未知的榜单周期：{period}")
        with self._lock:
            self._ensure_loaded_locked()
            entry = self._data.get("guilds", {}).get(str(guild_id), {})
            data = entry.get("scheduled_channel") if isinstance(entry, dict) else None
            if not isinstance(data, dict):
                return
            data[field] = period_key
            data["updated_at"] = _now_iso()
            self._save_locked()

    # -- 迁移旧版本数据库 -------------------------------------------------
    def migrate_from(self, storage: Any) -> None:
        """把旧版 SQLite 里的设置补进 JSON；已有 JSON 设置不覆盖。"""
        with self._lock:
            self._ensure_loaded_locked()
            if self._data.get("legacy_migrated"):
                return
        try:
            limits = storage.legacy_channel_limits()
            schedules = storage.legacy_scheduled_channels()
        except Exception:
            log.exception("读取旧版设置失败，跳过迁移")
            return

        migrated_limits = 0
        migrated_schedules = 0
        with self._lock:
            self._ensure_loaded_locked()
            for guild_id, channel_ids, updated_by in limits:
                entry = self._entry(guild_id)
                if "channel_limit" not in entry:
                    entry["channel_limit"] = {
                        "channel_ids": list(channel_ids),
                        "updated_at": _now_iso(),
                        "updated_by": updated_by,
                    }
                    migrated_limits += 1
            for guild_id, scheduled in schedules:
                entry = self._entry(guild_id)
                if "scheduled_channel" not in entry:
                    entry["scheduled_channel"] = {
                        "channel_id": scheduled.channel_id,
                        "last_daily": scheduled.last_daily,
                        "last_weekly": scheduled.last_weekly,
                        "last_monthly": scheduled.last_monthly,
                        "updated_at": _now_iso(),
                    }
                    migrated_schedules += 1
            self._data["legacy_migrated"] = True
            self._save_locked()
            log.info(
                "旧数据库设置迁移完成：%d 个频道限制，%d 个定时频道",
                migrated_limits,
                migrated_schedules,
            )
