# Dota 2 Discord Bot — Project Spec (v2)

## 1. Overview
A Python Discord bot for a small group of friends (2–15 people) that:
1. Lets anyone look up Dota 2 match stats, profiles, and hero/meta info on demand via slash commands.
2. **Automatically posts a highlight card to a channel whenever a linked friend finishes a match** — this is the headline feature. No command needed; it just happens.

Data source: the **OpenDota API** (https://docs.opendota.com), free tier, no API key required for v1.

## 2. Tech Stack
| Layer | Choice | Notes |
|---|---|---|
| Language | Python 3.11+ | |
| Discord library | `discord.py` 2.x | Use slash commands via `discord.app_commands` / `commands.Bot` + cogs |
| HTTP client | `httpx` (async) | Prefer over `requests` since everything else is async |
| Storage | SQLite via `aiosqlite` | Enough for this scale; no need for Postgres |
| Config | `.env` + `python-dotenv` | Never commit the token |
| Hosting | Docker → Dokploy on Hetzner VPS | No exposed ports; long-running process only |
| Background jobs | `discord.ext.tasks.loop` | Built into discord.py, no extra dependency needed |
| Logging | stdlib `logging`, JSON-ish format to stdout | Dokploy/Docker captures stdout as logs — don't write to a log file inside the container unless it's on a volume |

## 3. Core Concept: IDs
Every Dota 2 player has a numeric **32-bit Account ID** (a.k.a. "friend ID"). OpenDota is keyed off this, not the full SteamID64.

Conversion: `account_id = steamid64 - 76561197960265728`

The bot must accept and auto-detect, in the `/link` command:
- A raw account ID (e.g. `123456789`)
- A SteamID64 (e.g. `76561198083722517`) — convert automatically
- A full Steam profile URL (e.g. `https://steamcommunity.com/profiles/76561198083722517`) — extract the ID and convert
- A vanity Steam URL (e.g. `https://steamcommunity.com/id/somename`) is **out of scope for v1** — resolving vanity URLs requires the official Steam Web API + a Steam API key, which adds a second credential to manage. Document this limitation clearly in `/link`'s error message ("vanity URLs aren't supported yet, use your numeric profile link instead") rather than silently failing.

**Private profile handling**: a linked player must have "Expose Public Match Data" enabled in their in-game Dota 2 settings, or OpenDota simply won't have their matches. Detect this (empty/null match arrays) and surface a clear message rather than treating it as a bug.

## 4. Slash Commands

### 4.1 `/link account_id_or_url:<string>`
- Parses input per §3, validates via `GET /players/{account_id}`.
- On success: stores `(discord_user_id, dota_account_id, last_seen_match_id)` in `linked_players`, where `last_seen_match_id` is set to the player's **current** most recent match (see cold-start rule in §6) — not null.
- Reply: ephemeral confirmation embed with their Steam name/avatar, plus a note that auto-highlights are now active if a recap channel is configured for this server.
- If the account ID doesn't resolve (404) or the account has zero recorded matches, say so plainly.

### 4.2 `/unlink`
- Deletes the caller's row from `linked_players`. Confirmed with an ephemeral reply.

### 4.3 `/dotalast [user:<@mention>]`
- Defaults to the caller if no mention.
- `GET /players/{account_id}/matches?limit=1` → `GET /matches/{match_id}` → build embed (hero, W/L, K/D/A, duration, game mode, link).
- If the target user isn't linked: reply telling them (or the mentioned user) to run `/link` first — don't error silently.

### 4.4 `/dotaprofile [user:<@mention>]`
- Name/avatar, rank tier (converted via static mapping table — see §7), win/loss totals (`/players/{id}/wl`), top 3 heroes by games played (`/players/{id}/heroes`).

### 4.5 `/hero name:<string>`
- Fuzzy match against the cached hero list (handle abbreviations like "am" → Anti-Mage; use `difflib.get_close_matches` or simple substring/alias matching — maintain a small alias dict for common nicknames: `am→antimage`, `pa→phantom_assassin`, `sf→shadow_fiend`, `es→earthshaker`, `cm→crystal_maiden`, `wr→windranger`, etc.)
- Pulls win rate/pick rate from `/heroStats`, roles from `/heroes`.
- If no match found, reply with the closest 2–3 suggestions instead of a flat "not found."

### 4.6 `/lfg message:<string> [players_needed:<int=1>]`
- Posts an embed, adds a ✅ reaction, tracks joiners via `on_raw_reaction_add`/`on_raw_reaction_remove`, live-edits the embed's "Joined" field.
- Auto-expire: after 3 hours with no edits, the bot should edit the embed to say "Expired" and stop tracking reactions for it (store the message ID + expiry in memory or a lightweight table; a full job queue is overkill here).

### 4.7 Auto Match Highlights — CORE FEATURE
Covered fully in §6.

### 4.8 `/leaderboard` (stretch, v1.1)
- Ranks linked members by win rate (min. games threshold, e.g. 10+, to avoid a 1-game 100% win rate topping the board) or by rank tier.

## 5. Slash Command Summary Table
| Command | Who can run | Cooldown |
|---|---|---|
| `/link` | anyone | none |
| `/unlink` | anyone (self only) | none |
| `/dotalast` | anyone | 1 per 10s per user (avoid hammering API) |
| `/dotaprofile` | anyone | 1 per 10s per user |
| `/hero` | anyone | none (served from cache) |
| `/lfg` | anyone | 1 per 60s per user |
| `/recap-channel set/disable` | Manage Server permission | none |
| `/recap-players` | anyone | none |
| `/recap-mentions` | Manage Server permission | none |

Use discord.py's built-in `app_commands.checks.cooldown` and `app_commands.default_permissions` for the above.

## 6. Auto Match Highlights — Full Detail

**Goal**: whenever a linked friend finishes a match, post a highlight embed to the server's configured channel automatically.

### 6.1 Setup commands
- `/recap-channel set channel:<#channel>` — admin-only (`Manage Server`). Upserts `(guild_id, channel_id)` into `recap_settings`.
- `/recap-channel disable` — sets `channel_id` to null for that guild; loop skips guilds with no channel set.
- `/recap-players` — lists linked members visible in the current guild (cross-reference `linked_players` with `guild.members`).
- `/recap-mentions on|off` — admin-only, toggles whether the player is @mentioned in the message content of their own highlight post.

### 6.2 Polling loop design
- **One global loop**, not one per guild/player: `@tasks.loop(minutes=2)` in `recap.py`, started in `bot.py`'s `on_ready` (guarded so it only starts once even if `on_ready` fires multiple times after a reconnect).
- Each tick:
  1. `SELECT * FROM linked_players`.
  2. For each player: `GET /players/{account_id}/matches?limit=1`.
  3. If the returned `match_id` differs from `last_seen_match_id` (and `last_seen_match_id` is not null): this is a new match. Add to a `newly_finished` list for this tick.
  4. Immediately `UPDATE linked_players SET last_seen_match_id = ? WHERE discord_user_id = ?` — do this **before** attempting to post, so a Discord API failure never causes a duplicate/loop.
  5. After scanning all players, group `newly_finished` entries by `match_id` (handles friends who queued together — see §6.5), then post one embed per unique match_id to every guild that has that match's players' recap channel configured.
- **Pacing**: `await asyncio.sleep(1)` between each player's request within a tick to stay well under 60 req/min. For >30 linked players, consider stretching the loop interval instead of tightening the sleep (e.g. move to `minutes=3`).
- **Monthly cap awareness**: OpenDota's free tier is 50,000 calls/month in addition to the 60/min limit. A 2-minute loop = 720 ticks/day = 21,600 ticks/month. With N players, that's `21,600 × N` calls just for the polling check (before match-detail fetches). At N=10 that's ~216,000/month — **over the free limit**. Mitigate by:
  - Increasing the loop interval to 5 minutes for servers with more than ~5 linked players (`21,600/2.5 ≈ 8,640 ticks/month × N` — still tight at higher N), and/or
  - Only polling players who have an active Steam/Dota session hint (not reliably available without more integration — skip for v1), and/or
  - Documenting this clearly so the user can decide, and optionally registering a free OpenDota API key later, which raises limits — leave a `OPENDOTA_API_KEY` env var as optional support even in v1 so this is a one-line fix later, not a rewrite.
- **Backoff on errors**: wrap each request in try/except; on a 429 (rate limited), stop the current tick early and log a warning rather than retrying immediately. On repeated failures (e.g. 5 consecutive ticks failing), log at ERROR level so it's visible in `docker logs` / Dokploy.

### 6.3 Cold start rule
On `/link`, set `last_seen_match_id` to the player's current most recent match_id **at link time** (fetch it as part of the link command), never null. This guarantees the very first poll after linking won't fire a highlight for a match that already happened before they linked.

### 6.4 Highlight embed contents
- **Author/title**: `{PersonaName} — {Victory/Defeat}` (embed color: green `#43B581` for win, red `#F04747` for loss)
- **Thumbnail**: hero icon — construct from the hero's internal name via `https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/heroes/{hero_short_name}.png` (short name comes from the cached `/heroes` response's `name` field, stripped of the `npc_dota_hero_` prefix)
- **Fields**:
  - `Hero`: hero display name
  - `K / D / A`: e.g. `12 / 3 / 8`
  - `Duration`: `MM:SS`
  - `Mode`: mapped from `game_mode`/`lobby_type` (e.g. "Ranked All Pick", "Turbo", "Unranked")
  - `Highlight` (optional, omit field entirely if none apply): pick the single most notable fact:
    1. Rampage (5 kills in one streak, if parsed data available) — highest priority
    2. Most kills in the match
    3. Highest net worth on their team
    4. First blood
  - `Full match`: link as a field or just put it in the embed's URL property (clicking the title opens it) → `https://www.opendota.com/matches/{match_id}`
- **Message content** (outside the embed): `<@discord_user_id>` only if `recap_mentions` is enabled for that guild; otherwise empty content, embed only.

### 6.5 Combined match handling
If `newly_finished` in a single tick contains 2+ linked players sharing the same `match_id`, post **one** embed titled `Match Result — {N} friends played together`, with one field block per friend (`{PersonaName}: {Hero}, {K}/{D}/{A}, {W/L}`), rather than N separate messages. This is common since friends often queue together.

### 6.6 Parsed vs unparsed data
Basic match data (hero, K/D/A, duration, win/loss) is available almost immediately after a match ends. Advanced stats needed for "Highlight" (kill streaks, net worth ranking) require the match to be **parsed** by OpenDota, which can take a few minutes and isn't guaranteed to happen automatically for a random unranked pub.
- v1 approach: attempt to read parsed fields; if missing, just omit the `Highlight` field — post the basic summary immediately regardless.
- v1.1 stretch: after posting, optionally call `POST /request/{match_id}` to request a parse, wait ~90s, then edit the message once if parsed data becomes available. Not required for launch.

### 6.7 Data model
```sql
CREATE TABLE linked_players (
    discord_user_id TEXT PRIMARY KEY,
    dota_account_id INTEGER NOT NULL,
    persona_name TEXT,
    last_seen_match_id INTEGER,
    linked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE recap_settings (
    guild_id TEXT PRIMARY KEY,
    channel_id TEXT,
    mentions_enabled BOOLEAN DEFAULT 1
);

CREATE TABLE hero_cache (
    hero_id INTEGER PRIMARY KEY,
    name TEXT,          -- internal name, e.g. npc_dota_hero_antimage
    display_name TEXT,  -- e.g. Anti-Mage
    img_short_name TEXT,
    roles TEXT,          -- JSON array
    cached_at TIMESTAMP
);
```
Note: `linked_players` only supports **one Discord account per Dota account and vice versa** in this schema (both are primary/unique). That's fine for this use case (one friend = one Dota account), but document it as a known constraint.

## 7. Static Reference Data
- **Rank tier mapping**: OpenDota's `rank_tier` is a 2-digit number: first digit = tier (1=Herald … 8=Immortal), second digit = star (1–5, ignored for Immortal). Hardcode the tier names: Herald, Guardian, Crusader, Archon, Legend, Ancient, Divine, Immortal. Immortal additionally has a `leaderboard_rank` field for a numeric rank if present.
- **Hero cache**: refresh `hero_cache` table once every 24h via a scheduled `tasks.loop(hours=24)`, and also populate it once on bot startup if the table is empty, so `/hero` works immediately after first deploy.

## 8. Project Structure
```
dota2-bot/
├── bot.py                    # entry point: creates Bot, loads cogs, starts background loops in on_ready
├── cogs/
│   ├── linking.py             # /link, /unlink
│   ├── matches.py              # /dotalast
│   ├── profile.py               # /dotaprofile
│   ├── heroes.py                 # /hero + hero cache refresh loop
│   ├── lfg.py                     # /lfg
│   └── recap.py                    # CORE: polling loop, /recap-channel, /recap-players, /recap-mentions
├── opendota_client.py          # async wrapper: get_player, get_player_matches, get_match, get_heroes, get_hero_stats — centralizes base URL, timeout, error handling, optional API key
├── db.py                        # aiosqlite setup, migrations (just CREATE TABLE IF NOT EXISTS on startup is fine at this scale), typed helper functions
├── utils.py                      # steamid64<->account_id conversion, rank_tier formatting, hero name fuzzy match/aliases, duration formatting
├── embeds.py                      # embed-building functions kept separate from command logic for testability
├── requirements.txt
├── Dockerfile
├── docker-compose.yml (optional, for local dev)
├── .env.example
└── README.md
```

## 9. Environment Variables
```
DISCORD_TOKEN=              # required
OPENDOTA_API_KEY=           # optional; raises rate limits if set later
DATABASE_PATH=./data/bot.db
RECAP_POLL_INTERVAL_MINUTES=2   # configurable so the user can tune it per §6.2 without a code change
LOG_LEVEL=INFO
```
The SQLite file should live on a mounted volume in Docker (`./data:/app/data`) so it survives redeploys — call this out explicitly in the Dockerfile/README, since Dokploy redeploys rebuild the container filesystem.

## 10. Error Handling & Resilience Requirements
- Every OpenDota call goes through `opendota_client.py`, which:
  - Sets a request timeout (e.g. 10s) so a hung request can't stall the polling loop or a command indefinitely.
  - Catches `httpx.HTTPStatusError`/timeouts and returns `None`/raises a small custom `OpenDotaError` rather than letting raw exceptions bubble into command handlers.
  - Logs 429s distinctly from other errors so rate-limit issues are easy to spot in logs.
- Slash command handlers wrap logic in try/except and reply with a user-friendly ephemeral error message on failure — never let a command silently fail or throw an unhandled exception the user just sees as "The application did not respond."
- The polling loop must **never crash and stop**: wrap the entire tick body in try/except, log the error, and continue to the next scheduled tick. An unhandled exception inside a `tasks.loop` body silently stops the loop forever unless caught — this is critical to get right.
- Discord API errors when posting (e.g. missing channel permissions after `/recap-channel set`) should be caught; if posting fails repeatedly for a guild, consider disabling that guild's recap automatically and logging a clear message telling them to re-run `/recap-channel set`.

## 11. Testing Expectations
- Add a small `tests/` folder with unit tests (pytest) for the pure-logic pieces that don't need Discord or network access:
  - `utils.py`: steamid64↔account_id conversion, rank tier formatting, hero alias/fuzzy matching, duration formatting
  - `embeds.py`: given a fake match/player dict, assert the embed has the expected fields (this catches formatting bugs without needing a live API)
- Mock `opendota_client` responses with `pytest-httpx` or simple fixture JSON files rather than hitting the real API in tests.
- Manual test checklist (put in README): link a real account, confirm `/dotalast` and `/dotaprofile` work, confirm a real match after linking triggers an auto-post within one polling interval, confirm two friends in the same match produce one combined post not two.

## 12. Deployment (Dokploy on Hetzner)
- Build type: Dockerfile (not Nixpacks) for full control.
- No ports need to be exposed — the bot only makes outbound connections (Discord gateway + OpenDota REST). If Dokploy's health check requires a port, either disable health checking for this app or add a trivial one-line `http.server`/`aiohttp` endpoint on a background thread that just returns 200, purely to satisfy the check.
- Mount a volume for `DATABASE_PATH` so linked accounts and match-tracking state survive redeploys.
- Set `Restart: unless-stopped` (or Dokploy's equivalent) so the container recovers automatically from crashes/host reboots.
- Set env vars (`DISCORD_TOKEN`, etc.) in Dokploy's environment tab, never baked into the image.

## 13. Non-Goals (v1)
- No paid OpenDota tier — free tier only, with the API key env var left available as an easy future upgrade.
- No web dashboard — Discord-only.
- No vanity Steam URL resolution (requires a separate Steam Web API key).
- No Albion Online integration (separate future spec).
- No multi-account-per-user support (one Dota account per Discord user).

## 14. Suggested Build Order
1. `db.py` + schema, `opendota_client.py`, `utils.py` — foundational, testable without Discord.
2. `/link`, `/unlink` (cogs/linking.py) — get the core data model working end-to-end.
3. `/dotalast`, `/dotaprofile` — validates the OpenDota client and embed building against real data.
4. `/hero` + hero cache loop.
5. **Auto highlight polling loop** (`cogs/recap.py`) — the headline feature, build last once the client/embeds/DB are proven solid.
6. `/lfg`.
7. Dockerize, deploy to Dokploy, do a real end-to-end test with actual matches.
8. Stretch: `/leaderboard`, parsed-match edit-in stat enrichment.

## 15. Reference Docs
- OpenDota API docs: https://docs.opendota.com
- OpenDota rate limits: free tier is 60 requests/minute and 50,000 requests/month without an API key
- discord.py docs: https://discordpy.readthedocs.io
- discord.py slash commands / app_commands: https://discordpy.readthedocs.io/en/stable/interactions/api.html
- discord.py background tasks (`tasks.loop`): https://discordpy.readthedocs.io/en/stable/ext/tasks/
