from __future__ import annotations

from db import CachedHero
from embeds import (
    WIN_COLOR,
    LOSS_COLOR,
    build_combined_match_embed,
    build_hero_embed,
    build_highlight_embed,
    build_link_embed,
    build_lfg_embed,
    build_match_embed,
    build_profile_embed,
)
from utils import find_player_in_match, pick_highlight, player_won


def test_match_embed_fields(sample_match: dict) -> None:
    player = sample_match["players"][0]
    won = player_won(player["player_slot"], sample_match["radiant_win"])
    embed = build_match_embed(
        persona_name="TestPlayer",
        hero_name="Anti-Mage",
        hero_short_name="antimage",
        won=won,
        kills=player["kills"],
        deaths=player["deaths"],
        assists=player["assists"],
        duration=sample_match["duration"],
        game_mode=sample_match["game_mode"],
        lobby_type=sample_match["lobby_type"],
        match_id=sample_match["match_id"],
    )
    names = [f.name for f in embed.fields]
    assert "Hero" in names
    assert "K / D / A" in names
    assert "Duration" in names
    assert "Mode" in names
    assert embed.color == WIN_COLOR
    assert "8000000000" in (embed.url or "")
    kda = next(f.value for f in embed.fields if f.name == "K / D / A")
    assert kda == "12 / 3 / 8"


def test_highlight_embed_omits_highlight_when_none(unparsed_match: dict) -> None:
    player = unparsed_match["players"][0]
    won = player_won(player["player_slot"], unparsed_match["radiant_win"])
    highlight = pick_highlight(player, unparsed_match)
    assert highlight is None
    embed = build_highlight_embed(
        persona_name="TestPlayer",
        hero_name="Anti-Mage",
        hero_short_name="antimage",
        won=won,
        kills=player["kills"],
        deaths=player["deaths"],
        assists=player["assists"],
        duration=unparsed_match["duration"],
        game_mode=unparsed_match["game_mode"],
        lobby_type=unparsed_match["lobby_type"],
        match_id=unparsed_match["match_id"],
        highlight=highlight,
    )
    names = [f.name for f in embed.fields]
    assert "Highlight" not in names
    assert embed.color == LOSS_COLOR


def test_highlight_embed_includes_highlight(sample_match: dict) -> None:
    player = sample_match["players"][0]
    embed = build_highlight_embed(
        persona_name="TestPlayer",
        hero_name="Anti-Mage",
        hero_short_name="antimage",
        won=True,
        kills=12,
        deaths=3,
        assists=8,
        duration=754,
        game_mode=22,
        lobby_type=7,
        match_id=sample_match["match_id"],
        highlight="Most kills in the match",
    )
    field = next(f for f in embed.fields if f.name == "Highlight")
    assert field.value == "Most kills in the match"


def test_combined_match_embed() -> None:
    friends = [
        {
            "persona_name": "Alice",
            "hero_name": "Anti-Mage",
            "kills": 12,
            "deaths": 3,
            "assists": 8,
            "won": True,
        },
        {
            "persona_name": "Bob",
            "hero_name": "Axe",
            "kills": 4,
            "deaths": 9,
            "assists": 2,
            "won": False,
        },
    ]
    embed = build_combined_match_embed(
        friends=friends,
        match_id=8000000000,
        duration=754,
        game_mode=22,
        lobby_type=7,
    )
    assert embed.title == "Match Result — 2 friends played together"
    names = [f.name for f in embed.fields]
    assert "Alice" in names
    assert "Bob" in names


def test_profile_embed(sample_player: dict) -> None:
    profile = sample_player["profile"]
    embed = build_profile_embed(
        persona_name=profile["personaname"],
        avatar_url=profile["avatarfull"],
        rank_tier=sample_player["rank_tier"],
        leaderboard_rank=sample_player["leaderboard_rank"],
        wins=100,
        losses=80,
        top_heroes=[("Anti-Mage", 50, 30), ("Axe", 20, 11), ("Invoker", 15, 7)],
    )
    names = [f.name for f in embed.fields]
    assert "Rank" in names
    assert "W / L" in names
    assert "Top heroes" in names
    rank = next(f.value for f in embed.fields if f.name == "Rank")
    assert rank == "Legend 4"


def test_hero_embed() -> None:
    am = CachedHero(1, "npc_dota_hero_antimage", "Anti-Mage", "antimage", ["Carry", "Escape"], 100, 52)
    axe = CachedHero(2, "npc_dota_hero_axe", "Axe", "axe", ["Initiator"], 80, 40)
    embed = build_hero_embed(am, [am, axe])
    assert embed.title == "Anti-Mage"
    names = [f.name for f in embed.fields]
    assert "Roles" in names
    assert "Win rate" in names
    assert "Pick rate" in names


def test_link_and_lfg_embeds() -> None:
    link = build_link_embed(
        persona_name="TestPlayer",
        avatar_url="https://example.com/a.png",
        recap_configured=False,
        private_or_empty=True,
    )
    assert link.title == "Account linked"
    lfg = build_lfg_embed(
        author_name="Alice",
        message="turbo 4k",
        players_needed=2,
        joined_mentions=["<@1>"],
    )
    assert any(f.name == "Joined" for f in lfg.fields)
    expired = build_lfg_embed(
        author_name="Alice",
        message="turbo 4k",
        players_needed=2,
        joined_mentions=[],
        expired=True,
    )
    assert expired.title == "LFG — Expired"


def test_find_player_in_match(sample_match: dict) -> None:
    found = find_player_in_match(sample_match, 123456789)
    assert found is not None
    assert found["kills"] == 12
    assert find_player_in_match(sample_match, 0) is None
