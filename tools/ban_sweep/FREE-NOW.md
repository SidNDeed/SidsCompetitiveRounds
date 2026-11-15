# When the ban sweep's leave is free (BAN-R15)

The room sweep (`GameStateWatcher.TickBanSweep`) leaves a room only on a
"banned" answer its own stay asked for at most 30 s ago, for an actor still in
the room, and only at a moment `BanRules.FreeNow` calls **free**: leaving then
costs this client's player nothing on the live server (no rating, gold, XP,
win, loss, disconnect count or departure), from this client's exit calls or
from another client's report about the exit. At a moment that is not free the
seat stays, plays and reports as the shipped client does, shows one notice for
the stay, and asks again at the first free moment.

Every input is this client's own state; none is the room's name (lore #286).
Line numbers: client at the tip that carries this file, server
(`backend/api/main.py`, and `backend/api/tournaments.py` where named) at
main 36e027bd.

## The rule

`plugin/BanRules.cs` 817-827, inputs from `plugin/GameStateWatcher.cs`
9483-9484:

| input | what it reads | client line |
|---|---|---|
| spectator | `RoomActors.LocalIsSpectator` | GameStateWatcher 9482 |
| ffa | FFA engine active, an FFA game started in the room, an FFA lobby or slot held, or the `ffa_` mirror of the exit handler's own test (it can only make a room count as FFA) | GameStateWatcher 9563-9576 |
| tournament | `IsTournamentMatch` | GameStateWatcher 9483 |
| game running | a tracked game not yet over (`isTracking && !gameOverReported`), or vanilla's `battleOngoing` | GameStateWatcher 9524-9529 |
| game scene loaded | `GM_ArmsRace.instance != null` | GameStateWatcher 9533-9536 |
| own pick on | vanilla `CardChoice` is picking and its picker is this client's player (`pickrID == PlayerID` of the `IsMine` player; the picking client sets the picker to -1 when it picks) | GameStateWatcher 9543-9557 |
| game over seen | the rise of `gameOverReported` during the stay (`SweepStay.ObserveGameOver`) | BanRules 871-875, GameStateWatcher 9478 |

| verdict | when | BanRules line |
|---|---|---|
| FREE | spectator, any state | 820 |
| NEVER | FFA room or tournament match, any state | 821 |
| WAIT | a game running | 822 |
| FREE | own opening pick on, no game over seen in the stay | 824-825 |
| FREE | own opening pick on, from 3 s (`SettleSeconds`) after the game over the stay saw | 824-825 |
| FREE | no game over seen in the stay and the game scene not loaded | 826 |
| WAIT | anything else (scene loaded before the own pick, the victory screen, the rematch prompt, another player's pick, the own pick already made) | 826 |

## Why each FREE row costs nothing

**No other client can start a game without this one.** Before this client's
game scene loads, no game starts: vanilla starts one only when the player
bodies in the room reach the room's player count (`GM_ArmsRace.PlayerJoined`,
`playersNeededToStart`), and this client's body is made in its game scene.
While this client's own pick is on, every other client is inside
vanilla's `CardChoice.DoPick` for this client's player, waiting for its
`RPCA_DonePicking`; a departed picker never sends it. So in every FREE row the
other clients are not tracking a game when the leave reaches them, and stay so.

**The exit sends what the shipped client sends for a fighter that is not in a
tracked game.** The room-exit handler (`GameStateWatcher` 3784-4075): the
tracked-game branches at 3793 and 3841 need `isTracking && !gameOverReported`
and do not run; what runs is `SpectateClose` (3982, the room leaves the
spectate list), `OnRoomExitPolled` (3994, local state), the tournament context
(3997) and the `ovt_` slot (4002-4006) cleared locally, and the local resets. Nothing
in it records a result.

**No other client reports the exit.** The 1v1 opponent-left report needs
`inRoom && isTracking && !gameOverReported` (`GameStateWatcher` 4366); the
team and 1v2 report needs `IsInMatch`, that is `isTracking` (`Plugin.cs`
5158). Each client clears `isTracking` at its own game over (`GameStateWatcher`
6897) and sets it again only when the next game's players move in (the
"MOVE PLAYERS END" hook, after the opening picks). Vanilla then ends the room
for the others (`NetworkConnectionHandler.OnPlayerLeftRoom` -> `DoDisconnect`,
left to run for a fighter's departure outside FFA by
`SpectatorPatches.cs` 691), and their exits are the same not-tracking exits.

## Rows by room kind (fighter)

| room kind | state | verdict | the exit | server, main.py |
|---|---|---|---|---|
| ranked 1v1 | no game yet, scene not loaded; or the own opening pick | FREE | the not-tracking exit above | a series with no match is abandoned and its bets refunded after 30 min (`_prune_stale_series` mode 1: 38124-38127 and the selection 38164-38174; the write at 38369-38373) |
| ranked 1v1 | the own opening pick of the next game (the rematch is confirmed for every seat by `PopUpHandler_StartPicking_Competitive_Patch`, `Plugin.cs` 7940) | FREE | same | an undecided mid-BO3 stays active with no player record and reattaches if the pair plays again; bets refunded after 60 min (mode 2: 38128-38130 and the selection 38175-38191; the refund at 38324-38330); ratings move only when a series completes |
| 1v1 by room code | no game yet, scene not loaded; or the own opening pick (after a game over, once both players answered the vanilla rematch prompt) | FREE | same | a rated game's series as for ranked 1v1 (modes 1 and 2 above); nothing for an unrated game |
| team 2v2 | no game yet, scene not loaded; or the own opening pick | FREE | same | a series short of 4 spawn confirmations is cancelled by `assembly_timeout` (50886-50912) or the stale-queue sweep (4071-4083) |
| team 2v2 | the own opening pick of the next game | FREE | same | no DC report is filed, so no `report-dc` path (dc_incomplete, lead forfeit) runs; ratings move only at series completion |
| 1v2 | no game yet, scene not loaded; or the own opening pick | FREE | same | a zero-game sitting with no live member is cancelled (`janitor_dead_lock`, 5248-5286) |
| 1v2 | the own opening pick of the next game | FREE | same | the sitting is closed as `sitting_abandoned` (53876-53911) or as `series_abandoned` by the 24 h abandoned mid-series sweep (5302-5326): match rows stay, the series shell is cancelled, no series bonus to either side |
| base-game quick match, other casual rooms | no game yet, scene not loaded; or the own opening pick | FREE | same | nothing is recorded for a casual room |
| any of the above | a game running (a tracked game, or a battle) | WAIT | none: stay, play, report as shipped; one notice for the stay | - |
| any of the above | scene loaded before the own pick; the victory screen and rematch prompt; another player's pick; the own pick made | WAIT | none | - |
| FFA | any state | NEVER | none; the stay's other notice | once a game has started the exit sends the FFA leave with an in-room cause (`GameStateWatcher` 4035), a recorded departure (60660-60670, 60736-60801); before the start, the startup window and the `start_granted_at` gate (63041-63045) can count one too |
| tournament match | any state | NEVER | none; the stay's other notice | at the ready deadline the no-show pass (`_apply_no_show_forfeits`, `tournaments.py` 4408-4447) settles the match in `_resolve_overdue_match` (4080-4407): when exactly one seat is banned the other seat wins by forfeit whatever its heartbeat (4111-4144); otherwise the no-show arbitration decides it (4302-4402; an async match by the deadline alone), so a seat that left a room it could have played in can lose the match. The verdict does not read which actor holds a seat, so no tournament state is shown free |

## Spectating (A6)

| state | verdict | the exit | server |
|---|---|---|---|
| any | FREE (`BanRules` 820) | `SpectatorSync.LeaveToMenu` (`SpectatorSync.cs` 817), which sends `SpectateLeaveNotify` (825; `ApiClient.cs` 28844-28853): POST `/api/v1/spectate/leave` (75895) for the spectator's own session; a spectator does not send `spectate/close` (`GameStateWatcher` 3980) | a spectator's departure starts no DC report (`Plugin.cs` 5140) and no vanilla room end (`SpectatorPatches.cs` 691) |

The sweep runs for spectators: `Poll` calls `TickBanSweep` (`GameStateWatcher`
1432) before the spectator branch returns (1439).

## What every FREE row shares with any exit in that state

The mode's queue lease is not released by the exit: it lapses 15 min after its
last renewal (`LEASE_TTL_ASSEMBLY`, `LEASE_TTL_INGAME`, 16812-16818), and
`/api/v1/queues/escape` (19502) frees it at once. The shipped client's exit in
the same state leaves the same lease.

## The opponent check (A5)

`ApiClient.CheckOpponentRanked` leaves on a banned opponent at the moment the
opponent's id resolves in a 1v1 room and on its 5 s retries
(`GameStateWatcher` 4277-4299), which can be inside a running game. That moment
is not always free; it is BAN-R15's residual 3, kept as main has it (only the
request is shared, through `ApiClient.ModCheckAsk`).

## Limits

- After a game over, a free moment comes only with the next game's opening
  pick. If no next game starts (a vanilla rematch prompt left unanswered), the
  seat stays until the room ends; the notice's "when this game is over" holds
  for every room that plays on.
- The sweep checks every 2 s, and every 0.25 s while a leave is deferred; a
  pick made faster than the check and the answer's round trip is missed, and
  the next game's pick is the next chance.
- The free test reads vanilla's picker. A path that picks for the local player
  without vanilla's `CardChoice` picker would not be seen; none is in this tree
  (`TeamHoldPick` ends only an absent slot's pick).
