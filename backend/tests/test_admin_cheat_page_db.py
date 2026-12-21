"""The cheat page (admin_cheat_page.py) against a real PostgreSQL 16: every SQL
statement the module holds is executed by the server through asyncpg.

The schema is the combat evidence lane's build (combat_evidence_pg.case: the
seat-evidence build with every evidence lane's tables, as the calibration
tool's live cases use it). Each read is called as the tab's door calls it,
for an admin it has already verified (cheat_page_direct), in a session of the
case engine; a statement recorder on that engine sees every text the server
is sent.

  * empty tables: each of the six reads answers 200 with its empty shape (and
    with no rule set loaded); a game or a player that does not exist is 404
    `not_found`, never a 500;
  * a small MADE-UP data set (three players, ranked games with rooms, identity
    records attached by attach key, one finding per kind, a flag, one finding
    of an older rule set): each read answers 200; the game read marks the
    right player for a `seat` item and for a `witness` item, and nobody where
    the game row's stored record count differs from the records present; the
    player and players reads split games as the contract says and count no
    game twice;
  * one admin_actions row per game read and per player read;
  * a second made-up data set, ten days old (inside the 30-day coverage
    window, outside the 7-day one, so the difference of the two windows is
    this set alone), for law 1 of ORDER-5 (who a finding is about) and the
    rule of one game's records: two pairs that share one room, two pairs
    that share one stable key (and that room), a game whose records have no
    game row in any lane, a game row that belongs to another match, an item
    with both index keys and a cut finding. A record counts for a game when
    its lane's game row of (stable key, pair) names the game and its own
    attach key is the game's room (ORDER-R2 finding 24);
  * the census: every statement of the module was executed at least once.

Rules here are MADE UP (made-up ids, made-up levels, a made-up revision); no
rule, id or level of the private rule store appears. Steam ids are synthetic
16-digit ids (no Steam account has 16 digits). Live cases FAIL rather than
skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1 (seat_evidence_pg.require_live_pg).

How it runs on the dev seat: SEAT_EVIDENCE_TEST_PG_DSN names a throwaway
database of this file's own on the local test server's SECOND port (55433),
never a database another lane uses; each run builds and drops its own case
schema inside it. Run under the seat's turn and memory cap like every test.
"""

import ast
import asyncio
import hashlib
import io
import json
import os
import re
import sys
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp
import cheat_page_direct  # noqa: E402
import rule_cheat_fixture  # noqa: E402
import review_measures as rm  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402

S_ADMIN, S_A, S_B = "1000000000009301", "1000000000009311", "1000000000009312"
D_ADMIN = "900000000000009301"
REV, OLD_REV = "r0cdb0001", "r0cdb0000"
MADE_UP = "com.example.madeup.helper"
KEY1, KEY2 = "cdbkey1", "cdbkey2"


# -- made-up rules --------------------------------------------------------------------

class _Rule:
    def __init__(self, **kw):
        self.id = kw["id"]
        self.scope = kw.get("scope", "combat")
        self.effect = kw.get("effect", "flag")
        self.post = kw.get("post", False)
        self.post_since = None
        self.when = kw.get("when")
        self.sitting = kw.get("sitting")
        self.show = kw.get("show", [])
        self.raw = {"line": kw.get("line", "made-up line {x}")}


def _m(name):
    return rm.Entry("measure", name)


def _cmp(measure, rel, level):
    op = rm.Entry("operator", "op.cmp", args=(("a", "expr"), ("rel", "rel"), ("b", "expr")))
    return ("op", op, [("m", _m(measure)), ("v", rel), ("v", level)])


R_CARD, R_COMBAT, R_SEAT, R_WIT, R_PLUG, R_SIT, R_NOTE = (
    "r0d0c0001", "r0d0c0002", "r0d0c0003", "r0d0c0004", "r0d0c0005", "r0d0c0006", "r0d0c0007")
R_OLD = "r0d0c0099"
R_SEAT_B, R_SEAT_C = "r0d0c0008", "r0d0c0009"

RULES = [
    # MR2: b4.hand.n, the count of cards in the offered hand (the finding stores n = 11). rw: b4.hand.n is a
    # context measure, so this check, reading nothing else, is filed under `other` (context does not file)
    _Rule(id=R_CARD, scope="card", post=True, when=_cmp("b4.hand.n", "gt", 9),
          show=[("n", _m("b4.hand.n"))]),
    _Rule(id=R_COMBAT, scope="combat", when=_cmp("b2.refill.made_up", "lt", 1),
          show=[("ms", _m("b2.refill.made_up"))]),
    _Rule(id=R_SEAT, scope="identity", when=_cmp("ic.seat.gdig_not_ok", "gt", 0),
          show=[("seat", _m("ic.seat.index")), ("n", _m("ic.seat.gdig_not_ok"))]),
    _Rule(id=R_WIT, scope="identity", when=_cmp("ic.seat.gdig_not_ok", "gt", 0),
          show=[("witness", _m("ic.seat.index")), ("n", _m("ic.seat.gdig_not_ok"))]),
    # names come only from the finding's own items, and belong to the player whose record the
    # item's index names (law 1, N1, N2, N4): the check shows the seat index beside the names
    _Rule(id=R_PLUG, scope="identity", when=_cmp("ic.seat.plug_names", "ne", 0),
          show=[("seat", _m("ic.seat.index")), ("plugins", _m("ic.seat.plug_names"))]),
    _Rule(id=R_SIT, scope="sitting",
          sitting=(rm.Entry("sitting", "sitting.rate_vs_own", args=(("num", "side"), ("den", "side"))),
                   {"num": "side.shots_hit", "den": "side.shots_fired"}, {}),
          show=[("r", "rate"), ("o", "own_rate")]),
    _Rule(id=R_NOTE, scope="combat", effect="note", when=_cmp("b5.made_up", "lt", 1)),
    # the second data set's extra seat-index checks (one finding per check and key)
    _Rule(id=R_SEAT_B, scope="identity", when=_cmp("ic.seat.gdig_not_ok", "gt", 0),
          show=[("seat", _m("ic.seat.index")), ("n", _m("ic.seat.gdig_not_ok"))]),
    _Rule(id=R_SEAT_C, scope="identity", when=_cmp("ic.seat.gdig_not_ok", "gt", 0),
          show=[("seat", _m("ic.seat.index")), ("n", _m("ic.seat.gdig_not_ok"))]),
]


class _RS:
    rev = REV
    rules = RULES
    params = {}           # review_rules.Ruleset always sets it; the seat and card views read it

    def render_line(self, rule, items):
        return "made-up line of %s over %d item(s)" % (rule.id, len(items))


# -- the case ---------------------------------------------------------------------------

def _sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatdb")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    loop.run_until_complete(_follow_live(sm))
    mp = pytest.MonkeyPatch()
    stmts = []
    engine = sm.kw["bind"]

    def record(conn, cursor, statement, params, context, executemany):
        stmts.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    ns = None
    state = {"rules": ("loaded", _RS(), None)}
    try:
        mp.setattr(cp, "loaded_rules", lambda: state["rules"])
        admin = loop.run_until_complete(_make_admin(sm))
        ns = types.SimpleNamespace(run=loop.run_until_complete, case=c, sm=sm, stmts=stmts,
                                   admin=admin, state=state, mp=mp, rule_cheat_made=False)
        yield ns
    finally:
        if ns is not None and ns.rule_cheat_made:          # round rx: the census drops only what the build left
            loop.run_until_complete(rule_cheat_fixture.undeclare(sm, True))
        mp.undo()
        event.remove(engine.sync_engine, "before_cursor_execute", record)
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


# The case schema follows the live database where the ORM-made table differs from it (ORDER-5Z
# item D; test_d_the_case_schema_matches_the_live_columns measures every table the module reads):
# flagged_matches.player_steam_ids is text[] live (migration 027) and varchar[] by the ORM, and its
# flag_reason, review_action and reviewed_by_steam_id are text live and varchar by the ORM (measured
# against the live columns read on 20 Dec 2026).
FOLLOW_LIVE = (("flagged_matches", "player_steam_ids", "text[]"),
               ("flagged_matches", "flag_reason", "text"),
               ("flagged_matches", "review_action", "text"),
               ("flagged_matches", "reviewed_by_steam_id", "text"))


async def _follow_live(sm):
    async with sm() as db:
        for table, column, typ in FOLLOW_LIVE:
            await db.execute(text("ALTER TABLE %s ALTER COLUMN %s TYPE %s USING %s::%s"
                                  % (table, column, typ, column, typ)))
        await db.commit()


async def _make_admin(sm):
    import main
    import test_title_ladder_hooks_live as lh
    async with sm() as db:
        p = await main.get_or_create_player(db, S_ADMIN, "Made-up admin")
        await db.commit()
        await db.execute(text("UPDATE players SET discord_id = :d WHERE id = :i"), {"d": D_ADMIN, "i": p.id})
        await lh._insert(db, "admin_users", {"steam_id": S_ADMIN})
        await db.commit()
        return str(p.id)


def _get(live, read, **params):
    """(status, body) of `read` for the admin S_ADMIN (cheat_page_direct.call)."""
    return live.run(cheat_page_direct.call(live.sm, read, S_ADMIN, **params))


# -- (a) empty tables -------------------------------------------------------------------------

# round rx: the authors' declarations (rule_cheat, migration 447; rule_cheat_fixture makes the table until it
# merges and drops it again before the case schema goes)
DECLARED = [(REV, r, "modified_client") for r in (R_SEAT, R_WIT, R_PLUG, R_SEAT_B, R_SEAT_C)] + [
    (REV, R_COMBAT, "instant_reload"), (REV, R_SIT, "aimbot"), (OLD_REV, R_CARD, "extra_cards")]


def _assert_empty_reads(live):
    st, ov = _get(live, "overview")
    assert st == 200, ov
    assert len(ov["days"]) == 30 and all(d["games_ended"] == 0 and d["findings"] == 0 for d in ov["days"])
    assert ov["coverage"]["7"]["games"] == 0 and ov["coverage"]["30"]["games"] == 0
    assert ov["history"]["findings"] == 0 and ov["plugins"] == []
    st, ch = _get(live, "cheats")
    assert st == 200, ch
    # round rx: ten cheats plus "Unlabelled" (checks whose author declared no cheat for the rule set)
    assert ch["games_ended"] == 0 and len(ch["cheats"]) == 11
    assert [c["key"] for c in ch["cheats"]][-2:] == ["other", "unlabelled"], [c["key"] for c in ch["cheats"]]
    assert all(c["games_fired"] == 0 and c["findings"] == 0 for c in ch["cheats"])
    st, fi = _get(live, "findings")
    assert st == 200, fi
    assert fi["items"] == [] and fi["next_before"] is None
    st, pl = _get(live, "players")
    assert st == 200, pl
    assert pl["players"] == [] and pl["scan_capped"] is False
    return ov, ch


def test_empty_tables_each_read_answers_its_empty_shape(live):
    ov, ch = _assert_empty_reads(live)
    assert ov["judging"]["rules"]["state"] == "loaded" and ov["judging"]["rules"]["rev"] == REV
    assert ov["judging"]["rules"]["first_finding_at"] is None
    assert ch["rules_rev"] == REV
    # the admin's own account exists and has played nothing
    st, me = _get(live, "player", id=S_ADMIN)
    assert st == 200, me
    assert me["games_played"] == 0 and me["findings"] == [] and me["flags"] == []
    assert (me["games_named"], me["games_source"], me["games_unnamed"]) == (0, 0, 0)
    # ids that do not exist: what the code documents (404 not_found), never a 500
    assert _get(live, "game", match_id=uuid.uuid4().hex) == (404, {"detail": "not_found"})
    assert _get(live, "game", match_id=uuid.uuid4().hex[:12]) == (404, {"detail": "not_found"})
    assert _get(live, "player", id="1000000000009399") == (404, {"detail": "not_found"})
    assert _get(live, "findings", player="1000000000009399") == (404, {"detail": "not_found"})


def test_empty_tables_with_no_rule_set_loaded(live):
    saved = live.state["rules"]
    live.state["rules"] = ("absent", None, "no rule set")
    try:
        ov, ch = _assert_empty_reads(live)
    finally:
        live.state["rules"] = saved
    assert ov["judging"]["rules"]["state"] == "absent" and ov["judging"]["on"] is False
    assert ch["rules_state"] == "absent" and all(c["checks"] == [] for c in ch["cheats"])


# -- (b) a small made-up data set ----------------------------------------------------------------

async def _seed(live):
    import main
    import test_title_ladder_hooks_live as lh
    sm = live.sm
    now = datetime.now(timezone.utc).replace(microsecond=0)
    ended = now - timedelta(hours=2)
    async with sm() as db:
        p1 = (await main.get_or_create_player(db, S_A, "Made-up A")).id
        p2 = (await main.get_or_create_player(db, S_B, "Made-up B")).id
        await db.commit()
    # A is the lower id: the sitting key and every pair below are (A, B)
    (a, sa), (b, sb) = sorted([(p1, S_A), (p2, S_B)], key=lambda t: str(t[0]))
    lo, hi = str(a), str(b)
    rooms = {n: "cdbroom_%s_%s" % (n, uuid.uuid4().hex[:8]) for n in ("g1", "g2", "g3", "g4", "g5")}
    async with sm() as db:
        async def match(room, ranked=True, invalid=None):
            row = await lh._insert(db, "matches", {
                "player1_id": a, "player2_id": b, "photon_room_id": room, "is_ranked": ranked,
                "p1_rounds_won": 5, "p2_rounds_won": 3, "winner_id": a, "reported_by": a,
                "ended_at": ended})
            if invalid is not None:
                await db.execute(text("UPDATE matches SET invalidated_at = :t WHERE id = :i"),
                                 {"t": invalid, "i": row["id"]})
            return row["id"]
        g1 = await match(rooms["g1"])
        g2 = await match(rooms["g2"])
        g3 = await match(rooms["g3"])
        g4 = await match(rooms["g4"], ranked=False)          # casual: never counted
        g5 = await match(rooms["g5"], invalid=now)           # invalidated: never counted
        await db.commit()

        async def ident(key, room, seat, other, payload):
            p = json.dumps(payload)
            await db.execute(text(
                "INSERT INTO identity_clock_evidence (stable_game_key, attach_key, seat_player_id, "
                "  other_player_id, header_mod_version, payload, payload_sha256, received_at) "
                "VALUES (:k, :r, :s, :o, '1.41.0', CAST(:p AS jsonb), :h, :t)"),
                {"k": key, "r": room, "s": seat, "o": other, "p": p, "h": _sha(p), "t": ended})
        # G1: A's record first (the lower row id: index 0), then B's
        await ident(KEY1, rooms["g1"], a, b, {"plug": [MADE_UP, cp.MOD_PLUGIN_ID]})
        await ident(KEY1, rooms["g1"], b, a, {"plug": [cp.MOD_PLUGIN_ID]})
        await ident(KEY2, rooms["g2"], a, b, {})
        await ident(KEY2, rooms["g2"], b, a, {})
        for key, mid, n in ((KEY1, g1, 2), (KEY2, g2, 3)):       # G2's stored count differs from its 2 records
            await db.execute(text(
                "INSERT INTO identity_clock_games (stable_game_key, pair_lo, pair_hi, match_id, records_n, "
                "  processed_at, finalized_at, evaluated_rev) VALUES (:k, :lo, :hi, :m, :n, :t, :t, :rev)"),
                {"k": key, "lo": a, "hi": b, "m": mid, "n": n, "t": now, "rev": REV})
        p = json.dumps({"made_up": True})
        await db.execute(text(
            "INSERT INTO seat_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, "
            "  header_mod_version, payload, payload_sha256, received_at) "
            "VALUES ('cdbseat1', :r, :s, :o, '1.41.0', CAST(:p AS jsonb), :h, :t)"),
            {"r": rooms["g1"], "s": a, "o": b, "p": p, "h": _sha(p), "t": ended})
        await db.execute(text(
            "INSERT INTO card_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, "
            "  deal_profile, payload, payload_sha256, received_at) "
            "VALUES ('cdbcard1', :r, :s, :o, 'made_up', CAST(:p AS jsonb), :h, :t)"),
            {"r": rooms["g1"], "s": b, "o": a, "p": p, "h": _sha(p), "t": ended})
        await db.execute(text(
            "INSERT INTO combat_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, "
            "  payload, payload_sha256, received_at) "
            "VALUES ('cdbcombat1', :r, :s, :o, CAST(:p AS jsonb), :h, :t)"),
            {"r": rooms["g1"], "s": a, "o": b, "p": p, "h": _sha(p), "t": ended})
        for table, k in (("seat_evidence_games", "cdbseat1"), ("card_games", "cdbcard1"),
                         ("combat_games", "cdbcombat1")):
            await db.execute(text(
                "INSERT INTO %s (stable_game_key, pair_lo, pair_hi, match_id, processed_at, finalized_at, "
                "  evaluated_rev) VALUES (:k, :lo, :hi, :m, :t, :t, :rev)" % table),
                {"k": k, "lo": a, "hi": b, "m": g1, "t": now, "rev": REV})
        flag = (await lh._insert(db, "flagged_matches", {
            "match_id": g1, "player_steam_ids": [sa, sb], "flag_reason": "made_up_reason",
            "created_at": now}))["id"]
        await db.commit()

        ids = {}

        async def finding(name, scope, domain, dedup, rule, mid, items, rev=REV, flag_id=None):
            ids[name] = (await db.execute(text(
                "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
                "  details, computed_at, changed_at, flag_id) "
                "VALUES (:sc, :dom, :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t, :f) RETURNING id"),
                {"sc": scope, "dom": domain, "dk": dedup, "r": rule, "rev": rev, "m": mid,
                 "d": json.dumps({"items": items}), "t": now, "f": flag_id})).scalar()
        idk1 = "identity %s|%s|%s" % (KEY1, lo, hi)
        await finding("card", "game", "card", "card cdbk1|%s|%s" % (lo, hi), R_CARD, g1, [{"n": 11}],
                      flag_id=flag)
        await finding("combat", "game", "combat", "combat cdbk1|%s|%s" % (lo, hi), R_COMBAT, g1, [{"ms": 3}])
        await finding("seat", "game", "seat", idk1, R_SEAT, g1, [{"seat": 1, "n": 2}])
        await finding("witness", "game", "seat", idk1, R_WIT, g1, [{"witness": 1, "n": 1}])
        await finding("plugin", "game", "seat", idk1, R_PLUG, g1,
                      [{"seat": 0, "plugins": [MADE_UP, cp.MOD_PLUGIN_ID]}])
        await finding("g2seat", "game", "seat", "identity %s|%s|%s" % (KEY2, lo, hi), R_SEAT, g2,
                      [{"seat": 0, "n": 1}])
        await finding("sitting", "sitting", "seat", "%s|%s|%s" % (lo, hi, ended.date().isoformat()), R_SIT, g3,
                      [{"subject_is_lo": True, "r": 0.61, "o": 0.32}])
        await finding("old", "game", "seat", idk1, R_OLD, g1, [{"n": 1}], rev=OLD_REV)
        await db.commit()
        # round rx: each check is filed under the cheat its author declared for (rules_rev, rule_id);
        # R_CARD is declared only under an older rule set, so under the loaded one it is unlabelled
        made = await rule_cheat_fixture.declare(sm, DECLARED)
        live.rule_cheat_made = getattr(live, "rule_cheat_made", False) or made
    return types.SimpleNamespace(a=str(a), b=str(b), sa=sa, sb=sb, g1=str(g1), g2=str(g2), g3=str(g3),
                                 g4=str(g4), g5=str(g5), flag=str(flag), ids=ids, rooms=rooms)


@pytest.fixture(scope="module")
def data(live):
    # after the empty-table cases in file order; a lone run seeds here too
    before = list(live.stmts)
    out = live.run(_seed(live))
    out.before = before
    return out


def _rules_of(items):
    return sorted(it["check"]["rule_id"] for it in items)


def test_each_read_answers_200_over_the_data_set(live, data):
    st, ov = _get(live, "overview")
    assert st == 200, ov
    assert sum(d["games_ended"] for d in ov["days"]) == 3          # G1-G3; casual and invalidated left out
    assert sum(d["findings"] for d in ov["days"]) == 7             # the loaded revision's, ranked valid games
    assert sum(d["flags_posted"] for d in ov["days"]) == 1
    assert ov["history"] == dict(ov["history"], findings=1, rule_sets=1)
    assert ov["coverage"]["30"]["games"] == 3
    assert ov["coverage"]["30"]["lanes"]["identity_clock"] == {"one": 2, "both": 2, "judged": 2}
    assert ov["coverage"]["30"]["lanes"]["seat"] == {"one": 1, "both": 0, "judged": 1}
    assert [p["steam_id"] for p in ov["plugins"]] == [data.sa] and ov["plugins"][0]["names"] == [MADE_UP]
    assert ov["judging"]["rules"]["first_finding_at"] is not None

    st, ch = _get(live, "cheats")
    assert st == 200, ch
    assert ch["games_ended"] == 3
    docs = {d["rule_id"]: d for c in ch["cheats"] for d in c["checks"]}
    assert docs[R_SEAT]["times_fired"] == 2 and docs[R_SEAT]["games_fired"] == 2
    assert docs[R_CARD]["times_fired"] == 1
    # proof S: the sitting finding on G3 says its subject is the lower id (A), and A and B are G3's
    # two players, so it names A (finding_item over CHEATS_NAMED_SQL's rows, which carry the pair)
    assert docs[R_SIT]["players_marked"] == 1 and docs[R_SIT]["players_marked_partial"] is False
    assert docs[R_NOTE]["times_fired"] is None and R_OLD not in docs

    st, fi = _get(live, "findings")
    assert st == 200, fi
    assert _rules_of(fi["items"]) == sorted([R_CARD, R_COMBAT, R_SEAT, R_WIT, R_PLUG, R_SEAT, R_SIT])
    assert [it["flag"]["id"] for it in fi["items"] if it["flag"]] == [data.flag]
    st, flags = _get(live, "findings", flags_only="1")
    assert st == 200 and _rules_of(flags["items"]) == [R_CARD]
    st, page = _get(live, "findings", limit="1")
    assert st == 200 and len(page["items"]) == 1 and page["next_before"] == page["items"][0]["id"]
    # round rx: a check is filed under the cheat its author declared, whatever player its finding names
    st, mc = _get(live, "findings", cheat="modified_client")
    assert st == 200 and _rules_of(mc["items"]) == sorted([R_SEAT, R_WIT, R_PLUG, R_SEAT])
    # R_CARD has no declaration under the loaded rule set (only under an older one): unlabelled; nobody
    # declared `other`, so nothing is filed there
    st, un = _get(live, "findings", cheat="unlabelled")
    assert st == 200 and _rules_of(un["items"]) == [R_CARD]
    st, other = _get(live, "findings", cheat="other")
    assert st == 200 and _rules_of(other["items"]) == []
    assert {d["rule_id"]: d["cheat"] for c in ch["cheats"] for d in c["checks"]}[R_CARD] == "unlabelled"
    assert {c["key"]: c["findings"] for c in ch["cheats"]}["unlabelled"] == 1
    st, one = _get(live, "findings", rule=R_SIT, player=data.sb)
    assert st == 200 and _rules_of(one["items"]) == [R_SIT]

    for read, params in (("game", {"match_id": data.g1}), ("player", {"id": data.sa}), ("players", {})):
        st, body = _get(live, read, **params)
        assert st == 200, (read, body)


def test_z5_b_each_cheats_games_fired_lies_between_its_checks_max_and_sum(live, data):
    # Builder Z5, the class: a game counts in a cheat's games_fired exactly when it counts in the
    # games_fired of at least one of the cheat's counted checks, so for every cheat of the answer
    # max(checks' games_fired) <= cheat's games_fired <= sum(checks' games_fired) (0 with no counted check).
    st, ch = _get(live, "cheats")
    assert st == 200, ch
    rows = {}
    for c in ch["cheats"]:
        gs = [k["games_fired"] for k in c["checks"] if k["counted"]]
        assert all(isinstance(g, int) for g in gs), (c["key"], gs)
        assert max(gs, default=0) <= c["games_fired"] <= sum(gs), (c["key"], c["games_fired"], gs)
        rows[c["key"]] = (c["games_fired"], max(gs, default=0), sum(gs))
    assert len(rows) == 11                     # round rx: ten cheats plus "unlabelled"
    # not vacuous: modified_client's checks fire on G1 and G2 (R_SEAT on both, R_PLUG and R_WIT on G1):
    # max 2 and sum 4, and the cheat counts the two distinct games (round rx: all three declared there)
    assert rows["modified_client"] == (2, 2, 4)
    # R_CARD (G1 only) is declared under an older rule set only: unlabelled, and not extra_cards
    assert rows["unlabelled"] == (1, 1, 1) and rows["other"] == (0, 0, 0) and rows["extra_cards"] == (0, 0, 0)
    assert rows["instant_reload"] == (1, 1, 1)
    # the sitting finding on G3 (the sitting pass took no game in) is a finding of its cheat and no game
    sit = next(c for c in ch["cheats"] if any(k["rule_id"] == R_SIT for k in c["checks"]))
    doc = next(k for k in sit["checks"] if k["rule_id"] == R_SIT)
    assert (doc["times_fired"], doc["games_fired"]) == (1, 0) and sit["findings"] >= 1


def test_findings_pages_follow_the_cursor_without_repeat_or_gap(live, data):
    seen, before, pages = [], None, 0
    while True:
        params = {"limit": "3"} if before is None else {"limit": "3", "before": str(before)}
        st, page = _get(live, "findings", **params)
        assert st == 200, page
        pages += 1
        ids = [it["id"] for it in page["items"]]
        assert ids == sorted(ids, reverse=True) and len(ids) <= 3
        assert not set(ids) & set(seen)
        seen += ids
        before = page["next_before"]
        if before is None:
            break
        assert before == ids[-1] and pages < 10
    st, whole = _get(live, "findings")
    assert st == 200 and seen == [it["id"] for it in whole["items"]]
    assert (pages, len(seen)) == (3, 7)


def test_game_read_marks_the_seat_and_the_witness_item(live, data):
    st, g = _get(live, "game", match_id=data.g1)
    assert st == 200, g
    pa, pb = g["columns"]
    assert (pa["player"]["steam_id"], pb["player"]["steam_id"]) == (data.sa, data.sb)
    # `seat` index 1 is B's record: the finding is about B
    assert _rules_of(pb["findings"]) == [R_SEAT]
    # `witness` index 1 is B's record: B saw it, it is about A; the plugin stands in A's own record
    assert _rules_of(pa["findings"]) == sorted([R_WIT, R_PLUG])
    assert _rules_of(pb["witnessed"]) == [R_WIT] and pa["witnessed"] == []
    assert _rules_of(g["both"]) == sorted([R_CARD, R_COMBAT])
    seat = next(it for it in pb["findings"] if it["check"]["rule_id"] == R_SEAT)
    assert [r["steam_id"] for r in seat["recorded_by"]] == [data.sb]
    assert all(it["rules_rev"] == REV for it in pa["findings"] + pb["findings"] + g["both"])
    assert pa["lanes"]["identity_clock"]["record"] and pb["lanes"]["identity_clock"]["record"]
    assert pa["lanes"]["seat"]["record"] and not pb["lanes"]["seat"]["record"]
    assert g["judged"]["identity_clock"]["rev"] == REV and g["judged"]["seat"]["rev"] == REV
    assert [f["id"] for f in g["flags"]] == [data.flag]
    assert g["game"]["rounds"] == [5, 3] and g["game"]["mode"] == "ranked_1v1"
    # the same game by its 12-hex code
    st, by_code = _get(live, "game", match_id=data.g1.replace("-", "")[:12])
    assert st == 200 and by_code["game"]["match_id"] == data.g1


def test_game_read_with_a_changed_record_count_marks_nobody(live, data):
    st, g = _get(live, "game", match_id=data.g2)
    assert st == 200, g
    assert all(c["findings"] == [] and c["witnessed"] == [] for c in g["columns"])
    assert _rules_of(g["both"]) == [R_SEAT]
    assert g["both"][0]["about_state"] == "unknown"
    assert all(p["marked"] is None for p in g["both"][0]["players"])


def test_game_read_full_views_answer(live, data):
    st, g = _get(live, "game", match_id=data.g1, full="1")
    assert st == 200, g
    assert set(g["views"]) == set(cp.LANES)
    # the four views belong to other modules; with a rule set that has `params` (as every loaded
    # one has) each answers, and each keeps only G1's entries and this pair's records in G1's room
    print("VIEWS:", {k: (v.get("error") if isinstance(v, dict) else type(v).__name__)
                     for k, v in g["views"].items()})
    assert all(isinstance(v, dict) and "error" not in v for v in g["views"].values()), g["views"]
    ice = g["views"]["identity_clock"]["games"]
    assert [x["match_id"] for x in ice] == [data.g1]
    assert sorted(r["seat_steam_id"] for r in ice[0]["records"]) == sorted([data.sa, data.sb])
    assert all(r["attach_key"] == data.rooms["g1"] for r in ice[0]["records"])


def test_player_read_splits_games_and_counts_none_twice(live, data):
    st, pa = _get(live, "player", id=data.sa)
    assert st == 200, pa
    assert pa["games_played"] == 3
    assert pa["games_judged"] == {"seat": 1, "card": 1, "combat": 1, "identity_clock": 2}
    # G1 names A (witness, plugin), G3 names A (sitting subject), G2 names nobody
    assert (pa["games_named"], pa["games_source"], pa["games_unnamed"]) == (2, 0, 1)
    assert pa["plugins"][0]["names"] == [MADE_UP] and pa["plugins"][0]["games"] == 1
    assert pa["findings"][0]["check"]["rule_id"] == R_PLUG          # the plugin finding stands first
    assert [f["id"] for f in pa["flags"]] == [data.flag]
    assert all(it["rules_rev"] == REV for it in pa["findings"])
    st, pb = _get(live, "player", id=data.sb)
    assert st == 200, pb
    # G1 names B (seat item), G2 names nobody; G3's sitting finding names A only
    assert (pb["games_named"], pb["games_source"], pb["games_unnamed"]) == (1, 0, 1)
    for body in (pa, pb):
        for c in body["by_cheat"]:
            assert c["games_named"] + c["games_source"] + c["games_unnamed"] == c["games"], c


def test_players_read_counts_each_game_once(live, data):
    st, body = _get(live, "players")
    assert st == 200, body
    rows = {p["steam_id"]: p for p in body["players"]}
    assert set(rows) == {data.sa, data.sb}
    a, b = rows[data.sa], rows[data.sb]
    assert (a["games_played"], a["games_with_finding"], a["findings"], a["flags"]) == (3, 3, 6, 1)
    assert (a["games_named"], a["games_source"], a["games_unnamed"]) == (2, 0, 1)
    assert (b["games_played"], b["games_with_finding"], b["findings"], b["flags"]) == (3, 2, 4, 1)
    assert (b["games_named"], b["games_source"], b["games_unnamed"]) == (1, 0, 1)
    for p in (a, b):
        assert p["games_named"] + p["games_source"] + p["games_unnamed"] == p["games_with_finding"]
    assert [p["steam_id"] for p in body["players"]] == [data.sa, data.sb]


# -- the audit rows ---------------------------------------------------------------------------------

async def _audits(sm, shape):
    async with sm() as db:
        return [dict(r) for r in (await db.execute(text(
            "SELECT admin_steam_id, action, target_steam_id, CAST(target_match_id AS text) mid, details "
            "FROM admin_actions WHERE action = 'cheat_tab_read' AND details->>'shape' = :s "
            "ORDER BY created_at, id"), {"s": shape})).mappings().all()]


def test_one_audit_row_per_game_read_and_per_player_read(live, data):
    g0, p0 = len(live.run(_audits(live.sm, "game"))), len(live.run(_audits(live.sm, "player")))
    assert _get(live, "game", match_id=data.g1)[0] == 200
    games = live.run(_audits(live.sm, "game"))
    assert len(games) == g0 + 1
    assert (games[-1]["admin_steam_id"], games[-1]["mid"]) == (S_ADMIN, data.g1)
    assert len(live.run(_audits(live.sm, "player"))) == p0            # a game read writes no player row
    assert _get(live, "player", id=data.sa)[0] == 200
    players = live.run(_audits(live.sm, "player"))
    assert len(players) == p0 + 1
    assert (players[-1]["admin_steam_id"], players[-1]["target_steam_id"]) == (S_ADMIN, data.sa)
    assert len(live.run(_audits(live.sm, "game"))) == g0 + 1


# -- (c) the second data set: one game's records, and who a finding is about ----------------------

S_C, S_D, S_E = "1000000000009313", "1000000000009314", "1000000000009315"


async def _seed2(live):
    import main
    import test_title_ladder_hooks_live as lh
    sm = live.sm
    now = datetime.now(timezone.utc).replace(microsecond=0)
    ended = now - timedelta(days=10)          # inside the 30-day window, outside the 7-day one
    async with sm() as db:
        pid = {}
        for s, n in ((S_C, "Made-up C"), (S_D, "Made-up D"), (S_E, "Made-up E")):
            pid[s] = (await main.get_or_create_player(db, s, n)).id
        await db.commit()
    c, d, e = pid[S_C], pid[S_D], pid[S_E]

    def pair(x, y):
        return tuple(sorted((x, y), key=str))
    tag = uuid.uuid4().hex[:8]
    room_shared, room3, room5 = "cdbshared_" + tag, "cdbr3_" + tag, "cdbr5_" + tag
    kk, ks, k5 = "cdbkk_" + tag, "cdbks_" + tag, "cdbk5_" + tag
    async with sm() as db:
        async def match(p1, p2, room):
            return (await lh._insert(db, "matches", {
                "player1_id": p1, "player2_id": p2, "photon_room_id": room, "is_ranked": True,
                "p1_rounds_won": 5, "p2_rounds_won": 2, "winner_id": p1, "reported_by": p1,
                "ended_at": ended}))["id"]
        h1 = await match(c, d, room_shared)     # pair (C, D) in the shared room: no record of its own
        h2 = await match(d, e, room_shared)     # pair (D, E) in the same room: records, NO game row
        h3 = await match(c, d, room3)           # pair (C, D), key KK shared with pair (C, E)
        h5 = await match(c, e, room5)           # pair (C, E): its game row names H3, another match
        await db.commit()

        async def rec(table, key, room, seat, other, extra=""):
            p = json.dumps({"made_up": key})
            cols = {"identity_clock_evidence": ("header_mod_version", "'1.41.0'"),
                    "seat_evidence": ("header_mod_version", "'1.41.0'"),
                    "card_evidence": ("deal_profile", "'made_up'"),
                    "combat_evidence": None}[table]
            col, val = ((", " + cols[0], ", " + cols[1]) if cols else ("", ""))
            await db.execute(text(
                "INSERT INTO %s (stable_game_key, attach_key, seat_player_id, other_player_id%s, payload, "
                "  payload_sha256, received_at) VALUES (:k, :r, :s, :o%s, CAST(:p AS jsonb), :h, :t)"
                % (table, col, val)),
                {"k": key, "r": room, "s": seat, "o": other, "p": p, "h": _sha(p), "t": ended})
        ice = "identity_clock_evidence"
        # key KK in room 3: C's record of (C, D), then E's record of (E, C) -- another pair under the
        # same key and room, between them in id order -- then D's record of (C, D)
        await rec(ice, kk, room3, c, d)
        await rec(ice, kk, room3, e, c)
        await rec(ice, kk, room3, d, c)
        await rec(ice, ks, room_shared, d, e)
        await rec(ice, ks, room_shared, e, d)
        await rec(ice, k5, room5, c, e)
        await rec(ice, k5, room5, e, c)
        # H2's records in the other three lanes; no lane has a game row for H2
        await rec("seat_evidence", "cdbs2_" + tag, room_shared, d, e)
        await rec("card_evidence", "cdbc2_" + tag, room_shared, e, d)
        await rec("combat_evidence", "cdbb2_" + tag, room_shared, d, e)
        for key, (lo, hi), mid, n, rev in ((kk, pair(c, d), h3, 2, REV),
                                           (kk, pair(c, e), None, 1, None),   # the shared key's other pair
                                           (k5, pair(c, e), h3, 2, REV)):     # belongs to another match
            await db.execute(text(
                "INSERT INTO identity_clock_games (stable_game_key, pair_lo, pair_hi, match_id, records_n, "
                "  processed_at, finalized_at, evaluated_rev) VALUES (:k, :lo, :hi, :m, :n, :t, :t, :rev)"),
                {"k": key, "lo": lo, "hi": hi, "m": mid, "n": n, "t": now, "rev": rev})
        await db.commit()

        ids = {}

        async def finding(name, rule, mid, key, p, details):
            ids[name] = (await db.execute(text(
                "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
                "  details, computed_at, changed_at) "
                "VALUES ('game', 'seat', :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t) RETURNING id"),
                {"dk": "identity %s|%s|%s" % ((key,) + tuple(str(x) for x in p)), "r": rule, "rev": REV,
                 "m": mid, "d": json.dumps(details), "t": now})).scalar()
        cd, ce, de = pair(c, d), pair(c, e), pair(d, e)
        await finding("h3seat", R_SEAT, h3, kk, cd, {"items": [{"seat": 1, "n": 1}]})
        await finding("h3wit", R_WIT, h3, kk, cd, {"items": [{"witness": 0, "n": 1}]})
        await finding("h3both", R_SEAT_B, h3, kk, cd, {"items": [{"seat": 1, "witness": 0, "n": 1}]})
        await finding("h3cut", R_SEAT_C, h3, kk, cd, {"items": [{"seat": 1, "n": 1}], "truncated": True})
        await finding("h5seat", R_SEAT, h5, k5, ce, {"items": [{"seat": 0, "n": 1}]})
        await finding("h2seat", R_SEAT, h2, ks, de, {"items": [{"seat": 0, "n": 1}]})
        await db.commit()
    return types.SimpleNamespace(h1=str(h1), h2=str(h2), h3=str(h3), h5=str(h5), ids=ids,
                                 rooms={"shared": room_shared, "3": room3, "5": room5})


@pytest.fixture(scope="module")
def data2(live, data):
    # after the first data set, and after every test above it in file order (their totals stand)
    return live.run(_seed2(live))


def _lane_records(col):
    return {lane: col["lanes"][lane]["record"] for lane in cp.LANES}


def _marks_by_steam(it):
    return {p["steam_id"]: p["marked"] for p in it["players"]}


def test_a2_r2_24_coverage_counts_a_record_only_by_its_lanes_game_row(live, data2):
    # JOB 1, test 2 (coverage half): the 30-day window minus the 7-day one is the second set alone.
    # ORDER-R2 finding 24 replaced the room-and-pair rule: a record counts for the game its lane's
    # game row names, when its own attach key is that game's room.
    st, ov = _get(live, "overview")
    assert st == 200, ov
    a, b = ov["coverage"]["30"], ov["coverage"]["7"]
    assert a["games"] - b["games"] == 4                              # H1, H2, H3, H5
    delta = {lane: {k: a["lanes"][lane][k] - b["lanes"][lane][k] for k in ("one", "both", "judged")}
             for lane in cp.LANES}
    # identity: H3 only (C and D; E's record of another pair is not H3's). H2 has no game row; H5's
    # game row names H3, whose room is not the room of H5's records; H1 lends nothing
    assert delta["identity_clock"] == {"one": 1, "both": 1, "judged": 1}, delta
    # H2's one record in each other lane has no game row: it counts for no game
    for lane in ("seat", "card", "combat"):
        assert delta[lane] == {"one": 0, "both": 0, "judged": 0}, (lane, delta)


def test_a2_two_pairs_in_one_room_lend_each_other_no_record(live, data2):
    # JOB 1, test 1: H1 (C, D) and H2 (D, E) share a room; only H2's records exist
    st, g = _get(live, "game", match_id=data2.h1)
    assert st == 200, g
    for col in g["columns"]:
        assert _lane_records(col) == {lane: False for lane in cp.LANES}, col["player"]


def test_a2_r2_24_a_game_with_no_game_row_shows_no_record(live, data2):
    # JOB 1, test 2 (game read half): H2 has records and no game row in any lane; since ORDER-R2
    # finding 24 a record no lane attached to H2 is not H2's
    st, g = _get(live, "game", match_id=data2.h2)
    assert st == 200, g
    pd, pe = g["columns"]
    assert (pd["player"]["steam_id"], pe["player"]["steam_id"]) == (S_D, S_E)
    assert _lane_records(pd) == {lane: False for lane in cp.LANES}
    assert _lane_records(pe) == {lane: False for lane in cp.LANES}
    # proof I still needs the game row: H2's seat finding names nobody
    assert _rules_of(g["both"]) == [R_SEAT] and g["both"][0]["about_state"] == "unknown"
    assert _marks_by_steam(g["both"][0]) == {S_D: None, S_E: None}


def test_a2_a_shared_key_and_room_mark_by_this_pairs_records_only(live, data2):
    # ORDER_SQL and GAME_ROW_SQL with rows: key KK holds pair (C, D) and pair (C, E), one record of
    # each in room 3; the index counts only (C, D)'s two records, so `seat` 1 is D's record
    st, g = _get(live, "game", match_id=data2.h3)
    assert st == 200, g
    pc, pd = g["columns"]
    assert (pc["player"]["steam_id"], pd["player"]["steam_id"]) == (S_C, S_D)
    assert _rules_of(pd["findings"]) == sorted([R_SEAT, R_WIT])
    assert pc["findings"] == [] and _rules_of(pc["witnessed"]) == [R_WIT] and pd["witnessed"] == []
    seat = next(it for it in pd["findings"] if it["check"]["rule_id"] == R_SEAT)
    assert [r["steam_id"] for r in seat["recorded_by"]] == [S_D]
    wit = next(it for it in pd["findings"] if it["check"]["rule_id"] == R_WIT)
    assert [r["steam_id"] for r in wit["recorded_by"]] == [S_C]
    # an item with both index keys, and a cut list: nobody named, nobody recorded
    assert _rules_of(g["both"]) == sorted([R_SEAT_B, R_SEAT_C])
    for it in g["both"]:
        assert it["about_state"] == "unknown" and it["recorded_by"] == []
        assert _marks_by_steam(it) == {S_C: None, S_D: None}
    assert _lane_records(pc)["identity_clock"] and _lane_records(pd)["identity_clock"]


def test_a2_a_game_row_of_another_match_names_nobody(live, data2):
    st, g = _get(live, "game", match_id=data2.h5)
    assert st == 200, g
    assert all(c["findings"] == [] and c["witnessed"] == [] for c in g["columns"])
    assert _rules_of(g["both"]) == [R_SEAT] and g["both"][0]["about_state"] == "unknown"
    # its records do not count for it (ORDER-R2 finding 24): their lane's game row names H3
    assert not any(_lane_records(c)["identity_clock"] for c in g["columns"])


def test_a2_the_findings_and_player_reads_follow_the_proofs(live, data2):
    # FINDINGS_SQL (player filter) and the player read over the second set
    st, fi = _get(live, "findings", player=S_D)
    assert st == 200, fi
    by_id = {it["id"]: it for it in fi["items"]}
    assert set(data2.ids.values()) - {data2.ids["h5seat"]} <= set(by_id)
    assert _marks_by_steam(by_id[data2.ids["h3seat"]])[S_D] is True
    for name in ("h3both", "h3cut", "h2seat"):
        assert set(_marks_by_steam(by_id[data2.ids[name]]).values()) == {None}, name
    st, pd = _get(live, "player", id=S_D)
    assert st == 200, pd
    # H3 names D (seat item); H2 names nobody; H1 has no finding
    assert (pd["games_named"], pd["games_source"], pd["games_unnamed"]) == (1, 0, 1)
    st, pc = _get(live, "player", id=S_C)
    assert st == 200, pc
    # H3 names D, not C, and its other two findings name nobody; H5 names nobody
    assert (pc["games_named"], pc["games_source"], pc["games_unnamed"]) == (0, 0, 2)


# -- the census: every statement of the module ran -----------------------------------------------

_BIND = re.compile(r"(?<![:\w]):[A-Za-z_]\w*")
_POS = re.compile(r"\$\d+(?:::[A-Za-z_]+(?:\[\])?)?")
# the module's own helpers that build statements; each is accounted for below
SQL_BUILDERS = {"_days_sql", "_coverage_sql", "_judged_sql", "_records_sql", "_judged_game_sql"}
# 21 *_SQL strings, ORDER_SQL and GAME_ROW_SQL (1 each), 8 lane statements, 3 inline. Lane B (the door)
# turned two inline account statements into CP_ACCOUNT_SQL and CP_CLI_ACCOUNT_SQL and added begin_snapshot's
# literal SET TRANSACTION; its SET LOCAL statement_timeout text is built with % and is not a literal here.
# Lane C (every number names its own base) removed SITTING_ROWS_SQL and CHEAT_GAMES_SQL and added
# CHEATS_NAMED_SQL, GAME_FINDINGS_TOTAL_SQL, PLAYER_FINDINGS_SQL, PLAYER_FINDINGS_TOTAL_SQL and GAME_FLAGS_SQL:
# now 24 *_SQL strings, ORDER_SQL and GAME_ROW_SQL, 8 lane statements, 3 inline.
# Lane G2 (every statement of a read through _cp_rows) named the player lookup PLAYER_ID_SQL:
# 25 *_SQL strings, ORDER_SQL and GAME_ROW_SQL, 8 lane statements, 2 inline.
# The browser page's removal took out CP_ACCOUNT_SQL, CP_CLI_ACCOUNT_SQL and the login's inline account
# statement: 23 *_SQL strings, ORDER_SQL and GAME_ROW_SQL, 8 lane statements, 1 inline.
# Round rx added the declared-cheat read: RULE_CHEAT_TABLE_SQL and RULE_CHEAT_SQL (25 *_SQL strings), then
# PAIR_RECORDS_SQL, the two seat records of a seat-lane finding (26).
MODULE_STATEMENTS = 37

# A seat-lane check showing a measure whose state reads the finding's two seat records (PAIR_MEASURES).
R_PAIR = "r0d0c0301"


def pair_pass(live, data, items, key="cdbseat1"):
    """The findings read with one seat-lane finding of R_PAIR on `key` (G1's pair) storing `items`, under a
    rule set holding R_PAIR; the finding is removed again. Returns the finding's item from /findings."""
    lo, hi = sorted((data.a, data.b))

    class _PairRS(_RS):
        rules = RULES + [_Rule(id=R_PAIR, scope="game", when=_cmp("seat.blocks_unrecorded_by_other", "gt", 0),
                               show=[("b", _m("seat.blocks_unrecorded_by_other"))])]

    async def put(sql, args):
        async with live.sm() as db:
            await db.execute(text(sql), args)
            await db.commit()
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", _PairRS(), None)
    try:
        live.run(put(
            "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details) "
            "VALUES ('game', 'seat', :dk, :r, :rev, :m, CAST(:d AS jsonb))",
            {"dk": "%s|%s|%s" % (key, lo, hi), "r": R_PAIR, "rev": REV, "m": data.g1,
             "d": json.dumps({"items": items})}))
        st, fi = _get(live, "findings")
        assert st == 200, fi
        return next(it for it in fi["items"] if it["check"]["rule_id"] == R_PAIR)
    finally:
        live.state["rules"] = saved
        live.run(put("DELETE FROM seat_evidence_findings WHERE rule_id = :r", {"r": R_PAIR}))


def _norm_src(sql):
    return " ".join(_BIND.sub("?", sql).split())


def _norm_run(sql):
    return " ".join(_POS.sub("?", sql).split())


def _inline_texts(path, call_name, functions=None):
    """(line, text) of every `call_name("...")` whose argument is a string
    literal, inside the named functions (or anywhere)."""
    tree = ast.parse(io.open(path, encoding="utf-8").read())
    scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and (functions is None or n.name in functions)] if functions else [tree]
    out = []
    for scope in scopes:
        for node in ast.walk(scope):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == call_name
                    and node.args and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                out.append((node.lineno, node.args[0].value))
    return out


def module_statements():
    out = {}
    for name in sorted(vars(cp)):
        v = getattr(cp, name)
        if name.endswith("_SQL") and isinstance(v, str):
            out[name] = v
        elif name.endswith("_SQL") and isinstance(v, dict):
            for k, s in v.items():
                out["%s[%s]" % (name, k)] = s
    for lane in cp.LANES:
        out["_records_sql(%s)" % lane] = cp._records_sql(lane)
        out["_judged_game_sql(%s)" % lane] = cp._judged_game_sql(lane)
    for line, s in _inline_texts(cp.__file__, "_cp_text"):
        out["inline@%d" % line] = s
    return out


def borrowed_statements():
    import admin_evidence as ae
    # lane C: the game read's flags come from the module's own GAME_FLAGS_SQL (limited and counted), so
    # admin_evidence's FLAGS_SQL is no longer borrowed and left this list
    return {"_ae.R1_ID_SQL": ae.R1_ID_SQL, "_ae.R1_CODE_SQL": ae.R1_CODE_SQL}


def test_the_census_holds_every_statement_of_the_module():
    tree = ast.parse(io.open(cp.__file__, encoding="utf-8").read())
    builders = {n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.endswith("_sql")}
    assert builders == SQL_BUILDERS, builders
    stmts = module_statements()
    assert len(stmts) == MODULE_STATEMENTS, sorted(stmts)
    assert len(borrowed_statements()) == 2


def test_every_statement_of_the_module_was_executed(live, data):
    # one more pass of every read, so that the test stands on its own
    _get(live, "overview"), _get(live, "cheats"), _get(live, "findings", player=data.sa)
    _get(live, "players"), _get(live, "player", id=data.sa)
    _get(live, "game", match_id=data.g1.replace("-", "")[:12])
    pair_pass(live, data, [{"b": 0}])                  # PAIR_RECORDS_SQL: a seat-lane finding with a pair measure
    ran = {_norm_run(s) for s in live.stmts}
    mine = module_statements()
    never = sorted(n for n, s in mine.items() if _norm_src(s) not in ran)
    distinct = {_norm_src(s) for s in mine.values()}
    print("CENSUS: statements in the module: %d (%d distinct texts); executed: %d; never executed: %s"
          % (len(mine), len(distinct), len(mine) - len(never), never))
    near = {n: [r for r in ran if r[:40] == _norm_src(mine[n])[:40]][:2] for n in never}
    assert never == [], near
    # control: before the data set existed, the statements that only a finding row
    # reaches had not run, so the census does report a statement that never ran
    before = {_norm_run(s) for s in data.before}
    never_before = {n for n, s in mine.items() if _norm_src(s) not in before}
    assert {"ORDER_SQL[identity_clock]", "GAME_ROW_SQL[identity_clock]"} <= never_before
    borrowed = borrowed_statements()
    never_b = sorted(n for n, s in borrowed.items() if _norm_src(s) not in ran)
    assert never_b == [], never_b


# -- the statement time limit (ORDER-5Z item P) ---------------------------------------------------

def test_p_the_statement_time_limit_is_a_module_constant():
    # begin_snapshot's SET LOCAL statement_timeout is built with %, so the census above does not count
    # it. What it formats is int() of the module constant CP_STATEMENT_TIMEOUT_MS, an int literal
    # assigned once, and nothing of the request; inside a read the server answers it as "5s"
    # (test_admin_cheat_page_fix_b.py::test_r1_9_live_inside_a_read_the_transaction_is_repeatable_read_
    # read_only_with_the_limit, run on PostgreSQL with this file).
    tree = ast.parse(io.open(cp.__file__, encoding="utf-8").read())
    assigns = [n for n in tree.body if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "CP_STATEMENT_TIMEOUT_MS" for t in n.targets)]
    assert len(assigns) == 1 and isinstance(assigns[0].value, ast.Constant)
    assert assigns[0].value.value == 5000 and cp.CP_STATEMENT_TIMEOUT_MS == 5000
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "begin_snapshot")
    mods = [n for n in ast.walk(fn) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod)]
    assert len(mods) == 1
    left, right = mods[0].left, mods[0].right
    assert isinstance(left, ast.Constant) and left.value == "SET LOCAL statement_timeout = %d"
    assert (isinstance(right, ast.Call) and isinstance(right.func, ast.Name) and right.func.id == "int"
            and len(right.args) == 1 and isinstance(right.args[0], ast.Name)
            and right.args[0].id == "CP_STATEMENT_TIMEOUT_MS")
    assert [a.arg for a in fn.args.args] == ["db"]                    # no request reaches it
    # the module's census of literal statements does not hold it (the comment above MODULE_STATEMENTS)
    assert not any("statement_timeout" in s for s in module_statements().values())


# -- the live column types (ORDER-5Z item D) --------------------------------------------------------

LIVE_COLUMNS_VAR = "CHEAT_PAGE_LIVE_COLUMNS"
# the tables the module's own and borrowed statements name (FROM, JOIN, INTO), written out so that a
# statement that starts reading another table moves this list on purpose
TABLES_READ = ("admin_actions", "card_evidence", "card_games", "combat_evidence", "combat_games",
               "flagged_matches", "identity_clock_evidence", "identity_clock_games", "matches", "players",
               # R2 29 (W2): the population filter pop.completed_series joins ranked_series (popf)
               "ranked_series", "review_cursor", "review_seen", "review_sitting_dirty", "runtime_settings", "seat_evidence",
               "seat_evidence_findings", "seat_evidence_games")
# R2 29 (W2): ranked_series is read only for pop.completed_series (id, status, invalidated_at); live
# holds invalidation_reason as text where the migrations give varchar. Exempt because the page never
# reads that column, and varchar and text are one text family on PostgreSQL; only while no statement
# names the column (the test asserts it). The drift itself is filed for a later batch.
KNOWN_DRIFT = {"ranked_series.invalidation_reason: case varchar, live text": "invalidation_reason"}
_TABLE_REF = re.compile(r"\b(?:FROM|JOIN|INTO)\s+([a-z_][a-z0-9_]*)\b(?!\()", re.I)


def _live_columns():
    """{table: {column: udt name}} from the file of the live database's columns (one line a
    table: `name | col:type col:type ...`), or a skip when the file is absent."""
    path = os.environ.get(LIVE_COLUMNS_VAR) or os.path.join(
        HERE, "..", "..", "ai-collab", "cheat-page-1219", "LIVE-COLUMNS-1220.txt")
    if not os.path.isfile(path):
        pytest.skip("the live column file is absent (set %s to its path): the live types are NOT compared"
                    % LIVE_COLUMNS_VAR)
    out = {}
    for line in io.open(path, encoding="utf-8"):
        m = re.match(r"^\s*([a-z_][a-z0-9_]*)\s*\|\s*(\S.*?)\s*$", line)
        if not m or m.group(1) == "table_name":
            continue
        pairs = m.group(2).split()
        assert all(p.count(":") == 1 for p in pairs), line[:80]
        out[m.group(1)] = dict(p.split(":") for p in pairs)
    return out


def column_differences(tables, case, live_cols):
    """Each table of `tables`: a column of the case schema that the live table lacks, or whose type
    differs. Every statement of the module ran on the case schema (the census), so every column a
    statement names is a case column: case columns within live, with live's types, holds for them."""
    out = []
    for t in tables:
        if t not in live_cols:
            out.append("%s: no such table live" % t)
            continue
        for col, typ in sorted(case.get(t, {}).items()):
            if col not in live_cols[t]:
                out.append("%s.%s: absent live (case %s)" % (t, col, typ))
            elif live_cols[t][col] != typ:
                out.append("%s.%s: case %s, live %s" % (t, col, typ, live_cols[t][col]))
    return out


async def _case_columns(sm):
    async with sm() as db:
        rows = (await db.execute(text(
            "SELECT table_name, column_name, udt_name FROM information_schema.columns "
            "WHERE table_schema = current_schema()"))).all()
    out = {}
    for t, c, u in rows:
        out.setdefault(t, {})[c] = u
    return out


def test_d_the_case_schema_matches_the_live_columns(live):
    live_cols = _live_columns()
    case = live.run(_case_columns(live.sm))
    texts = list(module_statements().values()) + list(borrowed_statements().values())
    named = {t for s in texts for t in _TABLE_REF.findall(s)} & set(case)
    diffs = column_differences(sorted(named | set(TABLES_READ)), case, live_cols)
    # a drift is let through only in a column that no statement of the module names
    for d, col in KNOWN_DRIFT.items():
        assert not any(col in s for s in texts), d
    diffs = [d for d in diffs if d not in KNOWN_DRIFT]
    extra = sorted("%s.%s" % (t, c) for t in TABLES_READ for c in live_cols.get(t, {}) if c not in case.get(t, {}))
    print("LIVE-COLUMNS: tables named %s; differences: %s; live columns the case lacks: %s"
          % (sorted(named), diffs, extra))
    assert sorted(named) == sorted(TABLES_READ), sorted(named)
    assert diffs == []
    assert case["flagged_matches"]["player_steam_ids"] == "_text"
    # control: the comparison reports a type that differs and a column live lacks
    bent = {t: dict(c) for t, c in live_cols.items()}
    bent["flagged_matches"]["player_steam_ids"] = "_varchar"
    del bent["matches"]["photon_room_id"]
    assert column_differences(("flagged_matches", "matches"), case, bent) == [
        "flagged_matches.player_steam_ids: case _text, live _varchar",
        "matches.photon_room_id: absent live (case %s)" % case["matches"]["photon_room_id"]]


async def _udt(db, table, column):
    return (await db.execute(text(
        "SELECT udt_name FROM information_schema.columns WHERE table_schema = current_schema() "
        "AND table_name = :t AND column_name = :c"), {"t": table, "c": column})).scalar()


def test_d_the_flag_statements_return_the_planted_rows_on_text_and_on_varchar_arrays(live, data):
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=30)

    async def go():
        out = {}
        async with live.sm() as db:
            out["type"] = await _udt(db, "flagged_matches", "player_steam_ids")
            out["player"] = [str(r["id"]) for r in await cp._cp_rows(
                db, cp.PLAYER_FLAGS_SQL, {"steams": [data.sa], "since": since, "now": now, "lim": 100})]
            out["nobody"] = await cp._cp_rows(
                db, cp.PLAYER_FLAGS_SQL, {"steams": [S_ADMIN], "since": since, "now": now, "lim": 100})
            out["game"] = [str(r["id"]) for r in await cp._cp_rows(
                db, cp.GAME_FLAGS_SQL, {"mid": data.g1, "lim": 50})]
        # the ORM's type, inside one transaction of its own only: the same uncast bind. A connection of
        # its own (the case engine pools none), because a connection that has already prepared the
        # statement keeps the parameter type it was prepared with, text[], across the change.
        async with live.sm() as db:
            await db.execute(text("ALTER TABLE flagged_matches ALTER COLUMN player_steam_ids "
                                  "TYPE varchar[] USING player_steam_ids::varchar[]"))
            out["type_v"] = await _udt(db, "flagged_matches", "player_steam_ids")
            out["player_v"] = [str(r["id"]) for r in await cp._cp_rows(
                db, cp.PLAYER_FLAGS_SQL, {"steams": [data.sb], "since": since, "now": now, "lim": 100})]
            out["nobody_v"] = await cp._cp_rows(
                db, cp.PLAYER_FLAGS_SQL, {"steams": [S_ADMIN], "since": since, "now": now, "lim": 100})
            await db.rollback()
        async with live.sm() as db:
            out["type_after"] = await _udt(db, "flagged_matches", "player_steam_ids")
        return out
    got = live.run(go())
    assert (got["type"], got["type_v"], got["type_after"]) == ("_text", "_varchar", "_text")
    assert got["player"] == [data.flag] and got["game"] == [data.flag] and got["player_v"] == [data.flag]
    assert got["nobody"] == [] and got["nobody_v"] == []
    # the reads themselves, on the text[] column
    st, pa = _get(live, "player", id=data.sa)
    assert st == 200 and [f["id"] for f in pa["flags"]] == [data.flag]
    st, g = _get(live, "game", match_id=data.g1)
    assert st == 200 and [f["id"] for f in g["flags"]] == [data.flag]
