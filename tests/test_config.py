from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from heatbot.config import ConfigError, load_settings


def write_config(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def test_missing_file_uses_defaults(tmp_path: Path) -> None:
    settings = load_settings(tmp_path / "missing.yaml")
    assert settings.scan.window_hours == 24
    assert settings.scan.sample_messages == 50
    assert settings.scoring.weights["messages"] == pytest.approx(0.35)
    assert settings.database_path == (tmp_path / "data" / "heat.db").resolve()
    assert settings.guild_id is None
    assert settings.channels == ()
    assert settings.proxy.enabled is True
    assert settings.proxy.scheme == "auto"
    assert settings.proxy.host == "127.0.0.1"
    assert settings.proxy.port == 10808
    assert settings.scheduled.timezone == "Asia/Shanghai"
    assert settings.scheduled.catch_up_hours == 3


def test_scheduled_override(tmp_path: Path) -> None:
    path = write_config(
        tmp_path,
        {"scheduled_rankings": {"timezone": "UTC", "catch_up_hours": 1}},
    )
    settings = load_settings(path)
    assert settings.scheduled.timezone == "UTC"
    assert settings.scheduled.catch_up_hours == 1


def test_invalid_timezone(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"scheduled_rankings": {"timezone": "Mars/Olympus"}})
    with pytest.raises(ConfigError):
        load_settings(path)


@pytest.mark.parametrize("hours", [-1, 13])
def test_invalid_catch_up_hours(tmp_path: Path, hours: int) -> None:
    path = write_config(tmp_path, {"scheduled_rankings": {"catch_up_hours": hours}})
    with pytest.raises(ConfigError):
        load_settings(path)


def test_proxy_override(tmp_path: Path) -> None:
    path = write_config(
        tmp_path,
        {"proxy": {"enabled": False, "scheme": "socks5", "host": "192.168.1.2", "port": 7890}},
    )
    settings = load_settings(path)
    assert settings.proxy.enabled is False
    assert settings.proxy.scheme == "socks5"
    assert settings.proxy.host == "192.168.1.2"
    assert settings.proxy.port == 7890
    assert settings.proxy.url() is None


def test_proxy_url_default(tmp_path: Path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    assert settings.proxy.url() == "http://127.0.0.1:10808"


def test_invalid_proxy_scheme(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"proxy": {"scheme": "socks4"}})
    with pytest.raises(ConfigError):
        load_settings(path)


@pytest.mark.parametrize("port", [0, 70000, "abc"])
def test_invalid_proxy_port(tmp_path: Path, port: object) -> None:
    path = write_config(tmp_path, {"proxy": {"port": port}})
    with pytest.raises(ConfigError):
        load_settings(path)


def test_partial_override_keeps_other_defaults(tmp_path: Path) -> None:
    path = write_config(
        tmp_path,
        {
            "scan": {"window_hours": 6},
            "scoring": {"weights": {"messages": 0.6}},
            "channels": [123456789012345678],
        },
    )
    settings = load_settings(path)
    assert settings.scan.window_hours == 6
    assert settings.scan.sample_messages == 50
    assert settings.scoring.weights["messages"] == pytest.approx(0.6)
    assert settings.scoring.weights["reactions"] == pytest.approx(0.30)
    assert settings.channels == (123456789012345678,)


def test_relative_database_resolves_against_config_dir(tmp_path: Path) -> None:
    nested = tmp_path / "deploy"
    nested.mkdir()
    path = write_config(nested, {"database": "db/heat.db"})
    settings = load_settings(path)
    assert settings.database_path == nested / "db" / "heat.db"


def test_old_default_weights_are_migrated(tmp_path: Path) -> None:
    path = write_config(
        tmp_path,
        {
            "scoring": {
                "weights": {
                    "messages": 0.45,
                    "participants": 0.20,
                    "recent": 0.20,
                    "reactions": 0.15,
                }
            }
        },
    )
    settings = load_settings(path)
    assert settings.scoring.weights["messages"] == pytest.approx(0.35)
    assert settings.scoring.weights["reactions"] == pytest.approx(0.30)


def test_absolute_database_is_kept(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere" / "heat.db"
    path = write_config(tmp_path, {"database": str(target)})
    assert load_settings(path).database_path == target


def test_unknown_weight_rejected(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"scoring": {"weights": {"vibes": 1.0}}})
    with pytest.raises(ConfigError):
        load_settings(path)


def test_all_zero_weights_rejected(tmp_path: Path) -> None:
    path = write_config(
        tmp_path,
        {"scoring": {"weights": {"messages": 0, "participants": 0, "recent": 0, "reactions": 0}}},
    )
    with pytest.raises(ConfigError):
        load_settings(path)


def test_tier_order_validated(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"scoring": {"tier_hot": 10, "tier_warm": 50}})
    with pytest.raises(ConfigError):
        load_settings(path)


def test_invalid_window_hours(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"scan": {"window_hours": 0}})
    with pytest.raises(ConfigError):
        load_settings(path)


def test_token_reads_environment(tmp_path: Path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    assert settings.token({"DISCORD_TOKEN": "abc"}) == "abc"
    assert settings.token({}) is None


def test_guild_id_zero_is_none(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"guild_id": 0})
    assert load_settings(path).guild_id is None


def test_bad_yaml(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("scan: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings(path)
