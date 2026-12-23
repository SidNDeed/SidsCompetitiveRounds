"""Ranked 2v2 and ranked FFA in the Cheats tab: how many of these games were
judged and how, which records are missing and why, whom the findings name, and
the read of one such game.

admin_cheat_page.py's build functions call it as the last step of a read, so an
answer about 1v1 games is whole before anything here runs:

  tm_look     what the server holds about judging these games pair by pair:
              `state` "ok", "not_ready" (the tables of team_attach.py are not
              there yet) or "unread" (it could not be asked this time), which
              modes and kinds of record the loaded revision's list
              (rule_pair) names, and `ev`, what the worker writes on a game it
              judges now: the revision, the code and the list.
  tm_games    /overview and /player `team_games`: the window's games by the
              word of each (GAME_WORDS), and their records by kind.
  tm_players  /players `mode_players`: whom the findings of the window name.
  tm_game     /game for a 2v2 or FFA game, by its id or its code.

The findings themselves are admin_cheat_page.mode_findings'. A count is null
when it was not read; a 0 is a count that was made. A game that was made
invalid, or whose series or lobby was, is in no count and shows no finding.

Which game is "judged" and what a missing record is called are team_attach.py's
own columns: `evaluated_rev` is the `ev` a game was judged under and begins with
the revision, `judged` holds one part per kind of record that was judged, and
`states` one word per player and kind. "Judged and nothing found" is said only
of the players `judged` names in `answered`: those about whom at least one check
could have made a finding from the records that were there. It is never said of
one whom `raised` names, nor of a game in which it names anybody: a check failed
there.

Every statement that reads a window runs under admin_cheat_page._mode_apart, and so does what the judging and the
findings say of one game: when they cannot be read, the game and its players are still answered.
Typed binds, no LATERAL join.
"""

from __future__ import annotations

from fastapi import HTTPException as _TmHTTPException

import admin_cheat_page as _tm_cp

# team_evidence.TEAM_KINDS, in the order the tab lists them (a test holds the two equal).
TM_KINDS = ("seat", "card", "combat", "identity_clock", "movement")
TM_KIND_NAMES = {"seat": "game record", "card": "card record", "combat": "combat record",
                 "identity_clock": "clock record", "movement": "movement record"}
TM_STATE_WORDS = {
    "ok": None,
    "not_ready": "This server does not keep these records yet.",
    "unread": "This could not be read this time.",
}
# The word of one game, in the order the answer lists them. The first four are judged games.
TM_GAME_WORDS = {
    "finding": "Judged: a finding stands.",
    "no_finding": "Judged: no finding.",
    "no_answer": "Judged, but not enough could be read or checked to say that nothing was found.",
    "answer_not_known": "Judged, no finding. Which players an answer was made about was not stored.",
    "judge_again": ("Judged before; its records, the list of checks or the code changed since, so it is judged "
                    "again."),
    "put_off": "The judging did not end. It is tried again a day later.",
    "waiting": "Waiting for its turn.",
    "older_rule_set": "Judged under an older rule set only.",
    "no_record": "Not judged: no card or combat record is tied to it.",
    "no_rule_listed": "Not judged: no check is listed for this mode.",
    "no_rule_set": "Not judged: this server has no rule set loaded.",
    "not_looked_at": "Not judged: the worker has not looked at this game.",
}
TM_JUDGED = ("finding", "no_finding", "no_answer", "answer_not_known")
# team_attach's word for a record -> a sentence about the record, never about the player.
TM_RECORD_WORDS = {
    "given": "Record received.",
    "twice": "Two records received. Neither is read.",
    "not_attached": "Record received, but not tied to this game.",
    "not_recording": ("No record. The mod version last seen for this player does not send this record, or the player "
                      "has never run the mod."),
    "intake_off": "The server was not taking these records.",
    "left_early": "No record. The player left before the end.",
    "not_known": "No record, cause not known.",
}
# What the judging of one kind of record says of one player of the game.
TM_PLAYER_WORDS = {
    "finding": "A finding names this player.",
    "no_finding": "Checked, no finding.",
    "no_answer": "Not enough could be read or checked to say that nothing was found about this player.",
    "answer_not_known": "Not known whether this player could be checked.",
    "not_judged": "Not judged.",
}
TM_SCAN = 2000          # the findings tm_players reads, newest first; `scan_capped` says when there are more

TM_READY_SQL = "SELECT to_regclass('team_evidence_games') IS NOT NULL AND to_regclass('rule_pair') IS NOT NULL AS ready"

# The ranked, valid games of the window, of one player with :pid (an FFA game that player sat out is not theirs).
# 2v2: the index on ended_at. FFA: ffa_matches has none on ended_at, so the table is read whole.
_TM_WINDOW = """
w AS (SELECT CAST('2v2' AS text) AS mode, m.id FROM team_matches m LEFT JOIN team_series s ON s.id = m.series_id
       WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND s.invalidated_at IS NULL
         AND m.ended_at >= CAST(:since AS timestamptz) AND m.ended_at <= CAST(:now AS timestamptz)
         AND (CAST(:pid AS uuid) IS NULL OR CAST(:pid AS uuid) IN (m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id))
      UNION ALL
      SELECT CAST('ffa' AS text), m.id FROM ffa_matches m LEFT JOIN ffa_lobbies l ON l.id = m.lobby_id
       WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND l.invalidated_at IS NULL
         AND m.ended_at >= CAST(:since AS timestamptz) AND m.ended_at <= CAST(:now AS timestamptz)
         AND (CAST(:pid AS uuid) IS NULL OR EXISTS (
              SELECT 1 FROM ffa_match_players x
               WHERE x.match_id = m.id AND x.player_id = CAST(:pid AS uuid) AND NOT x.absent)))"""
_TM_ONE = "\nw AS (SELECT CAST(:mode AS text) AS mode, CAST(:g AS uuid) AS id)"
# Whether the stored judging of either kind names somebody under KEY; with :pid, that player.
_TM_NAMES = """(CASE WHEN CAST(:pid AS uuid) IS NULL
                              THEN COALESCE(e.judged #> '{card,KEY}', '[]') <> '[]'
                                   OR COALESCE(e.judged #> '{combat,KEY}', '[]') <> '[]'
                              ELSE COALESCE(e.judged #> '{card,KEY}', '[]')
                                     @> to_jsonb(CAST(CAST(:pid AS uuid) AS text))
                                   OR COALESCE(e.judged #> '{combat,KEY}', '[]')
                                     @> to_jsonb(CAST(CAST(:pid AS uuid) AS text)) END)"""
# The games of `w`, each with its one word (TM_GAME_WORDS), of one player with :pid. The findings are read by the unique
# index that begins with (domain, scope), the game rows by their primary key (mode, game_id), the records of a game by
# ix_team_evidence_match. A stored finding of the loaded revision comes first: the list shows it, so no other word may
# stand for its game. A kind of record that is not in `judged` was not judged. A game judged under this revision but by
# other code or another list is one the worker judges again (JUDGE_CANDIDATES), as is one whose records changed. A game
# with no `states` was opened and never visited: nothing is known of its records yet.
_TM_WORD = """,
fnd AS (SELECT DISTINCT f.mode, f.game_id FROM seat_evidence_findings f
         WHERE f.domain = 'mode' AND f.scope = 'game' AND f.rules_rev = CAST(:rev AS varchar)
           AND (CAST(:pid AS uuid) IS NULL OR split_part(f.dedup_key, '|', 4) = CAST(CAST(:pid AS uuid) AS text))),
g AS (SELECT w.mode, w.id,
             CASE
               WHEN fnd.game_id IS NOT NULL THEN 'finding'
               WHEN e.game_id IS NULL THEN 'not_looked_at'
               WHEN CAST(:rev AS varchar) IS NULL THEN 'no_rule_set'
               WHEN NOT (w.mode = ANY(CAST(:listed AS text[]))) THEN 'no_rule_listed'
               WHEN e.judged ->> 'put_off' IS NOT NULL THEN 'put_off'
               WHEN e.evaluated_rev = CAST(:ev AS varchar)
                    AND (e.judged -> 'card' IS NOT NULL OR e.judged -> 'combat' IS NOT NULL) THEN
                 CASE
                   WHEN e.judged_signature IS DISTINCT FROM e.signature THEN 'judge_again'
                   WHEN """ + _TM_NAMES.replace("KEY", "answered") + """
                        AND NOT """ + _TM_NAMES.replace("KEY", "raised") + """ THEN 'no_finding'
                   WHEN (e.judged -> 'card' IS NULL OR e.judged #> '{card,answered}' IS NOT NULL)
                        AND (e.judged -> 'combat' IS NULL OR e.judged #> '{combat,answered}' IS NOT NULL)
                     THEN 'no_answer'
                   ELSE 'answer_not_known'
                 END
               WHEN e.evaluated_rev <> CAST(:ev AS varchar)
                    AND split_part(e.evaluated_rev, '|', 1) = CAST(:rev AS varchar) THEN 'judge_again'
               WHEN e.states IS NULL THEN 'waiting'
               WHEN NOT EXISTS (SELECT 1 FROM team_evidence r WHERE r.match_id = w.id AND r.mode = w.mode
                                   AND r.kind IN ('card', 'combat')) THEN 'no_record'
               WHEN split_part(e.evaluated_rev, '|', 1) <> CAST(:rev AS varchar) THEN 'older_rule_set'
               ELSE 'waiting'
             END AS word
        FROM w LEFT JOIN team_evidence_games e ON e.mode = w.mode AND e.game_id = w.id
        LEFT JOIN fnd ON fnd.mode = w.mode AND fnd.game_id = w.id)"""
TM_COUNTS_SQL = "WITH" + _TM_WINDOW + _TM_WORD + "\nSELECT mode, word, count(*) n FROM g GROUP BY mode, word"
TM_WORD_SQL = "WITH" + _TM_ONE + _TM_WORD + "\nSELECT word FROM g"
# The records of the games of `w`, by kind and word; of one player's own with :pid. A game no pass has visited yet has
# no states and is in none of them. The two jsonb_each of one row step together.
TM_RECORDS_SQL = "WITH" + _TM_WINDOW + """,
p AS (SELECT w.mode, (jsonb_each(e.states)).key AS player, (jsonb_each(e.states)).value AS kinds
        FROM w JOIN team_evidence_games e ON e.mode = w.mode AND e.game_id = w.id
       WHERE jsonb_typeof(e.states) = 'object'),
k AS (SELECT p.mode, (jsonb_each_text(p.kinds)).key AS kind, (jsonb_each_text(p.kinds)).value AS word
        FROM p WHERE CAST(:pid AS uuid) IS NULL OR p.player = CAST(CAST(:pid AS uuid) AS text))
SELECT mode, kind, word, count(*) n FROM k GROUP BY mode, kind, word"""

# Which of the pairs (game, player) :gids[i], :pids[i] stand: the player sits in that game. Primary keys on both sides.
TM_SEATED_SQL = """
SELECT v.n FROM unnest(CAST(:ns AS int[]), CAST(:gids AS uuid[]), CAST(:pids AS uuid[])) AS v(n, gid, pid)
  LEFT JOIN team_matches t ON t.id = v.gid
 WHERE v.pid IN (t.t1a_id, t.t1b_id, t.t2a_id, t.t2b_id)
    OR EXISTS (SELECT 1 FROM ffa_match_players x WHERE x.match_id = v.gid AND x.player_id = v.pid)"""
# The ranked, valid games of the window the named players played. One arm per place of a 2v2, each by its own index
# (player, ended_at); FFA by the index (player_id, match_id).
_TM_ARM = """SELECT CAST('2v2' AS text) AS mode, m.%s AS pid
  FROM team_matches m LEFT JOIN team_series s ON s.id = m.series_id
 WHERE m.%s = ANY(CAST(:ids AS uuid[]))
   AND m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND s.invalidated_at IS NULL
   AND m.ended_at >= CAST(:since AS timestamptz) AND m.ended_at <= CAST(:now AS timestamptz)
UNION ALL
"""
TM_PLAYED_SQL = "SELECT y.mode, y.pid, count(*) n FROM (\n" + "".join(
    _TM_ARM % (c, c) for c in ("t1a_id", "t1b_id", "t2a_id", "t2b_id")) + """SELECT CAST('ffa' AS text), x.player_id
  FROM ffa_match_players x JOIN ffa_matches m ON m.id = x.match_id LEFT JOIN ffa_lobbies l ON l.id = m.lobby_id
 WHERE x.player_id = ANY(CAST(:ids AS uuid[])) AND NOT x.absent
   AND m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND l.invalidated_at IS NULL
   AND m.ended_at >= CAST(:since AS timestamptz) AND m.ended_at <= CAST(:now AS timestamptz)) y
 GROUP BY y.mode, y.pid"""

# One game by its full id (primary keys) or by its code of 12 (the indexes of 143 and 163, whose expression this is).
_TM_FIND = """
SELECT CAST('2v2' AS text) AS mode, m.id, m.ended_at, m.is_ranked, m.series_id,
       (m.invalidated_at IS NULL AND s.invalidated_at IS NULL) AS valid
  FROM team_matches m LEFT JOIN team_series s ON s.id = m.series_id WHERE %s
UNION ALL
SELECT CAST('ffa' AS text), m.id, m.ended_at, m.is_ranked, m.lobby_id,
       (m.invalidated_at IS NULL AND l.invalidated_at IS NULL)
  FROM ffa_matches m LEFT JOIN ffa_lobbies l ON l.id = m.lobby_id WHERE %s
 LIMIT 2"""
_TM_BY_ID, _TM_BY_CODE = "m.id = CAST(:v AS uuid)", "LEFT(REPLACE(m.id::text, '-', ''), 12) = CAST(:v AS text)"
TM_BY_ID_SQL, TM_BY_CODE_SQL = (_TM_FIND % (w, w) for w in (_TM_BY_ID, _TM_BY_CODE))
TM_FFA_SEATS_SQL = "SELECT player_id, absent, left_early FROM ffa_match_players WHERE match_id = CAST(:g AS uuid)"
TM_ROW_SQL = """
SELECT CAST(states AS text) states, CAST(seen AS text) seen, CAST(judged AS text) judged, first_seen_at, judged_at,
       (evaluated_rev = CAST(:ev AS varchar) AND judged_signature IS NOT DISTINCT FROM signature) AS holds
  FROM team_evidence_games WHERE mode = CAST(:mode AS varchar) AND game_id = CAST(:g AS uuid)"""
# The findings of one game, by the unique index (domain, scope, dedup_key, rule_id): :keys holds every key one can have.
TM_GAME_FINDINGS_SQL = _tm_cp._MODE_VALID + """
   AND f.scope = 'game' AND f.dedup_key = ANY(CAST(:keys AS varchar[]))
 ORDER BY f.id DESC
 LIMIT CAST(:lim AS int)"""


def tm_state(teams):
    """The two keys every answer about these games begins with."""
    return {"state": teams["state"], "words": TM_STATE_WORDS[teams["state"]]}


async def _tm_look(read, rs):
    rows = await read(TM_READY_SQL, {})
    if not rows or rows[0]["ready"] is not True:
        return {"state": "not_ready", "listed": {}, "ev": None}
    if rs is None:
        return {"state": "ok", "listed": {}, "ev": None}
    # The worker's own statement and its own digest: another order or form of the same list would read as another list.
    # main.py has imported both modules, so the digest of the code is a value that is there. No level goes out.
    import rule_pair as _rp
    import team_attach as _ta
    entries = [{k: r[k] for k in _rp.ENTRY_KEYS} for r in await read(_rp.READ_SQL.text, {"rev": rs.rev})]
    listed = {}
    for e in entries:
        listed.setdefault(e["mode"], set()).add(e["kind"])
    return {"state": "ok", "listed": {m: sorted(kinds) for m, kinds in listed.items()},
            "ev": _ta.judged_as(rs.rev, entries)}


async def tm_look(db, rs):
    """{"state", "listed": mode -> kinds of record, "ev"} (the module text)."""
    async def work(read):
        return await _tm_look(read, rs)
    return await _tm_cp._mode_apart(db, work) or {"state": "unread", "listed": {}, "ev": None}


def tm_listed(teams, rs):
    """The modes the loaded revision's list of pair checks names; None when that could not be read this time. With no
    rule set loaded nothing is listed, whatever the look said."""
    return None if teams["state"] == "unread" and rs is not None else set(teams["listed"])


def _tm_binds(rs, teams, pid=None, **more):
    return dict({"rev": rs.rev if rs is not None else None, "ev": teams["ev"], "listed": sorted(teams["listed"]),
                 "pid": pid}, **more)


def tm_words(table, counts, name):
    """The counted words of one table in its order, then a word it does not know, which has no sentence."""
    order = list(table) + sorted(w for w in counts if w not in table)
    return [{"word": w, "words": table.get(w), name: counts[w]} for w in order if counts.get(w)]


def tm_modes(words, records, listed):
    """`team_games.modes` from the rows of TM_COUNTS_SQL and TM_RECORDS_SQL."""
    out = []
    for mode, (key, name) in _tm_cp.MODE_NAMES.items():
        games = {r["word"]: int(r["n"]) for r in words if r["mode"] == mode}
        kinds = {}
        for r in records:
            if r["mode"] == mode:
                kinds.setdefault(r["kind"], {})[r["word"]] = int(r["n"])
        judged = sum(games.get(w, 0) for w in TM_JUDGED)
        out.append({"mode": key, "name": name, "kinds_listed": list(listed.get(mode, ())),
                    "games": sum(games.values()), "games_judged": judged,
                    "games_with_finding": games.get("finding", 0), "games_not_judged": sum(games.values()) - judged,
                    "by_word": tm_words(TM_GAME_WORDS, games, "games"),
                    "records": [{"kind": k, "name": TM_KIND_NAMES.get(k), "given": kinds[k].get("given", 0),
                                 "not_read": tm_words(TM_RECORD_WORDS, dict(kinds[k], given=0), "records")}
                                for k in list(TM_KINDS) + sorted(set(kinds) - set(TM_KINDS)) if k in kinds]})
    return out


async def tm_games(db, teams, rs, since, now, pid=None):
    """`team_games`: the state, and per mode the window's games and records; with `pid` the games that player played,
    the word of each about that player, and their own records. `modes` is null when they were not read."""
    body = dict(tm_state(teams), modes=None)
    if teams["state"] != "ok":
        return body
    binds = _tm_binds(rs, teams, pid, since=since, now=now)

    async def work(read):
        words = await read(TM_COUNTS_SQL, binds)
        records = await read(TM_RECORDS_SQL, {k: binds[k] for k in ("since", "now", "pid")})
        return tm_modes(words, records, teams["listed"])
    modes = await _tm_cp._mode_apart(db, work)
    return dict(body, modes=modes) if modes is not None else dict(tm_state({"state": "unread"}), modes=None)


def tm_judged(team_games):
    """mode -> its judged games, out of tm_games' answer; None when they were not read."""
    if team_games["modes"] is None:
        return None
    mode = {key: m for m, (key, _name) in _tm_cp.MODE_NAMES.items()}
    return {mode[m["mode"]]: m["games_judged"] for m in team_games["modes"]}


def tm_named(rows):
    """[(row, marked player's id, the day or None)] of the findings that can be read, in the order of `rows`."""
    out = []
    for r in rows:
        details = _tm_cp.read_details(_tm_cp.row_details(r))
        got = (_tm_cp.pair_marked if r["scope"] == "game" else _tm_cp.mode_marked)(r, details)
        if got is not None:
            out.append((r, got[0], got[1]))
    return out


def tm_ranked(named, declared):
    """One entry per named player, most findings first, then most games and days, then by id."""
    acc = {}
    for r, pid, day in named:
        a = acc.setdefault(pid, {"findings": 0, "games": set(), "days": set(), "modes": {}, "cheats": {}})
        a["findings"] += 1
        if day is None:
            a["games"].add(str(r["game_id"]))
        else:
            a["days"].add(day)               # one date, also when both modes have a finding of it
        a["modes"][r["mode"]] = a["modes"].get(r["mode"], 0) + 1
        cheat = _tm_cp.filed_cheat(declared, r["rule_id"])
        a["cheats"][cheat] = a["cheats"].get(cheat, 0) + 1
    return sorted(acc.items(), key=lambda kv: (-kv[1]["findings"], -len(kv[1]["games"]) - len(kv[1]["days"]), kv[0]))


async def tm_players(db, teams, rs, since, now, declared, limit):
    """`mode_players`: the players whom findings of the window in ranked 2v2 and ranked FFA name, both kinds of finding
    (a day, one game) together. It adds nothing to the 1v1 ranking beside it."""
    empty = {"players": None, "players_total": None, "more": None, "findings_total": None, "findings_unnamed": None,
             "scan_capped": None}
    body = dict(tm_state(teams), **empty)
    if teams["state"] == "unread":
        return body
    if teams["state"] == "not_ready" and not _tm_cp.day_modes(rs):
        return body                          # no finding can stand, and none was counted
    if rs is None:
        return dict(body, players=[], players_total=0, more=False, findings_total=0, findings_unnamed=0,
                    scan_capped=False)

    async def work(read):
        rows = await read(_tm_cp.MODE_FINDINGS_SQL, _tm_cp._mode_binds(rs, since, now, lim=TM_SCAN))
        named = await _tm_cp._cp_off_loop(tm_named, rows)
        if named:
            seated = {r["n"] for r in await read(TM_SEATED_SQL, {
                "ns": list(range(len(named))), "gids": [str(r["game_id"]) for r, _p, _d in named],
                "pids": [p for _r, p, _d in named]})}
            named = [x for i, x in enumerate(named) if i in seated]
        ranked = tm_ranked(named, declared)
        shown = ranked[:limit]
        ids = [p for p, _a in shown]
        names = {str(p["id"]): p for p in await read(_tm_cp.MODE_OTHERS_SQL, {"ids": ids})} if ids else {}
        played = {(r["mode"], str(r["pid"])): int(r["n"]) for r in await read(
            TM_PLAYED_SQL, {"ids": ids, "since": since, "now": now})} if ids else {}
        total = int(rows[0]["total"]) if rows else 0
        return {"players": [{
            "steam_id": (names.get(p) or {}).get("steam_id"),
            "name": _tm_cp._cp_name((names.get(p) or {}).get("display_name")),
            "findings": a["findings"], "games": len(a["games"]), "days": len(a["days"]),
            "by_mode": [{"mode": key, "findings": a["modes"].get(m, 0), "games_played": played.get((m, p), 0)}
                        for m, (key, _n) in _tm_cp.MODE_NAMES.items()],
            "by_cheat": [{"key": k, "name": _tm_cp.CHEAT_NAME[k], "findings": a["cheats"][k]}
                         for k in _tm_cp.CHEAT_KEYS if k in a["cheats"]]} for p, a in shown],
            "players_total": len(ranked), "more": len(ranked) > limit, "findings_total": total,
            "findings_unnamed": len(rows) - len(named), "scan_capped": total > len(rows)}
    got = await _tm_cp._mode_apart(db, work)
    return dict(body, **got) if got is not None else dict(tm_state({"state": "unread"}), **empty)


# -- one game --------------------------------------------------------------------

def _tm_object(value):
    """A stored object from its text, else {}."""
    got = _tm_cp._cp_decoded(value)[0] if isinstance(value, str) else None
    return got if isinstance(got, dict) else {}


def tm_player_word(judged, kind, pid, named, whole=True):
    """The word (TM_PLAYER_WORDS) of one player and kind: `judged` is the game row's, `named` the (kind, player) of the
    findings this answer shows; `whole` False when it does not show them all, and then nobody is without a finding."""
    if (kind, pid) in named:
        return "finding"
    part = judged.get(kind)
    if not isinstance(part, dict):
        return "not_judged"
    who = part.get("answered")
    if not isinstance(who, list) or not whole:
        return "answer_not_known"
    return "no_finding" if pid in who else "no_answer"


def tm_game_players(mode, seats, ffa, row, named, current, whole=True):
    """The players of one game in the order of their places, each with a word per kind of record. `current` False: the
    game's stored judging is not one of the loaded rule set over the records it has now, so it says nothing here (a
    finding that stands is still named). Nor does it of a player who sat the game out: the worker judges only those who
    played."""
    states, seen, judged = (_tm_object(row.get(k)) for k in ("states", "seen", "judged"))
    sat = {str(r["player_id"]): r for r in ffa}
    out = []
    for p in sorted(seats, key=lambda p: p["place"]):
        pid = str(p["pid"])
        kinds, had = states.get(pid), seen.get(pid)
        kinds = kinds if isinstance(kinds, dict) else {}
        records = [{"kind": k, "name": TM_KIND_NAMES[k], "word": kinds[k], "words": TM_RECORD_WORDS.get(kinds[k])}
                   for k in TM_KINDS if isinstance(kinds.get(k), str)]
        played = mode == "2v2" or (pid in sat and not sat[pid]["absent"])
        checks = []
        for k in _tm_cp.PAIR_KINDS:
            word = tm_player_word(judged if current and played else {}, k, pid, named, whole)
            checks.append({"kind": k, "name": TM_KIND_NAMES[k], "word": word, "words": TM_PLAYER_WORDS[word]})
        out.append({"steam_id": p["steam_id"], "name": _tm_cp._cp_name(p["display_name"]), "seat": int(p["place"]),
                    "team": int(p["place"]) // 2 + 1 if mode == "2v2" else None,
                    "played": played,
                    "left_early": bool(sat[pid]["left_early"]) if pid in sat else None,
                    "mod_version_seen": had.get("mod_version") if isinstance(had, dict) else None,
                    "records": records, "checks": checks})
    return out


def tm_near(judged, current):
    """Per judged kind, what fired and is no finding: `below_need` (too few other players' records show it) and
    `turned` (one record alone disagrees with everybody), and how often a check, or the judging of a pair, failed."""
    out = []
    for k in (_tm_cp.PAIR_KINDS if current else ()):
        counts = judged[k].get("counts") if isinstance(judged.get(k), dict) else None
        if isinstance(counts, dict):
            out.append(dict({"kind": k, "name": TM_KIND_NAMES[k]},
                            **{n: counts[n] if _tm_cp._is_count(counts.get(n)) else None
                               for n in ("below_need", "turned", "rule_errors")}))
    return out


async def tm_game(db, raw, now):
    """The body of the game read for a 2v2 or FFA game. `raw`: 12 or 32 hex, as the read parsed it; no 1v1 game has
    it. 404, the answer of the 1v1 look alone, unless exactly one game is found: also when the look here fails or runs
    out of time. `mode_findings` is null when the game's findings are not shown, and `team_game` says why. The game and
    its players are the answer itself: they stand when what the judging says of them could not be read ("unread").
    `beta_ready` as in the other reads (admin_cheat_page.beta_marks); false when no finding was read."""
    async def find(read):
        return await read(TM_BY_ID_SQL if len(raw) == 32 else TM_BY_CODE_SQL, {"v": raw})
    rows = await _tm_cp._mode_apart(db, find)
    if rows is None or len(rows) != 1:
        raise _TmHTTPException(404, "not_found")
    g = rows[0]
    mode, gid = g["mode"], str(g["id"])
    word, rs, _reason = _tm_cp.loaded_rules()
    rules_state, rev = _tm_cp.rules_words(word, rs)
    teams = await tm_look(db, rs)

    async def read(sql, binds):
        return await _tm_cp._cp_rows(db, sql, binds)

    async def own_limit():
        """The read's own time limit again: _mode_apart leaves its short one on the transaction."""
        await read(_tm_cp.MODE_LIMIT_SQL, {"ms": str(int(_tm_cp.CP_STATEMENT_TIMEOUT_MS))})
    await own_limit()
    seats = await read(_tm_cp.MODE_PLAYERS_SQL, {"teams": [gid] if mode == "2v2" else [],
                                                 "ffas": [gid] if mode == "ffa" else []})
    ffa = await read(TM_FFA_SEATS_SQL, {"g": gid}) if mode == "ffa" else []

    async def judging(read):
        """(the game's word, its row, its findings, whom they name, whether all of them are shown)"""
        said = (await read(TM_WORD_SQL, _tm_binds(rs, teams, mode=mode, g=gid)))[0]["word"]
        row = (await read(TM_ROW_SQL, {"mode": mode, "g": gid, "ev": teams["ev"]}) or [{}])[0]
        keys = ["pair %s|%s|%s|%s" % (mode, gid, k, p["pid"]) for k in _tm_cp.PAIR_KINDS for p in seats]
        stored = await read(TM_GAME_FINDINGS_SQL, {"rev": rev, "keys": keys, "lim": _tm_cp.BOUNDS["GAME_FINDINGS"]})
        if not stored:
            return said, row, {"items": [], "total": 0}, set(), True
        findings = await _tm_cp._mode_entries(read, stored, {r.id: r for r in rs.rules},
                                              await _tm_cp.declared_cheats(db, rev, read))
        # by the key alone, one of `keys`: a finding whose details cannot be read still stands for its player
        named = {tuple(r["dedup_key"].split("|")[2:]) for r in stored}
        whole = findings["total"] <= len(stored)
        return said, row, findings, named, whole
    said, row, findings, named, whole = None, {}, None, set(), True
    beta_ready = False
    if g["is_ranked"] is not True:
        said, words = "not_ranked", "Not judged: this game is not ranked."
    elif g["valid"] is not True:
        said, words = "invalid", "This game was made invalid. What was found in it is not shown."
    elif teams["state"] != "ok":
        words = None
    else:
        got = await _tm_cp._mode_apart(db, judging)
        if got is not None:
            beta_ready = await _tm_cp.beta_marks(db, (), got[2])
        await own_limit()
        if got is None:
            teams = dict(teams, state="unread")
        else:
            said, row, findings, named, whole = got
        words = TM_GAME_WORDS.get(said)
    current = said in TM_JUDGED and row.get("holds") is True
    judged = _tm_object(row.get("judged"))
    players = tm_game_players(mode, seats, ffa, row, named, current, whole)
    if teams["state"] == "unread":
        for p in players:
            p["checks"] = []                 # it was not read whether anybody was judged: no word, "not judged" neither
    iso = _tm_cp._ae._iso
    body = {"generated_at": iso(now), "rules_state": rules_state, "rules_rev": rev,
            "game": {"match_id": None, "game_id": gid, "code": _tm_cp._ae._code(gid), "ended_at": iso(g["ended_at"]),
                     "mode": _tm_cp.MODE_NAMES[mode][0], "ranked": g["is_ranked"] is True,
                     "series_id": str(g["series_id"]) if g["series_id"] else None,
                     "game_valid": g["valid"] is True},
            "mode_findings": findings, "beta_ready": beta_ready,
            "team_game": dict(tm_state(teams), word=said, word_words=words,
                              kinds_listed=list(teams["listed"].get(mode, ())),
                              looked_at=iso(row.get("first_seen_at")),
                              # the worker also stamps a judging that did not end (team_attach.PUT_OFF)
                              judged_at=None if "put_off" in judged else iso(row.get("judged_at")),
                              near=tm_near(judged, current), players=players),
            **_tm_cp.GENERAL_NOTES}
    return _tm_cp.cp_whole(db, body)
