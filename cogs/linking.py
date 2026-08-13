"""Slash commands: /link and /unlink."""

from __future__ import annotations

import logging
import sqlite3

import discord
from discord import app_commands
from discord.ext import commands

from db import Database
from embeds import build_link_embed
from opendota_client import OpenDotaClient, OpenDotaError
from utils import ParseIdError, VanityUrlError, parse_account_id, send_ephemeral

log = logging.getLogger(__name__)

VANITY_MESSAGE = (
    "Vanity URLs aren't supported yet (`steamcommunity.com/id/...`). "
    "Use your numeric profile link instead (`steamcommunity.com/profiles/7656...`), "
    "a SteamID64, or your 32-bit Dota account ID."
)


class Linking(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db

    @property
    def opendota(self) -> OpenDotaClient:
        return self.bot.opendota

    @app_commands.command(name="link", description="Link your Discord account to a Dota 2 account")
    @app_commands.describe(account_id_or_url="Dota account ID, SteamID64, or numeric Steam profile URL")
    async def link(self, interaction: discord.Interaction, account_id_or_url: str) -> None:
        try:
            account_id = parse_account_id(account_id_or_url)
        except VanityUrlError:
            await send_ephemeral(interaction, VANITY_MESSAGE)
            return
        except ParseIdError as exc:
            await send_ephemeral(interaction, str(exc))
            return

        await interaction.response.defer(ephemeral=True)

        try:
            player = await self.opendota.get_player(account_id)
        except OpenDotaError:
            await interaction.followup.send(
                "Couldn't reach OpenDota right now. Try again shortly.",
                ephemeral=True,
            )
            return

        if not player:
            await interaction.followup.send(
                "That account ID didn't resolve on OpenDota. Double-check the ID or URL.",
                ephemeral=True,
            )
            return

        profile = player.get("profile") or {}
        persona = profile.get("personaname") or f"Player {account_id}"
        avatar = profile.get("avatarfull")

        existing = await self.db.get_linked_player_by_dota_id(account_id)
        if existing and existing.discord_user_id != str(interaction.user.id):
            await interaction.followup.send(
                "That Dota account is already linked to another Discord user. "
                "One Discord user ↔ one Dota account.",
                ephemeral=True,
            )
            return

        try:
            matches = await self.opendota.get_player_matches(account_id, limit=1)
        except OpenDotaError:
            await interaction.followup.send(
                "Linked lookup failed while fetching recent matches. Try again shortly.",
                ephemeral=True,
            )
            return

        matches = matches or []
        private_or_empty = len(matches) == 0
        last_seen = int(matches[0]["match_id"]) if matches and matches[0].get("match_id") else 0

        try:
            await self.db.upsert_linked_player(
                discord_user_id=str(interaction.user.id),
                dota_account_id=account_id,
                persona_name=persona,
                last_seen_match_id=last_seen,
            )
        except sqlite3.IntegrityError:
            await interaction.followup.send(
                "That Dota account is already linked to another Discord user. "
                "One Discord user ↔ one Dota account.",
                ephemeral=True,
            )
            return

        recap_configured = False
        if interaction.guild:
            settings = await self.db.get_recap_settings(str(interaction.guild.id))
            recap_configured = bool(settings and settings.channel_id)

        embed = build_link_embed(
            persona_name=persona,
            avatar_url=avatar,
            recap_configured=recap_configured,
            private_or_empty=private_or_empty,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="unlink", description="Unlink your Dota 2 account from Discord")
    async def unlink(self, interaction: discord.Interaction) -> None:
        deleted = await self.db.delete_linked_player(str(interaction.user.id))
        if deleted:
            await send_ephemeral(interaction, "Unlinked. Auto-highlights for your account are off.")
        else:
            await send_ephemeral(interaction, "You don't have a linked Dota account.")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Linking(bot))
