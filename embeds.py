"""Discord embed builders. Keep command cogs free of field layout."""

from __future__ import annotations

from typing import Any, Sequence

import discord

from db import CachedHero
from utils import (
    format_duration,
    format_game_mode,
    format_rank_tier,
    hero_image_url,
    hero_pick_rate,
    player_won,
)
from utils import HeroMatch

WIN_COLOR = discord.Color(0x43B581)
LOSS_COLOR = discord.Color(0xF04747)
INFO_COLOR = discord.Color.blurple()
LFG_COLOR = discord.Color.gold()
EXPIRED_COLOR = discord.Color.dark_grey()


def _kda(kills: Any, deaths: Any, assists: Any) -> str:
    return f"{kills if kills is not None else 0} / {deaths if deaths is not None else 0} / {assists if assists is not None else 0}"


def build_link_embed(
    *,
    persona_name: str,
    avatar_url: str | None,
    recap_configured: bool,
    private_or_empty: bool,
) -> discord.Embed:
    embed = discord.Embed(
        title="Account linked",
        description=f"**{persona_name}** is now linked to your Discord account.",
        color=INFO_COLOR,
    )
    if avatar_url:
        embed.set_thumbnail(url=avatar_url)
    if recap_configured:
        embed.add_field(
            name="Auto highlights",
            value="On — new matches will be posted in this server's recap channel.",
            inline=False,
        )
    else:
        embed.add_field(
            name="Auto highlights",
            value="A recap channel isn't set for this server yet. An admin can run `/recap-channel set`.",
            inline=False,
        )
    if private_or_empty:
        embed.add_field(
            name="Match data",
            value=(
                "OpenDota has no matches for this account. Enable **Expose Public Match Data** "
                "in Dota 2 settings (Settings → Options → Social) if you want lookups and auto-highlights."
            ),
            inline=False,
        )
    return embed


def build_match_embed(
    *,
    persona_name: str,
    hero_name: str,
    hero_short_name: str,
    won: bool,
    kills: int | None,
    deaths: int | None,
    assists: int | None,
    duration: int | None,
    game_mode: int | None,
    lobby_type: int | None,
    match_id: int,
) -> discord.Embed:
    result = "Victory" if won else "Defeat"
    embed = discord.Embed(
        title=f"{persona_name} — {result}",
        url=f"https://www.opendota.com/matches/{match_id}",
        color=WIN_COLOR if won else LOSS_COLOR,
    )
    if hero_short_name:
        embed.set_thumbnail(url=hero_image_url(hero_short_name))
    embed.add_field(name="Hero", value=hero_name or "Unknown", inline=True)
    embed.add_field(name="K / D / A", value=_kda(kills, deaths, assists), inline=True)
    embed.add_field(name="Duration", value=format_duration(duration), inline=True)
    embed.add_field(name="Mode", value=format_game_mode(game_mode, lobby_type), inline=True)
    embed.add_field(
        name="Full match",
        value=f"[OpenDota](https://www.opendota.com/matches/{match_id})",
        inline=True,
    )
    return embed


def build_profile_embed(
    *,
    persona_name: str,
    avatar_url: str | None,
    rank_tier: int | None,
    leaderboard_rank: int | None,
    wins: int,
    losses: int,
    top_heroes: Sequence[tuple[str, int, int]],
) -> discord.Embed:
    """top_heroes: sequence of (display_name, games, wins)."""
    embed = discord.Embed(title=persona_name or "Unknown player", color=INFO_COLOR)
    if avatar_url:
        embed.set_thumbnail(url=avatar_url)
    embed.add_field(name="Rank", value=format_rank_tier(rank_tier, leaderboard_rank), inline=True)
    total = wins + losses
    wr = f"{(wins / total * 100):.0f}%" if total else "n/a"
    embed.add_field(name="W / L", value=f"{wins} / {losses} ({wr})", inline=True)
    if top_heroes:
        lines = [
            f"**{name}** — {games} games ({hero_wins}W)"
            for name, games, hero_wins in top_heroes
        ]
        embed.add_field(name="Top heroes", value="\n".join(lines), inline=False)
    else:
        embed.add_field(name="Top heroes", value="No hero data yet.", inline=False)
    return embed


def build_hero_embed(hero: CachedHero | HeroMatch, all_heroes: Sequence[CachedHero | HeroMatch]) -> discord.Embed:
    display = hero.display_name
    embed = discord.Embed(title=display, color=INFO_COLOR)
    short = getattr(hero, "img_short_name", "") or ""
    if short:
        embed.set_thumbnail(url=hero_image_url(short))
    roles = getattr(hero, "roles", None) or []
    embed.add_field(name="Roles", value=", ".join(roles) if roles else "Unknown", inline=False)

    pick_count = getattr(hero, "pick_count", 0) or 0
    win_count = getattr(hero, "win_count", 0) or 0
    if pick_count:
        wr = win_count / pick_count
        embed.add_field(name="Win rate", value=f"{wr:.1%} ({win_count}/{pick_count})", inline=True)
    else:
        embed.add_field(name="Win rate", value="n/a", inline=True)

    as_match = HeroMatch(
        hero_id=hero.hero_id,
        display_name=hero.display_name,
        img_short_name=short,
        name=getattr(hero, "name", "") or "",
        roles=list(roles),
        pick_count=pick_count,
        win_count=win_count,
    )
    others = [
        HeroMatch(
            hero_id=h.hero_id,
            display_name=h.display_name,
            img_short_name=getattr(h, "img_short_name", "") or "",
            name=getattr(h, "name", "") or "",
            roles=list(getattr(h, "roles", None) or []),
            pick_count=getattr(h, "pick_count", 0) or 0,
            win_count=getattr(h, "win_count", 0) or 0,
        )
        for h in all_heroes
    ]
    pr = hero_pick_rate(as_match, others)
    embed.add_field(name="Pick rate", value=f"{pr:.1%}" if pr is not None else "n/a", inline=True)
    return embed


def build_highlight_embed(
    *,
    persona_name: str,
    hero_name: str,
    hero_short_name: str,
    won: bool,
    kills: int | None,
    deaths: int | None,
    assists: int | None,
    duration: int | None,
    game_mode: int | None,
    lobby_type: int | None,
    match_id: int,
    highlight: str | None,
) -> discord.Embed:
    result = "Victory" if won else "Defeat"
    embed = discord.Embed(
        title=f"{persona_name} — {result}",
        url=f"https://www.opendota.com/matches/{match_id}",
        color=WIN_COLOR if won else LOSS_COLOR,
    )
    if hero_short_name:
        embed.set_thumbnail(url=hero_image_url(hero_short_name))
    embed.add_field(name="Hero", value=hero_name or "Unknown", inline=True)
    embed.add_field(name="K / D / A", value=_kda(kills, deaths, assists), inline=True)
    embed.add_field(name="Duration", value=format_duration(duration), inline=True)
    embed.add_field(name="Mode", value=format_game_mode(game_mode, lobby_type), inline=True)
    if highlight:
        embed.add_field(name="Highlight", value=highlight, inline=False)
    embed.add_field(
        name="Full match",
        value=f"[OpenDota](https://www.opendota.com/matches/{match_id})",
        inline=False,
    )
    return embed


def build_combined_match_embed(
    *,
    friends: Sequence[dict[str, Any]],
    match_id: int,
    duration: int | None,
    game_mode: int | None,
    lobby_type: int | None,
) -> discord.Embed:
    n = len(friends)
    embed = discord.Embed(
        title=f"Match Result — {n} friends played together",
        url=f"https://www.opendota.com/matches/{match_id}",
        color=INFO_COLOR,
    )
    embed.add_field(name="Duration", value=format_duration(duration), inline=True)
    embed.add_field(name="Mode", value=format_game_mode(game_mode, lobby_type), inline=True)
    for friend in friends:
        won = friend.get("won")
        wl = "W" if won else "L"
        line = (
            f"{friend.get('hero_name') or 'Unknown'}, "
            f"{_kda(friend.get('kills'), friend.get('deaths'), friend.get('assists'))}, "
            f"{wl}"
        )
        embed.add_field(
            name=str(friend.get("persona_name") or "Unknown"),
            value=line,
            inline=False,
        )
    embed.add_field(
        name="Full match",
        value=f"[OpenDota](https://www.opendota.com/matches/{match_id})",
        inline=False,
    )
    return embed


def build_lfg_embed(
    *,
    author_name: str,
    message: str,
    players_needed: int,
    joined_mentions: Sequence[str],
    expired: bool = False,
) -> discord.Embed:
    if expired:
        embed = discord.Embed(
            title="LFG — Expired",
            description=message,
            color=EXPIRED_COLOR,
        )
        embed.add_field(name="Status", value="Expired", inline=False)
        return embed

    embed = discord.Embed(
        title="Looking for Group",
        description=message,
        color=LFG_COLOR,
    )
    embed.set_author(name=author_name)
    embed.add_field(name="Players needed", value=str(players_needed), inline=True)
    joined = ", ".join(joined_mentions) if joined_mentions else "None yet"
    embed.add_field(name="Joined", value=joined, inline=False)
    embed.set_footer(text="React with ✅ to join · expires in 3 hours")
    return embed


def won_from_match_player(match: dict[str, Any], player: dict[str, Any]) -> bool:
    return player_won(player.get("player_slot"), match.get("radiant_win"))
