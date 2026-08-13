from __future__ import annotations

import pytest

from db import Database


@pytest.mark.asyncio
async def test_link_unique_and_cold_start(tmp_path) -> None:
    db = Database(str(tmp_path / "bot.db"))
    await db.connect()
    try:
        await db.upsert_linked_player(
            discord_user_id="1",
            dota_account_id=111,
            persona_name="Alice",
            last_seen_match_id=50,
        )
        player = await db.get_linked_player("1")
        assert player is not None
        assert player.last_seen_match_id == 50
        assert player.dota_account_id == 111

        taken = await db.get_linked_player_by_dota_id(111)
        assert taken is not None
        assert taken.discord_user_id == "1"

        await db.update_last_seen_match("1", 99)
        player = await db.get_linked_player("1")
        assert player is not None
        assert player.last_seen_match_id == 99

        deleted = await db.delete_linked_player("1")
        assert deleted is True
        assert await db.get_linked_player("1") is None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_recap_settings_and_hero_cache(tmp_path) -> None:
    db = Database(str(tmp_path / "bot.db"))
    await db.connect()
    try:
        assert await db.hero_cache_empty() is True
        await db.replace_hero_cache(
            [
                {
                    "hero_id": 1,
                    "name": "npc_dota_hero_antimage",
                    "display_name": "Anti-Mage",
                    "img_short_name": "antimage",
                    "roles": ["Carry"],
                    "pick_count": 10,
                    "win_count": 6,
                }
            ]
        )
        assert await db.hero_cache_empty() is False
        hero = await db.get_hero(1)
        assert hero is not None
        assert hero.display_name == "Anti-Mage"
        assert hero.roles == ["Carry"]
        assert hero.win_rate == pytest.approx(0.6)

        await db.set_recap_channel("guild", "channel")
        settings = await db.get_recap_settings("guild")
        assert settings is not None
        assert settings.channel_id == "channel"
        assert settings.mentions_enabled is True

        await db.set_recap_mentions("guild", False)
        settings = await db.get_recap_settings("guild")
        assert settings is not None
        assert settings.mentions_enabled is False

        await db.disable_recap_channel("guild")
        settings = await db.get_recap_settings("guild")
        assert settings is not None
        assert settings.channel_id is None
    finally:
        await db.close()
