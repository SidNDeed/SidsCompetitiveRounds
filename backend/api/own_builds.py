"""Our own test builds of the mod (migration 485, table own_test_builds).

The cheat page asks this module one question about a finding of the check on
unreleased builds: is it about a build of ours? The build's id is the SHA-256
of the dll that a player's seat record states (seat_evidence.dll_sha256). The
finding itself does not hold it, so it is read from the records the finding's
game was judged from: those of the finding's stable key, room and pair.

The states of one such finding (ob_state_of):
  own       a build of the game is on the list, whichever account ran it, and
            every other record of the game states a registered build;
  listed    a build of the game is on the list, and another record of the game
            states a build that is neither on it nor registered, or states
            none: a full finding;
  unlisted  no build of the game is on the list;
  unknown   no record of the game states a build id.

Nothing here judges anything or changes a finding. The table is written only by
ob_add() and ob_remove(), for the signed action of the Cheats tab. No function hands
out a build id for an answer: a caller gets the state, its words and whether
the action can apply (ob_block). A build comes onto the list only from a record
of an account on the admin roster (ob_markable); once it is there, the account
is not asked about again.

`run` is the caller's way to send one statement: await run(sql, binds) -> a
list of dicts (the page's own, which holds each statement to the read's
deadline).
"""

from __future__ import annotations

OB_OWN, OB_LISTED, OB_UNLISTED, OB_UNKNOWN = "own", "listed", "unlisted", "unknown"
OB_STATE_WORDS = {OB_OWN: "our own test build", OB_LISTED: "one of our unreleased test builds"}
OB_NOTE_MAX = 120

OB_TABLE_SQL = "SELECT to_regclass('own_test_builds') IS NOT NULL t"
# One row per seat record of a finding's game (at most two per finding: a
# record is unique by its stable key and seat, and the pair is given). The
# tests of a build and of an account are the ones judging and the admin check
# use: the registered tuple (review_measures seat.build_registered) and
# admin_users.
OB_RECORDS_SQL = """
SELECT w.fid, e.dll_sha256 sha,
       EXISTS (SELECT 1 FROM mod_release_digests d
                WHERE d.version = e.build_version AND d.variant = COALESCE(e.build_variant, '')
                  AND d.commit_sha = COALESCE(e.build_commit, '')
                  AND d.dll_sha256 = COALESCE(e.dll_sha256, '')) registered,
       EXISTS (SELECT 1 FROM players p JOIN admin_users a ON a.steam_id = p.steam_id
                WHERE p.id = e.seat_player_id) on_roster
  FROM unnest(CAST(:fids AS bigint[]), CAST(:keys AS varchar[]), CAST(:rooms AS varchar[]),
              CAST(:los AS uuid[]), CAST(:his AS uuid[])) AS w(fid, k, room, lo, hi)
  JOIN seat_evidence e ON e.stable_game_key = w.k AND e.attach_key = w.room
   AND ((e.seat_player_id = w.lo AND e.other_player_id = w.hi)
     OR (e.seat_player_id = w.hi AND e.other_player_id = w.lo))"""
OB_LISTED_SQL = ("SELECT dll_sha256 sha FROM own_test_builds "
              "WHERE dll_sha256 = ANY(CAST(:shas AS varchar[]))")
OB_ADD_SQL = """
INSERT INTO own_test_builds (dll_sha256, note, added_by_steam_id)
SELECT x.sha, CAST(:note AS varchar), CAST(:by AS varchar) FROM unnest(CAST(:shas AS varchar[])) AS x(sha)
ON CONFLICT (dll_sha256) DO NOTHING
RETURNING dll_sha256 sha"""
OB_REMOVE_SQL = "DELETE FROM own_test_builds WHERE dll_sha256 = ANY(CAST(:shas AS varchar[])) RETURNING dll_sha256 sha"

_OB_FINDING_COLUMNS = """
SELECT f.id, f.rule_id, f.scope, f.domain, f.dedup_key, f.match_id, f.flag_id, m.ended_at,
       m.player1_id, m.player2_id, m.photon_room_id room, p1.steam_id s1, p2.steam_id s2
  FROM seat_evidence_findings f
  JOIN matches m ON m.id = f.match_id
  JOIN players p1 ON p1.id = m.player1_id
  JOIN players p2 ON p2.id = m.player2_id"""
# One finding of the loaded rule set by its id, for the action.
OB_FINDING_SQL = _OB_FINDING_COLUMNS + """
 WHERE f.id = CAST(:id AS bigint) AND f.rules_rev = CAST(:rev AS varchar)"""


def ob_scan_sql(window: str) -> str:
    """The findings of the checks `:rules` in the page's window (`window`, the
    page's own test over `m`), of one player's games with `:pid`, newest
    first, at most `:lim`."""
    return _OB_FINDING_COLUMNS + """
 WHERE f.rules_rev = CAST(:rev AS varchar)
   AND f.rule_id = ANY(CAST(:rules AS varchar[]))
   AND f.scope = 'game'
   AND """ + window + """
   AND (CAST(:pid AS uuid) IS NULL OR m.player1_id = CAST(:pid AS uuid) OR m.player2_id = CAST(:pid AS uuid))
 ORDER BY f.id DESC
 LIMIT CAST(:lim AS int)"""


async def ob_ready(run) -> bool:
    """True when the table is there (migration 485 applied)."""
    rows = await run(OB_TABLE_SQL, {})
    return bool(rows and rows[0].get("t"))


async def ob_read(run, wants, have_table) -> tuple:
    """(records, listed) for `wants`, one (finding id, stable key, room, lo,
    hi) each: OB_RECORDS_SQL's rows, and the set of their builds on the list."""
    recs = await run(OB_RECORDS_SQL, {"fids": [w[0] for w in wants], "keys": [w[1] for w in wants],
                                   "rooms": [w[2] for w in wants], "los": [w[3] for w in wants],
                                   "his": [w[4] for w in wants]})
    shas = sorted({r["sha"] for r in recs if r.get("sha")})
    listed = {r["sha"] for r in await run(OB_LISTED_SQL, {"shas": shas})} if have_table and shas else set()
    return recs, listed


def ob_state_of(recs, listed) -> str:
    """The state of one finding from its game's records (the module docstring)."""
    if not any(r.get("sha") for r in recs):
        return OB_UNKNOWN
    if not any(r.get("sha") in listed for r in recs):
        return OB_UNLISTED
    if all(r.get("registered") is True for r in recs if r.get("sha") not in listed):
        return OB_OWN
    return OB_LISTED


def ob_markable(recs) -> list:
    """The build ids "this is our own test build" puts on the list: of the
    game's records, those of an account on the admin roster whose build has an
    id and is not a registered one."""
    return sorted({r["sha"] for r in recs
                   if r.get("sha") and r.get("on_roster") is True and r.get("registered") is not True})


def ob_block(state, can_mark=False, can_unmark=False) -> dict:
    """What an answer says of one finding's build."""
    return {"state": state, "words": OB_STATE_WORDS.get(state), "can_mark": can_mark, "can_unmark": can_unmark}


def ob_blocks(recs, listed, have_table) -> dict:
    """{finding id: block} for every finding that has a record. The action
    needs the table."""
    by = {}
    for r in recs:
        by.setdefault(int(r["fid"]), []).append(r)
    return {fid: ob_block(ob_state_of(rs, listed),
                       bool(have_table and set(ob_markable(rs)) - listed),
                       bool(have_table and any(r.get("sha") in listed for r in rs)))
            for fid, rs in by.items()}


async def ob_add(run, shas, note, by) -> int:
    """Put `shas` on the list; how many were not on it."""
    return len(await run(OB_ADD_SQL, {"shas": list(shas), "note": note, "by": by}))


async def ob_remove(run, shas) -> int:
    """Take `shas` off the list; how many were on it."""
    return len(await run(OB_REMOVE_SQL, {"shas": list(shas)}))
