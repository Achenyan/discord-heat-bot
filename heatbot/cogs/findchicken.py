"""「找鸡」：用 SauceNAO + IQDB + TraceMoe 搜索图片出处。"""

from __future__ import annotations

import asyncio
import logging
import os

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from ..findchicken import (
    SauceNAOClient,
    SauceNAOError,
    format_hits,
    format_iqdb_embed,
    format_tracemoe_embed,
    parse_results,
)
from ..iqdb import IQDBClient, IQDBError
from ..tracemoe import TraceMoeClient, TraceMoeError
from ..embeds import error_embed
from .heat import UserError

log = logging.getLogger(__name__)

_SAUCE_KEY_ENV = "SAUCENAO_API_KEY"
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
    """SauceNAO + IQDB + TraceMoe 图片搜索。"""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _sauce_key(self) -> str:
        return (os.environ.get(_SAUCE_KEY_ENV) or "").strip()

    def _session(self) -> aiohttp.ClientSession:
        session = getattr(self.bot.http, "_HTTPClient__session", None)
        if session is None or getattr(session, "closed", True):
            raise UserError("机器人还没有连接 Discord，请稍后再试。")
        return session

    def _proxy(self) -> str | None:
        return getattr(self.bot.http, "proxy", None)

    async def _search(
        self,
        interaction: discord.Interaction,
        *,
        attachment: discord.Attachment | None = None,
        image_url: str | None = None,
    ) -> None:
        if attachment is None and not image_url:
            raise UserError("请上传一张图片，或提供图片链接。")

        await interaction.response.defer(thinking=True)

        data: bytes | None = None
        filename = "image.jpg"
        if attachment is not None:
            if not _is_image_attachment(attachment):
                raise UserError("这个附件不是图片。")
            if attachment.size > _MAX_IMAGE_BYTES:
                raise UserError("图片超过 10MB，请压缩后再试。")
            try:
                data = await attachment.read()
            except Exception as exc:
                raise UserError("读取 Discord 附件失败，请重试。") from exc
            filename = attachment.filename or "image.jpg"
        elif not str(image_url).lower().startswith(("http://", "https://")):
            raise UserError("图片链接必须以 http:// 或 https:// 开头。")

        session = self._session()
        proxy = self._proxy()
        use_file = attachment is not None

        sauce_key = self._sauce_key()
        sauce_coro = None
        if sauce_key:
            client = SauceNAOClient(session, api_key=sauce_key, proxy=proxy)
            sauce_coro = (
                client.search_bytes(data or b"", filename)
                if use_file
                else client.search_url(str(image_url))
            )

        iqdb_client = IQDBClient(session, proxy=proxy, timeout=15.0)
        iqdb_coro = (
            iqdb_client.search_bytes(data or b"", filename)
            if use_file
            else iqdb_client.search_url(str(image_url))
        )

        tracemoe_client = TraceMoeClient(session, proxy=proxy, timeout=25.0)
        tracemoe_coro = (
            tracemoe_client.search_bytes(data or b"", filename)
            if use_file
            else tracemoe_client.search_url(str(image_url))
        )

        coros = [c for c in (sauce_coro, iqdb_coro, tracemoe_coro) if c is not None]
        results = await asyncio.gather(*coros, return_exceptions=True)
        index = 0

        sauce_payload = None
        sauce_error: str | None = None
        if sauce_coro is not None:
            outcome = results[index]
            index += 1
            if isinstance(outcome, BaseException):
                sauce_error = self._err_text(outcome, SauceNAOError, "SauceNAO")
            else:
                sauce_payload = outcome
        else:
            sauce_error = "未配置 SAUCENAO_API_KEY，已跳过；IQDB / TraceMoe 结果见下。"

        iqdb_hits = []
        iqdb_error: str | None = None
        outcome = results[index]
        index += 1
        if isinstance(outcome, BaseException):
            iqdb_error = self._err_text(outcome, IQDBError, "IQDB")
        else:
            iqdb_hits = outcome

        tracemoe_hits = []
        tracemoe_error: str | None = None
        outcome = results[index]
        if isinstance(outcome, BaseException):
            tracemoe_error = self._err_text(outcome, TraceMoeError, "TraceMoe")
        else:
            tracemoe_hits = outcome

        hits = (
            parse_results(
                sauce_payload,
                threshold=_SIMILARITY_THRESHOLD,
                max_results=_MAX_RESULTS,
            )
            if isinstance(sauce_payload, dict)
            else []
        )

        embeds = [
            format_hits(hits, threshold=_SIMILARITY_THRESHOLD, sauce_error=sauce_error),
            format_iqdb_embed(iqdb_hits, error=iqdb_error),
            format_tracemoe_embed(tracemoe_hits, error=tracemoe_error),
        ]
        await interaction.followup.send(embeds=embeds[:10])

    @staticmethod
    def _err_text(error: BaseException, known: type[BaseException], name: str) -> str:
        if isinstance(error, known):
            return str(error)
        if isinstance(error, asyncio.TimeoutError):
            return f"{name} 请求超时，请稍后再试。"
        if isinstance(error, aiohttp.ClientError):
            return f"连接 {name} 失败（{type(error).__name__}），请检查代理。"
        return f"{name} 请求失败（{type(error).__name__}）。"

    @app_commands.command(
        name="找鸡",
        description="找鸡：用 SauceNAO + IQDB + TraceMoe 搜索图片出处",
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
