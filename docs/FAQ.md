# Sid's Competitive Rounds — FAQ

Canonical copy of the #scr-faq sheet. Posted to Discord channel `1159243585309384805`
via `pending_channel_posts` (migration 110). Since migration 338 a correction EDITS the
posted message in place instead of appending a new one: change a section here, then carry
the same text in a migration that bumps that row's `revision`.
`backend/tests/test_faq_surfaces.py` fails when this file and the migration disagree.

Each `## Message N` section below is one Discord message (must stay under 2000 chars).

IP Geolocation by DB-IP (https://db-ip.com), CC BY 4.0: the rough region kept for a banned
account (message 1) is read from DB-IP's file.

---

## Message 1 — Installing

**INSTALLING THE MOD**

**Option A — the installer (recommended)**
1. Grab `CompetitiveRoundsInstaller.exe` from the pinned post in #releases.
2. Close ROUNDS, run the installer. It finds your Steam ROUNDS install automatically and sets up BepInEx + the mod.
3. Launch ROUNDS. You'll see a consent prompt on first launch — the mod is online-only, so it needs a yes to track your matches.

**Option B — Thunderstore / r2modman**
1. Install "SidsCompetitiveRounds" through r2modman or the Thunderstore app (it pulls BepInEx automatically).
2. **Launch through the mod manager**, not plain Steam.
3. Updates come from the mod manager — it will NOT self-update like the installer version.

**Requirements**
- ROUNDS on Steam (current version 1.1.2), Windows. Mac isn't supported.
- **No other mods.** This is a competitive mod — if it detects any other plugin at launch it disables itself to keep matches fair. Uninstall other mods (or use a clean r2modman profile with only this mod).

Press **F5** in-game to open the competitive menu. That's the hub for everything: queue, stats, leaderboard, shop, settings.

**What the server may record at sign-in, for fair-play review:** what Steam reports about your account, namely whether your copy of ROUNDS is owned or borrowed through Steam Family Sharing (for a borrowed copy, a keyed one-way code of the lending account, never its id) and whether the account has a VAC ban or a game ban; and from your connection, keyed one-way codes of your internet address and of its network block (never the address itself), whether it is IPv4 or IPv6, and its connection class, such as VPN or hosting. With these go the times each was first and last seen, and on how many days a storage limit was reached. Each record is deleted no later than 90 days after it was last seen, and at once if you delete your account. For a banned account the server also records the rough region of its connection (country and state) and keeps these records until the ban has ended.

## Message 2 — Updating

**UPDATING**

- **Installer version:** the mod checks for updates when ROUNDS starts and applies them when the game **closes**. So if a new version just dropped: launch → quit → launch again and you're on it. The F5 menu shows your version + the latest in the top corner.
- **Thunderstore version:** update through r2modman/Thunderstore like any other mod.
- If your version is too old, the server refuses to talk to it and the mod tells you to update — nothing counts until you do.
- Not sure what version you're on? F5 — it's in the header. Compare with the pinned #releases post.

## Message 3 — "Why didn't my game count as ranked?"

**RANKED — HOW A GAME QUALIFIES**

A match records as **ranked** only when **both** players:
1. Have the mod installed and running, and
2. Have ranked enabled (F5 → Ranked tab → the Enable/Disable button).

Everything else records as **casual** (still tracked, no rating change). The mod shows a notice at match start when your opponent isn't ranked-capable, so you know before you invest 10 minutes.

- Games vs vanilla (unmodded) players can never be ranked.
- Ranked queue matches (F5 → Search Ranked) are always ranked — queueing is consent.
- Ranked plays as a **best-of-3 series** vs the same opponent. Ratings (Glicko-2) apply when the series completes.
- If a series gets interrupted (crash, disconnect), just rematch the same player — the series **resumes where it left off**, no matter how much later. Unfinished series never expire, so leaving mid-series can't save your rating.
- Leaving mid-series counts as a DC on your record; your leave % is visible on the leaderboard. Occasional crashes won't tank it, rage-quits will.

## Message 4 — Queue, 2v2, tournaments

**FINDING GAMES**

- **1v1 ranked queue:** F5 → Ranked tab → Search Ranked. When a match is found, both players have 90 seconds to click Ready — then the mod auto-connects you into a private room. Don't press Escape while it's loading; that cancels the connection (the mod recovers, but it costs time). If a ranked match could not be joined and the queue finds nobody, press **Leave Queue** once and join again.
- **2v2:** F5 → 2v2 tab. Two queues: **Search Random** (auto-balanced teams by rating) and **Find Custom Lobby** (you pick your team — grab 3 friends). 2v2 has its own rating and leaderboard.
- **1v2:** F5 → 1v2 tab. One solo against a duo — separate Solo and Duo leaderboards, and the solo can take an extra starting pick if the lobby enables it.
- **FFA:** F5 → FFA tab. 3-10 players, everyone for themselves — last one standing scores, first to **5** points wins by default (the host can set that target anywhere from 3 to 10), everyone picks cards at the same time. Own rating and leaderboard.
- Queue searches cap at **30 minutes** in every mode — you'll get an in-game notice if you hit it; just rejoin if you're still around.
- **Tournaments:** F5 → Tournaments. A sync (same-time) tournament runs weekly — sign up, vote a time, the bracket auto-connects your matches. An async tournament follows the bracket, not a calendar: the next one opens **2 days after the previous one finishes**, and if that one was cancelled (or never recorded a finish) only **24 hours** after it was created, so a bracket that failed to fill doesn't cost everyone a wait. Each round has a **7-day** deadline; coordinate with your opponent on Discord.
- **Playing a friend directly?** Private-room games between two modded, ranked-enabled players count as ranked automatically.

## Message 5 — Gold, shop, bets, achievements

**ECONOMY & COSMETICS**

- You earn **gold + XP** from every recorded match; ranked pays roughly double, winning pays more.
- **Shop (F5):** titles, trails, map color skins, nametag styles, body colors, cursors, effects — and community-made **character cosmetics** (faces, accessories), equipped in ROUNDS' own character editor (F8 or main-menu Characters).
- **Achievements (F5):** one-time challenges paying **100g** by default — the hardest pay 300g, 500g or 1000g; some unlock exclusive titles.
- **Betting:** you can bet gold on other players' live ranked series — in-game from the Leaderboard tab's live panel, or from Discord via the live-bet buttons the bot posts. Bets lock once game 1 reaches 2 points. If a series never finishes, stakes are refunded automatically: after 30 minutes when no game was ever reported, after 60 minutes when it stalls mid-series. Tournament series sit outside both clocks — a tournament bet settles on the bracket instead, and a forfeited or bye'd match refunds its stakes.
- **Link your Discord** with `/link` in the Discord server — connects your accounts for bet buttons, bug-report DMs, and server-booster gold perks.
- In-game chat: press **T** during a game. It bridges both ways with the #in-game-chat channel.

## Message 6 — Troubleshooting & bug reports

**WHEN SOMETHING BREAKS**

- **"Mod disabled: other mods detected"** — remove every other BepInEx plugin. Vanilla ROUNDS + this mod only.
- **F5 does nothing / menu button gone** — restart ROUNDS. If it keeps happening, file a bug report.
- **Queue found a match but nothing happened** — usually the other player didn't ready in time; you're re-queued automatically. If you get stuck alone in a room the mod warns you, then returns you to the menu on its own — 60s in 1v1, 90s in 2v2 and 1v2, 2 min in FFA, 6 min in a tournament room (the server gives your tournament opponent a longer grace). No penalty either way.
- **Leaderboard/stats look frozen** — the server may be restarting; check #announcements, give it a minute.
- **Game froze or crashed?** Relaunch and rejoin your opponent — the series resumes.

**Filing a bug report (please do!):**
F5 → Settings → **Report a Bug**. Describe what happened and **tick the "attach log" box** — the log is what makes bugs fixable. You can file up to 10/day. If your Discord is linked, you'll get a DM when your report gets a response. Reports are triaged regularly and fixes are called out in #releases notes.

If the game is in a weird state a report can't capture, ping @Sid in #bug-reports with a screenshot.
