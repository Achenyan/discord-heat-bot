"""「找鸡」：用 SauceNAO 搜索图片来源。"""

from __future__ import annotations

import asyncio
import logging
import os

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from ..findchicken import SauceNAOClient, SauceNAOError, format_hits, parse_results
from ..embeds import error_embed
from .heat import UserError

log = logging.getLogger(__name__)

_API_KEY_ENV = "SAUCENAO_API_KEY"
_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_SIMILARITY_THRESHOLD = 30.0
_MAX_RESULTS = 3


def _is_image_attachment(attachment: discord.Attachment) -> bool:
    content_type = (attachment.content_type or "").lower()
    if content_type.startswith("image/"):
        return True
    lower = attachment.filename.lower()
    return lower.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"))


class FindChickenCog(commands.Cog, name="FindChicken"):
    """SauceNAO 图片搜索。"""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _api_key(self) -> str:
        return (os.environ.get(_API_KEY_ENV) or "").strip()

    def _missing_key_error(self) -> UserError:
        return UserError(
            "还没有配置 SauceNAO API Key。\n"
            "1. 注册 SauceNAO 并获取 API Key：\n"
            "   <https://saucenao.com/user.php?page=search-api>\n"
            f"2. 在 `.env` 添加 `{_API_KEY_ENV}=你的Key`\n"
            "3. 重启机器人后再试。"
        )

    def _session(self) -> aiohttp.ClientSession:
        session = getattr(self.bot.http, "_HTTPClient__session", None)
        if session is None or getattr(session, "closed", True):
            raise UserError("机器人还没有连接 Discord，请稍后再试。")
        return session

    def _client(self, api_key: str) -> SauceNAOClient:
        proxy = getattr(self.bot.http, "proxy", None)
        return SauceNAOClient(self._session(), api_key=api_key, proxy=proxy)

    async def _search(
        self,
        interaction: discord.Interaction,
        *,
        attachment: discord.Attachment | None = None,
        image_url: str | None = None,
    ) -> None:
        api_key = self._api_key()
        if not api_key:
            raise self._missing_key_error()
        if attachment is None and not image_url:
            raise UserError("请上传一张图片，或提供图片链接。")

        await interaction.response.defer(thinking=True)
        client = self._client(api_key)

        try:
            if attachment is not None:
                if not _is_image_attachment(attachment):
                    raise UserError("这个附件不是图片。")
                if attachment.size > _MAX_IMAGE_BYTES:
                    raise UserError("图片超过 10MB，请压缩后再试。")
                try:
                    data = await attachment.read()
                except Exception as exc:
                    raise UserError("读取 Discord 附件失败，请重试。") from exc
                payload = await client.search_bytes(data, attachment.filename)
            else:
                payload = await client.search_url(str(image_url))
        except SauceNAOError as exc:
            raise UserError(str(exc)) from exc
        except asyncio.TimeoutError as exc:
            raise UserError("SauceNAO 请求超时，请稍后再试。") from exc
        except aiohttp.ClientError as exc:
            raise UserError(f"连接 SauceNAO 失败（{type(exc).__name__}），请检查代理。") from exc

        hits = parse_results(
            payload,
            threshold=_SIMILARITY_THRESHOLD,
            max_results=_MAX_RESULTS,
        )
        await interaction.followup.send(
            embed=format_hits(hits, threshold=_SIMILARITY_THRESHOLD),
        )

    @app_commands.command(
        name="找鸡",
        description="找鸡：用 SauceNAO 搜索图片出处",
    )
    @app_commands.describe(
        image="上传一张图片",
        url="或者提供图片链接（http/https）",
    )
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, 10.0)
    async def findchicken(
        self,
        interaction: discord.Interaction,
        image: discord.Attachment | None = None,
        url: str | None = None,
    ) -> None:
        if image is not None and url:
            raise UserError("`image` 和 `url` 只能选一个。")
        await self._search(interaction, attachment=image, image_url=url)

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, UserError):
            message = str(error)
        elif isinstance(error, app_commands.CommandOnCooldown):
            message = f"操作太频繁，请 **{error.retry_after:.0f}** 秒后再试。"
        elif isinstance(error, app_commands.CheckFailure):
            message = "该命令只能在服务器内使用。"
        else:
            log.exception("处理 /找鸡 时出错", exc_info=error)
            message = "搜索失败，请稍后再试；管理员可查看机器人日志。"

        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=error_embed(message), ephemeral=True)
            else:
                await interaction.response.send_message(embed=error_embed(message), ephemeral=True)
        except discord.HTTPException:
            log.debug("发送 /findchicken 错误提示失败", exc_info=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(FindChickenCog(bot))
