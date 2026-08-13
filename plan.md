---
name: Dota2 Discord Bot
overview: Initialize a greenfield Python Discord bot project from the v2 spec, then implement features in dependency order ending with auto match highlights, Docker, and Dokploy deploy readiness.
todos:
  - id: phase-0-init
    content: Git, venv, requirements, .env.example, scaffold layout, minimal bot.py, Docker/README stubs
    status: pending
  - id: phase-1-foundations
    content: db.py schema + helpers, opendota_client.py, utils.py, embeds.py + unit tests
    status: pending
  - id: phase-2-linking
    content: Implement /link and /unlink with ID parsing, cold-start, private-profile messaging
    status: pending
  - id: phase-3-lookups
    content: Implement /dotalast and /dotaprofile with cooldowns
    status: pending
  - id: phase-4-heroes
    content: Implement /hero + 24h hero cache loop
    status: pending
  - id: phase-5-recap
    content: Implement recap admin commands + global match-highlight polling loop
    status: pending
  - id: phase-6-lfg
    content: Implement /lfg with reactions and 3h expiry
    status: pending
  - id: phase-7-deploy
    content: Finalize Docker/Dokploy docs and run manual E2E checklist
    status: pending
isProject: false
---

# Dota 2 Discord Bot Implementation Plan

Greenfield build in [`/media/mihary/Nouveau nom/workspace/dotabot`](/media/mihary/Nouveau%20nom/workspace/dotabot) (files at workspace root, not a nested `dota2-bot/` folder). Follow [dota2-discord-bot-spec.md](dota2-discord-bot-spec.md) tech stack and command set exactly.

## Phase 0 — Project init (env & scaffold)

Do this first so every later phase has a runnable skeleton.

1. **Git**
   - `git init`, add `.gitignore` (`.env`, `data/`, `__pycache__/`, `.venv/`, `*.pyc`, `.pytest_cache/`)
   - Keep [dota2-discord-bot-spec.md](dota2-discord-bot-spec.md) tracked

2. **Python env**
   - Create `.venv` with Python 3.11+
   - `requirements.txt`: `discord.py`, `httpx`, `aiosqlite`, `python-dotenv`
   - `requirements-dev.txt`: `pytest`, `pytest-asyncio`, `pytest-httpx`
   - Install both into the venv

3. **Config & secrets**
   - `.env.example` with: `DISCORD_TOKEN`, `OPENDOTA_API_KEY` (optional), `DATABASE_PATH=./data/bot.db`, `RECAP_POLL_INTERVAL_MINUTES=2`, `LOG_LEVEL=INFO`
   - Local `.env` (gitignored) for the token later

4. **Scaffold package layout** (empty modules + stubs so imports work)

```
bot.py
cogs/ (__init__.py + linking, matches, profile, heroes, lfg, recap stubs)
opendota_client.py
db.py
utils.py
embeds.py
tests/
Dockerfile
docker-compose.yml
.env.example
README.md
requirements.txt
requirements-dev.txt
```

5. **Minimal `bot.py`**
   - `commands.Bot` with `intents` (members needed for `/recap-players`)
   - Load dotenv, configure stdout logging, load cogs, `tree.sync` on ready
   - Guarded start of background loops in `on_ready`

6. **Docker skeleton early**
   - `Dockerfile` (Python 3.11-slim, non-root optional, `CMD` runs `bot.py`)
   - `docker-compose.yml`: mount `./data:/app/data`, env file, `restart: unless-stopped`, no ports
   - Document volume requirement for SQLite survival on Dokploy redeploys

7. **README skeleton**
   - Setup (venv, `.env`, invite bot with applications.commands + Manage Server as needed)
   - Vanity Steam URL limitation, private match-data requirement
   - Manual test checklist from §11
   - Dokploy notes (Dockerfile build, volume, no health port / optional trivial probe)

**Init done when:** `python -c "import discord, httpx, aiosqlite"` works in venv, `bot.py` starts and exits cleanly without a token (or fails with a clear “DISCORD_TOKEN missing” message), and Docker build context is present.

---

## Architecture

```mermaid
flowchart LR
  Discord[Discord Gateway]
  Bot[bot.py + cogs]
  OD[opendota_client.py]
  DB[(SQLite via db.py)]
  OpenDota[OpenDota API]

  Discord <--> Bot
  Bot --> OD
  Bot --> DB
  OD --> OpenDota
  RecapLoop[recap tasks.loop] --> OD
  RecapLoop --> DB
  RecapLoop --> Discord
```

- **Commands** live in cogs; **embeds** built only in `embeds.py`; **IDs/formatting/fuzzy hero** in `utils.py`; **all HTTP** through `opendota_client.py` (timeout ~10s, optional `OPENDOTA_API_KEY`, distinct 429 logging, `OpenDotaError`).
- **Polling**: one global `@tasks.loop` in `cogs/recap.py`, interval from `RECAP_POLL_INTERVAL_MINUTES`, `asyncio.sleep(1)` between players, update `last_seen_match_id` before posting.

---

## Phase 1 — Foundations (no Discord required)

Order matches spec §14.

| Module | Responsibility |
|---|---|
| [`db.py`](db.py) | `CREATE TABLE IF NOT EXISTS` for `linked_players`, `recap_settings`, `hero_cache`; typed helpers |
| [`opendota_client.py`](opendota_client.py) | `get_player`, `get_player_matches`, `get_match`, `get_heroes`, `get_hero_stats`, `get_wl` |
| [`utils.py`](utils.py) | SteamID64 ↔ account_id, URL parse (no vanity), rank_tier names, duration `MM:SS`, hero aliases + `difflib` |
| [`embeds.py`](embeds.py) | Match / profile / hero / highlight / LFG / combined-match builders |

**Tests first here:** `tests/test_utils.py`, `tests/test_embeds.py` with fixture JSON; mock client via fixtures/`pytest-httpx`.

---

## Phase 2 — Linking

[`cogs/linking.py`](cogs/linking.py): `/link`, `/unlink`

- Parse input per §3; vanity URL → clear ephemeral error
- Validate with OpenDota; cold-start: set `last_seen_match_id` to current latest match (never null)
- Private/empty matches: plain user message, not treated as a crash
- One Discord ↔ one Dota account (document constraint)

---

## Phase 3 — Lookups

- [`cogs/matches.py`](cogs/matches.py): `/dotalast` — cooldown 1/10s
- [`cogs/profile.py`](cogs/profile.py): `/dotaprofile` — W/L, top 3 heroes, rank mapping — cooldown 1/10s
- Unlinked target → tell them to `/link`

---

## Phase 4 — Heroes

[`cogs/heroes.py`](cogs/heroes.py): `/hero` + `tasks.loop(hours=24)` cache refresh; populate on startup if `hero_cache` empty; suggestions when fuzzy match fails.

---

## Phase 5 — Auto highlights (core)

[`cogs/recap.py`](cogs/recap.py):

- `/recap-channel set|disable`, `/recap-players`, `/recap-mentions` with `Manage Server` where required
- Global poll loop: detect new matches → update DB first → group by `match_id` → post single or combined embed (§6.5)
- Mentions only if guild setting on; omit Highlight field if parse data missing
- Tick body fully try/except so the loop never dies; 429 → abort tick early; repeated post failures → log / consider disable channel

---

## Phase 6 — LFG

[`cogs/lfg.py`](cogs/lfg.py): embed + ✅ reactions, live “Joined” edits, 3h expiry, cooldown 1/60s.

---

## Phase 7 — Harden deploy

- Finalize Dockerfile/compose, README checklist, optional tiny health endpoint only if Dokploy requires it
- End-to-end manual test: link → commands → real match auto-post → two friends same match → one combined post

**Out of v1:** `/leaderboard`, parse-request edit-in enrichment, vanity Steam URLs, multi-account linking.

---

## Implementation notes (locked defaults)

- Default poll interval **2 minutes**, overridable via env (document OpenDota monthly-cap math for N≈10).
- SQLite path `./data/bot.db` on a Docker volume.
- Logging: stdlib JSON-ish to stdout only.
- No force-push / no secrets in image; token only via env.
