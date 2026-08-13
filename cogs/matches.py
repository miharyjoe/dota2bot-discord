"""Slash command: /dotalast."""

from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from db import Database
from embeds import build_match_embed, won_from_match_player
from opendota_client import OpenDotaClient, OpenDotaError
from utils import find_player_in_match, send_ephemeral

log = logging.getLogger(__name__)


class Matches(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db

    @property
    def opendota(self) -> OpenDotaClient:
        return self.bot.opendota

    @app_commands.command(name="dotalast", description="Show a linked player's most recent match")
    @app_commands.describe(user="Whose last match to look up (defaults to you)")
    @app_commands.checks.cooldown(1, 10.0)
    async def dotalast(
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
            recent = await self.opendota.get_player_matches(linked.dota_account_id, limit=1)
            if not recent:
                await interaction.followup.send(
                    "OpenDota has no matches for that account. They may need to enable "
                    "**Expose Public Match Data** in Dota 2 settings.",
                )
                return
            match_id = recent[0].get("match_id")
            match = await self.opendota.get_match(int(match_id)) if match_id else None
        except OpenDotaError:
            await interaction.followup.send("Couldn't reach OpenDota right now. Try again shortly.")
            return

        if not match:
            await interaction.followup.send("Couldn't load that match from OpenDota.")
            return

        player = find_player_in_match(match, linked.dota_account_id) or recent[0]
        hero = await self.db.get_hero(int(player.get("hero_id") or 0))
        persona = linked.persona_name or target.display_name
        embed = build_match_embed(
            persona_name=persona,
            hero_name=hero.display_name if hero else f"Hero {player.get('hero_id')}",
            hero_short_name=(hero.img_short_name if hero else ""),
            won=won_from_match_player(match, player),
            kills=player.get("kills"),
            deaths=player.get("deaths"),
            assists=player.get("assists"),
            duration=match.get("duration"),
            game_mode=match.get("game_mode"),
            lobby_type=match.get("lobby_type"),
            match_id=int(match.get("match_id") or match_id),
        )
        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Matches(bot))
