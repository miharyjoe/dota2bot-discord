"""Entry point: Discord bot, logging, cog load, command sync."""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from db import Database
from opendota_client import OpenDotaClient, OpenDotaError
from utils import send_ephemeral

load_dotenv()

COGS = [
    "cogs.linking",
    "cogs.matches",
    "cogs.profile",
    "cogs.heroes",
    "cogs.lfg",
    "cogs.recap",
]


class JsonishFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging() -> None:
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonishFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


log = logging.getLogger("dotabot")


class DotaBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.db = Database(os.getenv("DATABASE_PATH", "./data/bot.db"))
        self.opendota = OpenDotaClient(api_key=os.getenv("OPENDOTA_API_KEY") or None)
        self._loops_started = False

    async def setup_hook(self) -> None:
        await self.db.connect()
        for ext in COGS:
            await self.load_extension(ext)
            log.info('{"event":"cog_loaded","cog":"%s"}', ext)

        guild_id = os.getenv("DISCORD_GUILD_ID", "").strip()
        if guild_id:
            guild = discord.Object(id=int(guild_id))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info('{"event":"commands_synced","scope":"guild","guild_id":"%s","count":%s}', guild_id, len(synced))
        else:
            synced = await self.tree.sync()
            log.info('{"event":"commands_synced","scope":"global","count":%s}', len(synced))

        self.tree.on_error = self.on_app_command_error

    async def on_ready(self) -> None:
        log.info(
            '{"event":"ready","user":"%s","id":"%s"}',
            self.user,
            getattr(self.user, "id", None),
        )
        if self._loops_started:
            return
        self._loops_started = True

        recap = self.get_cog("Recap")
        heroes = self.get_cog("Heroes")
        lfg = self.get_cog("LFG")
        if recap and hasattr(recap, "poll_matches") and not recap.poll_matches.is_running():
            recap.poll_matches.start()
        if heroes and hasattr(heroes, "refresh_heroes") and not heroes.refresh_heroes.is_running():
            heroes.refresh_heroes.start()
        if lfg and hasattr(lfg, "expire_lfgs") and not lfg.expire_lfgs.is_running():
            lfg.expire_lfgs.start()

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        if isinstance(error, app_commands.CommandOnCooldown):
            await send_ephemeral(
                interaction,
                f"Slow down — try again in {error.retry_after:.1f}s.",
            )
            return
        if isinstance(error, app_commands.MissingPermissions):
            await send_ephemeral(interaction, "You need **Manage Server** to run this command.")
            return
        if isinstance(error, app_commands.CheckFailure):
            await send_ephemeral(interaction, "You can't use that command here.")
            return

        original = error.original if isinstance(error, app_commands.CommandInvokeError) else error
        if isinstance(original, OpenDotaError):
            if original.is_rate_limited:
                await send_ephemeral(interaction, "OpenDota is rate-limiting us. Try again in a minute.")
            else:
                await send_ephemeral(interaction, "Couldn't reach OpenDota right now. Try again shortly.")
            log.warning('{"event":"opendota_command_error","error":"%s"}', original)
            return

        log.exception("Unhandled app command error: %s", error)
        await send_ephemeral(interaction, "Something went wrong running that command. Try again in a bit.")

    async def close(self) -> None:
        await self.opendota.close()
        await self.db.close()
        await super().close()


def main() -> None:
    setup_logging()
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        log.error("DISCORD_TOKEN missing - set it in .env or the environment.")
        sys.exit(1)
    bot = DotaBot()
    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()
