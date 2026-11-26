from __future__ import annotations

from pathlib import Path

from heatbot.runtime_settings import RuntimeSettingsStore
from heatbot.storage import SnapshotStore


def test_runtime_settings_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    store = RuntimeSettingsStore(path).open()
    store.set_channel_limit(1, [10, 11], updated_by=99)
    store.set_scheduled_channel(1, 20)
    store.mark_schedule_sent(1, "day", "2026-01-05")

    reloaded = RuntimeSettingsStore(path).open()
    assert reloaded.get_channel_limit(1) == (10, 11)
    scheduled = reloaded.get_scheduled_channel(1)
    assert scheduled is not None
    assert scheduled.channel_id == 20
    assert scheduled.last_daily == "2026-01-05"


def test_runtime_settings_keeps_markers_when_same_channel(tmp_path: Path) -> None:
    store = RuntimeSettingsStore(tmp_path / "settings.json").open()
    store.set_scheduled_channel(1, 20)
    store.mark_schedule_sent(1, "week", "2026-01-05")
    store.set_scheduled_channel(1, 20)
    scheduled = store.get_scheduled_channel(1)
    assert scheduled is not None
    assert scheduled.last_weekly == "2026-01-05"

    store.set_scheduled_channel(1, 21)
    scheduled = store.get_scheduled_channel(1)
    assert scheduled == type(scheduled)(channel_id=21)


def test_runtime_settings_migrates_legacy_database(tmp_path: Path) -> None:
    with SnapshotStore(tmp_path / "heat.db") as storage:
        storage.set_channel_limit(1, [10, 11], updated_by=7)
        storage.set_scheduled_channel(1, 20)
        storage.mark_schedule_sent(1, "day", "2026-01-05")

        settings = RuntimeSettingsStore(tmp_path / "settings.json").open()
        settings.migrate_from(storage)

        assert settings.get_channel_limit(1) == (10, 11)
        scheduled = settings.get_scheduled_channel(1)
        assert scheduled is not None
        assert scheduled.channel_id == 20
        assert scheduled.last_daily == "2026-01-05"

        # 用户清空后，不应在下次启动时又被旧库迁移回来。
        settings.clear_channel_limit(1)
        reloaded = RuntimeSettingsStore(tmp_path / "settings.json").open()
        reloaded.migrate_from(storage)
        assert reloaded.get_channel_limit(1) is None


def test_runtime_settings_quarantines_bad_json(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{broken", encoding="utf-8")

    store = RuntimeSettingsStore(path).open()

    assert store.get_channel_limit(1) is None
    assert list(tmp_path.glob("settings.json.corrupt-*"))
