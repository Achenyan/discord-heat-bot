from __future__ import annotations

import asyncio

import pytest

from heatbot.bot import HeatBot
from heatbot.config import load_settings


def test_http_proxy_is_passed_to_client(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")

    async def scenario() -> None:
        bot = HeatBot(settings, proxy="http://127.0.0.1:10808")
        try:
            assert bot.http.proxy == "http://127.0.0.1:10808"
        finally:
            await bot.close()

    asyncio.run(scenario())


def test_socks_connector_is_used(tmp_path) -> None:
    pytest.importorskip("aiohttp_socks")
    from aiohttp_socks import ProxyConnector

    settings = load_settings(tmp_path / "config.yaml")

    async def scenario() -> None:
        connector = ProxyConnector.from_url("socks5://127.0.0.1:10808")
        bot = HeatBot(settings, connector=connector)
        try:
            assert bot.http.connector is connector
        finally:
            await bot.close()
            await connector.close()

    asyncio.run(scenario())
