"""Slash command: /hero plus 24h hero cache refresh."""

from __future__ import annotations

import logging
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from db import Database
from embeds import build_hero_embed
from opendota_client import OpenDotaClient, OpenDotaError
from utils import HeroMatch, hero_short_name, resolve_hero, send_ephemeral

log = logging.getLogger(__name__)

RANK_PICK_KEYS = [f"{i}_pick" for i in range(1, 9)]
RANK_WIN_KEYS = [f"{i}_win" for i in range(1, 9)]


def _stats_totals(stat: dict[str, Any]) -> tuple[int, int]:
    picks = sum(int(stat.get(k) or 0) for k in RANK_PICK_KEYS)
    wins = sum(int(stat.get(k) or 0) for k in RANK_WIN_KEYS)
    return picks, wins


class Heroes(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db

    @property
    def opendota(self) -> OpenDotaClient:
        return self.bot.opendota

    def cog_unload(self) -> None:
        if self.refresh_heroes.is_running():
            self.refresh_heroes.cancel()

    @app_commands.command(name="hero", description="Look up a Dota 2 hero's roles and meta stats")
    @app_commands.describe(name="Hero name or nickname (e.g. am, pa, sf)")
    async def hero(self, interaction: discord.Interaction, name: str) -> None:
        cached = await self.db.get_heroes()
        if not cached:
            await send_ephemeral(
                interaction,
                "Hero cache isn't ready yet. Try again in a few seconds.",
            )
            return

        heroes = [
            HeroMatch(
                hero_id=h.hero_id,
                display_name=h.display_name,
                img_short_name=h.img_short_name,
                name=h.name,
                roles=h.roles,
                pick_count=h.pick_count,
                win_count=h.win_count,
            )
            for h in cached
        ]
        match, suggestions = resolve_hero(name, heroes)
        if match is None:
            if suggestions:
                listed = ", ".join(s.display_name for s in suggestions)
                await send_ephemeral(
                    interaction,
                    f"Couldn't find **{name}**. Did you mean: {listed}?",
                )
            else:
                await send_ephemeral(interaction, f"Couldn't find a hero named **{name}**.")
            return

        cached_hero = next(h for h in cached if h.hero_id == match.hero_id)
        await interaction.response.send_message(embed=build_hero_embed(cached_hero, cached))

    @tasks.loop(hours=24)
    async def refresh_heroes(self) -> None:
        try:
            await self._refresh()
        except Exception:
            log.exception('{"event":"hero_cache_refresh_failed"}')

    @refresh_heroes.before_loop
    async def before_refresh(self) -> None:
        await self.bot.wait_until_ready()

    async def _refresh(self) -> None:
        try:
            heroes = await self.opendota.get_heroes()
            stats = await self.opendota.get_hero_stats()
        except OpenDotaError:
            log.warning('{"event":"hero_cache_opendota_error"}')
            raise

        stats_by_id = {int(s["id"]): s for s in stats if s.get("id") is not None}
        rows: list[dict[str, Any]] = []
        for hero in heroes:
            hero_id = int(hero["id"])
            internal = hero.get("name") or ""
            stat = stats_by_id.get(hero_id, {})
            picks, wins = _stats_totals(stat)
            rows.append(
                {
                    "hero_id": hero_id,
                    "name": internal,
                    "display_name": hero.get("localized_name") or internal,
                    "img_short_name": hero_short_name(internal),
                    "roles": hero.get("roles") or [],
                    "pick_count": picks,
                    "win_count": wins,
                }
            )
        await self.db.replace_hero_cache(rows)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Heroes(bot))
