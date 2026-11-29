"""配置加载与校验。

配置文件为 YAML，所有字段都有默认值：只写想改的字段即可。
路径类配置（如数据库）相对于配置文件所在目录解析。
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from .build_info import TEXT_ONLY

DEFAULT_CONFIG: dict[str, Any] = {
    "token_env": "DISCORD_TOKEN",
    # 填入服务器 ID 可让斜杠命令立即生效；0 / 留空表示全局同步（最长约 1 小时）。
    "guild_id": 0,
    # 本地代理：默认 127.0.0.1:10808，scheme=auto 时自动识别 HTTP / SOCKS5。
    "proxy": {
        "enabled": True,
        "scheme": "auto",
        "host": "127.0.0.1",
        "port": 10808,
    },
    # 定时榜单：发布频道通过 /schedule 设置；这里只配置时区和补发窗口。
    "scheduled_rankings": {
        "timezone": "Asia/Shanghai",
        "catch_up_hours": 3,
    },
    "database": "data/heat.db",
    "retention_days": 45,
    # 为空 = 扫描服务器内全部论坛频道。
    "channels": [],
    # channels 为空时，只保留这些分类下的论坛频道。
    "category_ids": [],
    # 额外把普通文字频道里的子区（Thread）也当作“帖子”统计。
    "extra_thread_channels": [],
    "scan": {
        "window_hours": 24,
        "sample_messages": 50,
        "max_threads_per_channel": 120,
        "include_archived": True,
        "include_starter_message": False,
        "skip_inactive_threads": True,
        "concurrency": 8,
        "request_timeout": 25,
        "cache_ttl_seconds": 21600,
        "snapshot_min_interval_seconds": 3600,
        "cache_refresh_hours": 6,
    },
    "scoring": {
        "weights": {
            "messages": 0.35,
            "participants": 0.15,
            "recent": 0.20,
            "reactions": 0.30,
        },
        "half_life_hours": 72,
        "floor": 0.15,
        "scale": 10,
        "cap": 100,
        "tier_hot": 60,
        "tier_warm": 35,
        "tier_cool": 15,
    },
    "features": {
        "charts": True,
        "chart_top_n": 10,
        "chart_font": "Microsoft YaHei",
        "post_images": True,
        "post_images_placeholder": False,
        "attach_images": True,
        "attach_max_mb": 24,
        "attach_page_mb": 24,
    },
    "log_level": "INFO",
}

WEIGHT_KEYS = ("messages", "participants", "recent", "reactions")

# 旧版默认权重。用户从旧版本直接覆盖升级、又没有改过权重时，
# 自动迁移到新版默认值，避免配置文件把新公式“锁”回旧权重。
LEGACY_DEFAULT_WEIGHTS = {
    "messages": 0.45,
    "participants": 0.20,
    "recent": 0.20,
    "reactions": 0.15,
}


class ConfigError(ValueError):
    """配置文件内容不合法。"""


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(dict(base))
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _as_int(value: Any, name: str, *, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是整数，当前为 {value!r}") from exc
    if minimum is not None and number < minimum:
        raise ConfigError(f"{name} 不能小于 {minimum}，当前为 {number}")
    if maximum is not None and number > maximum:
        raise ConfigError(f"{name} 不能大于 {maximum}，当前为 {number}")
    return number


def _as_float(value: Any, name: str, *, minimum: float | None = None, maximum: float | None = None) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是数字，当前为 {value!r}") from exc
    if minimum is not None and number < minimum:
        raise ConfigError(f"{name} 不能小于 {minimum}，当前为 {number}")
    if maximum is not None and number > maximum:
        raise ConfigError(f"{name} 不能大于 {maximum}，当前为 {number}")
    return number


def _as_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "y", "1", "on"}:
            return True
        if lowered in {"false", "no", "n", "0", "off"}:
            return False
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise ConfigError(f"{name} 必须是 true/false，当前为 {value!r}")


def _as_id_list(value: Any, name: str) -> tuple[int, ...]:
    if value in (None, ""):
        return ()
    if isinstance(value, (int, str)):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ConfigError(f"{name} 必须是 ID 列表，当前为 {value!r}")
    ids: list[int] = []
    for item in value:
        try:
            number = int(str(item).strip())
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{name} 中的 {item!r} 不是合法的频道 / 分类 ID") from exc
        if number <= 0:
            raise ConfigError(f"{name} 中的 ID 必须为正整数，当前为 {number}")
        ids.append(number)
    return tuple(dict.fromkeys(ids))


@dataclass(frozen=True, slots=True)
class ProxySettings:
    enabled: bool = True
    scheme: str = "auto"
    host: str = "127.0.0.1"
    port: int = 10808

    def url(self) -> str | None:
        """返回代理 URL；``scheme=auto`` 时按 HTTP 兜底（实际会先探测）。"""
        if not self.enabled:
            return None
        scheme = "http" if self.scheme == "auto" else self.scheme
        return f"{scheme}://{self.host}:{self.port}"


@dataclass(frozen=True, slots=True)
class ScheduledSettings:
    timezone: str = "Asia/Shanghai"
    catch_up_hours: int = 3


@dataclass(frozen=True, slots=True)
class ScanSettings:
    window_hours: int = 24
    sample_messages: int = 50
    max_threads_per_channel: int = 120
    include_archived: bool = True
    include_starter_message: bool = False
    skip_inactive_threads: bool = True
    concurrency: int = 8
    request_timeout: float = 25.0
    cache_ttl_seconds: int = 21600
    snapshot_min_interval_seconds: int = 3600
    cache_refresh_hours: int = 6


@dataclass(frozen=True, slots=True)
class ScoringSettings:
    weights: Mapping[str, float] = field(
        default_factory=lambda: {key: DEFAULT_CONFIG["scoring"]["weights"][key] for key in WEIGHT_KEYS}
    )
    half_life_hours: float = 72.0
    floor: float = 0.15
    scale: float = 10.0
    cap: float = 100.0
    tier_hot: float = 60.0
    tier_warm: float = 35.0
    tier_cool: float = 15.0


@dataclass(frozen=True, slots=True)
class FeatureSettings:
    charts: bool = True
    chart_top_n: int = 10
    chart_font: str = "Microsoft YaHei"
    post_images: bool = True
    post_images_placeholder: bool = False
    attach_images: bool = True
    attach_max_mb: int = 24
    attach_page_mb: int = 24


@dataclass(frozen=True, slots=True)
class Settings:
    config_path: Path
    token_env: str
    guild_id: int | None
    database_path: Path
    retention_days: int
    proxy: ProxySettings
    scheduled: ScheduledSettings
    channels: tuple[int, ...]
    category_ids: tuple[int, ...]
    extra_thread_channels: tuple[int, ...]
    scan: ScanSettings
    scoring: ScoringSettings
    features: FeatureSettings
    log_level: str
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def token(self, env: Mapping[str, str] | None = None) -> str | None:
        """从环境变量读取 Bot Token（不落盘，避免泄露）。"""
        source = os.environ if env is None else env
        value = (source.get(self.token_env) or "").strip()
        return value or None

    def summary_rows(self) -> list[tuple[str, str]]:
        """给 ``/heat settings`` 用的可读配置摘要。"""
        scoring = self.scoring
        proxy_text = (
            "关闭"
            if not self.proxy.enabled
            else f"{self.proxy.host}:{self.proxy.port}（{self.proxy.scheme}）"
        )
        return [
            ("代理", proxy_text),
            (
                "定时榜单",
                f"{self.scheduled.timezone} · 补发 {self.scheduled.catch_up_hours}h",
            ),
            ("统计窗口", f"{self.scan.window_hours} 小时"),
            ("消息采样", f"每帖最多 {self.scan.sample_messages} 条"),
            ("帖子上限", f"每分区 {self.scan.max_threads_per_channel} 个"),
            ("并发 / 超时", f"{self.scan.concurrency} 路 / {self.scan.request_timeout:g} 秒"),
            ("缓存", f"{self.scan.cache_ttl_seconds} 秒"),
            ("快照间隔", f"≥ {self.scan.snapshot_min_interval_seconds} 秒/帖"),
            ("归档帖子", "统计" if self.scan.include_archived else "不统计"),
            ("首楼互动", "计入" if self.scan.include_starter_message else "不计入"),
            ("跳过不活跃", "是" if self.scan.skip_inactive_threads else "否"),
            ("缓存刷新", f"每 {self.scan.cache_refresh_hours} 小时"),
            ("权重", " · ".join(f"{key} {scoring.weights.get(key, 0):g}" for key in WEIGHT_KEYS)),
            ("半衰期 / 下限", f"{scoring.half_life_hours:g} 小时 / {scoring.floor:g}"),
            ("缩放 / 上限", f"{scoring.scale:g} / {scoring.cap:g}"),
            (
                "等级阈值",
                f"爆 {scoring.tier_hot:g} · 热 {scoring.tier_warm:g} · 温 {scoring.tier_cool:g}",
            ),
            ("图表", "开启" if self.features.charts else "关闭"),
            (
                "帖子首图",
                "占位图测试"
                if self.features.post_images and self.features.post_images_placeholder
                else ("开启" if self.features.post_images else "关闭"),
            ),
            ("数据库", str(self.database_path)),
        ]


def _build_settings(config: Mapping[str, Any], config_path: Path) -> Settings:
    scan_raw = config.get("scan") or {}
    scoring_raw = config.get("scoring") or {}
    features_raw = config.get("features") or {}

    if not isinstance(scan_raw, Mapping):
        raise ConfigError("scan 必须是一个映射（键值对）")
    if not isinstance(scoring_raw, Mapping):
        raise ConfigError("scoring 必须是一个映射（键值对）")
    if not isinstance(features_raw, Mapping):
        raise ConfigError("features 必须是一个映射（键值对）")

    scan = ScanSettings(
        window_hours=_as_int(scan_raw.get("window_hours"), "scan.window_hours", minimum=1, maximum=720),
        sample_messages=_as_int(scan_raw.get("sample_messages"), "scan.sample_messages", minimum=5, maximum=500),
        max_threads_per_channel=_as_int(
            scan_raw.get("max_threads_per_channel"), "scan.max_threads_per_channel", minimum=1, maximum=1000
        ),
        include_archived=_as_bool(scan_raw.get("include_archived"), "scan.include_archived"),
        include_starter_message=_as_bool(scan_raw.get("include_starter_message"), "scan.include_starter_message"),
        skip_inactive_threads=_as_bool(scan_raw.get("skip_inactive_threads"), "scan.skip_inactive_threads"),
        concurrency=_as_int(scan_raw.get("concurrency"), "scan.concurrency", minimum=1, maximum=16),
        request_timeout=_as_float(scan_raw.get("request_timeout"), "scan.request_timeout", minimum=5, maximum=120),
        cache_ttl_seconds=_as_int(scan_raw.get("cache_ttl_seconds"), "scan.cache_ttl_seconds", minimum=0, maximum=86400),
        snapshot_min_interval_seconds=_as_int(
            scan_raw.get("snapshot_min_interval_seconds"),
            "scan.snapshot_min_interval_seconds",
            minimum=0,
            maximum=86400,
        ),
        cache_refresh_hours=_as_int(
            scan_raw.get("cache_refresh_hours"),
            "scan.cache_refresh_hours",
            minimum=1,
            maximum=24,
        ),
    )

    raw_weights = scoring_raw.get("weights")
    if not isinstance(raw_weights, Mapping) or not raw_weights:
        raise ConfigError("scoring.weights 必须是非空映射，例如 {messages: 0.45, ...}")
    unknown = set(raw_weights) - set(WEIGHT_KEYS)
    if unknown:
        raise ConfigError(f"scoring.weights 包含未知指标：{', '.join(sorted(unknown))}")
    weights = {
        key: _as_float(raw_weights.get(key, DEFAULT_CONFIG["scoring"]["weights"][key]), f"scoring.weights.{key}", minimum=0)
        for key in WEIGHT_KEYS
    }
    if all(abs(weights[key] - LEGACY_DEFAULT_WEIGHTS[key]) < 1e-9 for key in WEIGHT_KEYS):
        weights = dict(DEFAULT_CONFIG["scoring"]["weights"])
    if sum(weights.values()) <= 0:
        raise ConfigError("scoring.weights 不能全为 0")

    scoring = ScoringSettings(
        weights=weights,
        half_life_hours=_as_float(scoring_raw.get("half_life_hours"), "scoring.half_life_hours", minimum=1, maximum=8760),
        floor=_as_float(scoring_raw.get("floor"), "scoring.floor", minimum=0, maximum=1),
        scale=_as_float(scoring_raw.get("scale"), "scoring.scale", minimum=0.01, maximum=1000),
        cap=_as_float(scoring_raw.get("cap"), "scoring.cap", minimum=1, maximum=10000),
        tier_hot=_as_float(scoring_raw.get("tier_hot"), "scoring.tier_hot", minimum=0),
        tier_warm=_as_float(scoring_raw.get("tier_warm"), "scoring.tier_warm", minimum=0),
        tier_cool=_as_float(scoring_raw.get("tier_cool"), "scoring.tier_cool", minimum=0),
    )
    if not (scoring.tier_hot >= scoring.tier_warm >= scoring.tier_cool):
        raise ConfigError("scoring 阈值需要满足 tier_hot >= tier_warm >= tier_cool")

    features = FeatureSettings(
        charts=_as_bool(features_raw.get("charts"), "features.charts"),
        chart_top_n=_as_int(features_raw.get("chart_top_n"), "features.chart_top_n", minimum=1, maximum=20),
        chart_font=str(features_raw.get("chart_font") or "Microsoft YaHei").strip(),
        post_images=(
            False
            if TEXT_ONLY
            else _as_bool(features_raw.get("post_images", True), "features.post_images")
        ),
        post_images_placeholder=_as_bool(
            features_raw.get("post_images_placeholder", False),
            "features.post_images_placeholder",
        ),
        attach_images=_as_bool(features_raw.get("attach_images", True), "features.attach_images"),
        attach_max_mb=_as_int(features_raw.get("attach_max_mb", 24), "features.attach_max_mb", minimum=1, maximum=25),
        attach_page_mb=_as_int(features_raw.get("attach_page_mb", 24), "features.attach_page_mb", minimum=1, maximum=100),
    )

    proxy_raw = config.get("proxy") or {}
    if not isinstance(proxy_raw, Mapping):
        raise ConfigError("proxy 必须是一个映射（键值对）")
    scheme = str(proxy_raw.get("scheme") or "auto").strip().lower()
    if scheme not in {"auto", "http", "socks5"}:
        raise ConfigError("proxy.scheme 只能是 auto / http / socks5")
    proxy_host = str(proxy_raw.get("host") or "127.0.0.1").strip()
    if not proxy_host:
        raise ConfigError("proxy.host 不能为空")
    proxy = ProxySettings(
        enabled=_as_bool(proxy_raw.get("enabled"), "proxy.enabled"),
        scheme=scheme,
        host=proxy_host,
        port=_as_int(proxy_raw.get("port"), "proxy.port", minimum=1, maximum=65535),
    )

    scheduled_raw = config.get("scheduled_rankings") or {}
    if not isinstance(scheduled_raw, Mapping):
        raise ConfigError("scheduled_rankings 必须是一个映射（键值对）")
    timezone_name = str(scheduled_raw.get("timezone") or "Asia/Shanghai").strip()
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(
            f"scheduled_rankings.timezone 不是有效的 IANA 时区：{timezone_name}"
        ) from exc
    scheduled = ScheduledSettings(
        timezone=timezone_name,
        catch_up_hours=_as_int(
            scheduled_raw.get("catch_up_hours"),
            "scheduled_rankings.catch_up_hours",
            minimum=0,
            maximum=12,
        ),
    )

    guild_id = _as_int(config.get("guild_id") or 0, "guild_id", minimum=0) or None

    base_dir = config_path.parent
    database_value = Path(str(config.get("database") or "data/heat.db")).expanduser()
    database_path = database_value if database_value.is_absolute() else (base_dir / database_value)

    log_level = str(config.get("log_level") or "INFO").strip().upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ConfigError(f"log_level 不合法：{log_level}")

    return Settings(
        config_path=config_path,
        token_env=str(config.get("token_env") or "DISCORD_TOKEN").strip(),
        guild_id=guild_id,
        database_path=database_path,
        retention_days=_as_int(config.get("retention_days"), "retention_days", minimum=1, maximum=3650),
        proxy=proxy,
        scheduled=scheduled,
        channels=_as_id_list(config.get("channels"), "channels"),
        category_ids=_as_id_list(config.get("category_ids"), "category_ids"),
        extra_thread_channels=_as_id_list(config.get("extra_thread_channels"), "extra_thread_channels"),
        scan=scan,
        scoring=scoring,
        features=features,
        log_level=log_level,
        raw=copy.deepcopy(dict(config)),
    )


def load_settings(path: str | Path = "config.yaml") -> Settings:
    """读取 YAML 配置；文件不存在时使用默认值。"""
    config_path = Path(path).expanduser().resolve()
    if config_path.exists():
        try:
            loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"无法解析 {config_path}：{exc}") from exc
        if not isinstance(loaded, Mapping):
            raise ConfigError(f"{config_path} 的顶层必须是键值对")
    else:
        loaded = {}

    merged = _deep_merge(DEFAULT_CONFIG, loaded)
    return _build_settings(merged, config_path)
