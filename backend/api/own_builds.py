"""Beta versions: our own test builds of the mod (migration 485, table own_test_builds).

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

A build registered as a release (mod_release_digests, source `release`) is no beta
version, whichever came first: every read passes over its row in the table, so "on
the list" is never said of it. It goes by the build id alone: the id is the hash of
the file, and a release is that file under any version, variant or commit that a
record or the register names beside it.

The other question is about a whole game: which of its players ran a beta version
(ob_beta)? It is asked for the mark on every finding of that game, and there a
build registered with the source `beta` counts as well as one on the list.

And of one player: how many different files do the player's own records state that
are none of these, neither registered, as a release or as a beta, nor on the list
(ob_player_files)?

Nothing here judges anything or changes a finding. The table is written only by
ob_add() and ob_remove(): for the signed action of the Cheats tab, and for the one
internal route the drop tool's call ends in, which only adds. The tab's answers
never carry a whole build id: a caller gets the state, its words, whether the action
can apply, and the first digits of the builds that are ours (ob_block). The whole
ids that a change moved go to the moderator log, which an admin can read. Through the tab a build comes onto the list only
from a record of an account on the admin roster (ob_markable); through the internal
route it comes by its id alone, before a game was played on it. Neither puts a build
on it that is registered as a release. Once it is there, no account is asked about.
Of the list itself an answer tells the newest builds, each by the first digits of
its commit, its day and who put it there (ob_builds).

A record may also state the module id and the length of its file
(seat_evidence.DLL_ID). Beside a release that is registered with its own
(migration 523) they say whether the file is that release changed after the
build, or a file that we do not know (ob_file_words). The player's game states
both, so the words name that player and say so; no check reads them and no
state here rests on them.

`run` is the caller's way to send one statement: await run(sql, binds) -> a
list of dicts (the page's own, which holds each statement to the read's
deadline).
"""

from __future__ import annotations

import re as _ob_re

OB_OWN, OB_LISTED, OB_UNLISTED, OB_UNKNOWN = "own", "listed", "unlisted", "unknown"
OB_STATE_WORDS = {OB_OWN: "beta version", OB_LISTED: "a beta version, beside a build that is not known"}
OB_NOTE_MAX = 120
# what the drop tool's route writes: in the place of the admin, and before the whole commit in the note
OB_DROP_TOOL, OB_COMMIT_NOTE = "drop-tool", "commit "
OB_SHA_SHOWN, OB_COMMIT_SHOWN = 8, 9          # the digits an answer shows of a build id and of its commit

OB_TABLE_SQL = "SELECT to_regclass('own_test_builds') IS NOT NULL t"
# One row per seat record of a finding's game (at most two per finding: a
# record is unique by its stable key and seat, and the pair is given). The
# tests of a build and of an account are the ones judging and the admin check
# use: the registered tuple (review_measures seat.build_registered) and
# admin_users. `released` goes by the build id alone, and so does `in_register`: the
# file is registered, as a release or as a beta, under whatever words.
# `release_stated`: the stated version and commit are those of a release. A file
# that is not in the register is then another one than that release's.
# Then the name of the record's player; what the record states of its file's
# module id and length; the release that has the stated module id (both looks
# take the same row); `release_known`: every release of the stated version and
# variant has a module id, null when there is none. A beta (source beta) is no
# release here. The two columns are read out of the whole row, so a table
# without them (before migration 523, or after its rollback) reads as null.
# `rel` is the releases, read once. `rec` is the records, and the only place
# that opens a payload (it is some KB, stored packed): once for a record, and
# not at all while no release has a module id or when the record's file is in
# the register, since nothing is said then (ob_file_words). So `module_id` is
# null for a registered file too. Whether a record states a dll_id cannot be
# seen without opening it. Both must stay MATERIALIZED: written into the
# statement again, `rec` would open the payload at each use of `di`.
OB_RECORDS_SQL = """
WITH rel AS MATERIALIZED (
  SELECT d.version, d.variant, d.commit_sha, d.dll_sha256,
         to_jsonb(d)->>'module_id' AS mid, to_jsonb(d)->>'file_length' AS len
    FROM mod_release_digests d WHERE d.source = 'release'),
rec AS MATERIALIZED (
  SELECT w.fid, e.seat_player_id, e.other_player_id, e.dll_sha256, e.build_version, e.build_variant, e.build_commit,
         CASE WHEN EXISTS (SELECT 1 FROM rel WHERE rel.mid IS NOT NULL)
               AND e.dll_sha256 NOT IN (SELECT k.dll_sha256 FROM mod_release_digests k)
              THEN e.payload->'dll_id' END AS di
    FROM unnest(CAST(:fids AS bigint[]), CAST(:keys AS varchar[]), CAST(:rooms AS varchar[]),
                CAST(:los AS uuid[]), CAST(:his AS uuid[])) AS w(fid, k, room, lo, hi)
    JOIN seat_evidence e ON e.stable_game_key = w.k AND e.attach_key = w.room
     AND ((e.seat_player_id = w.lo AND e.other_player_id = w.hi)
       OR (e.seat_player_id = w.hi AND e.other_player_id = w.lo)))
SELECT e.fid, e.seat_player_id seat, e.dll_sha256 sha, e.build_version, e.build_commit,
       (SELECT p.display_name FROM players p WHERE p.id = e.seat_player_id) AS player,
       e.di->>0 AS module_id, e.di->>1 AS file_length,
       (SELECT d.version FROM rel d WHERE d.mid = e.di->>0
         ORDER BY d.version, d.variant, d.commit_sha, d.dll_sha256 LIMIT 1) AS same_version,
       (SELECT d.len FROM rel d WHERE d.mid = e.di->>0
         ORDER BY d.version, d.variant, d.commit_sha, d.dll_sha256 LIMIT 1) AS same_length,
       (SELECT bool_and(d.mid IS NOT NULL) FROM rel d
         WHERE d.version = e.build_version
           AND d.variant = COALESCE(e.build_variant, '')) AS release_known,
       EXISTS (SELECT 1 FROM mod_release_digests d
                WHERE d.version = e.build_version AND d.variant = COALESCE(e.build_variant, '')
                  AND d.commit_sha = COALESCE(e.build_commit, '')
                  AND d.dll_sha256 = COALESCE(e.dll_sha256, '')) registered,
       e.dll_sha256 IN (SELECT r.dll_sha256 FROM mod_release_digests r WHERE r.source = 'release') released,
       EXISTS (SELECT 1 FROM mod_release_digests n WHERE n.dll_sha256 = e.dll_sha256) in_register,
       EXISTS (SELECT 1 FROM mod_release_digests o
                WHERE o.version = e.build_version AND o.commit_sha = e.build_commit AND o.commit_sha <> ''
                  AND o.source = 'release') release_stated,
       EXISTS (SELECT 1 FROM players p JOIN admin_users a ON a.steam_id = p.steam_id
                WHERE p.id = e.seat_player_id) on_roster
  FROM rec e"""
OB_LISTED_SQL = ("SELECT dll_sha256 sha FROM own_test_builds "
              "WHERE dll_sha256 = ANY(CAST(:shas AS varchar[])) "
              "AND dll_sha256 NOT IN (SELECT dll_sha256 FROM mod_release_digests WHERE source = 'release')")


def _ob_is_beta(sha: str) -> str:
    """The test of one build id, to stand behind WHERE or AND: it is not registered as a release, and it is on the
    list or registered with the source `beta`."""
    return ("%s NOT IN (SELECT dll_sha256 FROM mod_release_digests WHERE source = 'release')\n"
            "   AND (EXISTS (SELECT 1 FROM own_test_builds t WHERE t.dll_sha256 = %s)\n"
            "     OR EXISTS (SELECT 1 FROM mod_release_digests d WHERE d.dll_sha256 = %s AND d.source = 'beta'))"
            % (sha, sha, sha))


# Who ran a beta version in the 1v1 games `:ids`, by the seat records of each game: the stable keys tied to it, its
# room and its two players. A room can hold several games, so the room alone names none.
OB_BETA_SQL = """
SELECT DISTINCT CAST(m.id AS text) game, p.steam_id
  FROM (SELECT match_id, stable_game_key FROM seat_evidence_games WHERE match_id = ANY(CAST(:ids AS uuid[]))
        UNION
        SELECT match_id, stable_game_key FROM identity_clock_games WHERE match_id = ANY(CAST(:ids AS uuid[]))) g
  JOIN matches m ON m.id = g.match_id
  JOIN seat_evidence e ON e.stable_game_key = g.stable_game_key AND e.attach_key = m.photon_room_id
   AND ((e.seat_player_id = m.player1_id AND e.other_player_id = m.player2_id)
     OR (e.seat_player_id = m.player2_id AND e.other_player_id = m.player1_id))
  JOIN players p ON p.id = e.seat_player_id
 WHERE """ + _ob_is_beta("e.dll_sha256")
# The same of the 2v2 and FFA games `:ids`, by the seat records tied to each.
OB_BETA_TEAM_SQL = """
SELECT DISTINCT CAST(e.match_id AS text) game, p.steam_id
  FROM team_evidence e
  JOIN players p ON p.id = e.seat_player_id
 WHERE e.match_id = ANY(CAST(:ids AS uuid[])) AND e.kind = 'seat'
   AND """ + _ob_is_beta("(e.payload #>> '{s,dll,0}')")
OB_RELEASED_SQL = ("SELECT EXISTS (SELECT 1 FROM mod_release_digests "
                   "WHERE dll_sha256 = CAST(:sha AS varchar) AND source = 'release') r")
OB_BUILDS_MAX = 20                            # the builds of the list that an answer tells
_OB_COMMIT = _ob_re.compile(_ob_re.escape(OB_COMMIT_NOTE) + "([0-9a-f]{%d})[0-9a-f]{%d}"
                            % (OB_COMMIT_SHOWN, 40 - OB_COMMIT_SHOWN))
# The newest builds of the list, none that is registered as a release. The build id is not read, and the account that
# put a build there is read as its player's name alone: null when it has no player, or no name but its own id.
OB_BUILDS_SQL = """
SELECT t.note, to_char(t.added_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') AS day,
       t.added_by_steam_id = CAST(:tool AS varchar) AS by_tool,
       (SELECT NULLIF(p.display_name, p.steam_id) FROM players p WHERE p.steam_id = t.added_by_steam_id) AS by_name
  FROM own_test_builds t
 WHERE t.dll_sha256 NOT IN (SELECT dll_sha256 FROM mod_release_digests WHERE source = 'release')
 ORDER BY t.added_at DESC, t.dll_sha256
 LIMIT CAST(:lim AS int)"""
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


async def ob_released(run, sha) -> bool:
    """True when a release is registered under this build id."""
    rows = await run(OB_RELEASED_SQL, {"sha": sha})
    return bool(rows and rows[0].get("r"))


async def ob_read(run, wants, have_table) -> tuple:
    """(records, listed) for `wants`, one (finding id, stable key, room, lo,
    hi) each: OB_RECORDS_SQL's rows, and the set of their builds on the list, never a
    registered release."""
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
    """The build ids "this is a beta version" puts on the list: of the
    game's records, those of an account on the admin roster whose build has an
    id, is not a registered one and is no release under another name."""
    return sorted({r["sha"] for r in recs
                   if r.get("sha") and r.get("on_roster") is True and r.get("registered") is not True
                   and r.get("released") is not True})


def ob_id_words(recs, listed):
    """The builds of a finding's game that are ours, as "build 0a1b2c3d, commit 4e5f60718", or None: those that are
    not registered and either ran on an account of the admin roster or are on the list. Of any other build, and of a
    registered one, nothing is said."""
    ours = {(r["sha"][:OB_SHA_SHOWN], (r.get("build_commit") or "")[:OB_COMMIT_SHOWN]) for r in recs
            if r.get("sha") and r.get("registered") is not True
            and (r.get("on_roster") is True or r["sha"] in listed)}
    return " and ".join("build " + sha + (", commit " + commit if commit else "")
                        for sha, commit in sorted(ours)) or None


def ob_player_files(recs, listed, seat) -> list:
    """The different files that the records of the one player `seat` state and that are neither registered nor on the
    list, one {"ids": finding ids, "versions": stated versions, "release"} each, without the file's id. A file is
    registered by its id alone, whatever version, variant or commit a record states beside it. "release": every one of
    these records states a version and a commit of a release, which is another file."""
    out = {}
    for r in recs:
        own = str(r.get("seat")) == str(seat)
        if not own or not r.get("sha") or r.get("in_register") is True or r["sha"] in listed:
            continue
        f = out.setdefault(r["sha"], {"ids": set(), "versions": set(), "release": True})
        f["ids"].add(int(r["fid"]))
        f["versions"].update([r["build_version"]] if r.get("build_version") else [])
        f["release"] = f["release"] and r.get("release_stated") is True
    return list(out.values())


OB_NAME_MAX = 64                              # the page's own cut of a name (admin_cheat_page.CP_NAME_MAX)
OB_FILE_CHANGED = ("The game of %s states the module id of release %s and another file, %s: "
                   "changed after the build.")
OB_FILE_ELSEWHERE = ("The game of %s states version %s and a module id that is not that release's: "
                     "a file that we do not know. It can be a build of ours that is neither registered nor on the list, "
                     "a build made elsewhere, or a file to which a tool gave a new id.")
OB_FILE_STATED = "This is what a player's game stated. It is no proof."


def _ob_who(rec) -> str:
    name = rec.get("player")
    return '"%s"' % name[:OB_NAME_MAX] if name else "one of the two players"


def _ob_length_words(stated, release) -> str:
    by = int(stated) - int(release)
    if by == 0:
        return "of the same length"
    return "%d byte%s %s" % (abs(by), "" if abs(by) == 1 else "s", "longer" if by > 0 else "shorter")


def ob_file_words(recs, listed):
    """How the files of a finding's game that are neither registered nor on the list came to be, as far as their
    records state it, each with the name of the record's player, or None: no such file, a record without a module id,
    or a stated version of which a release stands without one. A registered file, a release's or a beta's, is that
    file whatever version or commit its record states. Nothing is said of a file on an account of the admin roster
    either (ob_id_words names it)."""
    said = set()
    for r in recs:
        if not r.get("sha") or r["sha"] in listed or not r.get("module_id"):
            continue
        if r.get("on_roster") is True or r.get("in_register") is True:
            continue
        if r.get("same_version"):
            said.add(OB_FILE_CHANGED % (_ob_who(r), r["same_version"],
                                        _ob_length_words(r["file_length"], r["same_length"])))
        elif r.get("release_known") is True:
            said.add(OB_FILE_ELSEWHERE % (_ob_who(r), r["build_version"]))
    return " ".join([*sorted(said), OB_FILE_STATED]) if said else None


def ob_block(state, can_mark=False, can_unmark=False, id_words=None, file_words=None) -> dict:
    """What an answer says of one finding's build."""
    return {"state": state, "words": OB_STATE_WORDS.get(state), "can_mark": can_mark, "can_unmark": can_unmark,
            "id_words": id_words, "file_words": file_words}


def ob_blocks(recs, listed, have_table) -> dict:
    """{finding id: block} for every finding that has a record. The action
    needs the table."""
    by = {}
    for r in recs:
        by.setdefault(int(r["fid"]), []).append(r)
    return {fid: ob_block(ob_state_of(rs, listed),
                       bool(have_table and set(ob_markable(rs)) - listed),
                       bool(have_table and any(r.get("sha") in listed for r in rs)),
                       ob_id_words(rs, listed), ob_file_words(rs, listed))
            for fid, rs in by.items()}


async def ob_beta(run, ids, team_ids=()):
    """{game id: the Steam ids of the players who ran a beta version in it} of the 1v1 games `ids` and the 2v2 and FFA
    games `team_ids`; a game in which no record states one has no entry. One statement for each of the two. None
    before the table."""
    if not await ob_ready(run):
        return None
    out = {}
    for sql, asked in ((OB_BETA_SQL, ids), (OB_BETA_TEAM_SQL, team_ids)):
        if asked:
            for r in await run(sql, {"ids": sorted(set(asked))}):
                out.setdefault(r["game"], set()).add(r["steam_id"])
    return out


def ob_beta_block(players, ran):
    """The mark of a finding whose game a beta version was played in, or None when none of its players ran one.
    `players`: the finding's own, each with steam_id, name and marked; `ran`: the Steam ids of those who ran one.
    `who` is "player" for a player the finding marks (the first one listed when it marks nobody), "other" for
    another one, "both" for the two, or for everybody of the game."""
    about = {p["steam_id"] for p in players if p["marked"]} or {p["steam_id"] for p in players[:1]}
    who = [p for p in players if p["steam_id"] in ran]
    if not who:
        return None
    sides = {p["steam_id"] in about for p in who}
    names = [p["name"] or p["steam_id"] for p in who]
    said = " and ".join([", ".join(names[:-1])] * (len(names) > 1) + names[-1:])
    return {"who": "both" if len(sides) == 2 or len(who) == len(players) > 1
            else "player" if True in sides else "other",
            "words": "beta version, run by " + said, "steam_ids": [p["steam_id"] for p in who]}


async def ob_builds(run, have_table=None):
    """The newest builds on the list, at most OB_BUILDS_MAX, the newest first, each {"commit", "day", "by"}: the first
    digits of its commit, null unless its note is the one the drop tool writes; the UTC day it came onto the list; who
    put it there, the drop tool or a player's name, null when there is none. Empty when no build is on the list, None
    before the table. No build id, no whole commit, no note and no Steam id is in it."""
    if not (await ob_ready(run) if have_table is None else have_table):
        return None
    out = []
    for r in await run(OB_BUILDS_SQL, {"tool": OB_DROP_TOOL, "lim": OB_BUILDS_MAX}):
        commit = _OB_COMMIT.fullmatch(r["note"] or "")
        by = "the drop tool" if r["by_tool"] else (r["by_name"] or "")[:OB_NAME_MAX] or None
        out.append({"commit": commit.group(1) if commit else None, "day": r["day"], "by": by})
    return out


async def ob_add(run, shas, note, by) -> list:
    """Put `shas` on the list; those that were not on it, in order."""
    return sorted(r["sha"] for r in await run(OB_ADD_SQL, {"shas": list(shas), "note": note, "by": by}))


async def ob_remove(run, shas) -> list:
    """Take `shas` off the list; those that were on it, in order."""
    return sorted(r["sha"] for r in await run(OB_REMOVE_SQL, {"shas": list(shas)}))
