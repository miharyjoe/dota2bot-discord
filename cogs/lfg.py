"""Slash command: /lfg with reaction join tracking and 3h expiry."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import discord
from discord import app_commands
from discord.ext import commands, tasks

from embeds import build_lfg_embed
from utils import send_ephemeral

log = logging.getLogger(__name__)

JOIN_EMOJI = "✅"
LFG_TTL_SECONDS = 3 * 60 * 60


@dataclass
class LfgPost:
    message_id: int
    channel_id: int
    author_id: int
    author_name: str
    message: str
    players_needed: int
    expires_at: float
    joined: set[int] = field(default_factory=set)


class LFG(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.active: dict[int, LfgPost] = {}

    def cog_unload(self) -> None:
        if self.expire_lfgs.is_running():
            self.expire_lfgs.cancel()

    @app_commands.command(name="lfg", description="Post a looking-for-group embed")
    @app_commands.describe(
        message="What you're looking for",
        players_needed="How many extra players you need (default 1)",
    )
    @app_commands.checks.cooldown(1, 60.0)
    async def lfg(
        self,
        interaction: discord.Interaction,
        message: str,
        players_needed: app_commands.Range[int, 1, 10] = 1,
    ) -> None:
        if not interaction.channel or not isinstance(interaction.channel, discord.abc.Messageable):
            await send_ephemeral(interaction, "You can only use /lfg in a text channel.")
            return

        embed = build_lfg_embed(
            author_name=interaction.user.display_name,
            message=message,
            players_needed=players_needed,
            joined_mentions=[],
        )
        await interaction.response.send_message(embed=embed)
        sent = await interaction.original_response()
        try:
            await sent.add_reaction(JOIN_EMOJI)
        except discord.HTTPException:
            log.warning('{"event":"lfg_reaction_failed","message_id":%s}', sent.id)

        self.active[sent.id] = LfgPost(
            message_id=sent.id,
            channel_id=sent.channel.id,
            author_id=interaction.user.id,
            author_name=interaction.user.display_name,
            message=message,
            players_needed=players_needed,
            expires_at=time.time() + LFG_TTL_SECONDS,
        )

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self._on_reaction(payload, added=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self._on_reaction(payload, added=False)

    async def _on_reaction(self, payload: discord.RawReactionActionEvent, *, added: bool) -> None:
        if str(payload.emoji) != JOIN_EMOJI:
            return
        if self.bot.user and payload.user_id == self.bot.user.id:
            return
        post = self.active.get(payload.message_id)
        if post is None:
            return

        if added:
            post.joined.add(payload.user_id)
        else:
            post.joined.discard(payload.user_id)

        await self._edit_post(post, expired=False)

    async def _edit_post(self, post: LfgPost, *, expired: bool) -> None:
        channel = self.bot.get_channel(post.channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(post.channel_id)
            except discord.HTTPException:
                return
        try:
            message = await channel.fetch_message(post.message_id)
        except (discord.HTTPException, AttributeError):
            return

        mentions = [f"<@{uid}>" for uid in post.joined]
        embed = build_lfg_embed(
            author_name=post.author_name,
            message=post.message,
            players_needed=post.players_needed,
            joined_mentions=mentions,
            expired=expired,
        )
        try:
            await message.edit(embed=embed)
        except discord.HTTPException:
            log.warning('{"event":"lfg_edit_failed","message_id":%s}', post.message_id)

    @tasks.loop(minutes=1)
    async def expire_lfgs(self) -> None:
        now = time.time()
        expired_ids = [mid for mid, post in self.active.items() if post.expires_at <= now]
        for mid in expired_ids:
            post = self.active.pop(mid, None)
            if post is None:
                continue
            try:
                await self._edit_post(post, expired=True)
            except Exception:
                log.exception('{"event":"lfg_expire_failed","message_id":%s}', mid)

    @expire_lfgs.before_loop
    async def before_expire(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(LFG(bot))
