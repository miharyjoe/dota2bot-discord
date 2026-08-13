"""Auto match highlights: recap commands + global polling loop."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Literal

import discord
from discord import app_commands
from discord.ext import commands, tasks

from db import Database
from embeds import build_combined_match_embed, build_highlight_embed, won_from_match_player
from opendota_client import OpenDotaClient, OpenDotaError
from utils import (
    find_player_in_match,
    group_by_match_id,
    pick_highlight,
    send_ephemeral,
)

log = logging.getLogger(__name__)

POST_FAILURE_LIMIT = 5


class Recap(commands.Cog):
    recap_channel = app_commands.Group(
        name="recap-channel",
        description="Configure the auto-highlight channel",
        default_permissions=discord.Permissions(manage_guild=True),
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._post_failures: dict[str, int] = {}
        minutes = float(os.getenv("RECAP_POLL_INTERVAL_MINUTES", "2") or "2")
        self.poll_matches.change_interval(minutes=max(minutes, 1.0))

    @property
    def db(self) -> Database:
        return self.bot.db

    @property
    def opendota(self) -> OpenDotaClient:
        return self.bot.opendota

    def cog_unload(self) -> None:
        if self.poll_matches.is_running():
            self.poll_matches.cancel()

    @recap_channel.command(name="set", description="Set the channel for auto match highlights")
    @app_commands.describe(channel="Channel that should receive highlight posts")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def recap_channel_set(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        assert interaction.guild is not None
        await self.db.set_recap_channel(str(interaction.guild.id), str(channel.id))
        self._post_failures.pop(str(interaction.guild.id), None)
        await send_ephemeral(
            interaction,
            f"Auto-highlights will be posted in {channel.mention}.",
        )

    @recap_channel.command(name="disable", description="Disable auto match highlights for this server")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def recap_channel_disable(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        await self.db.disable_recap_channel(str(interaction.guild.id))
        await send_ephemeral(interaction, "Auto-highlights are disabled for this server.")

    @app_commands.command(name="recap-players", description="List linked players in this server")
    @app_commands.guild_only()
    async def recap_players(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        linked = await self.db.list_linked_players()
        visible: list[str] = []
        for player in linked:
            member = interaction.guild.get_member(int(player.discord_user_id))
            if member is None:
                continue
            name = player.persona_name or member.display_name
            visible.append(f"{member.mention} — **{name}** (`{player.dota_account_id}`)")

        if not visible:
            await send_ephemeral(interaction, "No linked players are in this server yet.")
            return
        body = "\n".join(visible)
        await interaction.response.send_message(
            f"**Linked players in this server ({len(visible)}):**\n{body}"
        )

    @app_commands.command(name="recap-mentions", description="Toggle @mentions on auto-highlight posts")
    @app_commands.describe(enabled="on or off")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def recap_mentions(
        self,
        interaction: discord.Interaction,
        enabled: Literal["on", "off"],
    ) -> None:
        assert interaction.guild is not None
        on = enabled == "on"
        await self.db.set_recap_mentions(str(interaction.guild.id), on)
        await send_ephemeral(
            interaction,
            "Mentions enabled — players will be pinged on their highlight posts."
            if on
            else "Mentions disabled — highlight posts will be embed-only.",
        )

    @tasks.loop(minutes=2)
    async def poll_matches(self) -> None:
        try:
            await self._tick()
        except Exception:
            log.exception('{"event":"recap_tick_failed"}')

    @poll_matches.before_loop
    async def before_poll(self) -> None:
        await self.bot.wait_until_ready()

    async def _tick(self) -> None:
        players = await self.db.list_linked_players()
        if not players:
            return

        newly_finished: list[dict[str, Any]] = []
        for index, player in enumerate(players):
            try:
                recent = await self.opendota.get_player_matches(player.dota_account_id, limit=1)
            except OpenDotaError as exc:
                if exc.is_rate_limited:
                    log.warning('{"event":"recap_tick_aborted_429"}')
                    return
                log.warning(
                    '{"event":"recap_player_fetch_failed","dota_account_id":%s}',
                    player.dota_account_id,
                )
                recent = None
            if index < len(players) - 1:
                await asyncio.sleep(1)

            if not recent:
                continue
            match_id = recent[0].get("match_id")
            if match_id is None:
                continue
            match_id = int(match_id)
            last_seen = player.last_seen_match_id
            if last_seen is None:
                await self.db.update_last_seen_match(player.discord_user_id, match_id)
                continue
            if match_id == int(last_seen):
                continue

            newly_finished.append(
                {
                    "discord_user_id": player.discord_user_id,
                    "dota_account_id": player.dota_account_id,
                    "persona_name": player.persona_name or f"Player {player.dota_account_id}",
                    "match_id": match_id,
                }
            )
            # Update before posting so a Discord failure never duplicates.
            await self.db.update_last_seen_match(player.discord_user_id, match_id)

        if not newly_finished:
            return

        grouped = group_by_match_id(newly_finished)
        for match_id, events in grouped.items():
            try:
                match = await self.opendota.get_match(match_id)
            except OpenDotaError as exc:
                if exc.is_rate_limited:
                    log.warning('{"event":"recap_tick_aborted_429"}')
                    return
                log.warning('{"event":"recap_match_fetch_failed","match_id":%s}', match_id)
                continue
            if not match:
                continue
            await self._post_match(match_id, events, match)

    async def _post_match(
        self,
        match_id: int,
        events: list[dict[str, Any]],
        match: dict[str, Any],
    ) -> None:
        for guild in self.bot.guilds:
            settings = await self.db.get_recap_settings(str(guild.id))
            if not settings or not settings.channel_id:
                continue

            present = [
                event
                for event in events
                if guild.get_member(int(event["discord_user_id"])) is not None
            ]
            if not present:
                continue

            friends = [await self._friend_row(event, match) for event in present]
            if len(present) >= 2:
                embed = build_combined_match_embed(
                    friends=friends,
                    match_id=match_id,
                    duration=match.get("duration"),
                    game_mode=match.get("game_mode"),
                    lobby_type=match.get("lobby_type"),
                )
            else:
                row = friends[0]
                player = find_player_in_match(match, present[0]["dota_account_id"]) or {}
                embed = build_highlight_embed(
                    persona_name=row["persona_name"],
                    hero_name=row["hero_name"],
                    hero_short_name=row["hero_short_name"],
                    won=row["won"],
                    kills=row["kills"],
                    deaths=row["deaths"],
                    assists=row["assists"],
                    duration=match.get("duration"),
                    game_mode=match.get("game_mode"),
                    lobby_type=match.get("lobby_type"),
                    match_id=match_id,
                    highlight=pick_highlight(player, match) if player else None,
                )

            content = None
            if settings.mentions_enabled:
                content = " ".join(f"<@{e['discord_user_id']}>" for e in present)

            await self._send_recap(guild, settings.channel_id, content, embed)

    async def _friend_row(self, event: dict[str, Any], match: dict[str, Any]) -> dict[str, Any]:
        player = find_player_in_match(match, event["dota_account_id"]) or {}
        hero = None
        if player.get("hero_id") is not None:
            hero = await self.db.get_hero(int(player["hero_id"]))
        return {
            "persona_name": event["persona_name"],
            "hero_name": hero.display_name if hero else f"Hero {player.get('hero_id')}",
            "hero_short_name": hero.img_short_name if hero else "",
            "kills": player.get("kills"),
            "deaths": player.get("deaths"),
            "assists": player.get("assists"),
            "won": won_from_match_player(match, player) if player else False,
        }

    async def _send_recap(
        self,
        guild: discord.Guild,
        channel_id: str,
        content: str | None,
        embed: discord.Embed,
    ) -> None:
        channel = guild.get_channel(int(channel_id))
        if channel is None:
            try:
                fetched = await self.bot.fetch_channel(int(channel_id))
                channel = fetched if isinstance(fetched, discord.abc.Messageable) else None
            except discord.HTTPException:
                channel = None
        if channel is None or not isinstance(channel, discord.abc.Messageable):
            await self._note_post_failure(guild, "channel missing or not messageable")
            return
        try:
            await channel.send(content=content or None, embed=embed)
            self._post_failures[str(guild.id)] = 0
        except discord.HTTPException as exc:
            await self._note_post_failure(guild, str(exc))

    async def _note_post_failure(self, guild: discord.Guild, reason: str) -> None:
        gid = str(guild.id)
        count = self._post_failures.get(gid, 0) + 1
        self._post_failures[gid] = count
        log.warning(
            '{"event":"recap_post_failed","guild_id":"%s","count":%s,"reason":"%s"}',
            gid,
            count,
            reason,
        )
        if count >= POST_FAILURE_LIMIT:
            await self.db.disable_recap_channel(gid)
            self._post_failures[gid] = 0
            log.error(
                '{"event":"recap_channel_disabled","guild_id":"%s","reason":"repeated post failures"}',
                gid,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Recap(bot))
