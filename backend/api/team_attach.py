"""Ties each stored team record to its ranked 2v2 or FFA game, has the game
judged pair by pair, and keeps count of the records that are not there.

One call of the evidence worker (worker_step), after the 1v1 passes and the day
pass of these modes. Four steps, each with its own transactions:

  purge   records tied to no game after GAME_DAYS, the lists of tied records
          after the 1v1 term, game rows after a year.
  open    one row in team_evidence_games per ranked, valid game that ended at
          least the ready lag and at most GAME_DAYS ago. The same statement
          stores each player's mod_version, mod_seen_at and last_seen as last
          seen by the server at that time.
  attach  the records of a game (which ones: fits_ffa, fits_2v2), one
          transaction per game. A record that has a game keeps it: every
          statement that ties one asks for match_id IS NULL, and none clears it.
  judge   the games whose records, rule set, rule list or judging code changed.
          Read in one transaction, judged by team_pairs in a thread with no
          transaction open, stored in a second one that locks the game's row and
          drops the answer when the records moved meanwhile.

Which rules may judge these games is the list in rule_pair. Without a row of the
loaded revision, or without a revision, nothing is judged. A finding goes into
seat_evidence_findings (domain 'mode', scope 'game', key
`pair <mode>|<game id>|<kind>|<player>`), and nothing here posts one.

A game that was made invalid is not judged. The findings it has stay stored; the
reader leaves them out by the game's own columns.

A missing record is counted by its cause (missing_cause) and is never a finding.
A cause is a word only where stored data proves it. A record that was never sent
and one that was lost on the way leave the same data, so both read `not_known`.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re

from sqlalchemy import text

import card_evidence as cev
import combat_evidence as cbev
import identity_clock_evidence as ice
import mode_evidence as me
import rule_pair
import seat_evidence as se
import team_evidence as te
import team_pairs as tp

# How far apart two players' start times of ONE 2v2 game may lie, in seconds.
# None: only the reporter's own record is tied to a 2v2 game.
# All seats of one game open their record at its first fight; a seat that comes back
# to a running game opens one at that moment. Between any moment of a game and the first fight of the next one
# every player picks a card, which takes longer than this. So a record that was
# opened in one game is never this near to another game's start. A wider window
# would tie a returned player's record to the next game of the room.
START_APART_S = 5
GAME_DAYS = 14                 # a record not tied by then is deleted, and no game is opened later
LATE_WAIT_DAYS = 7             # the client deletes a queued record after seven days
LIST_DAYS = se.LIST_RETENTION_DAYS
ROW_DAYS = se.FINDING_RETENTION_DAYS

STEP_S = 60                    # the whole step, judging included; the day pass has its own
PURGE_S = 15                   # the purge's share of it
ATTACH_S = 30                  # the attaching's, so that the judging has a part of every round
VISIT_S = 5                    # one game's visit when it is attached
GAME_S = 20                    # one game's judging: its reads, the pairs and the storing together
PUT_OFF_S = 2                  # the date that a game which could not be judged is asked again
GAMES_PER_PASS = 500
LIST_ROWS_PER_PASS = 5000
ITEMS_MAX = 20                 # of one finding
KEY_DIGITS = 6                 # a record key ends in _ and this many digits (team_evidence)
ROOM_DAYS = 1                  # games of one 2v2 room lie within this of each other
DETAILS_MAX_BYTES = 4096
FAULTS_KEPT = 20
MARGIN_S = 300                 # a record's received_at is its transaction's begin, not its commit

# The first released version that sends each kind for these modes; None while no
# released version does.
RECORDS_FROM = {kind: None for kind in te.TEAM_KINDS}

# The room of a stored key, as the index ix_team_evidence_room holds it. The number
# is written into the text: an index on an expression is used for that text alone.
ROOM = "left(e.evidence_key, -%d)" % (KEY_DIGITS + 1)

TABLE = {"2v2": "team_matches", "ffa": "ffa_matches"}
START_KINDS = ("seat", "combat", "identity_clock")     # the kinds that hold a start time
PURGED = {"seat": se.LIST_ORDER, "combat": cbev.PURGED_LISTS, "identity_clock": ice.ICE_PURGED_LISTS,
          "movement": ("pk", "pv", "ms"), "card": cev.LIST_KEYS}

_REPORT_TAIL = re.compile(r"_r\d+$")
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")

with open(tp.__file__, "rb") as _f:
    PAIRS_DIGEST = hashlib.sha256(_f.read()).hexdigest()[:12]


# -- open ----------------------------------------------------------------------

# A game with a deleted player is closed (seat_evidence.open_pair): it is opened
# and its records are attached, but it is not judged. The keys of `seen` are the
# game's players; of a deleted one nothing else is noted.
_CLOSED = "jsonb_exists_any(g.seen, ARRAY(SELECT CAST(p.id AS text) FROM players p WHERE p.deleted_at IS NOT NULL))"
CLOSED_GAME = text("SELECT " + _CLOSED + " FROM team_evidence_games g "
                   " WHERE g.mode = CAST(:mode AS varchar) AND g.game_id = CAST(:g AS uuid)")


async def _closed(db, mode: str, game_id) -> bool:
    """Asked last in a judging, before its commit (seat_evidence.visit)."""
    return bool((await db.execute(CLOSED_GAME, {"mode": mode, "g": str(game_id)})).scalar())


_SEEN = ("jsonb_object_agg(CAST(p.id AS text), CASE WHEN p.deleted_at IS NOT NULL THEN '{}'::jsonb ELSE "
         "jsonb_build_object('mod_version', p.mod_version, 'mod_seen_at', p.mod_seen_at, 'last_seen', p.last_seen) END)")
OPEN_2V2 = text(
    "INSERT INTO team_evidence_games (mode, game_id, record_key, ended_at, seen) "
    "SELECT '2v2', m.id, "
    "       CASE WHEN length(substring(m.photon_room_id from '_(\\d+)_r\\d+$')) = CAST(:digits AS int) "
    "            THEN regexp_replace(m.photon_room_id, '_r\\d+$', '') END, m.ended_at, "
    "       COALESCE((SELECT " + _SEEN + " FROM players p "
    "                  WHERE p.id IN (m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id)), '{}'::jsonb) "
    "  FROM team_matches m LEFT JOIN team_series s ON s.id = m.series_id "
    " WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND s.invalidated_at IS NULL "
    "   AND m.ended_at <= now() - make_interval(secs => CAST(:lag AS int)) "
    "   AND m.ended_at >= now() - make_interval(days => CAST(:days AS int)) "
    "   AND NOT EXISTS (SELECT 1 FROM team_evidence_games g WHERE g.mode = '2v2' AND g.game_id = m.id) "
    "ON CONFLICT (mode, game_id) DO NOTHING")
OPEN_FFA = text(
    "INSERT INTO team_evidence_games (mode, game_id, record_key, ended_at, seen) "
    "SELECT 'ffa', m.id, "
    "       CASE WHEN length(substring(m.photon_room_id from '_r(\\d+)$')) <= CAST(:digits AS int) "
    "            THEN regexp_replace(m.photon_room_id, '_r\\d+$', '') || '_' "
    "                 || lpad(substring(m.photon_room_id from '_r(\\d+)$'), CAST(:digits AS int), '0') END, "
    "       m.ended_at, "
    "       COALESCE((SELECT " + _SEEN + " FROM ffa_match_players t JOIN players p ON p.id = t.player_id "
    "                  WHERE t.match_id = m.id AND NOT t.absent), '{}'::jsonb) "
    "  FROM ffa_matches m LEFT JOIN ffa_lobbies l ON l.id = m.lobby_id "
    " WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND l.invalidated_at IS NULL "
    "   AND m.ended_at <= now() - make_interval(secs => CAST(:lag AS int)) "
    "   AND m.ended_at >= now() - make_interval(days => CAST(:days AS int)) "
    "   AND NOT EXISTS (SELECT 1 FROM team_evidence_games g WHERE g.mode = 'ffa' AND g.game_id = m.id) "
    "ON CONFLICT (mode, game_id) DO NOTHING")


# -- the game row as the match tables hold it ------------------------------------

GAME_2V2 = text(
    "SELECT m.id, m.photon_room_id room, m.reported_by, m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id, "
    "       (m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND s.invalidated_at IS NULL) AS valid "
    "  FROM team_matches m LEFT JOIN team_series s ON s.id = m.series_id "
    " WHERE m.id = CAST(:g AS uuid)")
ROOM_2V2 = text(
    "SELECT m.id, m.photon_room_id room, m.reported_by, m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id "
    "  FROM team_matches m WHERE starts_with(m.photon_room_id, CAST(:room AS text) || '_') "
    "   AND m.ended_at BETWEEN CAST(:at AS timestamptz) - make_interval(days => CAST(:days AS int)) "
    "                      AND CAST(:at AS timestamptz) + make_interval(days => CAST(:days AS int)) ORDER BY m.id")
GAME_FFA = text(
    "SELECT m.id, m.photon_room_id room, m.reported_by, "
    "       (m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND l.invalidated_at IS NULL) AS valid, "
    "       ARRAY(SELECT t.player_id FROM ffa_match_players t "
    "              WHERE t.match_id = m.id AND NOT t.absent ORDER BY t.player_id) players, "
    "       ARRAY(SELECT t.player_id FROM ffa_match_players t "
    "              WHERE t.match_id = m.id AND NOT t.absent AND t.left_early ORDER BY t.player_id) gone "
    "  FROM ffa_matches m LEFT JOIN ffa_lobbies l ON l.id = m.lobby_id "
    " WHERE m.id = CAST(:g AS uuid)")


def _game(mode: str, r) -> dict:
    """One game's facts with every id as text. `team` is each player's side, and
    empty for FFA."""
    if mode == "2v2":
        team = {str(r[c]): c[:2] for c in ("t1a_id", "t1b_id", "t2a_id", "t2b_id")}
        players, gone = sorted(team), []
    else:
        team, players, gone = {}, sorted(str(p) for p in r["players"]), [str(p) for p in r["gone"]]
    return {"id": str(r["id"]), "reporter": str(r["reported_by"]) if r["reported_by"] else None,
            "key": _REPORT_TAIL.sub("", r["room"] or ""),
            "players": players, "team": team, "gone": gone, "valid": bool(r.get("valid"))}


async def _read_game(db, mode: str, game_id):
    row = (await db.execute(GAME_2V2 if mode == "2v2" else GAME_FFA, {"g": str(game_id)})).mappings().first()
    return None if row is None else _game(mode, row)


# -- which records are the game's ---------------------------------------------------

def room_of(key: str) -> str:
    """A record key without its number: the room."""
    return key.rpartition("_")[0]


def wrap_ms(a: int, b: int) -> int:
    """a - b of two readings of the room's shared clock, a signed counter that wraps."""
    return (a - b + 2 ** 31) % 2 ** 32 - 2 ** 31


def _starts(records: list) -> dict:
    """(player, key) -> the start time that player stored under that key. A 0 is
    no reading. The kinds are asked in the order of START_KINDS."""
    out = {}
    for kind in START_KINDS:
        for r in records:
            if r["kind"] == kind and r["t0"]:
                out.setdefault((r["seat"], r["key"]), r["t0"])
    return out


def fits_ffa(game: dict, key: str, records: list) -> list:
    """The records under the game's own key whose player played the game."""
    return [r for r in records if r["key"] == key and r["seat"] in game["players"]]


def fits_2v2(game: dict, games: list, records: list, apart_s) -> list:
    """The records of this game out of its whole room. `games` are all games of
    the room, valid or not. The reporter's record under the row's own key is the
    game's anchor. Another player's record fits when exactly one anchored game of
    the room started within `apart_s` of it, and that is this one."""
    anchor = (game["reporter"], game["key"])
    if sum((g["reporter"], g["key"]) == anchor for g in games) != 1:
        return []                       # two rows name one anchor: it cannot say which game it is
    starts = _starts(records)
    anchored = [(g["id"], starts.get((g["reporter"], g["key"]))) for g in games]
    out = []
    for r in records:
        if r["seat"] not in game["players"]:
            continue
        at = starts.get((r["seat"], r["key"]))
        if (r["seat"], r["key"]) == anchor:
            out.append(r)
        elif apart_s is not None and at is not None:
            near = [gid for gid, start in anchored
                    if start is not None and abs(wrap_ms(at, start)) <= apart_s * 1000]
            if near == [game["id"]]:
                out.append(r)
    return out


def choose(game: dict, fits: list) -> tuple:
    """(the records of the game, one per player and kind; the (kind, player)
    pairs with two of them). A record that already has another game is not this
    one's. Two records of one player and kind cannot both be the game's, so
    neither is read, and one that is not tied yet stays untied."""
    by = {}
    for r in fits:
        if r["match_id"] in (None, game["id"]):
            by.setdefault((r["kind"], r["seat"]), []).append(r)
    return ([rs[0] for _k, rs in sorted(by.items()) if len(rs) == 1],
            sorted(k for k, rs in by.items() if len(rs) != 1))


# -- the records that are not there -----------------------------------------------------

def _version(v):
    m = _VERSION.match(v) if isinstance(v, str) else None      # a build's suffix is not read
    return None if m is None else tuple(int(x) for x in m.groups())


def not_recording(seen, first) -> bool:
    """Whether the player's stored facts prove that no record of a kind could
    come: no released version sends it (`first` None), the player never ran the
    mod, or the version is below the first one that sends it. last_seen says
    nothing about the mod and is not asked."""
    if first is None:
        return True
    if not isinstance(seen, dict):
        return False
    if seen.get("mod_version") is None:
        return seen.get("mod_seen_at") is None
    have = _version(seen["mod_version"])
    return have is not None and have < _version(first)


def missing_cause(kind: str, player: str, *, seen: dict, loose, sent, gone, intake_off: bool) -> str:
    """Why this record is not there: a word that stored data proves, else
    `not_known`. The words are team_pairs.ABSENT's. A record speaks before a
    version: a player who has any record of this kind among those read (`sent`)
    is never `not_recording`, whatever version is stored for the player."""
    if (kind, player) in loose:
        return "not_attached"
    if (kind, player) not in sent and not_recording(seen.get(player), RECORDS_FROM.get(kind)):
        return "not_recording"
    if intake_off:
        return "intake_off"
    return "left_early" if player in gone else "not_known"


def record_states(game: dict, given: list, twice: list, *, seen: dict, loose, sent, intake_off: bool) -> dict:
    """player -> kind -> given, twice, or the cause the record is missing. Only
    the last one asks for a version."""
    have = {(r["kind"], r["seat"]) for r in given}
    return {p: {kind: "twice" if (kind, p) in twice else "given" if (kind, p) in have else
                missing_cause(kind, p, seen=seen, loose=loose, sent=sent, gone=game["gone"], intake_off=intake_off)
                for kind in te.TEAM_KINDS} for p in game["players"]}


def loose_records(mode: str, game: dict, games: list, records: list, twice: list) -> set:
    """The (kind, player) of a stored record without a game that can only be
    this game's: in FFA by its key, in 2v2 because the room holds no other game."""
    if mode == "2v2" and len(games) != 1:
        return set()
    return {(r["kind"], r["seat"]) for r in records if r["match_id"] is None} - set(twice)


def signature(given: list, twice: list, late_over: bool) -> str:
    """What the judging of a game rests on: its records with their conflict
    marks, the players whose records are not read, and whether the wait for late
    records is over."""
    doc = [sorted([r["id"], bool(r["conflict"])] for r in given), sorted(twice), bool(late_over)]
    return hashlib.sha256(json.dumps(doc).encode("ascii")).hexdigest()


# -- attach ------------------------------------------------------------------------------

# Both candidate queries ask for the game first whose last turn is longest ago: the
# time on its row, or the one that the process keeps of a turn that left none there
# (:fk and :ft, seat_evidence.failed_games).
_TURNS = ("  LEFT JOIN unnest(CAST(:fk AS text[]), CAST(:ft AS timestamptz[])) AS u(k, t) "
          "    ON u.k = CAST(g.mode AS text) || '|' || CAST(g.game_id AS text) ")

ATTACH_CANDIDATES = text(
    "SELECT g.mode, g.game_id FROM team_evidence_games g "
    + _TURNS +
    " WHERE g.finalized_at IS NULL "
    "   AND (g.processed_at IS NULL "
    "     OR (NOT g.late_over AND g.ended_at < now() - make_interval(days => CAST(:late AS int))) "
    "     OR g.ended_at < now() - make_interval(days => CAST(:days AS int)) "
    "     OR EXISTS (SELECT 1 FROM team_evidence e WHERE e.match_id IS NULL AND e.mode = g.mode "
    "                 AND " + ROOM + " = " + ROOM.replace("e.evidence_key", "g.record_key") + " "
    "                 AND e.received_at >= g.processed_at - make_interval(secs => CAST(:margin AS int))) "
    "     OR EXISTS (SELECT 1 FROM team_evidence e WHERE e.match_id = g.game_id "
    "                 AND e.conflict_at >= g.processed_at - make_interval(secs => CAST(:margin AS int)))) "
    " ORDER BY GREATEST(g.processed_at, u.t) NULLS FIRST, g.ended_at, g.game_id LIMIT CAST(:lim AS int)")
LOCK_GAME = text(
    "SELECT record_key, ended_at, seen, signature, "
    "       ended_at < now() - make_interval(days => CAST(:late AS int)) late_now, "
    "       ended_at < now() - make_interval(days => CAST(:days AS int)) over_now "
    "  FROM team_evidence_games WHERE mode = CAST(:mode AS varchar) AND game_id = CAST(:g AS uuid) "
    "   FOR NO KEY UPDATE")
_RECORD_COLS = ("SELECT e.id, e.kind, e.evidence_key, e.seat_player_id, e.match_id, e.conflict_at, "
                "       e.payload #>> '{s,t0}' t0 FROM team_evidence e WHERE e.mode = CAST(:mode AS varchar) ")
RECORDS_2V2 = text(_RECORD_COLS + "AND " + ROOM + " = CAST(:room AS text) ORDER BY e.id")
RECORDS_FFA = text(_RECORD_COLS + "AND " + ROOM + " = CAST(:room AS text) "
                   "AND e.evidence_key = CAST(:key AS varchar) ORDER BY e.id")
LOCK_RECORDS = text(
    "SELECT id FROM team_evidence WHERE id = ANY(CAST(:ids AS bigint[])) AND match_id IS NULL "
    " ORDER BY id FOR NO KEY UPDATE")
TIE_RECORDS = text(
    "UPDATE team_evidence SET match_table = CAST(:t AS varchar), match_id = CAST(:g AS uuid), attached_at = now() "
    " WHERE id = ANY(CAST(:ids AS bigint[])) AND match_id IS NULL")
TIE_SLOTS = text(
    "UPDATE team_evidence_others "
    "   SET attached = COALESCE(other_player_id = ANY(CAST(:players AS uuid[])), false) "
    " WHERE evidence_id = ANY(CAST(:ids AS bigint[]))")
VISITED = text(
    "UPDATE team_evidence_games SET states = COALESCE(CAST(:states AS jsonb), states), "
    "       faults = CAST(:faults AS jsonb), late_over = CAST(:late_over AS boolean), "
    "       signature = COALESCE(CAST(:sig AS varchar), signature), processed_at = now(), "
    "       finalized_at = CASE WHEN CAST(:final AS boolean) THEN now() END "
    " WHERE mode = CAST(:mode AS varchar) AND game_id = CAST(:g AS uuid)")


async def _intake_was_off(db, key) -> bool:
    """Whether the server took no team records when the game of `key` ended: the
    switch is off, and nobody has changed it since then."""
    return bool((await db.execute(text(
        "SELECT value <> '1' AND updated_at <= (SELECT ended_at FROM team_evidence_games "
        "        WHERE mode = CAST(:mode AS varchar) AND game_id = CAST(:g AS uuid)) AS was_off "
        "  FROM runtime_settings WHERE key = CAST(:k AS varchar)"), dict(key, k=te.SWITCH))).scalar())


def _record(r) -> dict:
    return {"id": int(r["id"]), "kind": r["kind"], "key": r["evidence_key"], "seat": str(r["seat_player_id"]),
            "match_id": None if r["match_id"] is None else str(r["match_id"]),
            "conflict": r["conflict_at"] is not None, "t0": int(r["t0"]) if r["t0"] is not None else None}


async def attach_game(db, mode: str, game_id) -> dict:
    """One visit of one game, in the caller's transaction. Locks the game's row,
    then its records in order of id, then their slots. Returns {"state",
    "attached"}."""
    key = {"mode": mode, "g": str(game_id)}
    row = (await db.execute(LOCK_GAME, dict(key, late=LATE_WAIT_DAYS, days=GAME_DAYS))).mappings().first()
    if row is None:
        return {"state": "gone", "attached": 0}
    game = await _read_game(db, mode, game_id)
    done = dict(key, late_over=bool(row["late_now"]), final=bool(row["over_now"]))
    if game is None or not game["valid"]:
        word = "game.gone" if game is None else "game.invalid"
        await db.execute(VISITED, dict(done, states=None, faults=json.dumps([{"word": word}]), sig=None))
        return {"state": word, "attached": 0}
    records, games, fits = [], [game], []
    if row["record_key"] is not None:
        room = room_of(row["record_key"])
        asked = {"mode": mode, "room": room}
        if mode == "2v2":
            rows = await db.execute(ROOM_2V2, {"room": room, "at": row["ended_at"], "days": ROOM_DAYS})
            games = [g for g in (_game(mode, m) for m in rows.mappings().all()) if room_of(g["key"]) == room]
            rows = await db.execute(RECORDS_2V2, asked)
        else:
            rows = await db.execute(RECORDS_FFA, dict(asked, key=row["record_key"]))
        records = [_record(r) for r in rows.mappings().all()]
        fits = (fits_2v2(game, games, records, START_APART_S) if mode == "2v2"
                else fits_ffa(game, row["record_key"], records))
    given, twice = choose(game, fits)
    ids = [r["id"] for r in given if r["match_id"] is None]
    if ids:
        ids = [int(i) for i in (await db.execute(LOCK_RECORDS, {"ids": ids})).scalars().all()]
        await db.execute(TIE_RECORDS, {"t": TABLE[mode], "g": str(game_id), "ids": ids})
        await db.execute(TIE_SLOTS, {"players": game["players"], "ids": ids})
        for r in records:
            r["match_id"] = str(game_id) if r["id"] in ids else r["match_id"]
    off = await _intake_was_off(db, key)
    states = record_states(game, given, twice, seen=se._jsonv(row["seen"]) or {}, intake_off=off,
                           loose=loose_records(mode, game, games, records, twice),
                           sent={(r["kind"], r["seat"]) for r in records})
    faults = [{"word": "record.twice", "kind": kind, "player": p} for kind, p in twice]
    await db.execute(VISITED, dict(done, states=json.dumps(states), faults=json.dumps(faults),
                                   sig=signature(given, twice, bool(row["late_now"]))))
    return {"state": "visited", "attached": len(ids)}


# -- judge ----------------------------------------------------------------------------------

JUDGE_CANDIDATES = text(
    "SELECT g.mode, g.game_id FROM team_evidence_games g "
    + _TURNS +
    " WHERE g.signature IS NOT NULL AND NOT " + _CLOSED + " "
    "   AND (g.signature IS DISTINCT FROM g.judged_signature "
    "     OR g.evaluated_rev IS DISTINCT FROM CAST(:ev AS varchar) "
    "     OR EXISTS (SELECT 1 FROM card_pool_registry p WHERE p.digest = ANY(g.pools_missing))) "
    "   AND (g.mode = ANY(CAST(:listed AS varchar[])) OR g.evaluated_rev IS NOT NULL) "
    "   AND (g.retry_at IS NULL OR g.retry_at <= now()) "
    "   AND EXISTS (SELECT 1 FROM team_evidence e WHERE e.match_id = g.game_id "
    "                AND e.kind = ANY(CAST(:kinds AS varchar[]))) "
    "   AND NOT EXISTS (SELECT 1 FROM team_evidence e WHERE e.match_id = g.game_id "
    "                    AND e.lists_purged_at IS NOT NULL) "
    " ORDER BY GREATEST(g.judged_at, u.t) NULLS FIRST, g.ended_at, g.game_id LIMIT CAST(:lim AS int)")
GAME_ROW = text(
    "SELECT signature, states, late_over FROM team_evidence_games "
    " WHERE mode = CAST(:mode AS varchar) AND game_id = CAST(:g AS uuid)")
GAME_RECORDS = text(
    "SELECT id, kind, seat_player_id, payload, conflict_at FROM team_evidence "
    " WHERE match_id = CAST(:g AS uuid) AND mode = CAST(:mode AS varchar) "
    "   AND kind = ANY(CAST(:kinds AS varchar[])) ORDER BY id")
GAME_SLOTS = text(
    "SELECT o.evidence_id, o.other_player_id, o.attached FROM team_evidence_others o "
    "  JOIN team_evidence e ON e.id = o.evidence_id "
    " WHERE e.match_id = CAST(:g AS uuid) ORDER BY o.evidence_id, o.slot")
STORE_FINDING = text(
    "INSERT INTO seat_evidence_findings (scope, domain, mode, game_id, dedup_key, rule_id, rules_rev, details) "
    "VALUES ('game', 'mode', CAST(:mode AS varchar), CAST(:g AS uuid), :k, :rid, :rev, CAST(:d AS jsonb)) "
    "ON CONFLICT (domain, scope, dedup_key, rule_id) DO UPDATE SET "
    "  details = EXCLUDED.details, rules_rev = EXCLUDED.rules_rev, "
    "  changed_at = CASE WHEN seat_evidence_findings.details = EXCLUDED.details "
    "                    THEN seat_evidence_findings.changed_at ELSE now() END, "
    "  computed_at = now()")
DROP_FINDINGS = text(
    "DELETE FROM seat_evidence_findings "
    " WHERE domain = 'mode' AND scope = 'game' AND flag_id IS NULL "
    "   AND dedup_key = ANY(CAST(:keys AS varchar[])) "
    "   AND NOT ((dedup_key || ' ' || rule_id) = ANY(CAST(:produced AS text[])))")
# team_pairs' fault words for an error: a listed rule raised on a pair, or the
# judging of a pair raised as a whole. The others name a record that is not
# there or not readable, an entry of the list that cannot run, or a seat that
# was turned round (which is an answer).
NO_ANSWER = ("rule.failed", "pair.failed")
JUDGED = text(
    "UPDATE team_evidence_games SET evaluated_rev = CAST(:ev AS varchar), judged_signature = signature, "
    "       judged = CAST(:judged AS jsonb), pools_missing = CAST(:pools AS text[]), "
    "       judged_at = now(), retry_at = NULL "
    " WHERE mode = CAST(:mode AS varchar) AND game_id = CAST(:g AS uuid)")
PUT_OFF = text(
    "UPDATE team_evidence_games SET judged_at = now(), retry_at = now() + make_interval(days => 1), "
    "       judged = jsonb_build_object('put_off', CAST(:word AS text)) "
    " WHERE mode = CAST(:mode AS varchar) AND game_id = CAST(:g AS uuid)")


def finding_key(mode: str, game_id, kind: str, player: str) -> str:
    return "pair %s|%s|%s|%s" % (mode, game_id, kind, player)


def list_digest(entries: list) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def judged_as(rev: str, entries: list) -> str:
    """What a game judged now carries in `evaluated_rev`: the revision, the code
    of the pairs and the list (rule_pair.read_list's entries). The Cheats tab
    compares with the same value."""
    return "|".join((rev, PAIRS_DIGEST, list_digest(entries)))


async def load_game(db, mode: str, game_id):
    """Everything the judging of one game reads, or None when the game is not
    there or not valid now."""
    key = {"mode": mode, "g": str(game_id)}
    row = (await db.execute(GAME_ROW, key)).mappings().first()
    game = await _read_game(db, mode, game_id)
    if row is None or game is None or not game["valid"]:
        return None
    slots = {}
    for s in (await db.execute(GAME_SLOTS, {"g": str(game_id)})).mappings().all():
        slots.setdefault(s["evidence_id"], []).append(str(s["other_player_id"]) if s["attached"] else None)
    states = se._jsonv(row["states"]) or {}
    twice = {(kind, p) for p, kinds in states.items() for kind, word in kinds.items() if word == "twice"}
    records, digests, known = [], set(), {}
    for r in (await db.execute(GAME_RECORDS, dict(key, kinds=list(tp.KINDS)))).mappings().all():
        if (r["kind"], str(r["seat_player_id"])) in twice:
            continue
        rec = se._jsonv(r["payload"])
        records.append({"kind": r["kind"], "seat": str(r["seat_player_id"]), "others": slots.get(r["id"], []),
                        "rec": rec, "conflict": r["conflict_at"] is not None})
        if r["kind"] == "card" and rec["pool"][1]:
            digests.add(rec["pool"][1])
    registry = await cev._registry(db, digests, known)
    # team_pairs reads neither of two records of one player and kind
    both = [{"kind": kind, "seat": p, "others": [], "rec": None} for kind, p in sorted(twice)]
    records += both + both
    absent = {p: {kind: word for kind, word in kinds.items() if word in tp.ABSENT} for p, kinds in states.items()}
    return {"mode": mode, "id": str(game_id), "game": game, "records": records, "registry": registry,
            "signature": row["signature"], "late_over": row["late_over"], "absent": absent,
            "pools_missing": sorted(digests - set(known))}


def judge_load(load: dict, rs, entries: list, stop) -> dict:
    """kind -> team_pairs' answer, each kind asked alone. A combat pair with one
    record is judged from it once the wait for late records is over; a card pair
    never is. In 2v2 a card record holds all four players' hands, so the hands of
    the two who are not in a pair are not a loss of that pair's record. `need` is
    the list's own number for each rule that was asked (rule_pair, column need)."""
    game, out = load["game"], {}
    for kind in tp.KINDS:
        rules = [e for e in entries if e["kind"] == kind and e["mode"] == load["mode"]]
        if not rules:
            continue
        out[kind] = {"need": {e["rule_id"]: e["need"] for e in rules}}
        out[kind].update(tp.judge_game(
            load["mode"], game["players"], [r for r in load["records"] if r["kind"] == kind], rs, rules,
            most=rules[0]["most"], teams=game["team"], registry=load["registry"],
            uncounted=("hd",) if kind == "card" and load["mode"] == "2v2" else (),
            one_sided=kind == "combat" and load["late_over"], absent=load["absent"], stop=stop))
    return out


def finding_details(finding: dict, used: list, one_sided: bool) -> dict:
    """A finding's stored details: whom it is about, who could answer, who says
    so, which records of the kind were read, and at most ITEMS_MAX items inside
    DETAILS_MAX_BYTES; `items_cut` says how many are left out. `at_least` (per
    item the labels of the numbers that are only a lower bound) stands beside the
    items where the finding has it, one entry for each item kept.
    `subject_is_lo` is not taken over: it compares the two ids of one 1v1 pair,
    these items come from several pairs, and `player` says whom they are about."""
    items, lows = list(finding["items"]), list(finding.get("at_least") or [])
    paired = len(lows) == len(items)         # a list of another length does not say which item it means
    out = {"player": finding["player"], "kind": finding["kind"], "asked": finding["asked"],
           "witnesses": finding["witnesses"], "own": finding["own"], "own_asked": finding["own_asked"],
           "records": used, "one_sided": one_sided, "items": items[:ITEMS_MAX]}
    while True:
        cut = len(items) - len(out["items"])
        if cut:
            out["items_cut"] = cut
        out.pop("at_least", None)
        if out["items"] and paired:
            out["at_least"] = lows[:len(out["items"])]
        if not out["items"] or len(json.dumps(out)) <= DETAILS_MAX_BYTES:
            return out
        out["items"] = out["items"][:-1]


def could_find(answer: dict, need: int) -> bool:
    """True when this rule could have made a finding about this player. team_pairs
    asks for `need` other players' records that show it, so with fewer that could
    answer (`asked`, a turned record left out) nothing is said by "no finding"."""
    if answer["result"] == "finding":
        return True
    return len(answer["asked"]) >= need if need > 0 else bool(answer["asked"] or answer["own_asked"])


def raised_faults(answer: dict) -> list:
    """The faults of one kind's judging that are an error (NO_ANSWER)."""
    return [f for f in answer["faults"] if f["word"] in NO_ANSWER]


def judged_line(answers: dict) -> dict:
    """What the game's row keeps of the judging: per kind which records were
    read, the counts (`rule_errors`: every error, of one rule or of a whole
    pair), `raised` (the players of a pair on which a rule, or the judging as a
    whole, raised), `answered` (the players at least one listed rule could have
    made a finding about, and on none of whose pairs anything raised: the Cheats
    tab says "no finding" of these alone), and the first faults with how many
    there were."""
    out = {}
    for kind, a in answers.items():
        raised = raised_faults(a)
        lost = {p for f in raised for p in f["players"]}
        who = {x["player"] for x in a["answers"]
               if x["player"] not in lost and could_find(x, a["need"][x["rule"]])}
        out[kind] = {"records": {p: s[kind] for p, s in a["records"].items()},
                     "counts": dict(a["counts"], rule_errors=len(raised)),
                     "answered": sorted(who), "raised": sorted(lost),
                     "faults": a["faults"][:FAULTS_KEPT], "faults_n": len(a["faults"])}
    return out


async def store_answers(db, load: dict, answers: dict, rs, ev: str) -> str:
    """The findings of one game, in the caller's transaction: "judged", or
    "moved" when the records are not the ones that were judged, or "closed" when
    a player was deleted meanwhile; the caller commits "judged" alone. Findings
    are written in order of key and rule. The game's
    unflagged findings that this judging did not produce are removed, except
    those of a kind in which an error left a pair without an answer (NO_ANSWER)."""
    mode, gid = load["mode"], load["id"]
    key = {"mode": mode, "g": gid}
    row = (await db.execute(LOCK_GAME, dict(key, late=LATE_WAIT_DAYS, days=GAME_DAYS))).mappings().first()
    game = await _read_game(db, mode, gid)
    if row is None or row["signature"] != load["signature"] or game is None or not game["valid"]:
        return "moved"
    rows = []
    for kind, a in answers.items():
        used = sorted(p for p, s in a["records"].items() if s[kind] == "given")
        for f in a["findings"]:
            rows.append((finding_key(mode, gid, kind, f["player"]), f["rule"],
                         finding_details(f, used, kind == "combat" and load["late_over"])))
    for k, rid, details in sorted(rows, key=lambda x: x[:2]):
        await db.execute(STORE_FINDING, dict(key, k=k, rid=rid, rev=rs.rev, d=json.dumps(details)))
    raised = {kind for kind, a in answers.items() if raised_faults(a)}
    await db.execute(DROP_FINDINGS, {
        "keys": [finding_key(mode, gid, kind, p) for kind in tp.KINDS if kind not in raised
                 for p in load["game"]["players"]],
        "produced": [k + " " + rid for k, rid, _d in rows]})
    await db.execute(JUDGED, dict(key, ev=ev, judged=json.dumps(judged_line(answers)), pools=load["pools_missing"]))
    return "judged" if await se.no_deletion_runs(db) and not await _closed(db, mode, gid) else "closed"


# -- the passes ----------------------------------------------------------------------------------

# A turn can leave nothing on its game's row: a visit that failed, or a judging
# that ended without an answer and without a date to ask again. Its time is then
# kept in the process, as the lanes of the ranked games between two players keep
# theirs (seat_evidence.failed_games), for the visiting and the judging apart. It
# is noted before the turn begins and taken out when the row has the time, so a
# round that ends in the middle of a turn leaves it noted. Every turn thus sends
# its game to the end of one queue, and what is GUARANTEED there holds here with
# the games that a round has time for, GAMES_PER_PASS at most, as one pass.
VISITS, JUDGINGS = "pair visit", "pair judging"


async def attach_pass(session_factory, end) -> dict:
    """Opens the games that ended since, then visits the games with work. A game
    that fails, or that is not done in VISIT_S, is counted, and the next one runs."""
    stats = {"opened": 0, "visited": 0, "attached": 0, "errors": 0, "left": 0}
    async with session_factory() as db:
        timed = me._Timed(db, end)
        if await se.setting(timed, "seat_evidence_worker") != "1":
            return {"off": 1}
        for sql in (OPEN_2V2, OPEN_FFA):
            stats["opened"] += (await timed.execute(sql, {
                "lag": se.READY_LAG_S, "days": GAME_DAYS, "digits": KEY_DIGITS})).rowcount
        await db.commit()
        games = (await timed.execute(ATTACH_CANDIDATES, {
            **se.failed_games(VISITS), "late": LATE_WAIT_DAYS, "days": GAME_DAYS, "margin": MARGIN_S,
            "lim": GAMES_PER_PASS})).all()
    for i, game in enumerate(games):
        if me._clock() >= end:
            stats["left"] = len(games) - i
            break
        se.visit_failed(VISITS, *game)
        async with session_factory() as db:
            try:
                got = await attach_game(me._Timed(db, min(end, me._clock() + VISIT_S)), *game)
                await db.commit()
            except Exception:                 # noqa: BLE001 -- counted, next game
                await db.rollback()
                stats["errors"] += 1
                continue
        se.visit_ended(VISITS, *game)
        stats["visited"] += 1
        stats["attached"] += got["attached"]
    return stats


async def _put_off(session_factory, game: tuple, word: str, end) -> bool:
    """A game that cannot be judged now is asked again in a day, so that it does
    not take the time of the others in every round. False when that could not be
    written in PUT_OFF_S, whatever the reason: nothing is raised, the time of this
    turn stays noted, and the game is tried again when its turn comes."""
    try:
        async with session_factory() as db:
            await me._Timed(db, min(end, me._clock() + PUT_OFF_S)).execute(
                PUT_OFF, {"mode": game[0], "g": str(game[1]), "word": word})
            await db.commit()
    except Exception:                         # noqa: BLE001 -- counted by the caller, next game
        return False
    se.visit_ended(JUDGINGS, *game)
    return True


async def judge_pass(session_factory, state, end) -> dict:
    """Judges the games that need it with the loaded revision and its list. One
    game has GAME_S for its reads, its judging and the storing together, then
    PUT_OFF_S for the date to ask again; `not_put_off` counts the games that did
    not get that date."""
    stats = {"judged": 0, "fired": 0, "moved": 0, "closed": 0, "invalid": 0, "cut": 0, "errors": 0, "left": 0,
             "not_put_off": 0}
    rs = state.ruleset if state is not None else None
    if rs is None:
        return {"no_rules": 1}
    async with session_factory() as db:
        timed = me._Timed(db, end)
        if await se.setting(timed, "seat_evidence_worker") != "1":
            return {"off": 1}
        entries = await rule_pair.read_list(timed, rs.rev)
        ev = judged_as(rs.rev, entries)
        games = (await timed.execute(JUDGE_CANDIDATES, {
            **se.failed_games(JUDGINGS), "ev": ev, "listed": sorted({e["mode"] for e in entries}),
            "kinds": list(tp.KINDS), "lim": GAMES_PER_PASS})).all()
    for i, game in enumerate(games):
        if me._clock() >= end:
            stats["left"] = len(games) - i
            break
        until = min(end, me._clock() + GAME_S)
        se.visit_failed(JUDGINGS, *game)
        try:
            async with session_factory() as db:
                load = await load_game(me._Timed(db, until), *game)
            if load is None:
                stats["invalid"] += 1
                stats["not_put_off"] += not await _put_off(session_factory, game, "invalid", end)
                continue
            answers = await asyncio.to_thread(judge_load, load, rs, entries,
                                              lambda until=until: me._clock() >= until)
            async with session_factory() as db:
                word = await store_answers(me._Timed(db, until), load, answers, rs, ev)
                await (db.commit() if word == "judged" else db.rollback())
        except Exception as exc:              # noqa: BLE001 -- counted, next game
            cut = isinstance(exc, tp.Stopped) or me._was_cut(exc)
            stats["cut" if cut else "errors"] += 1
            if me._clock() < end:             # the step's own end is no fault of this game
                stats["not_put_off"] += not await _put_off(
                    session_factory, game, "cut" if cut else type(exc).__name__, end)
            continue
        stats[word] += 1
        if word == "judged":
            se.visit_ended(JUDGINGS, *game)
            stats["fired"] += sum(len(a["findings"]) for a in answers.values())
    return stats


# -- retention --------------------------------------------------------------------------------------

DROP_UNTIED = text(
    "DELETE FROM team_evidence WHERE match_id IS NULL "
    "   AND received_at < now() - make_interval(days => CAST(:d AS int))")
_OLD = (" WHERE id IN (SELECT id FROM team_evidence WHERE kind = CAST(:kind AS varchar) AND match_id IS NOT NULL "
        "               AND lists_purged_at IS NULL "
        "               AND received_at < now() - make_interval(days => CAST(:d AS int)) "
        "             ORDER BY id LIMIT CAST(:lim AS int))")
DROP_LISTS_WHOLE = text(
    "UPDATE team_evidence SET payload = payload - CAST(:keys AS text[]), lists_purged_at = now()" + _OLD)
DROP_LISTS_PARTS = text(
    "UPDATE team_evidence SET lists_purged_at = now(), payload = jsonb_set(jsonb_set(payload, '{s}', "
    "       (payload -> 's') - CAST(:keys AS text[])), '{o}', "
    "       COALESCE((SELECT jsonb_agg(x.part - CAST(:keys AS text[]) ORDER BY x.n) "
    "                   FROM jsonb_array_elements(payload -> 'o') WITH ORDINALITY AS x(part, n)), '[]'::jsonb))" + _OLD)
DROP_GAMES = text(
    "DELETE FROM team_evidence_games WHERE ended_at < now() - make_interval(days => CAST(:d AS int))")


async def purge_pass(session_factory, end) -> dict:
    """Retention. The findings of these games are removed by the day pass's
    purge, which takes every finding of a mode after a year."""
    out = {"lists": 0}
    async with session_factory() as db:
        timed = me._Timed(db, end)
        if await se.setting(timed, "seat_evidence_purge") != "1":
            return {"off": 1}
        out["untied"] = (await timed.execute(DROP_UNTIED, {"d": GAME_DAYS})).rowcount
        for kind, keys in PURGED.items():
            sql = DROP_LISTS_WHOLE if kind == "card" else DROP_LISTS_PARTS
            out["lists"] += (await timed.execute(sql, {
                "keys": list(keys), "kind": kind, "d": LIST_DAYS, "lim": LIST_ROWS_PER_PASS})).rowcount
        await db.commit()
        out["games"] = (await timed.execute(DROP_GAMES, {"d": ROW_DAYS})).rowcount
        await db.commit()
    return out


async def worker_step(session_factory, state, purge: bool) -> None:
    """The worker's one call. Its statements and its judging take STEP_S at most,
    all together, the attaching ATTACH_S of them, so that games which cannot be
    visited never keep the judging from its part. The wait for a connection, a
    commit, and the pair that was being judged when the time ended are outside
    that bound. Whatever fails here is named in the line and stays here."""
    end = me._clock() + STEP_S
    out = {}
    for name, step in (("purge", (lambda: purge_pass(session_factory, min(end, me._clock() + PURGE_S)))
                        if purge else None),
                       ("attach", lambda: attach_pass(session_factory, min(end, me._clock() + ATTACH_S))),
                       ("judge", lambda: judge_pass(session_factory, state, end))):
        try:
            out[name] = await step() if step is not None else None
        except Exception as e:                # noqa: BLE001 -- named, never raised
            out[name] = "error: " + type(e).__name__
    print(f"[PAIRS] attach={out['attach']} judge={out['judge']} purge={out['purge']}", flush=True)
