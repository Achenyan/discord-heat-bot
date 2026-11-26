from __future__ import annotations

import asyncio

from heatbot.bot import HeatBot
from heatbot.cogs.privacy import PrivacyCog
from heatbot.config import load_settings


def test_privacy_command_is_registered(tmp_path) -> None:
    settings = load_settings(tmp_path / "config.yaml")
    bot = HeatBot(settings)

    async def scenario() -> list[str]:
        await bot.add_cog(PrivacyCog(bot))
        try:
            return [command.name for command in bot.tree.get_commands()]
        finally:
            await bot.close()

    assert "隐私政策" in asyncio.run(scenario())
