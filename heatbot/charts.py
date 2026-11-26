"""热度排行榜图表（可选功能，需要 matplotlib）。

matplotlib 属于可选依赖：没有安装时命令照常返回文字排行榜，只是不带图。
pyplot 不是线程安全的，而图表在 ``asyncio.to_thread`` 里生成，
因此用一个模块级锁把渲染串行化。
"""

from __future__ import annotations

import io
import threading
from typing import Sequence

from .models import PeriodPost, ScoredPost
from .util import truncate

_RENDER_LOCK = threading.Lock()

_CJK_CANDIDATES = (
    "Microsoft YaHei",
    "Microsoft YaHei UI",
    "SimHei",
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "Source Han Sans SC",
    "PingFang SC",
    "Hiragino Sans GB",
    "WenQuanYi Zen Hei",
    "Yu Gothic UI",
)


class ChartUnavailable(RuntimeError):
    """未安装 matplotlib 或没有可用的中文字体。"""


def _pick_font(preferred: str | None) -> str | None:
    from matplotlib import font_manager

    available = {font.name for font in font_manager.fontManager.ttflist}
    for candidate in (preferred, *_CJK_CANDIDATES):
        if candidate and candidate in available:
            return candidate
    return None


def render_heat_chart(
    posts: Sequence[ScoredPost],
    title: str,
    *,
    top_n: int = 10,
    font: str | None = None,
    width: float = 9.0,
) -> io.BytesIO:
    """把当前热度排行榜画成横向柱状图。"""
    items = [(item.post.title, item.heat.total) for item in posts[:top_n]]
    return _render_items(items, title, font=font, width=width)


def render_period_chart(
    posts: Sequence[PeriodPost],
    title: str,
    *,
    top_n: int = 10,
    font: str | None = None,
    width: float = 9.0,
) -> io.BytesIO:
    """把日/周/月榜画成横向柱状图。"""
    items = [(item.title, item.heat.total) for item in posts[:top_n]]
    return _render_items(items, title, font=font, width=width)


def _render_items(
    items: list[tuple[str, float]],
    title: str,
    *,
    font: str | None,
    width: float,
) -> io.BytesIO:
    if not items:
        raise ChartUnavailable("没有可绘制的数据")
    with _RENDER_LOCK:
        return _render(items, title, font=font, width=width)


def _render(
    items: list[tuple[str, float]],
    title: str,
    *,
    font: str | None,
    width: float,
) -> io.BytesIO:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - 取决于运行环境
        raise ChartUnavailable("未安装 matplotlib") from exc

    selected = list(items)[::-1]  # 反转后最热的画在最上方
    font_name = _pick_font(font)
    if font_name:
        plt.rcParams["font.sans-serif"] = [font_name]
    plt.rcParams["axes.unicode_minus"] = False

    if font_name:
        labels = [f"#{len(selected) - index} {truncate(label, 26)}" for index, (label, _) in enumerate(selected)]
        chart_title = title
    else:  # 没有中文字体时避免出现方块，退化为纯序号
        labels = [f"#{len(selected) - index}" for index in range(len(selected))]
        chart_title = "Thread heat ranking"

    values = [value for _, value in selected]
    colors = [plt.cm.plasma(0.15 + 0.7 * (index / max(1, len(selected) - 1))) for index in range(len(selected))]

    height = max(3.2, 0.52 * len(selected) + 1.6)
    figure, axes = plt.subplots(figsize=(width, height), dpi=160)
    figure.patch.set_facecolor("#1e1f22")
    axes.set_facecolor("#1e1f22")

    bars = axes.barh(labels, values, color=colors, height=0.62, edgecolor="none")
    axes.set_xlim(0, max(values) * 1.2 if values else 1)
    axes.set_title(chart_title, color="#f2f3f5", fontsize=14, loc="left", pad=14)
    axes.tick_params(axis="y", colors="#dbdee1", labelsize=9, length=0)
    axes.tick_params(axis="x", colors="#8c9099", labelsize=8, length=0)
    axes.grid(axis="x", color="#3f4147", linestyle="--", linewidth=0.6, alpha=0.6)
    axes.set_axisbelow(True)
    for spine in axes.spines.values():
        spine.set_visible(False)

    for bar, value in zip(bars, values):
        axes.text(
            bar.get_width() + max(values) * 0.015,
            bar.get_y() + bar.get_height() / 2,
            f"{value:.1f}",
            va="center",
            ha="left",
            color="#f2f3f5",
            fontsize=8.5,
        )

    figure.tight_layout()
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", facecolor=figure.get_facecolor(), bbox_inches="tight")
    plt.close(figure)
    buffer.seek(0)
    return buffer
