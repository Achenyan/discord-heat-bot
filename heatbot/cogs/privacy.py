"""`/隐私政策`：展示项目隐私政策和公开链接。"""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

PRIVACY_URL = "https://github.com/Achenyan/discord-heat-bot/blob/main/PRIVACY.md"


class PrivacyCog(commands.Cog, name="Privacy"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="隐私政策", description="查看机器人的隐私政策")
    async def privacy(self, interaction: discord.Interaction) -> None:
        embed = discord.Embed(
            title="🔒 隐私政策",
            url=PRIVACY_URL,
            color=0x5865F2,
            description=(
                "本机器人只处理生成帖子热度榜单所需的数据，**不保存消息正文和附件文件**。\n"
                "热度快照默认保留 45 天；首图 URL 只在内存中缓存最多 10 分钟。"
            ),
        )
        embed.add_field(
            name="完整政策",
            value=f"[点击查看完整隐私政策]({PRIVACY_URL})",
            inline=False,
        )
        embed.add_field(
            name="数据删除",
            value=(
                "可联系服务器管理员移除机器人，或通过 GitHub Issues 提交删除请求：\n"
                "<https://github.com/Achenyan/discord-heat-bot/issues>"
            ),
            inline=False,
        )
        embed.set_footer(text="Discord Heat Bot · GPL-3.0-or-later")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(PrivacyCog(bot))
