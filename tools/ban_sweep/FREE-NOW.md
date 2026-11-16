# When the ban sweep's leave is free (BAN-R15, BAN-R18)

The room sweep (`GameStateWatcher.TickBanSweep`) leaves a room only on a
"banned" answer its own stay asked for at most 30 s ago, for an actor still in
the room, and only at a moment `BanRules.FreeNow` calls **free**: leaving then
costs this client's player nothing on the live server (no rating, gold, XP,
win, loss, disconnect count, departure, forfeit or held seat), from this
client's exit calls, from another client's call about the exit, or from the
server's own timers. At a moment that is not free the seat stays, plays and
reports as the shipped client does, shows one notice for the stay, and asks
again at the first free moment.

A state is free only where this file shows it free, line by line, for every
entry of the list below (B1); every other state is WAIT (B2, B5).

The inputs are this client's own state, plus these readings of the room:
- the room's name, read twice, each time only toward a verdict that holds a
  leave back: BanFfaRoom's `ffa_` mirror of the exit handler's own test (it
  can only make a room count as FFA, which is NEVER), and the `team_`/`ovt_`
  test in BanRoomKindNow (it can only make the kind Unknown, which is WAIT);
- `cr_tgid`, the room's game state (TeamHoldRules.KEY_TGID): present in any
  form, or unreadable, it can only hold a leave back (WAIT);
- `cr_ff`, the 2v2 room's marker, and this client's own team-hold pin, which
  is looked up by the room's name and written only from the server's team and
  1v2 answers for this client's own match (`TeamHoldNet.cs` 134,
  `TeamHoldReturn.cs` 176). Either one makes the kind Team, whose one free
  row (no game yet) rests on a fact that holds in every room: no game can
  start without this client's player body (see "Team rooms" below). In a
  room that is not a team room they can only turn the own-pick row to WAIT.

None of these readings is a test of a room name's form toward a free verdict
(lore #286).

Line numbers: client at the tip that carries this file, server
(`backend/api/main.py`, `backend/api/match_hold.py` and
`backend/api/tournaments.py` where named) at main 36e027bd.

## The rule

`plugin/BanRules.cs` 943-961, inputs from `plugin/GameStateWatcher.cs`
9492-9499:

| input | what it reads | client line |
|---|---|---|
| spectator | `RoomActors.LocalIsSpectator` | GameStateWatcher 9497 |
| ffa | FFA engine active, an FFA game started in the room, an FFA lobby or slot held, or the `ffa_` mirror of the exit handler's own test | GameStateWatcher 9613 |
| tournament | `IsTournamentMatch` | GameStateWatcher 9498 |
| kind | Team when the pin says team or 1v2 or the room carries `cr_ff`; Unknown when the name starts `team_` or `ovt_` without either; else Duel when the game's own `playersNeededToStart` is 2 (so the game scene is loaded), Unknown otherwise (`BanRules.RoomKindOf`, BanRules 903-908) | GameStateWatcher 9577 |
| room game | `cr_tgid`: absent (None), `{G}:s` (Started), `{G}:g` (Over), anything else or no readable properties (Unreadable) (`BanRules.ReadRoomGame`, BanRules 914-924) | GameStateWatcher 9597 |
| game running | a tracked game not yet over (`isTracking && !gameOverReported`), or vanilla's `battleOngoing` | GameStateWatcher 9538 |
| game scene loaded | `GM_ArmsRace.instance != null` | GameStateWatcher 9547 |
| own pick on | vanilla `CardChoice` is picking and its picker is this client's player (`pickrID == PlayerID` of the `IsMine` player; the picking client sets the picker to -1 when it picks) | GameStateWatcher 9557 |
| the stay | begun by this client's own join (`BeganByJoin`) and not while coming back to a held seat (`BeganReturning`, from `TeamHoldReturn.Returning`); the game over and the game scene seen during it (`ObserveGameOver`, `ObserveScene`) | BanRules 1000-1003, 1040-1051; GameStateWatcher 9449-9462, 9492-9493 |

| verdict | when | BanRules line |
|---|---|---|
| FREE | spectator, any state | 946 |
| NEVER | FFA room or tournament match, any state | 947 |
| WAIT | no stay; a stay the poll found without a join; a stay begun while coming back to a held seat | 948 |
| WAIT | `cr_tgid` present in any form, or unreadable; a game running | 949 |
| FREE | Duel: the own opening pick, no game over seen in the stay | 953-954 |
| FREE | Duel: the own opening pick, from 3 s (`SettleSeconds`) after the game over the stay saw | 953-954 |
| WAIT | Duel: every other state (the scene loaded before the own pick, the victory screen, the rematch prompt, another player's pick, the own pick made, the first 3 s after a game over); before the game scene loads the kind is not Duel | 953-954 |
| WAIT | Team: the own opening pick, the first game's and every next game's (BAN-R18) | 956 |
| FREE | Team: no game yet: no game over and no game scene seen in the stay, the scene not loaded now (and, from the rows above, `cr_tgid` absent and the stay begun by the join) | 957 |
| WAIT | Team: every other state | 957 |
| WAIT | any other kind: Unknown, or a kind added later (the switch's default) | 958-959 |

## B1: every way something is recorded against a player who left

Made from the server side. The route manifest the tests pin,
`backend/tests/route_manifest_net_seat.json`, lists 430 routes. A scan of
every handler for writes kept each route whose handler writes a row that
names a player other than the caller or that is keyed by a room (76 routes);
`/api/v1/match/game/start` was added by hand, as the scan missed its writes
in `match_hold.py`. That is 77 routes, each handler read, plus the background
passes of 4 loops. The review and pack loops touch no room.

| entry | what it can record | who calls it, and the client gate | server line |
|---|---|---|---|
| hold family (8): `/api/v1/match/game/start`, `/api/v1/match/hold/open`, `beat`, `bind`, `claim`, `entered`, `end`, `mine` | a held seat for a departed fighter, with its points (open); the room's game G (game/start); the caller's own presence (beat); the others act on a hold that open made, for the caller | game/start: the master of a flagged room at DoStartGame's prefix (`TeamHoldWriter.cs` 76, `TeamHoldPatches.cs` 312). open: another client's `TeamHold.Classify` at the departure (`TeamHoldWriter.cs` 208-209), through `HoldGate` (`TeamHoldRules.cs` 205-212: a pin with the hold flag, mode team or 1v2, not a spectator, `cr_tgid` showing a started game) | game/start `match_hold.py` 413; open 855-984: refuses an unflagged series (734) and every mode but team and 1v2 (235); needs the room's game (726-728) and the held player's own presence (950-952); the hold row 954-956 |
| `/api/v1/report-disconnect`, `/api/v1/matches/casual-dc` | a ranked disconnect against the opponent; a casual disconnect | the remaining fighter's client, `GameStateWatcher` 4460 and 4513, under 4366 (`inRoom && isTracking && !gameOverReported`) and, for ranked, 4445-4446 | main 21348-21412 (relies on the client's gate, 21360-21363; spends the pair's grant at 21791, grants from 1354); 21901-22110 |
| `/api/v1/team/series/{id}/report-dc` | `dc_incomplete`, the lead forfeit | `ExecuteDcPlan` (`Plugin.cs` 5125) under `BuildDcPlan`: a 2v2 room, not 1v2 or FFA (5141-5142), not a spectator (5143), `IsInMatch`, that is `isTracking` (5161); the fallback report (`RoomActors.cs` 1872) | main 52196-52597 |
| results (4): `/api/v1/matches`, `/team/matches`, `/ovt/matches`, `/ffa/matches` | a game's result for every player in it | `OnGameOver` (`GameStateWatcher` 6081: `isTracking && !gameOverReported`) for the first three (6710, 6640, 6559); the FFA engine's report (7601) in an FFA room | main 9509, 70411, 54833, 66761 |
| live points (3): series, team series, FFA lobby | the live score the disconnect paths read | `MaybeSendLivePoints` (`GameStateWatcher` 5457: `isTracking`); the FFA engine | main 39148, 39273, 40186 |
| series lifecycle (6): `/api/v1/series/preflight`, `GET /api/v1/series/active`, `/team/series/continuation`, `/ovt/series/continuation`, `/team/series/{id}/spawn-confirm`, `GET /team/series/{id}/state` | the pair's series shell; the prune's abandonment and refund; a fresh series for the next game; the caller's own spawn; the team assembly's cancel; a legacy paused series' lapse | preflight from `PollRoomState` (`GameStateWatcher` 4252, 4358); continuation from `OnMatchStarted` (5866, 5875) with 4 or 3 active fighters (6920, 6970); spawn-confirm from `Plugin.cs` 2457 | main 38917; 38381 (the prune, 38387: modes 1 and 2 at 38124-38130 abandon and refund only, 38324-38330, 38369-38373); 52777; 54148; 50576; 50817 (`assembly_timeout` 50886-50912, the legacy `dc_paused` lapse 50927-50931) |
| queues and lobbies (12): ranked queue join, poll and ready; team queue join, leave and poll; 1v2 queue leave and poll; team and 1v2 lobby start and leave | the caller's queue rows; the series shell keyed by the room they mint; a 1v2 sitting's cancel | the caller's own matchmaking, before the room | main 19346, 20108, 20805, 49061, 49187, 49376 (the resume arm 49936-49950 takes only a series a report-dc flagged), 53517 (`assembly_timeout` 53593), 53695 (`sitting_abandoned` 53876-53911), 58944, 58923, 59183, 59171 |
| FFA (11): lobby create, settings, start, kick, assembly, connect, release, readmit, readmit offer, queue poll, and the FFA leave `/api/v1/ffa/queue/leave` | the FFA leave records a departure | the exit handler's `ffa_` branch (`GameStateWatcher` 4007-4014) and the FFA engine | main 60439-60865 (60660-60670, 60736-60801; before the start, the startup window and the `start_granted_at` gate 63041-63045) |
| `/api/v1/spectate/participant-attest` | the room's roster for spectating | `TickSpectateAttest` (`GameStateWatcher` 1763) | main 74584-74808 |
| tournament (5 routes and the no-show pass): play-now, forfeit, force-start-vote, unsignup, the internal check-in answer | the caller's own entry; the pass forfeits a seat by the ready deadline | the caller's own; the pass is a timer | `tournaments.py` 5104, 5149, 5044, 4786, main 43814; the pass `tournament_tick` (3696), `_apply_no_show_forfeits` (4408-4447), `_resolve_overdue_match` (4080-4407) |
| bets (9): game, Discord, lobby, FFA and team bets, and the lobby bet cancel | a bet that names a series or lobby | the bettor's own | main 40339, 40294, 70189, 70222, 70158, 69279, 69933, 70088, 40575 |
| caller-own (8): shop purchase, pack open (two routes), achievement unlock, i18n review, the ranked toggle, the data delete, the booster grant | the caller's own rows (the booster grant: the named booster's) | the caller's own | main 36838, 30710, 33002, 46125, 26718, 15787, 44587, 20015 |
| admin (7): FFA seat repair, achievement grant, record exclusion, series reversal (1v1 and team), team rating rebuild, team series resolve | an admin's correction | an admin by hand | main 64748, 48444, 14914, 48526, 51623, 51717, 51386 |
| `queue_cleanup_loop` | stale ranked queue rows; `hold_sweep` closes holds; the report-window janitor settles a flagged series' journaled reports; the 1v2 `janitor_dead_lock`; `series_abandoned`; the 1v2 horizon arm; the FFA janitor and dispersed close | a timer | main 5119; 5178 (`match_hold.py` 1100); 54738 (a window opens only for a series with `hold_v2`, 54621-54628); 5248-5286; 5302-5326; 4996; 5533-5542 |
| `team_queue_cleanup_loop` | `stale_queue_rows`, `rowless_husk`: cancels | a timer | main 3999; 4072-4074; 4141-4143 |
| `team_dc_fallback_sweep_loop` | `dc_incomplete` for a series with a fallback report | a timer | main 4563; needs `dc_fallback_at` (4426-4441), set only by the fallback report-dc (`RoomActors.cs` 1872); the write 4536-4540 |
| `tournament_tick` | the no-show pass above | a timer | `tournaments.py` 3624 |

## B2: the line that keeps each entry from recording, per free row

The free rows are the Duel own pick (the first game's, and the next game's
from 3 s after the game over), the Team no-game row, and the spectator. Each
entry is kept from recording at the leave and after it, whatever the others
do next, so on both sides of a game start.

### Duel rooms (ranked 1v1, 1v1 by room code, casual rooms): the own opening pick

No client tracks a game at the leave or after it. At the leave, every other
client is inside vanilla's `CardChoice.DoPick` for this client's player,
waiting for its `RPCA_DonePicking`; tracking starts only at the "MOVE PLAYERS
END" hook (`GameStateWatcher` 8787-8818) or the score edge (5090-5098), both
after the opening picks, and each client's last game over cleared it (6897).
After the leave, the departed picker never sends `RPCA_DonePicking`, and
vanilla ends the room for the others (`NetworkConnectionHandler.OnPlayerLeftRoom`
-> `DoDisconnect`, left to run for a fighter by `SpectatorPatches.cs` 723 and
by the hold patch, `TeamHoldPatches.cs` 342, as `Classify` is false in an
unflagged room, `TeamHoldWriter.cs` 208). For the next game's pick, every
other client has already passed its own game over: it is in the next game's
`DoPick`.

| entry | the line that keeps it from recording |
|---|---|
| hold family | no hold in these rooms (B7 below) |
| report-disconnect, casual-dc | `GameStateWatcher` 4366 needs the other client tracking: not at the leave, not after it (above) |
| team report-dc | `IsInMatch` (`Plugin.cs` 5161), the same tracking |
| results | `OnGameOver` returns without a tracked game (`GameStateWatcher` 6081) |
| live points | `MaybeSendLivePoints` returns without a tracked game (5457) |
| series lifecycle | preflight records the pair's series and nothing for a player; the prune abandons a ranked series with no match after 30 min (mode 1) and leaves an undecided one active, refunding its bets (mode 2): main 38124-38130, 38324-38330, 38369-38373; ratings move only when a series completes. The team and 1v2 routes act on team and 1v2 series only |
| queues and lobbies | done before the room; nothing for a player's record |
| FFA | the row needs `ffa` false (`BanRules` 947): no FFA engine, lobby, slot or `ffa_` room, so the exit sends no FFA leave (`GameStateWatcher` 4007) |
| participant-attest | a roster for spectating; no result |
| tournament | the row needs `tournament` false (947); the pass reads the seats' `ready_at` heartbeats (`tournaments.py` 4185-4186), which fire whenever ROUNDS is open (4305-4306), so leaving another room changes nothing it reads |
| bets | refunded with the series (main 38324-38330) |
| caller-own, admin | the caller's own rows; an admin by hand |
| loops | `hold_sweep` needs a hold; the report-window janitor needs a `hold_v2` series (main 54621-54628); the team, 1v2 and FFA passes act on those series and lobbies only; the fallback sweep needs a fallback report (4426-4441); the tournament tick as above |

### Team rooms (team 2v2, 1v2): no game yet

No game of the room can start with this client in it. The game starts when
the player bodies reach `playersNeededToStart` (4 in a 2v2 room, 3 in a 1v2
room: `Plugin.cs` 4155-4179), this client's body is made only in its own game
scene, and the row needs that scene never seen in the stay and not loaded now
(`BanRules` 957); the leave is taken in the same tick (`GameStateWatcher`
9508, `LeaveRoomForBan`), and after it this client is not in the room to make
a body. If this client is the master, its own `DoStartGame` runs in its game
scene, so the stay has seen the scene. The same holds in any room the kind
calls Team, so a wrong `cr_ff` or pin cannot show a costly state free.

| entry | the line that keeps it from recording |
|---|---|
| hold family | no game/start names this client and `cr_tgid` is absent (`BanRules` 949); `HoldGate` needs a started game in `cr_tgid` (`TeamHoldRules.cs` 212), so `Classify` is false at the departure and no open is sent; the server's open needs the room's game (`match_hold.py` 726-728). The departure is not held, so vanilla's teardown runs (`TeamHoldPatches.cs` 342: `Classify` false; `HoldsAnother` false with no hold or cut in the room, `TeamHoldWriter.cs` 270-276) |
| team report-dc | `IsInMatch` (`Plugin.cs` 5161): no client tracks a game that has not started; 1v2 has no disconnect plan (5142) |
| report-disconnect, casual-dc | `GameStateWatcher` 4366, the same tracking |
| results, live points | `GameStateWatcher` 6081, 5457 |
| series lifecycle | the departed player sends no spawn confirmation, and a 2v2 series short of 4 is cancelled by `assembly_timeout` (main 50886-50912), with a bet reconcile only; continuation runs only at `OnMatchStarted` (5866, 5875); the state route's legacy lapse needs `dc_paused` (50927-50931), which no new disconnect enters; preflight is for ranked 1v1 |
| queues and lobbies | the resume arm needs a report-dc's `dc_manual_pending` (main 49936-49950); the 1v2 `assembly_timeout` (53593) and `sitting_abandoned` (53876-53911) cancel with no player result |
| FFA, participant-attest, tournament, bets, caller-own, admin | as for Duel rooms |
| loops | `stale_queue_rows` (main 4072-4074) and `rowless_husk` (4141-4143) cancel; `janitor_dead_lock` cancels a zero-game sitting with no live member (5278-5281); `series_abandoned` cancels the series shell (5310-5314); the 1v2 horizon arm voids (4996); the fallback sweep needs a fallback report (4426-4441); `hold_sweep` needs a hold; the report-window janitor needs a journaled report of a started game |

### Spectating (A6)

| state | verdict | the exit | server |
|---|---|---|---|
| any | FREE (`BanRules` 946) | `SpectatorSync.LeaveToMenu` (`SpectatorSync.cs` 817), which sends `SpectateLeaveNotify` (825; `ApiClient.cs` 28861-28870): POST `/api/v1/spectate/leave` (75895) for the spectator's own session; a spectator does not send `spectate/close` (`GameStateWatcher` 3980) | a spectator's departure opens no hold (`TeamHoldRules.cs` 208), starts no disconnect plan (`Plugin.cs` 5143) and no vanilla room end (`SpectatorPatches.cs` 725-726); the 1v1 report watches the opponent fighter, and a spectator is none |

The sweep runs for spectators: `Poll` calls `TickBanSweep` (`GameStateWatcher`
1432) before the spectator branch returns (1439).

## B7: no hold can open in the 1v1 kinds and casual rooms

`cr_tgid` is published only by `TeamHoldWriter.OnGameStart` and `OnGameOver`,
each of which returns unless the room is flagged and this client is its
master (`TeamHoldWriter.cs` 76, 115). Flagged needs this client's pin for the
room with the hold flag and mode team or 1v2 (`TeamHoldRules.cs` 81-85), and
pins are written only from the server's team and 1v2 answers that name the
room (`TeamHoldNet.cs` 134, `TeamHoldReturn.cs` 176). The other clients' hold
gate needs the same pin (205-207). The server refuses an open for a series
without `hold_v2` and that room (`match_hold.py` 734) and for every mode but
team and 1v2 (235). So in a ranked 1v1, a 1v1 by room code and a casual room
nobody publishes `cr_tgid`, no client sends an open, and the server would
refuse one.

## Rows by room kind (fighter)

| room kind | state | verdict | the exit | server, main.py |
|---|---|---|---|---|
| ranked 1v1 | the own opening pick of the first game the stay sees | FREE | the not-tracking exit below | a series with no match is abandoned and its bets refunded after 30 min (`_prune_stale_series` mode 1: 38124-38127 and the selection 38164-38174; the write at 38369-38373) |
| ranked 1v1 | the own opening pick of the next game (the rematch is confirmed for every seat by `PopUpHandler_StartPicking_Competitive_Patch`, `Plugin.cs` 7943) | FREE | same | an undecided mid-BO3 stays active with no player record and reattaches if the pair plays again; bets refunded after 60 min (mode 2: 38128-38130 and the selection 38175-38191; the refund at 38324-38330); ratings move only when a series completes |
| 1v1 by room code | the own opening pick (after a game over, once both players answered the vanilla rematch prompt) | FREE | same | a rated game's series as for ranked 1v1; nothing for an unrated game |
| base-game quick match, other casual rooms | the own opening pick | FREE | same | nothing is recorded for a casual room |
| team 2v2 | no game yet (as in the rule) | FREE | same | a series short of 4 spawn confirmations is cancelled by `assembly_timeout` (50886-50912) or the stale-queue sweep (4071-4083) |
| 1v2 | no game yet (as in the rule) | FREE | same | a zero-game sitting with no live member is cancelled (`janitor_dead_lock`, 5248-5286) |
| team 2v2, 1v2 | the own opening pick, the first game's and every next game's | WAIT | none: stay, play, report as shipped; one notice for the stay | - |
| team 2v2, 1v2 | any state once the room's first game has started | WAIT | none (the residual below) | - |
| any of the above | a game running; `cr_tgid` present or unreadable; a stay the poll found; a stay begun while coming back to a held seat; a kind not shown | WAIT | none | - |
| 1v1 kinds, casual rooms | before the game scene loads; the scene loaded before the own pick; the victory screen and rematch prompt; another player's pick; the own pick made; the first 3 s after a game over | WAIT | none | - |
| FFA | any state | NEVER | none; the stay's other notice | once a game has started the exit sends the FFA leave with an in-room cause (`GameStateWatcher` 4014), a recorded departure (60660-60670, 60736-60801); before the start, the startup window and the `start_granted_at` gate (63041-63045) can count one too |
| tournament match | any state | NEVER | none; the stay's other notice | at the ready deadline the no-show pass (`_apply_no_show_forfeits`, `tournaments.py` 4408-4447) settles the match in `_resolve_overdue_match` (4080-4407): when exactly one seat is banned the other seat wins by forfeit whatever its heartbeat (4111-4144); otherwise the no-show arbitration decides it (4302-4402; an async match by the deadline alone), so a seat that left a room it could have played in can lose the match. The verdict does not read which actor holds a seat, so no tournament state is shown free |

**The not-tracking exit.** The room-exit handler (`GameStateWatcher`
3784-4075): the tracked-game branches at 3793 and 3841 need
`isTracking && !gameOverReported` and do not run; what runs is
`SpectateClose` (3982, the room leaves the spectate list), `OnRoomExitPolled`
(3994, local state), the tournament context (3997) and the `ovt_` slot
(4002-4006) cleared locally, and the local resets. The `ffa_` branch
(4007-4014) does not run, as the row needs `ffa` false. Nothing in it records
a result.

**Who ends the room for the others.** In a 1v1 kind or a casual room, vanilla
does (`NetworkConnectionHandler.OnPlayerLeftRoom` -> `DoDisconnect`), left to
run for a fighter's departure by `SpectatorPatches.cs` 723 and by the hold
patch (`TeamHoldPatches.cs` 342, `Classify` false in an unflagged room,
`TeamHoldWriter.cs` 208). In a team room with no game yet, vanilla does too:
the departure is not held (`HoldGate` needs a started game, `TeamHoldRules.cs`
212). In a team room whose game has started, a held departure skips vanilla's
teardown (`TeamHoldPatches.cs` 342) and the others wait on the hold; no such
state is free.

## The residual (B6)

In a team 2v2 or 1v2 room that has started its first game, this client's
player is not moved by the sweep until the room ends; the seat stays, plays
and reports as shipped and shows the stay's notice. A leave of such a room at
no cost needs the server (a leave that the server itself checks against the
ban and records as no departure). That is a follow-up item. Do not build it.

## What every FREE row shares with any exit in that state

The mode's queue lease is not released by the exit: it lapses 15 min after its
last renewal (`LEASE_TTL_ASSEMBLY`, `LEASE_TTL_INGAME`, 16812-16818), and
`/api/v1/queues/escape` (19502) frees it at once. The shipped client's exit in
the same state leaves the same lease.

## The opponent check (A4, A5)

`ApiClient.CheckOpponentRanked` leaves on a banned opponent at the moment the
opponent's id resolves in a 1v1 room and on its 5 s retries
(`GameStateWatcher` 4277-4310), which can be inside a running game. That moment
is not always free; it is BAN-R15's residual 3, kept as main has it. The
request is shared through `ApiClient.ModCheckAsk`, and the leave and its
notice run only when (`BanRules.OpponentCheckActs`, BAN-R19) the stay on at
the landing is the stay that was on at the ask, by its sequence number (an ask
made with no stay on never leaves); the answer was requested at or after that
stay's begin, so a shared request sent in an earlier stay, which the check
joined, moves nothing (A3); it is Fresh at the landing (asked at most 30 s
before, and inside the `ban_seconds_left` it carries); and the opponent is
still among the room's others. These are the sweep's terms for a leave without
its free moment, except that the check reads "banned" with its shipped reader.
An answer the check does not act on does not move the seat; the sweep's own
asks in the stay decide. What the check hands its caller is main's either way.

## Limits

- After a game over, a free moment in a 1v1 kind or a casual room comes only
  with the next game's opening pick. If no next game starts (a vanilla rematch
  prompt left unanswered), the seat stays until the room ends; the notice's
  "when this game is over" holds for every room that plays on.
- In a team or 1v2 room, the only free moment is before the first game; after
  it the seat stays until the room ends (the residual above).
- The sweep checks every 2 s, and every 0.25 s while a leave is deferred; a
  pick made faster than the check and the answer's round trip is missed, and
  the next game's pick is the next chance.
- The free test reads vanilla's picker. A path that picks for the local player
  without vanilla's `CardChoice` picker would not be seen; none is in this tree
  (`TeamHoldPick` ends only an absent slot's pick).
