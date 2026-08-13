# Dota 2 Discord Bot

Python Discord bot for a small friend group: slash-command lookups via [OpenDota](https://docs.opendota.com) plus **automatic match highlight posts** when a linked player finishes a game.

## Features

- `/link` `/unlink` — bind a Discord user to one Dota account
- `/dotalast` `/dotaprofile` — last match and profile (rank, W/L, top heroes)
- `/hero` — hero roles, win rate, pick rate (cached)
- Auto highlights in a configured channel (core feature)
- `/lfg` — looking-for-group post with ✅ joins, expires after 3 hours

## Requirements

- Python 3.11+
- A Discord application/bot token
- **Server Members Intent** enabled on the bot (Discord Developer Portal → Bot → Privileged Gateway Intents)
- Invite scopes: `bot` and `applications.commands`

Suggested bot permissions: Send Messages, Embed Links, Add Reactions, Read Message History, View Channel. Admins need **Manage Server** for `/recap-channel` and `/recap-mentions`.

## Local setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set DISCORD_TOKEN
python bot.py
```

Optional: set `DISCORD_GUILD_ID` to your test server ID so slash commands sync instantly (global sync can take up to an hour).

Dev dependencies / tests:

```bash
pip install -r requirements-dev.txt
pytest
```

## Environment variables

| Variable | Required | Default | Notes |
|---|---|---|---|
| `DISCORD_TOKEN` | yes | | Never commit this |
| `OPENDOTA_API_KEY` | no | empty | Raises OpenDota limits if you register a free key |
| `DATABASE_PATH` | no | `./data/bot.db` | SQLite file; must live on a volume in Docker |
| `RECAP_POLL_INTERVAL_MINUTES` | no | `2` | Auto-highlight poll interval |
| `LOG_LEVEL` | no | `INFO` | stdout JSON-ish logs |
| `DISCORD_GUILD_ID` | no | empty | Fast slash-command sync for one guild |

## Known limitations (v1)

- **Vanity Steam URLs** (`steamcommunity.com/id/name`) are not supported. Use a numeric profile URL (`steamcommunity.com/profiles/7656...`), a SteamID64, or the 32-bit Dota account ID.
- Linked players must enable **Expose Public Match Data** in Dota 2, or OpenDota will have no matches.
- One Discord user ↔ one Dota account (and vice versa).
- Auto-highlights only post for matches that finish *after* `/link` (cold start).

## OpenDota rate limits

Free tier: 60 requests/minute and **50,000 requests/month** without an API key.

A 2-minute poll is 21,600 ticks/month. With N linked players that is about `21,600 × N` poll calls before match-detail fetches. At N=10 that exceeds the free monthly cap.

Mitigations:

- Set `OPENDOTA_API_KEY` (free OpenDota key raises limits)
- Raise `RECAP_POLL_INTERVAL_MINUTES` to `5` as the group grows past ~5 linked players

## Docker

```bash
docker compose up -d --build
```

The `./data` volume is **required**. Linked accounts and `last_seen_match_id` live in SQLite; a rebuild without a volume wipes tracking state and can re-fire old matches incorrectly after re-link.

The bot makes only outbound connections (Discord gateway + OpenDota). No ports are published.

## Dokploy (Hetzner)

1. Build type: **Dockerfile** (not Nixpacks)
2. Set env vars in Dokploy (`DISCORD_TOKEN`, etc.) — never bake the token into the image
3. Mount a persistent volume at `/app/data` (match `DATABASE_PATH=/app/data/bot.db`)
4. Restart policy: unless-stopped (or Dokploy equivalent)
5. Health check: disable it, or the bot has no listen port. If Dokploy requires a port, add a trivial probe later; v1 does not expose one.

## Manual test checklist

- [ ] `/link` with a SteamID64 and with `steamcommunity.com/profiles/...`
- [ ] Vanity `/id/` URL returns a clear error
- [ ] `/dotalast` and `/dotaprofile` work for a linked account
- [ ] `/hero am` resolves Anti-Mage; a typo returns 2–3 suggestions
- [ ] `/recap-channel set` then play a match: a highlight posts within one poll interval
- [ ] Two linked friends in the same match produce **one** combined post, not two
- [ ] `/lfg` reactions update Joined; after 3 hours the embed says Expired

## Project layout

```
bot.py                 entry point
cogs/                  slash commands + background loops
opendota_client.py     OpenDota HTTP
db.py                  SQLite
utils.py               IDs, ranks, heroes, highlights
embeds.py              embed builders
```
