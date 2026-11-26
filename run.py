"""启动入口：python run.py [--config config.yaml] [--check]"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import discord
from dotenv import load_dotenv

from heatbot.bot import HeatBot
from heatbot.config import ConfigError, Settings, load_settings
from heatbot.proxy import ProxyError, build_proxy_url, detect_proxy_scheme

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def setup_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level, logging.INFO), format=LOG_FORMAT, datefmt="%H:%M:%S")
    logging.getLogger("discord.http").setLevel(logging.WARNING)
    logging.getLogger("discord.gateway").setLevel(logging.WARNING)


async def _start_bot(settings: Settings, token: str, proxy_url: str | None, scheme: str | None) -> None:
    """在已运行的事件循环里创建连接器并启动 Bot。

    HTTP 代理直接交给 aiohttp；SOCKS5 需要 ``aiohttp-socks`` 的 ProxyConnector，
    而连接器必须在事件循环内创建，所以不能再用简单的 ``bot.run()``。
    """
    connector = None
    client_proxy = proxy_url
    if proxy_url and scheme and scheme.startswith("socks"):
        try:
            from aiohttp_socks import ProxyConnector
        except ImportError as exc:
            raise ProxyError("SOCKS5 代理需要 aiohttp-socks，请执行 pip install -r requirements.txt") from exc
        try:
            connector = ProxyConnector.from_url(proxy_url)
        except Exception as exc:
            raise ProxyError(f"创建 SOCKS5 代理连接器失败：{exc}") from exc
        client_proxy = None

    bot = HeatBot(settings, connector=connector, proxy=client_proxy)
    async with bot:
        await bot.start(token)


def _print_check(settings: Settings) -> None:
    print(f"配置文件：{settings.config_path}")
    for label, value in settings.summary_rows():
        print(f"  {label}：{value}")
    print(f"  Token：{'已配置' if settings.token() else '未配置（请填写 .env）'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Discord 帖子热度查询机器人")
    parser.add_argument("--config", default="config.yaml", help="配置文件路径（默认 config.yaml）")
    parser.add_argument("--check", action="store_true", help="只检查配置并打印摘要，不连接 Discord")
    args = parser.parse_args(argv)

    load_dotenv(Path.cwd() / ".env")
    try:
        settings = load_settings(args.config)
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2

    setup_logging(settings.log_level)
    log = logging.getLogger("heatbot")

    if not Path(settings.config_path).exists():
        log.warning("未找到 %s，已使用默认配置", settings.config_path)

    if args.check:
        _print_check(settings)
        return 0

    token = settings.token()
    if not token:
        log.error(
            "未找到 Bot Token。\n"
            "  1) 复制 .env.example 为 .env\n"
            "  2) 把 DISCORD_TOKEN=你的Token 填进去\n"
            "  或设置环境变量 %s",
            settings.token_env,
        )
        return 1

    scheme = settings.proxy.scheme
    if settings.proxy.enabled and scheme == "auto":
        detected = detect_proxy_scheme(settings.proxy.host, settings.proxy.port)
        if detected is None:
            log.error(
                "无法连接或识别代理 %s:%s。\n"
                "  1) 请确认本地代理客户端已启动；\n"
                "  2) 或在 config.yaml 中把 proxy.scheme 改为 http / socks5；\n"
                "  3) 不需要代理时把 proxy.enabled 改为 false。",
                settings.proxy.host,
                settings.proxy.port,
            )
            return 3
        scheme = detected
        log.info("自动识别代理类型：%s", scheme)

    proxy_url = (
        build_proxy_url(scheme, settings.proxy.host, settings.proxy.port)
        if settings.proxy.enabled
        else None
    )
    if proxy_url:
        log.info("使用代理：%s", proxy_url)
    else:
        log.info("未启用代理，直连 Discord")

    try:
        asyncio.run(_start_bot(settings, token, proxy_url, scheme))
    except KeyboardInterrupt:
        log.info("已收到中断信号，机器人停止。")
    except discord.LoginFailure:
        log.error("Bot Token 无效，请到 Discord 开发者后台重新复制。")
        return 1
    except ProxyError as exc:
        log.error("%s", exc)
        return 3
    except OSError as exc:
        log.error("连接 Discord 失败：%s\n请检查代理 %s 是否可用。", exc, proxy_url or "（未启用）")
        return 1
    except Exception:
        log.exception("机器人启动失败")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
