"""SQLite 快照存储。

每次扫描都会把每个帖子的热度写一条快照，用来自动计算“相比上一个统计窗口”
的热度变化。数据只保存指标，不保存消息内容。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, TYPE_CHECKING

from .models import PeriodData, PeriodRecord, ScheduledChannel, SnapshotPoint

if TYPE_CHECKING:  # pragma: no cover
    from .models import ScoredPost

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id        INTEGER NOT NULL,
    channel_id      INTEGER NOT NULL,
    thread_id       INTEGER NOT NULL,
    title           TEXT    NOT NULL,
    captured_at     TEXT    NOT NULL,
    total_messages  INTEGER NOT NULL,
    participants    INTEGER NOT NULL,
    window_messages INTEGER NOT NULL,
    window_reactions INTEGER NOT NULL,
    heat            REAL    NOT NULL,
    created_at      TEXT,
    last_activity   TEXT,
    tags            TEXT,
    image_url       TEXT
);
CREATE INDEX IF NOT EXISTS idx_snapshots_guild_time ON snapshots (guild_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_thread_time ON snapshots (thread_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_guild_thread_time ON snapshots (guild_id, thread_id, captured_at);
CREATE TABLE IF NOT EXISTS guild_limits (
    guild_id    INTEGER PRIMARY KEY,
    channel_ids TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL,
    updated_by  INTEGER
);
CREATE TABLE IF NOT EXISTS scheduled_channels (
    guild_id     INTEGER PRIMARY KEY,
    channel_id   INTEGER NOT NULL,
    last_daily   TEXT,
    last_weekly  TEXT,
    last_monthly TEXT,
    updated_at   TEXT    NOT NULL
);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_dt(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _parse_tags(value: object) -> tuple[str, ...]:
    if not value:
        return ()
    try:
        data = json.loads(str(value))
    except (TypeError, ValueError):
        return ()
    if not isinstance(data, list):
        return ()
    return tuple(str(item) for item in data)


def _point(row: sqlite3.Row) -> SnapshotPoint:
    return SnapshotPoint(
        captured_at=_parse_dt(row["captured_at"]) or utcnow(),
        total_messages=int(row["total_messages"]),
        participants=int(row["participants"]),
        window_reactions=int(row["window_reactions"]),
        heat=float(row["heat"]),
    )


class SnapshotStore:
    """轻量同步存储层；调用方在异步代码里应通过 ``asyncio.to_thread`` 使用。"""

    def __init__(self, path: str | Path, *, retention_days: int = 45) -> None:
        self.path = Path(path)
        self.retention_days = retention_days
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    # -- 生命周期 ---------------------------------------------------------
    def open(self) -> "SnapshotStore":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._open_healthy_connection()
        self._conn = conn
        try:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            conn.commit()
        except sqlite3.DatabaseError as exc:
            if not self._is_corruption(exc):
                raise
            conn.close()
            self._conn = None
            self._quarantine()
            conn = self._open_healthy_connection()
            self._conn = conn
            conn.executescript(SCHEMA)
            self._migrate(conn)
            conn.commit()
        self.prune()
        return self

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            conn.close()
            raise
        return conn

    @staticmethod
    def _is_healthy(conn: sqlite3.Connection) -> bool:
        rows = conn.execute("PRAGMA quick_check").fetchall()
        return len(rows) == 1 and str(rows[0][0]).strip().lower() == "ok"

    @staticmethod
    def _is_corruption(exc: sqlite3.DatabaseError) -> bool:
        message = str(exc).lower()
        return (
            "malformed" in message
            or "not a database" in message
            or "file is encrypted" in message
        )

    def _open_healthy_connection(self) -> sqlite3.Connection:
        for attempt in range(2):
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect()
                if self._is_healthy(conn):
                    return conn
                conn.close()
            except sqlite3.DatabaseError as exc:
                if conn is not None:
                    conn.close()
                if not self._is_corruption(exc):
                    raise
            if attempt == 0:
                self._quarantine()
            else:
                raise sqlite3.DatabaseError("数据库损坏，自动重建失败")
        raise sqlite3.DatabaseError("数据库损坏，自动重建失败")

    def _quarantine(self) -> None:
        """把损坏的数据库和 WAL/SHM 改名保留，方便事后恢复。"""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        moved: list[Path] = []
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(f"{self.path}{suffix}")
            if not candidate.exists():
                continue
            target = Path(f"{candidate}.corrupt-{stamp}")
            index = 1
            while target.exists():
                target = Path(f"{candidate}.corrupt-{stamp}-{index}")
                index += 1
            candidate.replace(target)
            moved.append(target)
        if moved:
            log.error(
                "数据库损坏，已隔离到 %s；将创建新的数据库。"
                "历史快照不会自动恢复，/schedule 和 /limit 设置需要重新配置。",
                "、".join(str(path) for path in moved),
            )

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """兼容旧数据库：补齐周期榜单需要的列。"""
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(snapshots)")}
        for name, ddl in (
            ("created_at", "TEXT"),
            ("last_activity", "TEXT"),
            ("tags", "TEXT"),
            ("image_url", "TEXT"),
        ):
            if name not in columns:
                conn.execute(f"ALTER TABLE snapshots ADD COLUMN {name} {ddl}")

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SnapshotStore 尚未 open()")
        return self._conn

    # -- 写入 -------------------------------------------------------------
    def record_channel(
        self,
        guild_id: int,
        channel_id: int,
        posts: Iterable["ScoredPost"],
        captured_at: datetime | None = None,
        *,
        min_interval_seconds: int = 0,
    ) -> int:
        """写入一次分区扫描结果，返回实际写入条数。

        ``min_interval_seconds`` > 0 时，最近已记录过的帖子会被跳过，
        避免短时间反复扫描把数据库写爆（趋势只需要窗口级粒度的快照）。
        """
        moment_dt = captured_at or utcnow()
        moment = _iso(moment_dt)
        rows = [
            (
                guild_id,
                channel_id,
                item.post.thread_id,
                item.post.title,
                moment,
                item.post.total_messages,
                item.post.participants,
                item.post.window_messages,
                item.post.window_reactions,
                item.heat.total,
                _iso(item.post.created_at),
                _iso(item.post.last_activity),
                json.dumps(list(item.post.tags), ensure_ascii=False),
                getattr(item.post, "image_url", None),
            )
            for item in posts
        ]
        if not rows:
            return 0

        with self._lock:
            conn = self.connection
            if min_interval_seconds > 0:
                cutoff = _iso(moment_dt - timedelta(seconds=min_interval_seconds))
                thread_ids = [row[2] for row in rows]
                recent: set[int] = set()
                for start in range(0, len(thread_ids), 500):
                    chunk = thread_ids[start : start + 500]
                    placeholders = ",".join("?" * len(chunk))
                    recent.update(
                        int(record[0])
                        for record in conn.execute(
                            f"SELECT DISTINCT thread_id FROM snapshots "
                            f"WHERE thread_id IN ({placeholders}) AND captured_at > ?",
                            (*chunk, cutoff),
                        )
                    )
                rows = [row for row in rows if row[2] not in recent]
                if not rows:
                    return 0

            conn.executemany(
                """
                INSERT INTO snapshots (
                    guild_id, channel_id, thread_id, title, captured_at,
                    total_messages, participants, window_messages, window_reactions, heat,
                    created_at, last_activity, tags, image_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
        return len(rows)

    # -- 读取 -------------------------------------------------------------
    def previous_heats(
        self,
        guild_id: int,
        *,
        before: datetime,
        since: datetime,
    ) -> dict[int, float]:
        """取每个帖子在 [since, before] 区间内最近一次的热度。"""
        with self._lock:
            rows = self.connection.execute(
                """
                SELECT thread_id, heat FROM snapshots
                WHERE guild_id = ? AND captured_at <= ? AND captured_at >= ?
                ORDER BY captured_at ASC
                """,
                (guild_id, _iso(before), _iso(since)),
            ).fetchall()
        result: dict[int, float] = {}
        for row in rows:  # 按时间升序覆盖，最终保留最新一条
            result[int(row["thread_id"])] = float(row["heat"])
        return result

    def period_activity(self, guild_id: int, *, start: datetime, end: datetime) -> PeriodData:
        """取某周期内每个帖子的首尾快照，用于日/周/月榜。"""
        start_iso = _iso(start)
        end_iso = _iso(end)

        with self._lock:
            conn = self.connection
            baseline_rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT s.*,
                           ROW_NUMBER() OVER (PARTITION BY thread_id ORDER BY captured_at DESC) AS rn
                    FROM snapshots s
                    WHERE guild_id = ? AND captured_at < ?
                ) WHERE rn = 1
                """,
                (guild_id, start_iso),
            ).fetchall()
            edge_rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT s.*,
                           ROW_NUMBER() OVER (PARTITION BY thread_id ORDER BY captured_at ASC) AS rn_first,
                           ROW_NUMBER() OVER (PARTITION BY thread_id ORDER BY captured_at DESC) AS rn_last
                    FROM snapshots s
                    WHERE guild_id = ? AND captured_at >= ? AND captured_at <= ?
                ) WHERE rn_first = 1 OR rn_last = 1
                ORDER BY thread_id, captured_at ASC
                """,
                (guild_id, start_iso, end_iso),
            ).fetchall()
            coverage = conn.execute(
                """
                SELECT COUNT(*) AS total, MIN(captured_at) AS first, MAX(captured_at) AS last
                FROM snapshots WHERE guild_id = ?
                """,
                (guild_id,),
            ).fetchone()

        baselines = {int(row["thread_id"]): row for row in baseline_rows}
        grouped: dict[int, list[sqlite3.Row]] = {}
        for row in edge_rows:
            grouped.setdefault(int(row["thread_id"]), []).append(row)

        records: list[PeriodRecord] = []
        for thread_id, rows in grouped.items():
            earliest, latest = rows[0], rows[-1]
            earliest_point = _point(earliest)
            latest_point = _point(latest)
            baseline_row = baselines.get(thread_id)
            baseline_point = _point(baseline_row) if baseline_row is not None else None
            created_at = _parse_dt(latest["created_at"]) or _parse_dt(earliest["created_at"])
            last_activity = _parse_dt(latest["last_activity"])
            tags = _parse_tags(latest["tags"])

            estimated = False
            if baseline_point is None:
                if created_at is not None and created_at >= start:
                    # 周期内新发布的帖子：从 0 开始算，数据是准确的。
                    baseline_point = SnapshotPoint(
                        captured_at=start,
                        total_messages=0,
                        participants=0,
                        window_reactions=0,
                        heat=0.0,
                    )
                else:
                    # 没有周期前的基线，只能用周期内最早快照当基线，会偏低。
                    baseline_point = earliest_point
                    estimated = True
            elif baseline_point.captured_at < start - timedelta(days=1):
                # 基线太旧会把周期外的增长算进来，改用周期内最早快照（宁可偏低）。
                baseline_point = earliest_point
                estimated = True

            records.append(
                PeriodRecord(
                    thread_id=thread_id,
                    channel_id=int(latest["channel_id"]),
                    title=str(latest["title"]),
                    created_at=created_at,
                    last_activity=last_activity,
                    tags=tags,
                    earliest=earliest_point,
                    latest=latest_point,
                    baseline=baseline_point,
                    estimated=estimated,
                    image_url=latest["image_url"] if "image_url" in latest.keys() else None,
                )
            )

        return PeriodData(
            records=records,
            coverage_start=_parse_dt(coverage["first"]),
            coverage_end=_parse_dt(coverage["last"]),
            snapshot_count=int(coverage["total"] or 0),
        )

    # -- 旧版设置迁移 -----------------------------------------------------
    def legacy_channel_limits(self) -> list[tuple[int, tuple[int, ...], int | None]]:
        """旧版本放在 SQLite 里的频道限制，仅用于迁移到 settings.json。"""
        with self._lock:
            rows = self.connection.execute(
                "SELECT guild_id, channel_ids, updated_by FROM guild_limits"
            ).fetchall()
        result: list[tuple[int, tuple[int, ...], int | None]] = []
        for row in rows:
            try:
                values = json.loads(str(row["channel_ids"]))
            except (TypeError, ValueError):
                continue
            if not isinstance(values, list):
                continue
            ids: list[int] = []
            for value in values:
                try:
                    channel_id = int(value)
                except (TypeError, ValueError):
                    continue
                if channel_id > 0:
                    ids.append(channel_id)
            if ids:
                result.append((int(row["guild_id"]), tuple(dict.fromkeys(ids)), row["updated_by"]))
        return result

    def legacy_scheduled_channels(self) -> list[tuple[int, ScheduledChannel]]:
        """旧版本放在 SQLite 里的定时频道，仅用于迁移到 settings.json。"""
        with self._lock:
            rows = self.connection.execute(
                "SELECT guild_id, channel_id, last_daily, last_weekly, last_monthly "
                "FROM scheduled_channels"
            ).fetchall()
        return [
            (
                int(row["guild_id"]),
                ScheduledChannel(
                    channel_id=int(row["channel_id"]),
                    last_daily=row["last_daily"],
                    last_weekly=row["last_weekly"],
                    last_monthly=row["last_monthly"],
                ),
            )
            for row in rows
            if int(row["channel_id"]) > 0
        ]

    # -- 频道限制 ---------------------------------------------------------
    def get_channel_limit(self, guild_id: int) -> tuple[int, ...] | None:
        """返回该服务器的频道白名单；``None`` 表示未限制。"""
        with self._lock:
            row = self.connection.execute(
                "SELECT channel_ids FROM guild_limits WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(str(row["channel_ids"]))
        except (TypeError, ValueError):
            return None
        if not isinstance(data, list):
            return None
        ids: list[int] = []
        for item in data:
            try:
                channel_id = int(item)
            except (TypeError, ValueError):
                continue
            if channel_id > 0:
                ids.append(channel_id)
        return tuple(dict.fromkeys(ids)) or None

    def set_channel_limit(
        self,
        guild_id: int,
        channel_ids: Iterable[int],
        updated_by: int | None = None,
    ) -> tuple[int, ...]:
        ids = tuple(dict.fromkeys(int(item) for item in channel_ids))
        if not ids:
            self.clear_channel_limit(guild_id)
            return ()
        payload = json.dumps(list(ids), ensure_ascii=False)
        with self._lock:
            conn = self.connection
            conn.execute(
                """
                INSERT INTO guild_limits (guild_id, channel_ids, updated_at, updated_by)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    channel_ids = excluded.channel_ids,
                    updated_at = excluded.updated_at,
                    updated_by = excluded.updated_by
                """,
                (guild_id, payload, _iso(utcnow()), updated_by),
            )
            conn.commit()
        return ids

    def clear_channel_limit(self, guild_id: int) -> bool:
        with self._lock:
            conn = self.connection
            cursor = conn.execute("DELETE FROM guild_limits WHERE guild_id = ?", (guild_id,))
            conn.commit()
            return cursor.rowcount > 0

    # -- 定时榜单 ---------------------------------------------------------
    def get_scheduled_channel(self, guild_id: int) -> ScheduledChannel | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT channel_id, last_daily, last_weekly, last_monthly "
                "FROM scheduled_channels WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
        if row is None:
            return None
        return ScheduledChannel(
            channel_id=int(row["channel_id"]),
            last_daily=row["last_daily"],
            last_weekly=row["last_weekly"],
            last_monthly=row["last_monthly"],
        )

    def set_scheduled_channel(self, guild_id: int, channel_id: int) -> ScheduledChannel:
        moment = _iso(utcnow())
        with self._lock:
            conn = self.connection
            row = conn.execute(
                "SELECT channel_id FROM scheduled_channels WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO scheduled_channels "
                    "(guild_id, channel_id, last_daily, last_weekly, last_monthly, updated_at) "
                    "VALUES (?, ?, NULL, NULL, NULL, ?)",
                    (guild_id, channel_id, moment),
                )
            elif int(row["channel_id"]) == channel_id:
                conn.execute(
                    "UPDATE scheduled_channels SET updated_at = ? WHERE guild_id = ?",
                    (moment, guild_id),
                )
            else:
                # 换频道时清空发送标记，让新频道能收到下一次榜单。
                conn.execute(
                    "UPDATE scheduled_channels SET channel_id = ?, "
                    "last_daily = NULL, last_weekly = NULL, last_monthly = NULL, updated_at = ? "
                    "WHERE guild_id = ?",
                    (channel_id, moment, guild_id),
                )
            conn.commit()
        return ScheduledChannel(channel_id=channel_id)

    def clear_scheduled_channel(self, guild_id: int) -> bool:
        with self._lock:
            conn = self.connection
            cursor = conn.execute("DELETE FROM scheduled_channels WHERE guild_id = ?", (guild_id,))
            conn.commit()
            return cursor.rowcount > 0

    def mark_schedule_sent(self, guild_id: int, period: str, period_key: str) -> None:
        column = {"day": "last_daily", "week": "last_weekly", "month": "last_monthly"}.get(period)
        if column is None:
            raise ValueError(f"未知的榜单周期：{period}")
        with self._lock:
            conn = self.connection
            conn.execute(
                f"UPDATE scheduled_channels SET {column} = ?, updated_at = ? WHERE guild_id = ?",
                (period_key, _iso(utcnow()), guild_id),
            )
            conn.commit()

    def stats(self) -> dict[str, object]:
        with self._lock:
            row = self.connection.execute(
                "SELECT COUNT(*) AS total, MIN(captured_at) AS oldest, MAX(captured_at) AS newest FROM snapshots"
            ).fetchone()
        return {
            "snapshots": int(row["total"] or 0),
            "oldest": row["oldest"],
            "newest": row["newest"],
        }

    # -- 维护 -------------------------------------------------------------
    def prune(self, now: datetime | None = None) -> int:
        cutoff = _iso((now or utcnow()) - timedelta(days=self.retention_days))
        with self._lock:
            conn = self.connection
            cursor = conn.execute("DELETE FROM snapshots WHERE captured_at < ?", (cutoff,))
            conn.commit()
            return cursor.rowcount

    def __enter__(self) -> "SnapshotStore":
        return self.open()

    def __exit__(self, *exc_info: object) -> None:
        self.close()
