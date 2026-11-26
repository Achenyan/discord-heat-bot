from __future__ import annotations

import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from heatbot.models import ScheduledChannel
from heatbot.storage import SnapshotStore, utcnow
from tests.factories import NOW, make_scored


def test_previous_heats_respects_window(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        store.record_channel(1, 2, [make_scored(10, 20.0)], captured_at=NOW - timedelta(hours=3))
        store.record_channel(1, 2, [make_scored(10, 30.0)], captured_at=NOW - timedelta(minutes=30))

        previous = store.previous_heats(
            1,
            before=NOW - timedelta(hours=1),
            since=NOW - timedelta(hours=6),
        )
        assert previous == {10: 20.0}


def test_previous_heats_takes_latest_in_window(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        store.record_channel(1, 2, [make_scored(10, 10.0)], captured_at=NOW - timedelta(hours=5))
        store.record_channel(1, 2, [make_scored(10, 12.0)], captured_at=NOW - timedelta(hours=4))
        previous = store.previous_heats(1, before=NOW - timedelta(hours=1), since=NOW - timedelta(hours=6))
        assert previous == {10: 12.0}


def test_previous_heats_ignores_other_guilds(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        store.record_channel(1, 2, [make_scored(10, 20.0)], captured_at=NOW - timedelta(hours=3))
        store.record_channel(99, 2, [make_scored(10, 80.0)], captured_at=NOW - timedelta(hours=3))
        previous = store.previous_heats(1, before=NOW - timedelta(hours=1), since=NOW - timedelta(hours=6))
        assert previous == {10: 20.0}


def test_record_empty_is_noop(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        assert store.record_channel(1, 2, []) == 0
        assert store.stats()["snapshots"] == 0


def test_prune_removes_old_rows(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path / "heat.db", retention_days=45).open()
    try:
        store.record_channel(1, 2, [make_scored(10, 20.0)], captured_at=NOW - timedelta(days=100))
        store.record_channel(1, 2, [make_scored(11, 20.0)], captured_at=NOW - timedelta(days=1))
        assert store.prune(now=NOW) == 1
        assert store.stats()["snapshots"] == 1
    finally:
        store.close()


def test_record_channel_respects_min_interval(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        assert store.record_channel(1, 2, [make_scored(10, 20.0)], captured_at=NOW, min_interval_seconds=900) == 1
        assert (
            store.record_channel(
                1, 2, [make_scored(10, 25.0)], captured_at=NOW + timedelta(minutes=5), min_interval_seconds=900
            )
            == 0
        )
        assert (
            store.record_channel(
                1, 2, [make_scored(10, 30.0)], captured_at=NOW + timedelta(minutes=20), min_interval_seconds=900
            )
            == 1
        )
        assert store.stats()["snapshots"] == 2


def test_data_persists_across_reopen(tmp_path: Path) -> None:
    path = tmp_path / "heat.db"
    with SnapshotStore(path) as store:
        store.record_channel(1, 2, [make_scored(10, 20.0)], captured_at=utcnow())

    with SnapshotStore(path) as store:
        assert store.stats()["snapshots"] == 1


def _record(
    store: SnapshotStore,
    thread_id: int,
    total: int,
    participants: int,
    at,
    *,
    created_at=None,
    last_activity=None,
    tags=(),
) -> None:
    store.record_channel(
        1,
        2,
        [
            make_scored(
                thread_id,
                10.0,
                total_messages=total,
                participants=participants,
                created_at=created_at or NOW - timedelta(days=30),
                last_activity=last_activity or at,
                tags=tuple(tags),
            )
        ],
        captured_at=at,
    )


def test_period_activity_computes_deltas(tmp_path: Path) -> None:
    start = NOW - timedelta(days=7)
    with SnapshotStore(tmp_path / "heat.db") as store:
        # 有周期前基线的老帖
        _record(store, 10, 100, 10, NOW - timedelta(days=8), tags=("讨论",))
        _record(store, 10, 120, 12, NOW - timedelta(days=6), tags=("讨论",))
        _record(store, 10, 150, 15, NOW - timedelta(hours=1), tags=("讨论",))
        # 周期内发布的新帖：没有基线，从 0 算
        _record(store, 20, 5, 2, NOW - timedelta(days=2), created_at=NOW - timedelta(days=2))
        _record(store, 20, 20, 4, NOW - timedelta(hours=1), created_at=NOW - timedelta(days=2))
        # 周期内首条快照的老帖：没有基线，只能估算
        _record(store, 30, 50, 5, NOW - timedelta(days=6))
        _record(store, 30, 55, 5, NOW - timedelta(hours=1))

        data = store.period_activity(1, start=start, end=NOW)

    by_id = {record.thread_id: record for record in data.records}
    assert data.snapshot_count == 7
    assert data.coverage_start == NOW - timedelta(days=8)
    assert data.coverage_end == NOW - timedelta(hours=1)

    assert by_id[10].baseline is not None
    assert by_id[10].baseline.total_messages == 100
    assert by_id[10].latest.total_messages == 150
    assert by_id[10].estimated is False
    assert by_id[10].tags == ("讨论",)

    assert by_id[20].baseline is not None
    assert by_id[20].baseline.total_messages == 0
    assert by_id[20].estimated is False

    assert by_id[30].baseline is not None
    assert by_id[30].baseline.total_messages == 50
    assert by_id[30].estimated is True


def test_period_activity_ignores_too_old_baseline(tmp_path: Path) -> None:
    start = NOW - timedelta(days=7)
    with SnapshotStore(tmp_path / "heat.db") as store:
        _record(store, 40, 100, 10, NOW - timedelta(days=10))
        _record(store, 40, 110, 10, NOW - timedelta(days=6))
        _record(store, 40, 120, 12, NOW - timedelta(hours=1))
        data = store.period_activity(1, start=start, end=NOW)

    record = data.records[0]
    assert record.baseline is not None
    assert record.baseline.total_messages == 110  # 改用周期内最早快照
    assert record.estimated is True


def test_period_activity_empty(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        data = store.period_activity(1, start=NOW - timedelta(days=7), end=NOW)
    assert data.records == []
    assert data.coverage_start is None
    assert data.snapshot_count == 0


def test_channel_limit_roundtrip(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        assert store.get_channel_limit(1) is None
        assert store.set_channel_limit(1, [10, 20, 10], updated_by=5) == (10, 20)
        assert store.get_channel_limit(1) == (10, 20)
        assert store.set_channel_limit(1, [30]) == (30,)
        assert store.get_channel_limit(1) == (30,)
        assert store.clear_channel_limit(1) is True
        assert store.get_channel_limit(1) is None


def test_scheduled_channel_roundtrip(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        assert store.get_scheduled_channel(1) is None
        store.set_scheduled_channel(1, 20)
        assert store.get_scheduled_channel(1) == ScheduledChannel(channel_id=20)

        store.mark_schedule_sent(1, "day", "2026-01-05")
        store.mark_schedule_sent(1, "week", "2026-01-05")
        current = store.get_scheduled_channel(1)
        assert current is not None
        assert current.last_daily == "2026-01-05"
        assert current.last_weekly == "2026-01-05"

        # 同一个频道重新设置时保留发送标记
        store.set_scheduled_channel(1, 20)
        current = store.get_scheduled_channel(1)
        assert current is not None
        assert current.last_daily == "2026-01-05"

        # 换频道时清空标记
        store.set_scheduled_channel(1, 21)
        current = store.get_scheduled_channel(1)
        assert current == ScheduledChannel(channel_id=21)

        assert store.clear_scheduled_channel(1) is True
        assert store.get_scheduled_channel(1) is None


def test_mark_schedule_sent_rejects_unknown_period(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as store:
        store.set_scheduled_channel(1, 20)
        with pytest.raises(ValueError):
            store.mark_schedule_sent(1, "year", "2026")


def test_open_recovers_corrupt_database(tmp_path: Path) -> None:
    path = tmp_path / "heat.db"
    path.write_bytes(b"this is not a sqlite database")

    with SnapshotStore(path) as store:
        assert store.stats()["snapshots"] == 0
        assert store.get_channel_limit(1) is None

    quarantined = list(tmp_path.glob("heat.db.corrupt-*"))
    assert quarantined, "损坏的数据库应该被保留下来"
    assert path.exists(), "应该创建新的数据库"


def test_open_migrates_old_schema(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            thread_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            total_messages INTEGER NOT NULL,
            participants INTEGER NOT NULL,
            window_messages INTEGER NOT NULL,
            window_reactions INTEGER NOT NULL,
            heat REAL NOT NULL
        );
        """
    )
    conn.close()

    with SnapshotStore(path) as store:
        columns = {row["name"] for row in store.connection.execute("PRAGMA table_info(snapshots)")}
    assert {"created_at", "last_activity", "tags"} <= columns
