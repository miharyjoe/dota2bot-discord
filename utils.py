"""Pure helpers: IDs, ranks, duration, hero matching, highlights, Discord replies."""

from __future__ import annotations

import difflib
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable, Sequence
from urllib.parse import urlparse

import discord

STEAM64_BASE = 76561197960265728

VANITY_PATH_RE = re.compile(r"^/id/([^/]+)/?$", re.IGNORECASE)
PROFILES_PATH_RE = re.compile(r"^/profiles/(\d+)/?$", re.IGNORECASE)
DIGITS_RE = re.compile(r"^\d+$")

RANK_TIERS = {
    1: "Herald",
    2: "Guardian",
    3: "Crusader",
    4: "Archon",
    5: "Legend",
    6: "Ancient",
    7: "Divine",
    8: "Immortal",
}

GAME_MODES = {
    0: "Unknown",
    1: "All Pick",
    2: "Captains Mode",
    3: "Random Draft",
    4: "Single Draft",
    5: "All Random",
    7: "Diretide",
    8: "Reverse Captains Mode",
    11: "Mid Only",
    12: "Least Played",
    13: "Limited Heroes",
    15: "Custom",
    16: "Captains Draft",
    17: "Balanced Draft",
    18: "Ability Draft",
    19: "Event",
    20: "All Random Deathmatch",
    21: "1v1 Mid",
    22: "All Pick",
    23: "Turbo",
    24: "Mutation",
}

LOBBY_TYPES = {
    0: "Unranked",
    1: "Practice",
    2: "Tournament",
    4: "Tutorial",
    5: "Co-op Bots",
    6: "Team Match",
    7: "Ranked",
    8: "Ranked",
    9: "Ranked",
    12: "Spectator",
    13: "Event",
}

# Query aliases → display-name search keys (not internal npc names).
HERO_ALIASES = {
    "am": "anti-mage",
    "anti mage": "anti-mage",
    "pa": "phantom assassin",
    "sf": "shadow fiend",
    "es": "earthshaker",
    "cm": "crystal maiden",
    "wr": "windranger",
    "sk": "sand king",
    "qop": "queen of pain",
    "wk": "wraith king",
    "sb": "spirit breaker",
    "pl": "phantom lancer",
    "tb": "terrorblade",
    "ck": "chaos knight",
    "dk": "dragon knight",
    "mk": "monkey king",
    "ls": "lifestealer",
    "naix": "lifestealer",
    "od": "outworld destroyer",
    "wd": "witch doctor",
    "cw": "clockwerk",
    "clock": "clockwerk",
    "timber": "timbersaw",
    "voker": "invoker",
    "jugg": "juggernaut",
    "bb": "bristleback",
    "lc": "legion commander",
    "et": "elder titan",
    "ns": "night stalker",
    "np": "nature's prophet",
    "furion": "nature's prophet",
    "mag": "magnus",
    "io": "io",
    "wisp": "io",
    "underlord": "underlord",
    "pitlord": "underlord",
    "potm": "mirana",
    "th": "tidehunter",
    "tide": "tidehunter",
    "hook": "pudge",
    "ta": "templar assassin",
    "void": "faceless void",
    "fv": "faceless void",
    "ember": "ember spirit",
    "storm": "storm spirit",
    "earth": "earth spirit",
    "ds": "dark seer",
    "ww": "winter wyvern",
    "kotl": "keeper of the light",
    "omni": "omniknight",
    "ld": "lone druid",
    "bh": "bounty hunter",
    "nyx": "nyx assassin",
    "brood": "broodmother",
    "veno": "venomancer",
    "necro": "necrophos",
    "dp": "death prophet",
    "ss": "shadow shaman",
    "aa": "ancient apparition",
    "ogre": "ogre magi",
    "willow": "dark willow",
    "grim": "grimstroke",
    "snap": "snapfire",
    "dawn": "dawnbreaker",
    "hood": "hoodwink",
    "vs": "void spirit",
    "pango": "pangolier",
    "alch": "alchemist",
    "gyro": "gyrocopter",
    "drow": "drow ranger",
}


class VanityUrlError(ValueError):
    """Raised when the user pastes a steamcommunity.com/id/ vanity URL."""


class ParseIdError(ValueError):
    """Raised when the input cannot be parsed as a Dota account ID."""


def steamid64_to_account_id(steamid64: int) -> int:
    return steamid64 - STEAM64_BASE


def account_id_to_steamid64(account_id: int) -> int:
    return account_id + STEAM64_BASE


def parse_account_id(raw: str) -> int:
    """Parse a raw account ID, SteamID64, or numeric Steam profile URL.

    Vanity URLs (steamcommunity.com/id/...) raise VanityUrlError.
    """
    text = (raw or "").strip()
    if not text:
        raise ParseIdError("Provide a Dota account ID, SteamID64, or numeric Steam profile URL.")

    if text.startswith("http://") or text.startswith("https://") or "steamcommunity.com" in text.lower():
        if not text.startswith("http"):
            text = "https://" + text
        parsed = urlparse(text)
        host = (parsed.netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host != "steamcommunity.com":
            raise ParseIdError("That doesn't look like a Steam profile URL.")
        path = parsed.path or ""
        vanity = VANITY_PATH_RE.match(path)
        if vanity:
            raise VanityUrlError(vanity.group(1))
        profiles = PROFILES_PATH_RE.match(path)
        if not profiles:
            raise ParseIdError(
                "Couldn't read a Steam ID from that URL. Use a numeric profile link "
                "(steamcommunity.com/profiles/7656...) rather than a vanity /id/ URL."
            )
        return _int_to_account_id(int(profiles.group(1)))

    if not DIGITS_RE.match(text):
        raise ParseIdError(
            "Use a numeric Dota account ID, a SteamID64, or a steamcommunity.com/profiles/... URL. "
            "Vanity URLs aren't supported yet."
        )
    return _int_to_account_id(int(text))


def _int_to_account_id(value: int) -> int:
    if value >= STEAM64_BASE:
        return steamid64_to_account_id(value)
    if value <= 0:
        raise ParseIdError("That ID doesn't look valid.")
    return value


def format_rank_tier(rank_tier: int | None, leaderboard_rank: int | None = None) -> str:
    if not rank_tier:
        return "Uncalibrated"
    tier = rank_tier // 10
    stars = rank_tier % 10
    name = RANK_TIERS.get(tier)
    if name is None:
        return "Unknown"
    if name == "Immortal":
        if leaderboard_rank:
            return f"Immortal #{leaderboard_rank}"
        return "Immortal"
    if 1 <= stars <= 5:
        return f"{name} {stars}"
    return name


def format_duration(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return "0:00"
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_game_mode(game_mode: int | None, lobby_type: int | None = None) -> str:
    mode_name = GAME_MODES.get(game_mode or 0, "Unknown")
    lobby_name = LOBBY_TYPES.get(lobby_type if lobby_type is not None else -1)

    if game_mode == 23:
        if lobby_name in {"Ranked", "Unranked"}:
            return f"{lobby_name} Turbo"
        return "Turbo"
    if lobby_name == "Ranked":
        return f"Ranked {mode_name}"
    if lobby_name == "Unranked":
        return f"Unranked {mode_name}"
    if lobby_name:
        return f"{lobby_name} {mode_name}"
    return mode_name


def is_radiant(player_slot: int | None) -> bool:
    if player_slot is None:
        return True
    return int(player_slot) < 128


def player_won(player_slot: int | None, radiant_win: bool | None) -> bool:
    if radiant_win is None:
        return False
    return is_radiant(player_slot) == bool(radiant_win)


def hero_short_name(internal_name: str | None) -> str:
    name = internal_name or ""
    prefix = "npc_dota_hero_"
    if name.startswith(prefix):
        return name[len(prefix) :]
    return name


def hero_image_url(short_name: str) -> str:
    return (
        f"https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/heroes/"
        f"{short_name}.png"
    )


def find_player_in_match(match: dict[str, Any], account_id: int) -> dict[str, Any] | None:
    for player in match.get("players") or []:
        if player.get("account_id") == account_id:
            return player
    return None


def _max_map_key(value: Any) -> int:
    if not isinstance(value, dict) or not value:
        return 0
    best = 0
    for key in value:
        try:
            best = max(best, int(key))
        except (TypeError, ValueError):
            continue
    return best


def pick_highlight(player: dict[str, Any], match: dict[str, Any]) -> str | None:
    """Pick a single highlight line. Returns None if nothing notable applies."""
    players = list(match.get("players") or [])
    if not players:
        return None

    multi = _max_map_key(player.get("multi_kills"))
    streak = _max_map_key(player.get("kill_streaks"))
    if multi >= 5 or streak >= 10:
        return "Rampage"

    kills = player.get("kills")
    if kills is not None:
        all_kills = [p.get("kills") for p in players if p.get("kills") is not None]
        if all_kills and kills == max(all_kills) and kills > 0:
            return "Most kills in the match"

    net_worth = player.get("net_worth")
    if net_worth is not None:
        team = [
            p
            for p in players
            if is_radiant(p.get("player_slot")) == is_radiant(player.get("player_slot"))
        ]
        team_nw = [p.get("net_worth") for p in team if p.get("net_worth") is not None]
        if team_nw and net_worth == max(team_nw) and net_worth > 0:
            return "Highest net worth on their team"

    if player.get("firstblood_claimed"):
        return "First blood"

    return None


@dataclass
class HeroMatch:
    hero_id: int
    display_name: str
    img_short_name: str
    name: str
    roles: list[str]
    pick_count: int = 0
    win_count: int = 0


def _normalize_query(query: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", query.lower()).strip()


def resolve_hero(
    query: str,
    heroes: Sequence[HeroMatch],
) -> tuple[HeroMatch | None, list[HeroMatch]]:
    """Return (exact_or_best, suggestions). suggestions are the closest 2–3 names."""
    q = _normalize_query(query)
    if not q or not heroes:
        return None, []

    q = HERO_ALIASES.get(q, q)
    q = _normalize_query(q)

    names = { _normalize_query(h.display_name): h for h in heroes }
    shorts = { _normalize_query(h.img_short_name.replace("_", " ")): h for h in heroes }

    if q in names:
        return names[q], []
    if q in shorts:
        return shorts[q], []

    # Compact alias like "antimage" vs "anti mage"
    compact = { _normalize_query(h.display_name).replace(" ", ""): h for h in heroes }
    if q.replace(" ", "") in compact:
        return compact[q.replace(" ", "")], []

    substring = [
        h
        for h in heroes
        if q in _normalize_query(h.display_name) or q.replace(" ", "") in _normalize_query(h.display_name).replace(" ", "")
    ]
    if len(substring) == 1:
        return substring[0], []
    if len(substring) > 1:
        # Prefer starts-with
        starts = [h for h in substring if _normalize_query(h.display_name).startswith(q)]
        if len(starts) == 1:
            return starts[0], []
        pool = starts or substring
        suggestions = pool[:3]
        return None, suggestions

    display_names = [h.display_name for h in heroes]
    close = difflib.get_close_matches(query, display_names, n=3, cutoff=0.45)
    if not close:
        close = difflib.get_close_matches(q, [_normalize_query(n) for n in display_names], n=3, cutoff=0.45)
        # map normalized back
        norm_map = { _normalize_query(h.display_name): h for h in heroes }
        suggestions = [norm_map[c] for c in close if c in norm_map]
        return None, suggestions[:3]

    by_name = {h.display_name: h for h in heroes}
    suggestions = [by_name[n] for n in close if n in by_name]
    if suggestions and difflib.SequenceMatcher(None, q, _normalize_query(suggestions[0].display_name)).ratio() >= 0.75:
        return suggestions[0], suggestions[1:]
    return None, suggestions[:3]


def group_by_match_id(events: Iterable[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        grouped[int(event["match_id"])].append(event)
    return dict(grouped)


def hero_pick_rate(hero: HeroMatch, all_heroes: Sequence[HeroMatch]) -> float | None:
    total = sum(h.pick_count for h in all_heroes)
    if not total:
        return None
    return hero.pick_count / total


async def send_ephemeral(interaction: discord.Interaction, message: str) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        pass
