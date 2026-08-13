"""Slash command: /dotaprofile."""

from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from db import Database
from embeds import build_profile_embed
from opendota_client import OpenDotaClient, OpenDotaError
from utils import send_ephemeral

log = logging.getLogger(__name__)


class Profile(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db

    @property
    def opendota(self) -> OpenDotaClient:
        return self.bot.opendota

    @app_commands.command(name="dotaprofile", description="Show a linked player's Dota profile")
    @app_commands.describe(user="Whose profile to look up (defaults to you)")
    @app_commands.checks.cooldown(1, 10.0)
    async def dotaprofile(
        self,
        interaction: discord.Interaction,
        user: discord.User | None = None,
    ) -> None:
        target = user or interaction.user
        linked = await self.db.get_linked_player(str(target.id))
        if not linked:
            if target.id == interaction.user.id:
                await send_ephemeral(interaction, "You're not linked yet. Run `/link` first.")
            else:
                await send_ephemeral(
                    interaction,
                    f"{target.mention} isn't linked yet. They need to run `/link` first.",
                )
            return

        await interaction.response.defer()

        try:
            player = await self.opendota.get_player(linked.dota_account_id)
            wl = await self.opendota.get_player_wl(linked.dota_account_id)
            heroes = await self.opendota.get_player_heroes(linked.dota_account_id)
        except OpenDotaError:
            await interaction.followup.send("Couldn't reach OpenDota right now. Try again shortly.")
            return

        if not player:
            await interaction.followup.send("OpenDota didn't return a profile for that account.")
            return

        profile = player.get("profile") or {}
        persona = profile.get("personaname") or linked.persona_name or target.display_name
        avatar = profile.get("avatarfull")
        if persona != linked.persona_name:
            await self.db.update_persona_name(linked.discord_user_id, persona)

        wins = int((wl or {}).get("win") or 0)
        losses = int((wl or {}).get("lose") or 0)

        top: list[tuple[str, int, int]] = []
        for row in sorted(heroes or [], key=lambda h: int(h.get("games") or 0), reverse=True)[:3]:
            cached = await self.db.get_hero(int(row.get("hero_id") or 0))
            name = cached.display_name if cached else f"Hero {row.get('hero_id')}"
            top.append((name, int(row.get("games") or 0), int(row.get("win") or 0)))

        embed = build_profile_embed(
            persona_name=persona,
            avatar_url=avatar,
            rank_tier=player.get("rank_tier"),
            leaderboard_rank=player.get("leaderboard_rank"),
            wins=wins,
            losses=losses,
            top_heroes=top,
        )
        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Profile(bot))
