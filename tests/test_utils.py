from __future__ import annotations

import pytest

from utils import (
    HeroMatch,
    ParseIdError,
    STEAM64_BASE,
    VanityUrlError,
    account_id_to_steamid64,
    format_duration,
    format_game_mode,
    format_rank_tier,
    group_by_match_id,
    parse_account_id,
    pick_highlight,
    resolve_hero,
    steamid64_to_account_id,
)

SAMPLE_HEROES = [
    HeroMatch(1, "Anti-Mage", "antimage", "npc_dota_hero_antimage", ["Carry"], 100, 50),
    HeroMatch(2, "Axe", "axe", "npc_dota_hero_axe", ["Initiator"], 80, 40),
    HeroMatch(11, "Shadow Fiend", "nevermore", "npc_dota_hero_nevermore", ["Carry"], 90, 45),
    HeroMatch(44, "Phantom Assassin", "phantom_assassin", "npc_dota_hero_phantom_assassin", ["Carry"], 70, 30),
    HeroMatch(7, "Earthshaker", "earthshaker", "npc_dota_hero_earthshaker", ["Support"], 60, 28),
    HeroMatch(5, "Crystal Maiden", "crystal_maiden", "npc_dota_hero_crystal_maiden", ["Support"], 50, 22),
    HeroMatch(21, "Windranger", "windrunner", "npc_dota_hero_windrunner", ["Carry"], 55, 25),
]


def test_steamid64_roundtrip() -> None:
    steam64 = 76561198083722517
    account_id = steamid64_to_account_id(steam64)
    assert account_id == steam64 - STEAM64_BASE
    assert account_id_to_steamid64(account_id) == steam64


def test_parse_raw_account_id() -> None:
    assert parse_account_id("123456789") == 123456789


def test_parse_steamid64() -> None:
    assert parse_account_id("76561198083722517") == 123456789


def test_parse_profile_url() -> None:
    url = "https://steamcommunity.com/profiles/76561198083722517"
    assert parse_account_id(url) == 123456789


def test_parse_profile_url_trailing_slash() -> None:
    url = "https://steamcommunity.com/profiles/76561198083722517/"
    assert parse_account_id(url) == 123456789


def test_parse_vanity_url_rejected() -> None:
    with pytest.raises(VanityUrlError):
        parse_account_id("https://steamcommunity.com/id/somename")


def test_parse_invalid() -> None:
    with pytest.raises(ParseIdError):
        parse_account_id("not-an-id")
    with pytest.raises(ParseIdError):
        parse_account_id("")


def test_rank_tier_names() -> None:
    assert format_rank_tier(11) == "Herald 1"
    assert format_rank_tier(54) == "Legend 4"
    assert format_rank_tier(80) == "Immortal"
    assert format_rank_tier(80, 123) == "Immortal #123"
    assert format_rank_tier(None) == "Uncalibrated"


def test_format_duration() -> None:
    assert format_duration(0) == "0:00"
    assert format_duration(754) == "12:34"
    assert format_duration(3661) == "1:01:01"


def test_format_game_mode() -> None:
    assert format_game_mode(22, 7) == "Ranked All Pick"
    assert format_game_mode(23, 0) == "Unranked Turbo"
    assert format_game_mode(22, 0) == "Unranked All Pick"


def test_hero_alias_am() -> None:
    match, suggestions = resolve_hero("am", SAMPLE_HEROES)
    assert match is not None
    assert match.display_name == "Anti-Mage"
    assert suggestions == []


def test_hero_alias_sf() -> None:
    match, _ = resolve_hero("sf", SAMPLE_HEROES)
    assert match is not None
    assert match.display_name == "Shadow Fiend"


def test_hero_alias_pa() -> None:
    match, _ = resolve_hero("pa", SAMPLE_HEROES)
    assert match is not None
    assert match.display_name == "Phantom Assassin"


def test_hero_suggestions_on_typo() -> None:
    match, suggestions = resolve_hero("anti magee", SAMPLE_HEROES)
    names = [s.display_name for s in suggestions]
    if match is not None:
        assert match.display_name == "Anti-Mage"
    else:
        assert "Anti-Mage" in names


def test_group_by_match_id() -> None:
    events = [
        {"match_id": 1, "discord_user_id": "a"},
        {"match_id": 2, "discord_user_id": "b"},
        {"match_id": 1, "discord_user_id": "c"},
    ]
    grouped = group_by_match_id(events)
    assert set(grouped) == {1, 2}
    assert len(grouped[1]) == 2
    assert len(grouped[2]) == 1


def test_highlight_rampage(sample_match: dict) -> None:
    player = dict(sample_match["players"][0])
    player["multi_kills"] = {"5": 1}
    assert pick_highlight(player, sample_match) == "Rampage"


def test_highlight_most_kills(sample_match: dict) -> None:
    player = sample_match["players"][0]
    assert pick_highlight(player, sample_match) == "Most kills in the match"


def test_highlight_highest_net_worth() -> None:
    match = {
        "players": [
            {"account_id": 1, "player_slot": 0, "kills": 1, "net_worth": 20000},
            {"account_id": 2, "player_slot": 1, "kills": 8, "net_worth": 10000},
            {"account_id": 3, "player_slot": 128, "kills": 3, "net_worth": 50000},
        ]
    }
    player = match["players"][0]
    # Not most kills (8 > 1), so next is highest NW on team (radiant).
    assert pick_highlight(player, match) == "Highest net worth on their team"


def test_highlight_first_blood() -> None:
    match = {
        "players": [
            {
                "account_id": 1,
                "player_slot": 0,
                "kills": 1,
                "net_worth": 1000,
                "firstblood_claimed": 1,
            },
            {
                "account_id": 2,
                "player_slot": 1,
                "kills": 3,
                "net_worth": 9000,
                "firstblood_claimed": 0,
            },
            {
                "account_id": 3,
                "player_slot": 128,
                "kills": 10,
                "net_worth": 12000,
                "firstblood_claimed": 0,
            },
        ]
    }
    player = match["players"][0]
    assert pick_highlight(player, match) == "First blood"


def test_highlight_omitted_when_unparsed_and_not_notable(unparsed_match: dict) -> None:
    player = unparsed_match["players"][0]
    # 2 kills vs 15 — not most kills, no parse fields.
    assert pick_highlight(player, unparsed_match) is None
