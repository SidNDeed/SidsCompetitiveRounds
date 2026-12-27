"""The pair lane against a real PostgreSQL 16: its migration, which record is
tied to which game, when a game is judged and judged again, what is kept, what
is removed.

The schema is the combat evidence lane's build (370, 390, 401 and 472 whole),
then 440 and this lane's migration. NUMBER is the one place that holds this
migration's number. Games, players, records, rules and levels are MADE UP
(test_team_pairs holds the rules and the record builder).

Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1
(seat_evidence_pg.require_live_pg). MUTANTS names, for each rule, the module's
text without it; the check must then fail by its own assertion.
"""

import asyncio
import contextlib
import io
import json
import os
import sys
import threading
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import main  # noqa: E402
import mode_evidence as me  # noqa: E402
import review_rules as rr  # noqa: E402
import rule_pair as rp  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
import team_attach as ta  # noqa: E402
import test_team_pairs as ttp  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

NUMBER = "475"
UP = os.path.join(cf_pg.SQL_DIR, NUMBER + "_team_evidence_games.sql")
DOWN = os.path.join(cf_pg.SQL_DIR, "rollback_" + NUMBER + "_team_evidence_games.sql")
M440 = os.path.join(cf_pg.SQL_DIR, "440_team_evidence.sql")
SOURCE = os.path.join(HERE, "..", "api", "team_attach.py")
OWN = ("team_evidence_games", "rule_pair")
NAMES = "ABCDEF"
STEAM = {n: "765611900000093%02d" % (10 + i) for i, n in enumerate(NAMES)}
REV = "0123456789ab"


def _read(path):
    return io.open(path, encoding="utf-8").read()


async def _shape(conn):
    names = list(OWN) + ["team_evidence", "team_evidence_others"]
    got = [await conn.fetch(sql, names) for sql in (
        "SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns "
        " WHERE table_schema = current_schema() AND table_name = ANY($1::text[]) ORDER BY 1, 2",
        "SELECT t.relname, c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "  JOIN pg_class t ON t.oid = c.conrelid WHERE c.connamespace = current_schema()::regnamespace "
        "   AND t.relname = ANY($1::text[]) ORDER BY 1, 2",
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() "
        "   AND tablename = ANY($1::text[]) ORDER BY 1")]
    return [[tuple(r) for r in rows] for rows in got]


@contextlib.asynccontextmanager
async def _case():
    import combat_evidence_pg as cpg
    async with harness.CaseSchema(sp.DSN, "pairs") as c:
        await cpg.build(c, sp.DSN)
        run = c.conn.execute
        await run(_read(M440))
        await run(_read(UP))
        snaps = [await _shape(c.conn)]
        for path in (UP, DOWN, DOWN, UP):
            await run(_read(path))
            snaps.append(await _shape(c.conn))
        await c.seal()
        engine = harness.bound_engine(sp.DSN, c.schema)
        try:
            yield async_sessionmaker(engine, expire_on_commit=False), snaps
        finally:
            await engine.dispose()


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    loop = asyncio.new_event_loop()
    cm = _case()
    sm, snaps = loop.run_until_complete(cm.__aenter__())
    try:
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, snaps=snaps)
    finally:
        loop.run_until_complete(cm.__aexit__(None, None, None))
        loop.close()


class World:
    """The tables of one check, emptied when it starts, with six players."""

    def __init__(self, live):
        self.live, self.sm, self.run = live, live.sm, live.run
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.ids = self.run(self._start())
        self.name = {v: n for n, v in self.ids.items()}
        self.rs = ttp.ruleset()
        self.rs.rev = REV
        self.state = rr.State(REV, self.rs)

    async def _start(self):
        async with self.sm() as db:
            for t in ("seat_evidence_findings", "flagged_matches", "team_evidence", "team_evidence_games",
                      "rule_pair", "team_match_telemetry", "team_matches", "team_series", "ffa_match_players",
                      "ffa_matches", "ffa_lobbies"):
                await db.execute(text("DELETE FROM " + t))
            for key in ("seat_evidence_worker", "seat_evidence_purge"):
                await db.execute(text(
                    "INSERT INTO runtime_settings (key, value) VALUES (:k, '1') "
                    "ON CONFLICT (key) DO UPDATE SET value = '1'"), {"k": key})
            ids = {n: str((await main.get_or_create_player(db, s, "Made-up " + n)).id) for n, s in STEAM.items()}
            await db.execute(text("UPDATE players SET mod_version = '1.41.0' WHERE steam_id = ANY(:s)"),
                             {"s": list(STEAM.values())})
            await db.commit()
        return ids

    def rows(self, sql, **p):
        async def go():
            async with self.sm() as db:
                return [dict(r) for r in (await db.execute(text(sql), p)).mappings().all()]
        return self.run(go())

    def one(self, sql, **p):
        (row,) = self.rows(sql, **p)
        return next(iter(row.values()))

    def do(self, sql, **p):
        async def go():
            async with self.sm() as db:
                n = (await db.execute(text(sql), p)).rowcount
                await db.commit()
                return n
        return self.run(go())

    def game(self, mode, room, who="ABCD", days=0, reporter="A", absent="", gone=""):
        """A ranked game that ended 20 minutes, or `days` days, ago."""
        gid, sid = uuid.uuid4(), uuid.uuid4()
        at = self.now - timedelta(days=days, minutes=20)

        async def go():
            async with self.sm() as db:
                if mode == "2v2":
                    slots = dict(zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), (self.ids[n] for n in who)))
                    await lh._insert(db, "team_series", {"id": sid, **slots, "status": "completed", "created_at": at})
                    await lh._insert(db, "team_matches", {
                        "id": gid, "series_id": sid, **slots, "winner_team": 1, "photon_room_id": room,
                        "reported_by": self.ids[reporter], "is_ranked": True, "ended_at": at, "created_at": at})
                else:
                    await lh._insert(db, "ffa_lobbies", {"id": sid, "status": "completed", "created_at": at})
                    await lh._insert(db, "ffa_matches", {
                        "id": gid, "lobby_id": sid, "photon_room_id": room, "player_count": len(who),
                        "game_number": 1, "is_ranked": True, "ended_at": at, "created_at": at})
                    for n in who:
                        await lh._insert(db, "ffa_match_players", {
                            "match_id": gid, "player_id": self.ids[n], "absent": n in absent, "left_early": n in gone})
                await db.commit()
        self.run(go())
        return str(gid)

    def record(self, mode, key, seat, others, t0=None, kind="combat", payload=None, days=0):
        """One stored record; `others` in slot order, a name without a player reads as null."""
        payload = payload or {"schema": 1, "s": {"t0": t0}, "o": [{} for _ in others], "x": {"late": 0}}

        async def go():
            async with self.sm() as db:
                rid = (await db.execute(text(
                    "INSERT INTO team_evidence (kind, mode, evidence_key, seat_player_id, n_others, payload, digest, "
                    "  canon_digest, n_bytes, received_at) VALUES (:kind, :mode, :key, CAST(:seat AS uuid), :n, "
                    "  CAST(:p AS jsonb), repeat('a', 64), repeat('b', 64), 2, now() - make_interval(days => :days)) "
                    "RETURNING id"), {"kind": kind, "mode": mode, "key": key, "seat": self.ids[seat], "days": days,
                                      "n": len(others), "p": json.dumps(payload)})).scalar()
                for i, o in enumerate(others):
                    await db.execute(text(
                        "INSERT INTO team_evidence_others (evidence_id, slot, other_player_id) "
                        "VALUES (:e, :s, CAST(:o AS uuid))"), {"e": rid, "s": i + 1, "o": self.ids.get(o)})
                await db.commit()
                return int(rid)
        return self.run(go())

    def combat(self, mode, keys, hits, who="ABCD", send=None):
        """Real combat records of a game: `hits` holds (measurer, measured) names."""
        ids = [self.ids[n] for n in who]
        for r in ttp.combat_game(ids, hits={(self.ids[a], self.ids[b]) for a, b in hits}):
            seat = self.name[r["seat"]]
            if send is None or seat in send:
                self.record(mode, keys if isinstance(keys, str) else keys[seat], seat,
                            [self.name[o] for o in r["others"]], payload=r["rec"])

    def tied(self):
        """record id -> game id, for every tied record."""
        return {r["id"]: str(r["match_id"]) for r in
                self.rows("SELECT id, match_id FROM team_evidence WHERE match_id IS NOT NULL")}

    def attach(self):
        return self.run(ta.attach_pass(self.sm, me._clock() + 60))

    def judge(self):
        return self.run(ta.judge_pass(self.sm, self.state, me._clock() + 60))

    def listed(self, *rules, mode="ffa"):
        doc = {"rules_rev": REV, "pairs": [dict(ttp.listed(r, mode=mode), most=0.6) for r in rules]}

        async def go():
            async with self.sm() as db:
                return await rp.import_rule_pair(db, self.rs, doc, replace=True)
        return self.run(go())["status"]

    def found(self):
        return [(r["rule_id"], self.name[r["details"]["player"]]) for r in self.findings()]

    def findings(self):
        out = self.rows("SELECT * FROM seat_evidence_findings WHERE domain = 'mode' ORDER BY dedup_key, rule_id")
        return [dict(r, details=ta.se._jsonv(r["details"])) for r in out]

    def row(self, gid):
        (r,) = self.rows("SELECT * FROM team_evidence_games WHERE game_id = CAST(:g AS uuid)", g=gid)
        return {k: ta.se._jsonv(v) if k in ("seen", "states", "faults", "judged") else v for k, v in r.items()}


# -- the migration ---------------------------------------------------------------------

def test_the_migration_applies_twice_rolls_back_twice_and_applies_again(live):
    first, again, down, down_again, back = live.snaps
    assert again == first == back and down == down_again
    assert {r[0] for r in first[0]} == {*OWN, "team_evidence", "team_evidence_others"}
    assert {r[0] for r in down[0]} == {"team_evidence", "team_evidence_others"}
    gone = {tuple(r[:2]) for r in first[0]} - {tuple(r[:2]) for r in down[0]}
    assert {c for t, c in gone if t == "team_evidence"} == {"lists_purged_at"}


# -- which game -------------------------------------------------------------------------

def check_an_ffa_record_is_tied_by_the_games_number(w):
    g = w.game("ffa", "ffa_x_r7", absent="D")
    key = "ffa_x_000007"
    mine = w.record("ffa", key, "A", ["B", "D", "F", "-"])
    ghost, other = w.record("ffa", key, "D", ["A"]), w.record("ffa", "ffa_x_000008", "B", ["A"])
    assert w.attach()["attached"] == 1 and w.tied() == {mine: g}
    assert [r["attached"] for r in w.rows(
        "SELECT attached FROM team_evidence_others WHERE evidence_id = :i ORDER BY slot", i=mine)] \
        == [True, False, False, False]                       # D sat out, F is not of the game, one is unknown
    assert {ghost, other}.isdisjoint(w.tied())


def check_a_2v2_record_is_tied_by_its_start(w):
    g1, g2 = w.game("2v2", "tm_x_120000_r3"), w.game("2v2", "tm_x_121000_r3")
    at = {"A1": 5000, "A2": 605000, "B1": 6000, "B2": 604000, "C1": 300000}
    keys = {"A1": "tm_x_120000", "A2": "tm_x_121000", "B1": "tm_x_120003", "B2": "tm_x_121007", "C1": "tm_x_120500"}
    r = {n: w.record("2v2", keys[n], n[0], ["B" if n[0] == "A" else "A"], at[n]) for n in at}
    w.record("2v2", "tm_y_120000", "B", ["A"], 6000)         # another room
    w.attach()
    assert w.tied() == {r["A1"]: g1, r["B1"]: g1, r["A2"]: g2, r["B2"]: g2}


def check_a_record_opened_on_a_return_stays_untied(w):
    g1, g2 = w.game("2v2", "tm_x_120000_r3"), w.game("2v2", "tm_x_121020_r3")
    a1 = w.record("2v2", "tm_x_120000", "A", ["B"], 100000)
    a2 = w.record("2v2", "tm_x_121020", "A", ["B"], 720000)
    w.record("2v2", "tm_x_120950", "B", ["A"], 714000)      # back in the first game, 6 s before the second
    w.attach()
    assert w.tied() == {a1: g1, a2: g2}
    assert w.row(g2)["states"][w.ids["B"]]["combat"] != "given"


def check_a_tied_record_is_never_moved(w):
    g = w.game("ffa", "ffa_x_r7")
    rid = w.record("ffa", "ffa_x_000007", "A", ["B"])
    w.attach()
    was = w.rows("SELECT match_table, match_id, attached_at FROM team_evidence")

    async def again():
        async with w.sm() as db:
            n = (await db.execute(ta.TIE_RECORDS, {"t": "ffa_matches", "g": str(uuid.uuid4()), "ids": [rid]})).rowcount
            await db.commit()
            return n
    assert w.run(again()) == 0
    assert w.rows("SELECT match_table, match_id, attached_at FROM team_evidence") == was
    assert was[0]["match_table"] == "ffa_matches" and str(was[0]["match_id"]) == g


def check_only_ranked_valid_ended_games_are_opened(w):
    good = w.game("ffa", "ffa_a_r1")
    for i, sql in enumerate(("is_ranked = false", "invalidated_at = now()", "ended_at = now()",
                             "ended_at = now() - interval '15 days'")):
        w.do("UPDATE ffa_matches SET " + sql + " WHERE id = CAST(:g AS uuid)", g=w.game("ffa", "ffa_b%d_r1" % i))
    void = w.game("2v2", "tm_x_120000_r3")
    w.do("UPDATE team_series SET invalidated_at = now()")
    w.attach()
    assert [str(r["game_id"]) for r in w.rows("SELECT game_id FROM team_evidence_games")] == [good] and void


# -- the record that is not there ---------------------------------------------------------

def check_the_first_pass_keeps_what_the_server_had_seen(w):
    g = w.game("ffa", "ffa_x_r7", absent="D")
    w.attach()
    first = w.row(g)["seen"]
    assert {w.name[p] for p in first} == set("ABC")
    assert first[w.ids["A"]]["mod_version"] == "1.41.0" and set(first[w.ids["A"]]) \
        == {"mod_version", "mod_seen_at", "last_seen"}
    w.do("UPDATE players SET mod_version = '1.99.0' WHERE id = CAST(:p AS uuid)", p=w.ids["A"])
    w.record("ffa", "ffa_x_000007", "A", ["B"])
    assert w.attach()["visited"] == 1 and w.row(g)["seen"] == first


def check_every_record_of_the_game_has_a_state(w):
    g = w.game("2v2", "tm_x_120000_r3")
    w.record("2v2", "tm_x_120000", "A", ["B"], 5000)
    w.record("2v2", "tm_x_130000", "B", ["A"], 3605000)      # the room's one game, and too far from it
    w.record("2v2", "tm_x_120001", "C", ["A"], 5001)
    w.record("2v2", "tm_x_120002", "C", ["A"], 5002)
    w.attach()
    got = {w.name[p]: s["combat"] for p, s in w.row(g)["states"].items()}
    assert got == {"A": "given", "B": "not_attached", "C": "twice", "D": "not_recording"}
    assert w.row(g)["faults"] == [{"word": "record.twice", "kind": "combat", "player": w.ids["C"]}]


def check_the_intake_was_off_when_the_game_ended(w):
    """A missing record reads `intake_off` only where the switch is off and was
    last changed before the game's end, 20 minutes ago."""
    mod, key = ta, ta.te.SWITCH
    first, mod.RECORDS_FROM = mod.RECORDS_FROM, dict.fromkeys(mod.te.TEAM_KINDS, "1.41.0")     # all players have it
    try:
        for n, (value, minutes, want) in enumerate([
                (None, None, "not_known"), ("1", 30, "not_known"), ("0", 30, "intake_off"), ("0", 10, "not_known")]):
            w.do("DELETE FROM runtime_settings WHERE key = :k", k=key)
            if value is not None:
                w.do("INSERT INTO runtime_settings (key, value, updated_at) VALUES (:k, :v, CAST(:at AS timestamptz))",
                     k=key, v=value, at=w.now - timedelta(minutes=minutes))
            g = w.game("ffa", "ffa_x%d_r7" % n)
            w.attach()
            said = {word for kinds in w.row(g)["states"].values() for word in kinds.values()}
            assert said == {want}, (value, minutes)
    finally:
        mod.RECORDS_FROM = first
        w.do("DELETE FROM runtime_settings WHERE key = :k", k=key)


def check_a_room_is_asked_for_one_day_around_the_game(w):
    g, far = w.game("2v2", "tm_x_120000_r3"), w.game("2v2", "tm_x_110000_r3", days=3)
    w.record("2v2", "tm_x_130000", "B", ["A"], 5000)
    w.attach()
    assert w.row(g)["states"][w.ids["B"]]["combat"] == "not_attached" and far


def check_a_record_of_a_room_with_two_games_speaks_before_the_version(w):
    g, other = w.game("2v2", "tm_x_120000_r3"), w.game("2v2", "tm_x_121000_r3")
    w.record("2v2", "tm_x_130000", "B", ["A"], 3605000)      # no anchor, so it cannot say which game it is of
    w.attach()
    for gid in (g, other):
        got = {w.name[p]: s["combat"] for p, s in w.row(gid)["states"].items()}
        assert got == {"A": "not_recording", "B": "not_known", "C": "not_recording", "D": "not_recording"}


# -- judging ---------------------------------------------------------------------------------

HIT = {("A", "B"), ("C", "B")}


def check_a_finding_is_stored_and_a_second_round_changes_nothing(w):
    g = w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    assert w.judge()["judged"] == 1 and w.found() == [(ttp.AIM, "B")]
    (f,) = w.findings()
    assert (f["scope"], f["mode"], str(f["game_id"]), f["match_id"], f["rules_rev"]) == ("game", "ffa", g, None, REV)
    assert f["dedup_key"] == "pair ffa|%s|combat|%s" % (g, w.ids["B"])
    assert {w.name[p] for p in f["details"]["witnesses"]} == {"A", "C"} and len(f["details"]["records"]) == 4
    assert w.judge()["judged"] == 0 and w.findings() == [f]
    assert w.one("SELECT count(*) FROM flagged_matches") == 0


def check_a_2v2_game_is_judged_by_its_own_list(w):
    w.game("2v2", "tm_x_120000_r3")
    keys = {"A": "tm_x_120000", "B": "tm_x_120001", "C": "tm_x_120002", "D": "tm_x_120003"}
    w.combat("2v2", keys, {("A", "C"), ("B", "C")})
    w.do("UPDATE team_evidence SET payload = jsonb_set(payload, '{s,t0}', '7000')")
    w.listed(ttp.AIM)                                        # listed for FFA alone
    w.attach()
    assert len(w.tied()) == 4 and w.judge()["judged"] == 0
    w.listed(ttp.AIM, mode="2v2")
    assert w.judge()["judged"] == 1 and w.found() == [(ttp.AIM, "C")]


def check_nothing_is_judged_without_a_list(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.attach()
    assert w.judge()["judged"] == 0 and w.found() == []


def check_an_emptied_list_takes_the_findings_away(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    w.judge()
    assert w.found() and w.listed() == "replaced"
    assert w.judge()["judged"] == 1 and w.found() == []


def _found_once(w):
    """A judged game with one combat finding (returned), and beside it a card finding no judging of it produces."""
    g = w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    w.judge()
    (was,) = w.findings()
    w.do("INSERT INTO seat_evidence_findings (scope, domain, mode, game_id, dedup_key, rule_id, rules_rev, details) "
         "SELECT scope, domain, mode, game_id, replace(dedup_key, '|combat|', '|card|'), :r, rules_rev, details "
         "  FROM seat_evidence_findings", r=ttp.DUP)
    assert len(w.findings()) == 2
    return g, was


def _judged_again(w, g):
    """Has the game judged once more; the fault words the combat kind left."""
    w.do("UPDATE team_evidence_games SET evaluated_rev = 'older'")
    assert w.judge()["judged"] == 1
    return {f["word"] for f in w.row(g)["judged"]["combat"]["faults"]}


def check_a_rule_that_raises_keeps_the_findings_of_its_kind_alone(w):
    g, was = _found_once(w)
    rule = w.rs.rule(ttp.AIM)
    rule.show = w.rs.rule(ttp.RAISES).show
    assert _judged_again(w, g) == {"rule.failed"}
    assert w.findings() == [was]                             # untouched; the card finding is cleaned as ever
    assert w.judge()["judged"] == 0                          # and the game is not taken again for it
    assert w.listed() == "replaced" and w.judge()["judged"] == 1 and w.found() == []


def check_a_pair_whose_judging_raises_keeps_the_findings_of_its_kind(w):
    g, was = _found_once(w)
    real = ta.tp._judge_pair

    def broken(*a):
        raise RuntimeError("made up")
    ta.tp._judge_pair = broken
    try:
        words = _judged_again(w, g)
    finally:
        ta.tp._judge_pair = real
    assert words == {"pair.failed"} and w.findings() == [was]


def check_a_fault_that_is_no_error_keeps_nothing(w):
    """Two records of B: B's pairs are left out, no rule raised, and the finding about B goes."""
    g, _was = _found_once(w)
    w.do("UPDATE team_evidence_games SET states = jsonb_set(states, ARRAY[CAST(:p AS text), 'combat'], "
         "       to_jsonb(CAST('twice' AS text)))", p=w.ids["B"])
    assert _judged_again(w, g) == {"pair.left_out"}
    assert w.findings() == []


def check_a_late_record_has_the_game_judged_again(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT, send="AC")
    w.listed(ttp.AIM)
    w.attach()
    assert w.judge()["judged"] == 1 and w.found() == []      # a pair with one record is left out
    w.combat("ffa", "ffa_x_000007", HIT, send="B")
    assert w.attach()["attached"] == 1 and w.judge()["judged"] == 1
    assert w.found() == [(ttp.AIM, "B")]


def check_after_the_wait_one_record_is_enough(w):
    g = w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT, send="AC")
    w.listed(ttp.AIM)
    w.attach()
    w.judge()
    assert w.found() == [] and not w.row(g)["late_over"]
    w.do("UPDATE team_evidence_games SET ended_at = now() - interval '8 days'")
    assert w.attach()["visited"] == 1 and w.judge()["judged"] == 1
    assert w.found() == [(ttp.AIM, "B")] and w.findings()[0]["details"]["one_sided"] is True


def check_an_invalid_game_is_not_judged_and_keeps_its_findings(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    w.judge()
    w.do("UPDATE ffa_matches SET invalidated_at = now()")
    w.listed(ttp.REFUSED)
    got = w.judge()
    assert (got["judged"], got["invalid"]) == (0, 1) and w.found() == [(ttp.AIM, "B")]


def check_an_answer_over_other_records_is_dropped(w):
    g = w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT, send="ABC")
    w.listed(ttp.AIM)
    w.attach()

    async def store(load):
        async with w.sm() as db:
            entries = await rp.read_list(db, REV)
            word = await ta.store_answers(db, load, ta.judge_load(load, w.rs, entries, None), w.rs, "ev")
            await db.commit()
            return word

    async def read():
        async with w.sm() as db:
            return await ta.load_game(db, "ffa", g)
    old = w.run(read())
    w.combat("ffa", "ffa_x_000007", HIT, send="D")
    w.attach()
    assert w.run(store(old)) == "moved" and w.found() == []
    assert w.run(store(w.run(read()))) == "judged" and w.found() == [(ttp.AIM, "B")]


def check_two_records_of_one_player_are_not_read(w):
    g = w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    w.do("UPDATE team_evidence_games SET states = jsonb_set(states, ARRAY[CAST(:p AS text), 'combat'], "
         "       to_jsonb(CAST('twice' AS text)))", p=w.ids["B"])
    w.judge()
    assert w.found() == [] and w.row(g)["judged"]["combat"]["records"][w.ids["B"]] == "twice"


def check_the_judging_runs_off_the_event_loop(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    seen, real = [], ta.judge_load

    def spy(*a):
        seen.append(threading.get_ident())
        return real(*a)
    ta.judge_load = spy
    try:
        w.judge()
    finally:
        ta.judge_load = real
    assert len(seen) == 1 and seen[0] != threading.get_ident()


def check_a_game_out_of_time_waits_a_day_and_holds_up_no_other(w):
    slow, quick = w.game("ffa", "ffa_a_r1", days=1), w.game("ffa", "ffa_b_r1")
    w.combat("ffa", "ffa_a_000001", HIT)
    w.combat("ffa", "ffa_b_000001", HIT)
    w.listed(ttp.AIM)
    w.attach()
    real = ta.judge_load

    def load(held, rs, entries, stop):
        return real(held, rs, entries, (lambda: True) if held["id"] == slow else stop)
    ta.judge_load = load
    try:
        got = w.judge()
        assert (got["cut"], got["judged"], got["errors"]) == (1, 1, 0)
        assert [str(f["game_id"]) for f in w.findings()] == [quick] and w.row(slow)["retry_at"] is not None
        assert w.judge()["cut"] == 0
    finally:
        ta.judge_load = real
    w.do("UPDATE team_evidence_games SET retry_at = now()")
    assert w.judge()["judged"] == 1 and len(w.findings()) == 2


def check_no_time_left_judges_nothing(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    try:
        got = w.run(ta.judge_pass(w.sm, w.state, me._clock()))
    except me.OutOfTime:
        got = "out of time"
    assert got == "out of time" and w.found() == []
    assert w.one("SELECT count(*) FROM team_evidence_games WHERE judged_at IS NOT NULL") == 0


def check_the_day_pass_leaves_a_pair_finding_alone(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.listed(ttp.AIM)
    w.attach()
    w.judge()

    async def day():
        async with w.sm() as db:
            await db.execute(me.NOT_PRODUCED, {"rid": ttp.AIM, "days_back": 700000, "produced": []})
            await db.commit()
    w.run(day())
    assert w.found() == [(ttp.AIM, "B")]


# -- a row another session holds --------------------------------------------------------------------

LIMITS = {"VISIT_S": 0.4, "GAME_S": 1.5, "PUT_OFF_S": 0.4}
PASS_S = 8                                                   # the time of a whole pass in these checks


def _held(w, gid, work):
    """What the pass `work` begins answers, with short limits, while another session holds the row of the game `gid`
    (None: the whole table a judging reads the other players from); of one that raised, or did not end at all, the name
    of the error."""
    hold = ("SELECT 1 FROM team_evidence_games WHERE game_id = CAST(:g AS uuid) FOR UPDATE" if gid else
            "LOCK TABLE team_evidence_others IN ACCESS EXCLUSIVE MODE")

    async def go():
        async with w.sm() as holder:
            await holder.execute(text(hold), {"g": gid} if gid else {})
            try:
                return await asyncio.wait_for(work(me._clock() + PASS_S), PASS_S * 3)
            except Exception as ex:           # noqa: BLE001 -- told by its name, so the check fails by its assertion
                return {"raised": type(ex).__name__}
            finally:
                await holder.rollback()
    real = {k: getattr(ta, k) for k in LIMITS}
    for k, v in LIMITS.items():
        setattr(ta, k, v)
    try:
        return w.run(go())
    finally:
        for k, v in real.items():
            setattr(ta, k, v)


def _asked(name, work):
    """The games for which `work` calls the module's `name`, in their order."""
    real, got = getattr(ta, name), []

    async def spy(db, mode, game_id):
        got.append(str(game_id))
        return await real(db, mode, game_id)
    setattr(ta, name, spy)
    try:
        work()
    finally:
        setattr(ta, name, real)
    return got


def _two(w):
    """Two games with work; the first one is asked first."""
    first, second = w.game("ffa", "ffa_a_r1", days=1), w.game("ffa", "ffa_b_r1")
    w.combat("ffa", "ffa_a_000001", HIT)
    w.combat("ffa", "ffa_b_000001", HIT)
    w.listed(ttp.AIM)
    w.attach()
    return first, second


def _judge_held(w, gid):
    got = _held(w, gid, lambda end: ta.judge_pass(w.sm, w.state, end))
    return {k: got.get(k) for k in ("judged", "invalid", "cut", "errors", "not_put_off", "left")}


def check_a_held_row_ends_in_its_own_time_and_the_next_game_is_judged(w):
    """Neither the storing nor the date to ask again can be written for the first game."""
    first, second = _two(w)
    assert _judge_held(w, first) == {"judged": 1, "invalid": 0, "cut": 1, "errors": 0, "not_put_off": 1, "left": 0}
    assert [str(f["game_id"]) for f in w.findings()] == [second]
    assert w.row(first)["retry_at"] is None and w.row(first)["judged_at"] is None


def check_a_held_row_of_an_invalid_game_holds_up_no_other(w):
    first, second = _two(w)
    w.do("UPDATE ffa_matches SET invalidated_at = now() WHERE id = CAST(:g AS uuid)", g=first)
    assert _judge_held(w, first) == {"judged": 1, "invalid": 1, "cut": 0, "errors": 0, "not_put_off": 1, "left": 0}
    assert [str(f["game_id"]) for f in w.findings()] == [second]


def check_reads_that_wait_end_in_the_games_own_time(w):
    """Neither game can be read; both get their date, and nothing of the round is left."""
    _two(w)
    assert _judge_held(w, None) == {"judged": 0, "invalid": 0, "cut": 2, "errors": 0, "not_put_off": 0, "left": 0}
    assert w.one("SELECT count(*) FROM team_evidence_games WHERE retry_at > now()") == 2


def check_a_game_without_a_date_is_judged_after_the_others(w):
    """It would be the first by its row; the next round takes it last, and judges it once its row is free."""
    first, _second = _two(w)
    _judge_held(w, first)
    late = w.game("ffa", "ffa_c_r1")
    w.combat("ffa", "ffa_c_000001", HIT)
    w.attach()
    assert _asked("load_game", w.judge) == [late, first]
    assert len(w.findings()) == 3 and w.row(first)["judged_at"] is not None


def check_a_held_row_is_visited_in_its_own_time_and_after_the_others(w):
    first, second = _two(w)
    again = "UPDATE team_evidence_games SET processed_at = NULL"
    w.do(again)
    got = _held(w, first, lambda end: ta.attach_pass(w.sm, end))
    assert [got.get(k) for k in ("visited", "errors", "left")] == [1, 1, 0]
    w.do(again)
    assert _asked("attach_game", w.attach) == [second, first]
    w.do(again)
    assert _asked("attach_game", w.attach) == [first, second]               # visited since: the row's own order


def check_games_that_fail_keep_no_other_out(w):
    """Three games that fail in every round and leave nothing on their row, a younger one that does not, and two
    games a round: all four have their turn within two rounds, in the visiting and in the judging."""
    bad = [w.game("ffa", "ffa_%s_r1" % c, days=n) for c, n in (("a", 3), ("b", 2), ("c", 1))]
    good = w.game("ffa", "ffa_d_r1")
    for c in "abcd":
        w.combat("ffa", "ffa_%s_000001" % c, HIT)
    w.listed(ttp.AIM)
    asked = []

    def failing(fn):
        async def run(db, mode, game_id):
            asked.append(str(game_id))
            if str(game_id) in bad:
                raise RuntimeError("made up")
            return await fn(db, mode, game_id)
        return run

    async def no_date(*_a):
        return False

    def two_rounds(work, **stand_ins):
        real = {k: getattr(ta, k) for k in ("GAMES_PER_PASS", *stand_ins)}
        asked.clear()
        for k, v in dict(stand_ins, GAMES_PER_PASS=2).items():
            setattr(ta, k, v)
        try:
            work(), work()
        finally:
            for k, v in real.items():
                setattr(ta, k, v)
        return list(asked)
    visited = two_rounds(w.attach, attach_game=failing(ta.attach_game))
    assert visited[:2] == bad[:2] and set(visited) == {good, *bad}, visited
    assert w.attach()["errors"] == 0                         # all four have their records now
    judged = two_rounds(w.judge, load_game=failing(ta.load_game), _put_off=no_date)
    assert judged[:2] == bad[:2] and set(judged) == {good, *bad}, judged


def check_the_attaching_leaves_the_judging_its_part(w):
    left, real = {}, {n: getattr(ta, n) for n in ("purge_pass", "attach_pass", "judge_pass")}

    def stand_in(name):
        async def run(*args):
            left[name] = args[-1] - me._clock()
            return {}
        return run
    for n in real:
        setattr(ta, n, stand_in(n))
    try:
        w.run(ta.worker_step(w.sm, w.state, True))
    finally:
        for n, fn in real.items():
            setattr(ta, n, fn)
    assert [round(left[n]) for n in ("purge_pass", "attach_pass", "judge_pass")] == [ta.PURGE_S, ta.ATTACH_S, ta.STEP_S]
    assert ta.STEP_S - ta.PURGE_S - ta.ATTACH_S >= 10 and ta.VISIT_S < ta.ATTACH_S


# -- retention ------------------------------------------------------------------------------------

def check_untied_records_go_and_tied_ones_lose_their_lists(w):
    g = w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", HIT)
    w.record("ffa", "nowhere_000001", "A", ["B"], days=13)
    w.record("ffa", "nowhere_000002", "A", ["B"], days=15)
    w.listed(ttp.AIM)
    w.attach()
    w.judge()
    w.do("UPDATE team_evidence SET received_at = now() - interval '121 days' WHERE match_id IS NOT NULL")

    def purge():
        return w.run(ta.purge_pass(w.sm, me._clock() + 60))
    got = purge()
    assert (got["untied"], got["lists"], got["games"]) == (1, 4, 0) and purge()["lists"] == 0
    for r in w.rows("SELECT payload FROM team_evidence WHERE match_id IS NOT NULL"):
        rec = ta.se._jsonv(r["payload"])
        assert not set(ta.PURGED["combat"]) & {*rec["s"], *(k for o in rec["o"] for k in o)}
        assert len(rec["o"]) == 3 and "t0" in rec["s"] and rec["x"] == {"late": 0}
    w.listed(ttp.REFUSED)                                    # nothing to judge it from any more
    assert w.judge()["judged"] == 0 and w.found() == [(ttp.AIM, "B")]
    w.do("UPDATE team_evidence_games SET ended_at = now() - interval '366 days'")
    assert purge()["games"] == 1 and w.rows("SELECT 1 FROM team_evidence_games") == [] and g


def check_the_worker_step_never_raises(w):
    class Broken:
        def __call__(self):
            raise RuntimeError("made up")
    try:
        w.run(ta.worker_step(Broken(), w.state, True))
        w.do("UPDATE runtime_settings SET value = '0' WHERE key IN ('seat_evidence_worker', 'seat_evidence_purge')")
        w.game("ffa", "ffa_x_r7")
        w.run(ta.worker_step(w.sm, w.state, True))
    except Exception as ex:               # noqa: BLE001 -- a raise is the failed check
        raise AssertionError("raised %r" % (ex,))
    assert w.rows("SELECT 1 FROM team_evidence_games") == []


# -- the plans over a filled table ----------------------------------------------------------------

FILL = """
    INSERT INTO team_evidence (kind, mode, evidence_key, seat_player_id, n_others, payload, digest, canon_digest,
                               n_bytes, received_at, match_table, match_id)
    SELECT k.kind, CASE WHEN r.n % 2 = 0 THEN 'ffa' ELSE '2v2' END,
           'fill_' || r.n || '_' || lpad(CAST(s.n AS text), 6, '0'), CAST(:p AS uuid), 3, '{}'::jsonb,
           repeat('a', 64), repeat('b', 64), 2, now() - make_interval(hours => r.n),
           CASE WHEN r.n > 48 THEN CASE WHEN r.n % 2 = 0 THEN 'ffa_matches' ELSE 'team_matches' END END,
           CASE WHEN r.n > 48 THEN gen_random_uuid() END
      FROM generate_series(1, 2500) r(n), generate_series(1, 4) s(n), unnest(ARRAY['seat', 'card', 'combat']) k(kind)
"""
PLANS = {
    "records_of_a_2v2_room": ("RECORDS_2V2", {"mode": "2v2", "room": "fill_77"}, "ix_team_evidence_room"),
    "records_of_an_ffa_game": ("RECORDS_FFA", {"mode": "ffa", "room": "fill_78", "key": "fill_78_000002"},
                               "ix_team_evidence_room"),
    "games_with_work": ("ATTACH_CANDIDATES", {"late": 7, "days": 14, "margin": 300, "lim": 500, "fk": [], "ft": []},
                        "ix_team_evidence_"),
}


@pytest.mark.parametrize("name", sorted(PLANS))
def test_no_plan_reads_the_whole_record_table(live, name):
    """30,000 made-up records over 2,500 rooms and 100 days, 40 visited games."""
    statement, binds, index = PLANS[name]
    w = World(live)
    w.do(FILL, p=w.ids["A"])
    w.do("INSERT INTO team_evidence_games (mode, game_id, record_key, ended_at, processed_at) "
         "SELECT 'ffa', gen_random_uuid(), 'fill_' || n || '_000001', now() - interval '1 hour', now() "
         "  FROM generate_series(1, 40) n")
    w.do("ANALYZE team_evidence")
    w.do("ANALYZE team_evidence_games")
    plan = "\n".join(str(next(iter(r.values())))
                     for r in w.rows("EXPLAIN (ANALYZE, BUFFERS) " + getattr(ta, statement).text, **binds))
    print("\n" + name + "\n" + plan)                         # the seat's output is the record of the plan
    assert index in plan and "Seq Scan on team_evidence e" not in plan


CHECKS = {name[6:]: fn for name, fn in list(globals().items()) if name.startswith("check_")}

ASKED = ("        timed = me._Timed(db, %s)\n        if await se.setting(timed, \"seat_evidence_worker\") != \"1\":\n"
         "            return {\"off\": 1}\n        entries")
MUTANTS = [
    ("absent-tied", "WHERE t.match_id = m.id AND NOT t.absent ORDER BY t.player_id) players",
     "WHERE t.match_id = m.id ORDER BY t.player_id) players", "an_ffa_record_is_tied_by_the_games_number"),
    ("unpadded", "|| lpad(substring(m.photon_room_id from '_r(\\\\d+)$'), CAST(:digits AS int), '0') END",
     "|| substring(m.photon_room_id from '_r(\\\\d+)$') || left(CAST(CAST(:digits AS int) AS text), 0) END",
     "an_ffa_record_is_tied_by_the_games_number"),
    ("slots-unread", "COALESCE(other_player_id = ANY(CAST(:players AS uuid[])), false)",
     "(CAST(:players AS uuid[]) IS NOT NULL)", "an_ffa_record_is_tied_by_the_games_number"),
    ("switch-on-is-off", "SELECT value <> '1' AND updated_at <= (", "SELECT updated_at <= (",
     "the_intake_was_off_when_the_game_ended"),
    ("off-since-then", "AND updated_at <= (", "AND updated_at IS DISTINCT FROM (",
     "the_intake_was_off_when_the_game_ended"),
    ("off-not-said", "intake_off=off,", "intake_off=False,", "the_intake_was_off_when_the_game_ended"),
    ("anchor-alone", "START_APART_S = 5\n", "START_APART_S = None\n", "a_2v2_record_is_tied_by_its_start"),
    ("wide-start", "START_APART_S = 5\n", "START_APART_S = 60\n", "a_record_opened_on_a_return_stays_untied"),
    ("tied-again", " WHERE id = ANY(CAST(:ids AS bigint[])) AND match_id IS NULL\")",
     " WHERE id = ANY(CAST(:ids AS bigint[]))\")", "a_tied_record_is_never_moved"),
    ("casual-opened", "\" WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND l.invalidated_at IS NULL \"",
     "\" WHERE m.invalidated_at IS NULL AND l.invalidated_at IS NULL \"", "only_ranked_valid_ended_games_are_opened"),
    ("void-series-opened", "\" WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND s.invalidated_at IS NULL \"",
     "\" WHERE m.is_ranked IS TRUE AND m.invalidated_at IS NULL \"", "only_ranked_valid_ended_games_are_opened"),
    ("sent-forgotten", "sent={(r[\"kind\"], r[\"seat\"]) for r in records})", "sent=set())",
     "a_record_of_a_room_with_two_games_speaks_before_the_version"),
    ("any-day", "ROOM_DAYS = 1 ", "ROOM_DAYS = 9 ", "a_room_is_asked_for_one_day_around_the_game"),
    ("seen-renewed", "\"UPDATE team_evidence_games SET states = COALESCE(",
     "\"UPDATE team_evidence_games SET seen = '{}'::jsonb, states = COALESCE(",
     "the_first_pass_keeps_what_the_server_had_seen"),
    ("states-unwritten", "states=json.dumps(states), faults=", "states=\"{}\", faults=",
     "every_record_of_the_game_has_a_state"),
    ("always-again", "\"   AND (g.signature IS DISTINCT FROM g.judged_signature \"", "\"   AND (true \"",
     "a_finding_is_stored_and_a_second_round_changes_nothing"),
    ("every-mode", "\"listed\": sorted({e[\"mode\"] for e in entries})", "\"listed\": list(tp.MODES)",
     "a_2v2_game_is_judged_by_its_own_list"),
    ("no-list-judged", "\"listed\": sorted({e[\"mode\"] for e in entries})", "\"listed\": list(tp.MODES)",
     "nothing_is_judged_without_a_list"),
    ("findings-stay", "\"   AND NOT ((dedup_key || ' ' || rule_id)", "\"   AND ((dedup_key || ' ' || rule_id)",
     "an_emptied_list_takes_the_findings_away"),
    ("raised-kind-cleaned", "for kind in tp.KINDS if kind not in raised", "for kind in tp.KINDS",
     "a_rule_that_raises_keeps_the_findings_of_its_kind_alone"),
    ("raised-keeps-every-kind", "for kind in tp.KINDS if kind not in raised", "for kind in tp.KINDS if not raised",
     "a_rule_that_raises_keeps_the_findings_of_its_kind_alone"),
    ("failed-pair-cleaned", "NO_ANSWER = (\"rule.failed\", \"pair.failed\")", "NO_ANSWER = (\"rule.failed\",)",
     "a_pair_whose_judging_raises_keeps_the_findings_of_its_kind"),
    ("any-fault-keeps", "if raised_faults(a)}", "if a[\"faults\"]}",
     "a_fault_that_is_no_error_keeps_nothing"),
    ("late-unseen", "\"   AND (g.signature IS DISTINCT FROM g.judged_signature \"", "\"   AND (false \"",
     "a_late_record_has_the_game_judged_again"),
    ("wait-never-over", "\"     OR (NOT g.late_over AND g.ended_at < now()", "\"     OR (false AND g.ended_at < now()",
     "after_the_wait_one_record_is_enough"),
    ("invalid-judged", "if row is None or game is None or not game[\"valid\"]:", "if row is None or game is None:",
     "an_invalid_game_is_not_judged_and_keeps_its_findings"),
    ("moved-stored", "row[\"signature\"] != load[\"signature\"]", "False", "an_answer_over_other_records_is_dropped"),
    ("twice-reads-missing", "records += both + both", "records += []",
     "two_records_of_one_player_are_not_read"),
    ("on-the-loop", "await asyncio.to_thread(judge_load, load, rs, entries,", "judge_load(load, rs, entries,",
     "the_judging_runs_off_the_event_loop"),
    ("asked-every-round", "\"   AND (g.retry_at IS NULL OR g.retry_at <= now()) \"", "\"\"",
     "a_game_out_of_time_waits_a_day_and_holds_up_no_other"),
    ("asked-past-the-end", ASKED % "end", ASKED % "end + 60",
     "no_time_left_judges_nothing"),
    ("day-pass-scope", "VALUES ('game', 'mode', CAST(:mode AS varchar)", "VALUES ('sitting', 'mode', CAST(:mode AS varchar)",
     "the_day_pass_leaves_a_pair_finding_alone"),
    ("purged-judged", "\"                    AND e.lists_purged_at IS NOT NULL) \"",
     "\"                    AND false) \"", "untied_records_go_and_tied_ones_lose_their_lists"),
    ("untied-kept", "\"DELETE FROM team_evidence WHERE match_id IS NULL \"",
     "\"DELETE FROM team_evidence WHERE false \"", "untied_records_go_and_tied_ones_lose_their_lists"),
    ("step-raises", "        except Exception as e:                # noqa: BLE001 -- named, never raised",
     "        except ZeroDivisionError as e:", "the_worker_step_never_raises"),
    ("storing-takes-the-step", "store_answers(me._Timed(db, until),", "store_answers(me._Timed(db, end),",
     "a_held_row_ends_in_its_own_time_and_the_next_game_is_judged"),
    ("reading-takes-the-step", "load_game(me._Timed(db, until),", "load_game(me._Timed(db, end),",
     "reads_that_wait_end_in_the_games_own_time"),
    ("put-off-takes-the-step", "min(end, me._clock() + PUT_OFF_S)", "end",
     "a_held_row_ends_in_its_own_time_and_the_next_game_is_judged"),
    ("failed-put-off-ends-the-pass",
     "    except Exception:                         # noqa: BLE001 -- counted by the caller,",
     "    except ZeroDivisionError:                 #",
     "a_held_row_of_an_invalid_game_holds_up_no_other"),
    ("failed-game-first-again", "GREATEST(g.judged_at, u.t)", "g.judged_at",
     "a_game_without_a_date_is_judged_after_the_others"),
    ("failed-judgings-shut-out", "        se.visit_failed(JUDGINGS, *game)\n", "",
     "games_that_fail_keep_no_other_out"),
    ("failed-visits-shut-out", "GREATEST(g.processed_at, u.t)", "g.processed_at",
     "games_that_fail_keep_no_other_out"),
    ("visit-takes-the-step", "min(end, me._clock() + VISIT_S)", "end",
     "a_held_row_is_visited_in_its_own_time_and_after_the_others"),
    ("failed-visit-first-again", "        se.visit_failed(VISITS, *game)\n", "",
     "a_held_row_is_visited_in_its_own_time_and_after_the_others"),
    ("visited-stays-last", "        se.visit_ended(VISITS, *game)\n", "",
     "a_held_row_is_visited_in_its_own_time_and_after_the_others"),
    ("attaching-takes-the-step", "min(end, me._clock() + ATTACH_S)", "end",
     "the_attaching_leaves_the_judging_its_part"),
]


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_the_pass_holds(live, name):
    CHECKS[name](World(live))


@pytest.mark.parametrize("name,old,new,check", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_mutant_is_caught(live, monkeypatch, name, old, new, check):
    source = _read(SOURCE)
    assert source.count(old) == 1, "the mutant's text is not in the module exactly once"
    CHECKS[check](World(live))                                       # green on the module itself
    mutant = types.ModuleType("team_attach_mutant")
    mutant.__file__ = SOURCE
    exec(compile(source.replace(old, new), "team_attach_mutant.py", "exec", dont_inherit=True), mutant.__dict__)
    monkeypatch.setattr(sys.modules[__name__], "ta", mutant)
    with pytest.raises(AssertionError):
        CHECKS[check](World(live))
