"""SQLite persistence via aiosqlite."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS linked_players (
    discord_user_id TEXT PRIMARY KEY,
    dota_account_id INTEGER NOT NULL UNIQUE,
    persona_name TEXT,
    last_seen_match_id INTEGER,
    linked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS recap_settings (
    guild_id TEXT PRIMARY KEY,
    channel_id TEXT,
    mentions_enabled BOOLEAN DEFAULT 1
);

CREATE TABLE IF NOT EXISTS hero_cache (
    hero_id INTEGER PRIMARY KEY,
    name TEXT,
    display_name TEXT,
    img_short_name TEXT,
    roles TEXT,
    pick_count INTEGER DEFAULT 0,
    win_count INTEGER DEFAULT 0,
    cached_at TIMESTAMP
);
"""


@dataclass
class LinkedPlayer:
    discord_user_id: str
    dota_account_id: int
    persona_name: str | None
    last_seen_match_id: int | None
    linked_at: str | None = None


@dataclass
class RecapSettings:
    guild_id: str
    channel_id: str | None
    mentions_enabled: bool


@dataclass
class CachedHero:
    hero_id: int
    name: str
    display_name: str
    img_short_name: str
    roles: list[str]
    pick_count: int
    win_count: int
    cached_at: str | None = None

    @property
    def win_rate(self) -> float | None:
        if not self.pick_count:
            return None
        return self.win_count / self.pick_count


def _row_linked(row: aiosqlite.Row) -> LinkedPlayer:
    return LinkedPlayer(
        discord_user_id=row["discord_user_id"],
        dota_account_id=row["dota_account_id"],
        persona_name=row["persona_name"],
        last_seen_match_id=row["last_seen_match_id"],
        linked_at=row["linked_at"],
    )


def _row_recap(row: aiosqlite.Row) -> RecapSettings:
    return RecapSettings(
        guild_id=row["guild_id"],
        channel_id=row["channel_id"],
        mentions_enabled=bool(row["mentions_enabled"]),
    )


def _row_hero(row: aiosqlite.Row) -> CachedHero:
    roles_raw = row["roles"] or "[]"
    try:
        roles = json.loads(roles_raw)
        if not isinstance(roles, list):
            roles = []
    except json.JSONDecodeError:
        roles = []
    return CachedHero(
        hero_id=row["hero_id"],
        name=row["name"] or "",
        display_name=row["display_name"] or "",
        img_short_name=row["img_short_name"] or "",
        roles=[str(r) for r in roles],
        pick_count=row["pick_count"] or 0,
        win_count=row["win_count"] or 0,
        cached_at=row["cached_at"],
    )


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA foreign_keys = ON")
        await self._db.executescript(SCHEMA)
        await self._db.commit()
        log.info('{"event":"db_connected","path":"%s"}', self.path)

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("Database is not connected")
        return self._db

    async def get_linked_player(self, discord_user_id: str) -> LinkedPlayer | None:
        async with self.db.execute(
            "SELECT * FROM linked_players WHERE discord_user_id = ?",
            (str(discord_user_id),),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_linked(row) if row else None

    async def get_linked_player_by_dota_id(self, dota_account_id: int) -> LinkedPlayer | None:
        async with self.db.execute(
            "SELECT * FROM linked_players WHERE dota_account_id = ?",
            (dota_account_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_linked(row) if row else None

    async def list_linked_players(self) -> list[LinkedPlayer]:
        async with self.db.execute("SELECT * FROM linked_players") as cursor:
            rows = await cursor.fetchall()
        return [_row_linked(r) for r in rows]

    async def upsert_linked_player(
        self,
        *,
        discord_user_id: str,
        dota_account_id: int,
        persona_name: str | None,
        last_seen_match_id: int,
    ) -> None:
        await self.db.execute(
            """
            INSERT INTO linked_players (
                discord_user_id, dota_account_id, persona_name, last_seen_match_id, linked_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(discord_user_id) DO UPDATE SET
                dota_account_id = excluded.dota_account_id,
                persona_name = excluded.persona_name,
                last_seen_match_id = excluded.last_seen_match_id
            """,
            (
                str(discord_user_id),
                dota_account_id,
                persona_name,
                last_seen_match_id,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        await self.db.commit()

    async def delete_linked_player(self, discord_user_id: str) -> bool:
        cursor = await self.db.execute(
            "DELETE FROM linked_players WHERE discord_user_id = ?",
            (str(discord_user_id),),
        )
        await self.db.commit()
        return cursor.rowcount > 0

    async def update_last_seen_match(self, discord_user_id: str, match_id: int) -> None:
        await self.db.execute(
            "UPDATE linked_players SET last_seen_match_id = ? WHERE discord_user_id = ?",
            (match_id, str(discord_user_id)),
        )
        await self.db.commit()

    async def update_persona_name(self, discord_user_id: str, persona_name: str | None) -> None:
        await self.db.execute(
            "UPDATE linked_players SET persona_name = ? WHERE discord_user_id = ?",
            (persona_name, str(discord_user_id)),
        )
        await self.db.commit()

    async def get_recap_settings(self, guild_id: str) -> RecapSettings | None:
        async with self.db.execute(
            "SELECT * FROM recap_settings WHERE guild_id = ?",
            (str(guild_id),),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_recap(row) if row else None

    async def list_recap_settings(self) -> list[RecapSettings]:
        async with self.db.execute("SELECT * FROM recap_settings") as cursor:
            rows = await cursor.fetchall()
        return [_row_recap(r) for r in rows]

    async def set_recap_channel(self, guild_id: str, channel_id: str | None) -> None:
        await self.db.execute(
            """
            INSERT INTO recap_settings (guild_id, channel_id, mentions_enabled)
            VALUES (?, ?, 1)
            ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id
            """,
            (str(guild_id), channel_id),
        )
        await self.db.commit()

    async def set_recap_mentions(self, guild_id: str, enabled: bool) -> None:
        await self.db.execute(
            """
            INSERT INTO recap_settings (guild_id, channel_id, mentions_enabled)
            VALUES (?, NULL, ?)
            ON CONFLICT(guild_id) DO UPDATE SET mentions_enabled = excluded.mentions_enabled
            """,
            (str(guild_id), int(enabled)),
        )
        await self.db.commit()

    async def disable_recap_channel(self, guild_id: str) -> None:
        await self.set_recap_channel(guild_id, None)

    async def hero_cache_empty(self) -> bool:
        async with self.db.execute("SELECT COUNT(*) AS n FROM hero_cache") as cursor:
            row = await cursor.fetchone()
        return not row or row["n"] == 0

    async def get_heroes(self) -> list[CachedHero]:
        async with self.db.execute("SELECT * FROM hero_cache ORDER BY display_name") as cursor:
            rows = await cursor.fetchall()
        return [_row_hero(r) for r in rows]

    async def get_hero(self, hero_id: int) -> CachedHero | None:
        async with self.db.execute(
            "SELECT * FROM hero_cache WHERE hero_id = ?",
            (hero_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return _row_hero(row) if row else None

    async def replace_hero_cache(self, heroes: list[dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self.db.execute("DELETE FROM hero_cache")
        await self.db.executemany(
            """
            INSERT INTO hero_cache (
                hero_id, name, display_name, img_short_name, roles, pick_count, win_count, cached_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    h["hero_id"],
                    h["name"],
                    h["display_name"],
                    h["img_short_name"],
                    json.dumps(h.get("roles") or []),
                    h.get("pick_count") or 0,
                    h.get("win_count") or 0,
                    now,
                )
                for h in heroes
            ],
        )
        await self.db.commit()
        log.info('{"event":"hero_cache_refreshed","count":%s}', len(heroes))
