"""The Session report's block and aim values (R-008): one read-only statement of
its own, the pure rules over its rows, and the attach step. What the Cheats tab
has too is not here: aim_normal.py (the aim figures of a record, the normal
band), play_why.py (the `why` words), admin_cheat_play.py (the usual ranges).

GET /api/v1/report?stats=1 carries, beside `pstats` (session_stats.py, which
this module does not change):
  game["blk"]    a list, one part per player of the game, in every mode;
  game["aim2"]   a list, one part per player, on ranked 1v1 games only;
  envelope["aim_edges"], ["aim_normal"], ["blk_normal"], ["usual"]   once, when
                 the answer holds a ranked 1v1 game.
Without the word nothing here runs. Nothing here is read by a check or a
finding, and no value here moves a result, a rating, gold or a stored row.

TWO KINDS OF RANGE, the Cheats tab's own objects, one reading for both pages:
  usual                    over SINGLE games (hit share, block share, middle of
                           the aim, ping): for the values of one game
  aim_normal, blk_normal   over PLAYERS, each by all their games of the days
                           read: never for one game, which wanders far more
A range that cannot be read says `not_read` and costs the report nothing else.

THREE STATES, never mixed: "ok" is measured; "none" is measured and nothing
happened; "missing" is not recorded, and then the part has no number key.
"omit" says the game's parts did not fit under the body's bound.

WHERE EACH NUMBER COMES FROM
  used, ok           the game's stored counters, as the body's `totals` show
                     them (NULL is absent there, never zero)
  faced, absorbed    seat_evidence.payload `imp` [0] and [1] of the player's OWN
                     record: the opponent's bullets that reached the player's
                     body, and those of them that a block took
  refused            combat_evidence.payload `b5_tot.own_refused`, own record
  echo               entries of the own seat record's `blk_sent` of kind 3
  hist, n, no_sight  the own combat record's `a1s` and its `a1sum` row
  spr                the own combat record's `gun_s` rows
A record belongs to a game only when its attach key is the game's room key and
its two players are the game's two players. Of two records of one player for a
game the newest received counts.

A missing part carries a `why` word only when stored columns prove it
(play_why.py); otherwise it carries none, and so do a seat record's values when
the seats statement did not answer, and a combat record's values when the
record is stored and the worker's pass has not attached it to its game yet (a
report opened right after the game). The word `mode` stands for a game
that is no ranked 1v1 (matches.is_ranked, or another mode's table), and never
for the used/ok counters, which every mode's table has. An aim part whose combat
record is stored but does not hold the whole of the player's aim carries
`reason` (and `spr_reason`) "record_partial"; `spr_reason` alone where only the
list of the gun's states was cut. A measured aim part names its
`consts_version`: aims are compared only within one measurement version.

Every name of this module and of its imports has its own prefix: the route
manifest folds a module's names into the fingerprint of each route that
reaches the same name.
"""

from contextlib import contextmanager as _rplay_context

import admin_cheat_play as _rplay_pl
import aim_normal as _rplay_an
import play_why as _rplay_pw

RPLAY_MATCHES_MAX = 24            # the session report's games
RPLAY_KIND_ECHO = 3               # a blk_sent entry's kind for an Echo block (the client's own code)
RPLAY_USUAL_MS = 2000             # what one report may spend on the band, and again on the usual ranges together

# The newest seat record of each of a game's two players, or one row with the
# seat columns NULL when the game has none: at most two rows per game, so the
# limit of four never cuts one. The game's room key is compared here and never
# selected. `p1_combat`, `p2_combat`: a combat record of that player about the
# other one is stored for this room, attached to the game or not; found by
# ix_combat_evidence_attach (attach_key, migration 390). Several of them for one
# player are one row here too.
RPLAY_SEATS_SQL = (
    "SELECT DISTINCT ON (rpm.id, rpe.seat_player_id) "
    " rpm.id AS match_id, rpm.player1_id, rpm.player2_id, rpm.reported_by, "
    " rpm.reporter_mod_version, "
    " (rp1.id IS NOT NULL AND rp1.steam_auth_seen_at IS NULL AND rp1.mod_seen_at IS NULL "
    "  AND rp1.mod_version IS NULL) AS p1_never, "
    " (rp2.id IS NOT NULL AND rp2.steam_auth_seen_at IS NULL AND rp2.mod_seen_at IS NULL "
    "  AND rp2.mod_version IS NULL) AS p2_never, "
    " (rpc1.id IS NOT NULL) AS p1_combat, (rpc2.id IS NOT NULL) AS p2_combat, "
    " rpe.seat_player_id, rpe.payload->'imp' AS imp, rpe.payload->'blk_sent' AS blk_sent, "
    " rpe.payload->'omit'->>'blk_sent' AS blk_omit, rpe.payload->>'other_build' AS other_build, "
    " rpe.lists_purged_at "
    "FROM matches rpm "
    "LEFT JOIN players rp1 ON rp1.id = rpm.player1_id "
    "LEFT JOIN players rp2 ON rp2.id = rpm.player2_id "
    "LEFT JOIN combat_evidence rpc1 ON rpc1.attach_key = rpm.photon_room_id "
    " AND rpc1.seat_player_id = rpm.player1_id AND rpc1.other_player_id = rpm.player2_id "
    "LEFT JOIN combat_evidence rpc2 ON rpc2.attach_key = rpm.photon_room_id "
    " AND rpc2.seat_player_id = rpm.player2_id AND rpc2.other_player_id = rpm.player1_id "
    "LEFT JOIN seat_evidence rpe ON rpe.attach_key = rpm.photon_room_id "
    " AND ((rpe.seat_player_id = rpm.player1_id AND rpe.other_player_id = rpm.player2_id) "
    "  OR (rpe.seat_player_id = rpm.player2_id AND rpe.other_player_id = rpm.player1_id)) "
    "WHERE rpm.id = ANY(CAST(:rp_ids AS uuid[])) "
    "ORDER BY rpm.id, rpe.seat_player_id, rpe.received_at DESC, rpe.id DESC LIMIT CAST(:rp_n AS integer)")

# The limits of the seats statement, for its savepoint alone. The client gives a
# report 20 seconds; the seat records may take 2 of them, as the band may, and
# as the usual ranges may together. A read waits only for a lock that shuts the
# whole table (a schema change takes one), and for that half a second is enough.
RPLAY_SEATS_MS = 2000
RPLAY_SEATS_LOCK_MS = 500
RPLAY_LIMITS_SQL = ("SELECT set_config('lock_timeout', CAST(:lt AS text), true),"
                    " set_config('statement_timeout', CAST(:st AS text), true)")

# Every statement that reads a stored row. The two that set a time limit
# (RPLAY_LIMITS_SQL, admin_cheat_play.PL_LIMIT_SQL) read none.
RPLAY_STATEMENTS = {"seats": RPLAY_SEATS_SQL, "band": _rplay_an.AN_SQL,
                    "usual_games": _rplay_pl.PL_ONE_GAMES_SQL, "usual_blocks": _rplay_pl.PL_USUAL_SQL,
                    "usual_aims": _rplay_pl.PL_ONE_AIM_SQL}


# -- reading stored values ----------------------------------------------------------

def rplay_int(v):
    """v as an int, or None when it does not read as one."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return None


def rplay_json(v):
    """A jsonb column as a Python value, whether the driver decoded it or not."""
    import json
    if isinstance(v, (str, bytes)):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def rplay_field(rec, key, field):
    """One named field of a combat record's fixed row, or None."""
    import combat_measures
    at = (dict(combat_measures.IX).get(key) or {}).get(field)
    row = rec.get(key) if isinstance(rec, dict) else None
    if at is None or not isinstance(row, list) or at >= len(row):
        return None
    return rplay_int(row[at])


def rplay_missing(state_key, why, partial=False):
    """The keys of a value that is not there: its state, and beside it the word
    and the reason when there is one. `partial`: the record is stored and does
    not hold the whole of the value."""
    stem = state_key[:-len("state")]
    out = {state_key: "missing"}
    if partial:
        out[stem + "reason"] = "record_partial"
    if why:
        out[stem + "why"] = why
    return out


# -- one player's block part ---------------------------------------------------------

def rplay_deleted_block(body_id):
    """A deleted account: its id and missing states, no number and no word."""
    return {"id": str(body_id), "state": "missing", "hit_state": "missing",
            "ref_state": "missing", "echo_state": "missing", "card_state": "missing"}


def rplay_block_part(body_id, *, mode, ranked, totals, seat, combat, never=False, build=None, seat_read=True,
                     combat_stored=False):
    """One player's `blk` part. `totals`: the body's stored counters of this
    player in this game; `seat`: the player's own seat record as
    rplay_facts gives it, or None; `combat`: the player's own row of the
    combat loader ({"rec", "purged"}), or None. `seat_read`: the seats statement
    answered for this game. When it did not, nobody knows whether the seat
    record came, so its values get no word. `combat_stored`: the player's own
    combat record is stored, whether the loader has it or not."""
    rec = combat.get("rec") if combat else None
    rec = rec if isinstance(rec, dict) else None
    out = {"id": str(body_id)}
    known = {"ranked": ranked, "never": never, "build": build}
    came = combat is not None or combat_stored
    sibling = came and seat_read     # then the seat record did not come

    used, ok = rplay_int(totals.get("blocks")), rplay_int(totals.get("blocks_ok"))
    if used is None:
        out.update(rplay_missing("state", _rplay_pw.pw_counter(
            never=never, build=build, record=seat is not None or came,
            own_volleys=rplay_field(rec, "tot_s", "volleys") if rec else None)))
    else:
        out["state"], out["used"] = ("ok" if used else "none"), used
        if ok is not None:
            out["ok"] = ok

    imp = seat["imp"] if seat else None
    if imp is None:
        out.update(rplay_missing("hit_state", _rplay_pw.pw_record(
            came=seat is not None, sibling=sibling, **known)))
    else:
        out["hit_state"] = "ok" if imp[0] else "none"
        out["faced"], out["absorbed"] = imp

    # The count is one of the sums a record keeps when its lists are removed,
    # so a purged record still answers it.
    refused = rplay_field(rec, "b5_tot", "own_refused") if rec else None
    if refused is None:
        out.update(rplay_missing("ref_state", _rplay_pw.pw_record(
            came=came, sibling=seat is not None, **known)))
    else:
        out["ref_state"], out["refused"] = ("ok" if refused else "none"), refused

    echo = seat["echo"] if seat and not seat["purged"] else None
    if echo is None:
        out.update(rplay_missing("echo_state", _rplay_pw.pw_record(
            came=seat is not None, purged=bool(seat and seat["purged"]), sibling=sibling, **known)))
    else:
        out["echo_state"], out["echo"] = ("ok" if echo else "none"), echo

    # No client records which blocks a card made; there is no column to read.
    out["card_state"], out["card_why"] = "missing", "card_blocks_not_recorded"
    return out


# -- one player's aim part -----------------------------------------------------------

def rplay_aim_part(body_id, *, combat, seat_known=False, never=False, build=None, combat_stored=False):
    """One player's `aim2` part on a ranked 1v1 game, from that player's own
    combat record. `seat_known`: the player's own seat record is stored;
    `combat_stored`: so is the combat record, whether the loader has it or not.
    Only a record that was read can be said to be partial."""
    out = {"id": str(body_id)}
    rec = combat.get("rec") if combat else None
    rec = rec if isinstance(rec, dict) else {}
    rows = rec.get("a1sum")
    aim = _rplay_an.an_own_volleys(rec.get("a1s"), rows[0] if isinstance(rows, list) and rows else None,
                                   rec.get("caps"), rec.get("drop"))
    known = {"came": combat is not None or combat_stored, "never": never, "build": build, "sibling": seat_known}
    if aim is None:
        out.update(rplay_missing("state", _rplay_pw.pw_record(**known), partial=combat is not None))
    elif aim[1]:
        hist, n, no_sight = aim
        out.update({"state": "ok", "consts_version": rplay_int(rec.get("consts")),
                    "n": n, "no_sight": no_sight, "hist": hist,
                    "mid": _rplay_an.an_hist_bound(hist, 0.5), "p80": _rplay_an.an_hist_bound(hist, 0.8)})
    else:
        out["state"], out["n"] = "none", 0
    # The gun's own spread is a list of the record, and leaves it before the histogram does.
    purged = bool(combat and combat.get("purged"))
    omit = rec.get("omit")
    spreads = _rplay_an.an_spreads(rec.get("gun_s"), omit.get("gun_s") if isinstance(omit, dict) else None)
    spr = None if aim is None or purged else _rplay_an.an_lower_middle(spreads or ())
    if spr is None:
        out.update(rplay_missing("spr_state", _rplay_pw.pw_record(purged=purged, **known),
                                 partial=combat is not None and (aim is None or spreads is None)))
    else:
        out["spr_state"], out["spr"] = "ok", spr
    return out


def rplay_consts_version():
    """The current measurement version: the newest one the server reads."""
    import combat_measures
    return max(combat_measures.W["consts_known"])


# -- the statements --------------------------------------------------------------------

async def rplay_rows(db, sql, params, limited=False):
    """The rows of one of RPLAY_STATEMENTS, or None when it failed. It runs in
    a savepoint, so a failure costs these parts and never the report that
    released clients read. It runs under RPLAY_SEATS_MS and RPLAY_SEATS_LOCK_MS,
    and its savepoint is always rolled back, also when it was answered: that
    puts back the two limits that stood before, and it wrote nothing.
    `limited`: under the time limit of rplay_time instead, and after an answer
    the page's own limit is set, as pl_games_usual sets it."""
    from sqlalchemy import text
    try:
        async with db.begin_nested() as savepoint:
            if not limited:
                await db.execute(text(RPLAY_LIMITS_SQL), {"lt": str(RPLAY_SEATS_LOCK_MS), "st": str(RPLAY_SEATS_MS)})
                rows = (await db.execute(text(sql), params)).mappings().all()
                await savepoint.rollback()
                return rows
            rows = await _rplay_pl._pl_one_run(db, sql, params)
            await db.execute(text(_rplay_pl.PL_LIMIT_SQL), {"ms": str(_rplay_pl._pl_cp.CP_STATEMENT_TIMEOUT_MS)})
            return rows
    except Exception as ex:
        name = next((n for n, s in RPLAY_STATEMENTS.items() if s == sql), "?")
        print(f"[RPLAY-UNREAD] {name}: {type(ex).__name__}")
        return None


@_rplay_context
def rplay_time(db):
    """RPLAY_USUAL_MS for the statements inside that admin_cheat_play._pl_one_run
    sends, all together: it takes its limits from the session's deadline, and a
    report has none of its own."""
    info = getattr(db, "info", None)
    if isinstance(info, dict):                 # _pl_one_run keeps PL_ONE_KEEP_MS of this for its page
        info[_rplay_pl._pl_cp._CP_DEADLINE] = _rplay_pl._pl_cp._cp_clock() + (
            RPLAY_USUAL_MS + _rplay_pl.PL_ONE_KEEP_MS) / 1000.0
    try:
        yield
    finally:
        if isinstance(info, dict):
            info.pop(_rplay_pl._pl_cp._CP_DEADLINE, None)


async def rplay_band(db):
    """The normal band of the current measurement version, today (UTC)."""
    from datetime import datetime, timezone

    async def rows(session, sql, params):
        return await rplay_rows(session, sql, params, limited=True)
    with rplay_time(db):
        return await _rplay_an.aim_normal(db, rplay_consts_version(), datetime.now(timezone.utc).date(), rows=rows)


def rplay_held(name):
    """A range that is held in this process and still good, or None."""
    held = _rplay_an._AN_CACHE.get(name)
    return held if held is not None and _rplay_an._an_clock() < held[0] else None


async def rplay_usual(db):
    """{"usual", "blk_normal"}: the ranges over single games, and the blocks'
    range over players, which comes with the same reading. The report's LAST
    read: its time limit stays on the transaction. One that fails is held as
    `not_read` by pl_games_usual and not tried again at once."""
    from datetime import datetime, timezone
    one, blocks = rplay_held(_rplay_pl.PL_ONE_HELD), rplay_held(_rplay_pl.PL_USUAL_HELD)
    if one and not blocks and one[1]["block_share"]["reason"] != "not_read":
        _rplay_an._AN_CACHE.pop(_rplay_pl.PL_ONE_HELD, None)     # the two are read together, never one alone
    with rplay_time(db):
        usual = await _rplay_pl.pl_games_usual(db, datetime.now(timezone.utc))
    blocks = rplay_held(_rplay_pl.PL_USUAL_HELD)
    return {"usual": usual, "blk_normal": dict(blocks[1]) if blocks else
            _rplay_pl.pl_usual_answer("missing", "not_read", None)}


def rplay_seat(row):
    """What the parts use of one seat record: `imp` as (faced, absorbed) or
    None, the number of Echo blocks or None when the list is incomplete or
    unreadable, and whether its lists were removed."""
    imp = rplay_json(row["imp"])
    pair = [rplay_int(x) for x in imp[:2]] if isinstance(imp, list) else []
    sent = rplay_json(row["blk_sent"])
    echo = None
    if isinstance(sent, list) and rplay_int(row["blk_omit"]) == 0:
        echo = sum(1 for e in sent if isinstance(e, list) and len(e) > 1 and e[1] == RPLAY_KIND_ECHO)
    return {"imp": tuple(pair) if len(pair) == 2 and None not in pair else None,
            "echo": echo, "purged": row["lists_purged_at"] is not None}


def rplay_facts(rows):
    """{match id: {"seat": {pid: rplay_seat}, "never": {pid: bool}, "combat":
    {pid: bool}, "build": {pid: (major, minor, patch)}}} from the rows of the
    seats statement. Of two seat records of one player for a game the first row
    counts: the statement gives the newest first. `combat`: a combat record of
    the player for the game is stored."""
    out = {}
    for r in rows or ():
        p1, p2 = str(r["player1_id"]), str(r["player2_id"])
        f = out.setdefault(str(r["match_id"]), {
            "seat": {}, "never": {p1: bool(r["p1_never"]), p2: bool(r["p2_never"])},
            "combat": {p1: bool(r["p1_combat"]), p2: bool(r["p2_combat"])}, "build": {}})
        seat = str(r["seat_player_id"]) if r["seat_player_id"] is not None else None
        first = seat is not None and seat not in f["seat"]
        if first:
            f["seat"][seat] = rplay_seat(r)
        for pid in (p1, p2):
            filed = str(r["reported_by"]) == pid
            if filed or (first and pid != seat):       # the report's own build, or the one the opponent's record names
                build = _rplay_pw.pw_game_build(filed, r["reporter_mod_version"], r["other_build"])
                if build is not None:
                    f["build"][pid] = build
    return out


# -- the parts of a game and the attach step ---------------------------------------------

def rplay_pids(game, names, reader, cpid):
    """{body id: players.id} of a 1v1 game: the asker is known, and the other
    name belongs to the other slot. Empty when the game is not that shape."""
    pids = [str(s["pid"]) for s in game.get("slots") or () if s.get("pid") is not None]
    if len(pids) != 2 or len(names) != 2 or str(reader) not in names or str(cpid) not in pids:
        return {}
    out = {str(reader): str(cpid)}
    out[next(n for n in names if n != str(reader))] = next(p for p in pids if p != str(cpid))
    return out


def rplay_game_parts(shown, game, *, mode, order, reader, cpid, facts, records):
    """{"blk": [...]} of one game of the body, with "aim2" on a ranked 1v1.
    `shown`: the body's game object; `game`: the loaded one; `order`: the
    body's player ids, the asker's first. Players who did not play the game
    have no `scores` entry and get no part."""
    from session_stats import pstats_live_id
    names = [n for n in order if n in (shown.get("scores") or {})]
    ranked = mode == "1v1" and bool(game.get("is_ranked"))
    pids = rplay_pids(game, names, reader, cpid) if mode == "1v1" else {}
    seat_read, facts = facts is not None, facts or {}     # the statement has a row for every game it was asked
    blk, aim = [], []
    for name in names:
        if not pstats_live_id(name):
            blk.append(rplay_deleted_block(name))
            aim.append({"id": name, "state": "missing", "spr_state": "missing"})
            continue
        pid = pids.get(name)
        seat = (facts.get("seat") or {}).get(pid) if ranked else None
        combat = next((r for r in records or () if ranked and str(r["seat"]) == pid), None)
        known = {"never": bool((facts.get("never") or {}).get(pid)),
                 "build": (facts.get("build") or {}).get(pid),
                 "combat_stored": ranked and bool((facts.get("combat") or {}).get(pid))}
        blk.append(rplay_block_part(name, mode=mode, ranked=ranked, seat=seat, combat=combat, seat_read=seat_read,
                                    totals=(shown.get("totals") or {}).get(name) or {}, **known))
        aim.append(rplay_aim_part(name, combat=combat, seat_known=seat is not None, **known))
    return {"blk": blk, "aim2": aim} if ranked else {"blk": blk}


def rplay_omit_form(parts):
    """A game's parts as they stand when they did not fit."""
    return {k: [{"id": p["id"], "state": "omit"} for p in v] for k, v in parts.items()}


def rplay_attach_parts(envelope, parts, head, *, max_bytes, wire_bytes):
    """Put the parts on an envelope that is already fitted and already holds
    `pstats`. No game is ever dropped and no other key is touched. Every game
    first gets its omit form and the envelope gets `head`; when not even that
    fits, the envelope goes back as it came. Then, newest game first (games
    are oldest first), a game's omit form is replaced by its parts; the first
    game that does not fit ends the walk. Replacing a value changes the
    compact text by the two values' sizes, so the running size is exact."""
    games = envelope["games"]
    whole = [parts[str(g["match_id"])] for g in games]
    for g, p in zip(games, whole):
        g.update(rplay_omit_form(p))
    envelope.update(head)
    size = wire_bytes(envelope)
    if size > max_bytes:
        for g, p in zip(games, whole):
            for k in p:
                del g[k]
        for k in head:
            del envelope[k]
        return envelope
    for g, p in reversed(list(zip(games, whole))):
        grow = sum(wire_bytes(p[k]) - wire_bytes(g[k]) for k in p)
        if size + grow > max_bytes:
            break
        g.update(p)
        size += grow
    return envelope


async def rplay_attach(db, envelope, mode, games, reader, cpid, records, *, max_bytes, wire_bytes):
    """The route's step after `pstats` with stats=1. `records` is what the combat loader
    returned for `pstats`, read once for both. The number of statements does not
    grow with the number of games: the seats statement for a 1v1 set, and when a
    ranked 1v1 game is shown the band's and the usual ranges', each only when
    what is in memory is too old."""
    by_id = {str(g["id"]): g for g in games}
    kept = [str(g["match_id"]) for g in envelope["games"]]
    facts = {}
    if mode == "1v1" and kept:
        facts = rplay_facts(await rplay_rows(db, RPLAY_SEATS_SQL, {
            "rp_ids": kept[:RPLAY_MATCHES_MAX], "rp_n": RPLAY_MATCHES_MAX * 4}))
    head = {}
    if mode == "1v1" and any((by_id.get(mid) or {}).get("is_ranked") for mid in kept):
        head = {"aim_edges": list(_rplay_an.AN_EDGES), "aim_normal": await rplay_band(db)}
        head.update(await rplay_usual(db))
    names = [str(p["id"]) for p in envelope.get("players") or ()]
    order = [str(reader)] + [n for n in names if n != str(reader)]
    parts = {str(g["match_id"]): rplay_game_parts(
        g, by_id.get(str(g["match_id"])) or {}, mode=mode, order=order, reader=reader, cpid=cpid,
        facts=facts.get(str(g["match_id"])), records=records.get(str(g["match_id"])))
        for g in envelope["games"]}
    return rplay_attach_parts(envelope, parts, head, max_bytes=max_bytes, wire_bytes=wire_bytes)
