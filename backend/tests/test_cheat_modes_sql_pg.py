"""The 2v2 and FFA checks and their pass against a real PostgreSQL 16.

The schema is the combat evidence lane's build (combat_evidence_pg.case), with
migration 472 applied whole, last. Every game, name, id and level is MADE UP
(cheat_modes_kit holds the rules); Steam ids are the fixture kind the live
suites use. Six players A to F, their Steam ids in the order of their names, so
a player's place in an FFA game is his place among the names; in a 2v2 it is
his place in the four columns. The marked player is C, never first.

A seat is (name, hits of 100 shots, blocks that held of 40), or a dict of what
differs. A game is four of them, for either mode.

Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1
(seat_evidence_pg.require_live_pg).
"""

import asyncio
import hashlib
import hmac
import json
import os
import sys
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cheat_modes_kit as mk  # noqa: E402
import flag_now as fn  # noqa: E402
import main  # noqa: E402
import mode_evidence as me  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence as se  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

NAMES = "ABCDEF"
STEAM = {n: "765611900000092%02d" % (10 + i) for i, n in enumerate(NAMES)}
SECRET = "cheat-modes-made-up"
FEW, USUAL = 4, 20                    # blocks that held of 40: a short game, an ordinary one


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    loop = asyncio.new_event_loop()
    cm = cpg.case("cheatmodes")
    c, sm, _snaps = loop.run_until_complete(cm.__aenter__())
    try:
        yield types.SimpleNamespace(run=loop.run_until_complete, case=c, sm=sm)
    finally:
        loop.run_until_complete(cm.__aexit__(None, None, None))
        loop.close()


@pytest.fixture(scope="module")
def make_state(tmp_path_factory):
    """A loaded revision holding the given made-up mode rules."""
    tmp = tmp_path_factory.mktemp("modes")
    made = {}

    def make(*rules):
        key = json.dumps(rules, sort_keys=True)
        if key not in made:
            store, rev = tk.build_revision(tmp, mk.mode_doc(*rules), name="draft%d" % len(made))
            rs = rr.load_dir(os.path.join(store, "rules-" + rev))
            made[key] = rr.State(rs.rev, rs)
        return made[key]
    return make


class World:
    """The mode tables of one test, emptied when it starts."""

    def __init__(self, live):
        self.live, self.sm = live, live.sm
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.n = 0
        self.ids = live.run(self._start())
        self.name = {str(v): k for k, v in self.ids.items()}

    async def _start(self):
        async with self.sm() as db:
            for t in ("seat_evidence_findings", "flagged_matches",
                      "team_match_telemetry", "team_matches", "team_series", "ffa_match_players", "ffa_matches",
                      "ffa_lobbies"):
                await db.execute(text("DELETE FROM " + t))
            ids = {}
            for n, s in STEAM.items():
                ids[n] = (await main.get_or_create_player(db, s, "Made-up " + n)).id
            await db.commit()
        return ids

    def day(self, n):
        return (self.now - timedelta(days=n)).date()

    def _seat(self, spec):
        spec = dict(zip(("who", "hits", "held"), spec)) if isinstance(spec, tuple) else dict(spec)
        out = {"shots": 100, "hits": 20, "blocks": 40, "held": USUAL, "absent": False, "left": False, "row": True}
        out.update(spec)
        return out

    async def _game(self, mode, days, seats, *, ranked=True, status="completed", void=None, minute=0):
        self.n += 1
        # noon of that day, so no game stands across midnight; today's games end 20 minutes ago
        at = (datetime.combine(self.day(days), datetime.min.time(), timezone.utc)
              + timedelta(hours=12, minutes=minute or self.n)) if days else self.now - timedelta(minutes=20)
        seats = [self._seat(s) for s in seats]
        gid, sid = uuid.uuid4(), uuid.uuid4()
        room = "cm_%s_%d" % (uuid.uuid4().hex[:10], self.n)

        def counters(s):
            got = {"bullets_fired": s["shots"], "bullets_hit": s["hits"], "blocks_activated": s["blocks"],
                   "blocks_successful": s["held"]}
            return {k: v for k, v in got.items() if v is not None}     # left out: the column stays null
        async with self.sm() as db:
            if mode == "2v2":
                slots = dict(zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), (self.ids[s["who"]] for s in seats)))
                await lh._insert(db, "team_series", {"id": sid, **slots, "status": status, "created_at": at})
                await lh._insert(db, "team_matches", {
                    "id": gid, "series_id": sid, **slots, "winner_team": 1, "photon_room_id": room,
                    "is_ranked": ranked, "ended_at": at, "created_at": at})
                for s in seats:
                    if s["row"]:
                        await lh._insert(db, "team_match_telemetry", {
                            "match_id": gid, "player_id": self.ids[s["who"]], **counters(s)})
            else:
                await lh._insert(db, "ffa_lobbies", {"id": sid, "status": "completed", "created_at": at})
                await lh._insert(db, "ffa_matches", {
                    "id": gid, "lobby_id": sid, "photon_room_id": room, "game_number": self.n, "player_count": len(seats),
                    "is_ranked": ranked, "ended_at": at, "created_at": at})
                for s in seats:
                    if s["row"]:
                        await lh._insert(db, "ffa_match_players", {
                            "match_id": gid, "player_id": self.ids[s["who"]], "absent": s["absent"],
                            "left_early": s["left"], **counters(s)})
            if void is not None:
                table = {("2v2", "game"): "team_matches", ("2v2", "series"): "team_series",
                         ("ffa", "game"): "ffa_matches", ("ffa", "series"): "ffa_lobbies"}[mode, void]
                await db.execute(text("UPDATE %s SET invalidated_at = now() WHERE id = :i" % table),
                                 {"i": gid if void == "game" else sid})
            await db.commit()
        return str(gid)

    def game(self, mode, days, seats, **kw):
        return self.live.run(self._game(mode, days, seats, **kw))

    def rows(self, sql, **p):
        async def go():
            async with self.sm() as db:
                return [dict(r) for r in (await db.execute(text(sql), p)).mappings().all()]
        return self.live.run(go())

    def do(self, sql, **p):
        async def go():
            async with self.sm() as db:
                await db.execute(text(sql), p)
                await db.commit()
        self.live.run(go())

    def judge(self, rule, make_state):
        """The rule's statement over every day of the window: {(name, day back): row}."""
        rs = make_state(rule).ruleset
        sql, binds = rs.mode_statement(rs.rule(rule["id"]))
        back = {self.day(n): n for n in range(60)}
        return {(self.name[str(r["subject"])], back[r["d"]]): r for r in self.rows(sql, **binds, days_back=50)}

    def run_pass(self, state, **kw):
        return self.live.run(me.mode_pass(self.sm, state, **kw))

    def findings(self):
        return self.rows("SELECT * FROM seat_evidence_findings WHERE domain = 'mode' ORDER BY dedup_key, rule_id")


@pytest.fixture
def world(live):
    return World(live)


both = pytest.mark.parametrize("mode", mk.MODES)


def usual(*names):
    return [(n, 20, USUAL) for n in names]


# -- the hit rate ------------------------------------------------------------------------------------------------------

def _hit_days(world, mode, high):
    """C's rate is 0.2 on four days and `high` of 100 on the fifth (three days ago), two games a day."""
    last = None
    for d in (3, 6, 9, 12, 15):
        for _ in range(2):
            last_of_day = world.game(mode, d, [("A", 20, 20), ("B", 20, 20), ("C", high if d == 3 else 20, 20),
                                               ("D", 20, 20)])
        last = last_of_day if d == 3 else last
    return last


@both
def test_one_high_day_fires_and_is_read_against_the_other_days_alone(world, make_state, mode):
    last = _hit_days(world, mode, 60)
    got = world.judge(mk.hit_rule(mode), make_state)
    assert set(got) == {("C", 3)}
    r = got["C", 3]
    assert (r["games"], r["trials"], r["successes"]) == (2, 200, 120)
    # the judged day is left out of its own base: 0.2 over the four other days
    assert (r["own_games"], r["own_trials"], round(r["own_rate"], 6)) == (8, 800, 0.2)
    assert r["seat"] == 2 and str(r["last_mid"]) == last


@both
def test_the_same_rate_every_day_does_not_fire(world, make_state, mode):
    _hit_days(world, mode, 20)
    assert world.judge(mk.hit_rule(mode), make_state) == {}


@both
def test_a_low_day_does_not_fire(world, make_state, mode):
    _hit_days(world, mode, 1)
    assert world.judge(mk.hit_rule(mode), make_state) == {}


def test_the_two_modes_are_never_one_record(world, make_state):
    """C's high day is a 2v2 day and every other day of his is FFA: neither mode has a base for it."""
    for d in (3, 6, 9, 12):
        for _ in range(2):
            world.game("2v2" if d == 3 else "ffa", d,
                       [("A", 20, 20), ("B", 20, 20), ("C", 60 if d == 3 else 20, 20), ("D", 20, 20)])
    for mode in mk.MODES:
        assert world.judge(mk.hit_rule(mode), make_state) == {}


@both
def test_a_counter_that_was_not_reported_is_no_zero_in_the_base(world, make_state, mode):
    for d, hits in ((3, 60), (6, 20), (9, None), (12, None)):
        for _ in range(2):
            world.game(mode, d, [("A", 20, 20), ("B", 20, 20), ("C", hits, 20), ("D", 20, 20)])
    got = world.judge(mk.hit_rule(mode), make_state)
    assert set(got) == {("C", 3)}
    assert (got["C", 3]["own_games"], got["C", 3]["own_trials"]) == (2, 200)
    assert round(got["C", 3]["own_rate"], 6) == 0.2


# -- the opponents' blocks ---------------------------------------------------------------------------------------------

def own_records(world, mode):
    """Twelve ordinary games, 20 in 40 for everyone: each player has a record apart from each other player."""
    for d, third in ((8, "BDCF"), (9, "EFCD")):
        for _ in range(2):
            for names in ("ABEF", "DEFA", third):
                world.game(mode, d, usual(*names))


def bad_day(world, mode, *, a=FEW, b=FEW, others=("D", "E"), days=2, a_more=None, b_more=None, c=None, **kw):
    """Two games of C against A and B, each time beside another fourth player, so that nobody but C is in both
    games opposite both of them."""
    for other in others:
        world.game(mode, days, [dict({"who": "A", "held": a}, **(a_more or {})),
                                dict({"who": "B", "held": b}, **(b_more or {})),
                                dict({"who": "C"}, **(c or {})), (other, 20, USUAL)], **kw)


@both
def test_the_opponents_shortfall_names_x_and_not_the_witnesses(world, make_state, mode):
    own_records(world, mode)
    bad_day(world, mode)
    got = world.judge(mk.block_rule(mode), make_state)
    assert set(got) == {("C", 2)}
    r = got["C", 2]
    assert r["short"] == 2 and r["seat"] == 2 and r["games"] == 2
    assert r["not_separable"] is None
    if mode == "2v2":
        # A and B alone are opponents; each one's own record is 0.5, read without any game C was in
        assert (r["opponents"], r["trials"], r["successes"], round(r["expected"], 6)) == (2, 160, 16, 80.0)
    else:
        assert r["opponents"] == 4 and (r["trials"], r["successes"], round(r["expected"], 6)) == (240, 56, 120.0)


@both
def test_one_opponent_alone_never_fires_whatever_the_levels_say(world, make_state, mode):
    own_records(world, mode)
    bad_day(world, mode, a=0)
    bad_day(world, mode, a=0, b=USUAL)
    loose = mk.with_args(mk.block_rule(mode), min_opponents=0, z=0)
    world.do("UPDATE %s SET blocks_successful = 20 WHERE player_id = :b"
             % ("team_match_telemetry" if mode == "2v2" else "ffa_match_players"), b=world.ids["B"])
    assert ("C", 2) not in world.judge(loose, make_state)
    assert world.judge(mk.block_rule(mode), make_state) == {}


def test_the_partner_is_no_witness(world, make_state):
    """D plays beside C and falls short; of C's opponents only A does."""
    own_records(world, "2v2")
    for _ in range(3):
        world.game("2v2", 2, [("A", 20, 0), ("B", 20, USUAL), ("C", 20, USUAL), ("D", 20, 0)])
    assert world.judge(mk.block_rule("2v2"), make_state) == {}


def test_an_opponent_who_did_better_than_usual_weighs_against_the_finding(world, make_state):
    """The sum runs over every counted opponent: A and B short, D and E ordinary, names C; the same A and B with D
    and E far above their own record does not, though two opponents still fell short."""
    own_records(world, "ffa")
    bad_day(world, "ffa", a=12, b=12)
    rule = mk.with_args(mk.block_rule("ffa"), z=-2)
    got = world.judge(rule, make_state)
    assert ("C", 2) in got and got["C", 2]["short"] == 2
    world.do("UPDATE ffa_match_players p SET blocks_successful = 40 FROM ffa_matches m WHERE m.id = p.match_id "
             "AND p.player_id = ANY(CAST(:w AS uuid[])) AND m.ended_at > CAST(:t AS timestamptz)",
             w=[str(world.ids["D"]), str(world.ids["E"])], t=world.now - timedelta(days=4))
    assert ("C", 2) not in world.judge(rule, make_state)


@both
def test_a_fixed_pair_cannot_be_told_apart_and_the_finding_says_so(world, make_state, mode):
    own_records(world, mode)
    bad_day(world, mode, others=("D", "D"))
    got = world.judge(mk.block_rule(mode), make_state)
    assert set(got) == {("C", 2), ("D", 2)}
    assert got["C", 2]["not_separable"] == [str(world.ids["D"])]
    assert got["D", 2]["not_separable"] == [str(world.ids["C"])]
    assert (got["C", 2]["seat"], got["D", 2]["seat"]) == (2, 3)


@both
def test_the_list_of_the_ones_not_told_apart_is_the_same_read_by_game_as_by_opponent(world, make_state, mode):
    """The list is built from one row per player and game; built from one row per player, game and opponent, as many
    times larger as each has opponents, every row of the answer is the same."""
    own_records(world, mode)
    for other in ("D", "D", "E"):
        bad_day(world, mode, others=(other,), days=2)
    bad_day(world, mode, others=("D", "D"), days=4)
    rs = make_state(mk.block_rule(mode)).ruleset
    sql, binds = rs.mode_statement(rs.rule(mk.ID_BLOCK[mode]))
    pair = "FROM jg a JOIN jg b ON"
    assert sql.count(pair) == 1
    got, by_opponent = ([dict(r, not_separable=sorted(r["not_separable"] or [])) for r in sorted(
        world.rows(text_, **binds, days_back=50), key=lambda r: (str(r["subject"]), r["d"]))]
        for text_ in (sql, sql.replace(pair, "FROM jr a JOIN jr b ON")))
    assert got == by_opponent
    assert {world.name[str(r["subject"])] for r in got} >= {"C", "D"} and any(r["not_separable"] for r in got)


@both
def test_a_missing_block_count_is_no_failed_block(world, make_state, mode):
    own_records(world, mode)
    bad_day(world, mode, a=None, b=None)
    assert world.judge(mk.block_rule(mode), make_state) == {}


def test_a_seat_with_no_telemetry_row_is_not_counted(world, make_state):
    own_records(world, "2v2")
    bad_day(world, "2v2", a_more={"row": False}, b_more={"row": False})
    assert world.judge(mk.block_rule("2v2"), make_state) == {}


@pytest.mark.parametrize("flag", ("absent", "left"))
def test_an_absent_or_left_early_seat_is_neither_judged_nor_a_witness(world, make_state, flag):
    own_records(world, "ffa")
    bad_day(world, "ffa", a_more={flag: True}, b_more={flag: True})
    assert world.judge(mk.block_rule("ffa"), make_state) == {}
    bad_day(world, "ffa", days=4, c={flag: True})
    assert world.judge(mk.block_rule("ffa"), make_state) == {}
    bad_day(world, "ffa", days=5)                                  # the same games with everyone to the end
    assert set(world.judge(mk.block_rule("ffa"), make_state)) == {("C", 5)}


def test_the_place_in_an_ffa_game_counts_every_seat(world, make_state):
    """A was absent and still holds place 0, so C stays at 2."""
    for d in (3, 6, 9):
        for _ in range(2):
            world.game("ffa", d, [{"who": "A", "absent": True}, ("B", 20, 20), ("C", 60 if d == 3 else 20, 20),
                                  ("D", 20, 20)])
    got = world.judge(mk.hit_rule("ffa"), make_state)
    assert set(got) == {("C", 3)} and got["C", 3]["seat"] == 2


@both
@pytest.mark.parametrize("out", ({"void": "game"}, {"void": "series"}, {"ranked": False}, {"status": "active"}),
                         ids=("game", "series", "unranked", "unfinished"))
def test_a_game_that_does_not_count_is_out_of_both_checks(world, make_state, mode, out):
    if mode == "ffa" and "status" in out:
        out = {"void": "series"}                                    # an FFA game has no best-of series to finish
    own_records(world, mode)
    bad_day(world, mode, c={"hits": 80}, **out)
    assert world.judge(mk.block_rule(mode), make_state) == {}
    assert world.judge(mk.hit_rule(mode), make_state) == {}
    bad_day(world, mode, c={"hits": 80}, days=4)
    assert set(world.judge(mk.block_rule(mode), make_state)) == {("C", 4)}
    assert set(world.judge(mk.hit_rule(mode), make_state)) == {("C", 4)}


# -- the pass ----------------------------------------------------------------------------------------------------------

@both
def test_the_pass_stores_one_finding_and_a_second_pass_changes_nothing(world, make_state, mode):
    own_records(world, mode)
    bad_day(world, mode)
    st = make_state(mk.block_rule(mode), mk.hit_rule(mode))
    first = world.run_pass(st)
    assert (first["fired"], first["rule_errors"], first["posts_refused"]) == (1, 0, 0), first
    assert (first["evaluated"], first["removed"]) == (2, 0)
    (f,) = world.findings()
    c = str(world.ids["C"])
    assert (f["scope"], f["domain"], f["mode"], f["match_id"], f["flag_id"]) == ("sitting", "mode", mode, None, None)
    assert f["dedup_key"] == "mode %s|%s|%s" % (mode, c, world.day(2))
    det = se._jsonv(f["details"])
    assert det["player"] == c and det["not_separable"] == []
    (item,) = det["items"]
    # the place points at the marked player in the game the finding names
    async def players():
        async with world.sm() as db:
            return [str(r["id"]) for r in (await db.execute(
                me.GAME_PLAYERS[mode], {"g": str(f["game_id"])})).mappings().all()]
    seats = world.live.run(players())
    assert len(seats) == 4 and item["seat"] == 2 and seats[item["seat"]] == c
    again = world.run_pass(st)
    assert again == first                                  # the same answer, and nothing in the store says otherwise
    (g,) = world.findings()
    assert (g["id"], g["changed_at"]) == (f["id"], f["changed_at"])
    assert world.rows("SELECT 1 FROM flagged_matches") == []


def test_a_2v2_game_counts_once_its_series_is_completed(world, make_state):
    own_records(world, "2v2")
    bad_day(world, "2v2", status="active")
    st = make_state(mk.block_rule("2v2"))
    assert (world.run_pass(st)["fired"], world.findings()) == (0, [])
    world.do("UPDATE team_series SET status = 'completed'")
    assert world.run_pass(st)["fired"] == 1 and len(world.findings()) == 1


def test_a_new_revision_reads_the_window_again(world, make_state):
    own_records(world, "ffa")
    bad_day(world, "ffa")
    assert world.run_pass(make_state(mk.block_rule("ffa", post=False)))["fired"] == 1
    st = make_state(mk.block_rule("ffa", line="synthetic other line, seat {seat}"))
    out = world.run_pass(st)
    assert (out["fired"], out["removed"]) == (1, 0)
    (f,) = world.findings()
    assert f["rules_rev"] == st.ruleset.rev


@both
def test_a_rule_that_asks_for_posting_still_posts_nothing(world, make_state, mode):
    own_records(world, mode)
    bad_day(world, mode)
    out = world.run_pass(make_state(mk.block_rule(mode, post=True)))
    assert (out["fired"], out["posts_refused"], out["rule_errors"]) == (1, 1, 0)
    (f,) = world.findings()
    assert f["flag_id"] is None and world.rows("SELECT 1 FROM flagged_matches") == []


@both
def test_the_flag_a_mode_would_open_holds_the_marked_player_alone(world, make_state, mode, monkeypatch):
    """With the module's refusal taken out: the shape of the flag, and what each reader of the feed is given."""
    monkeypatch.setattr(me, "MODE_POSTS", mk.MODES)
    own_records(world, mode)
    bad_day(world, mode, others=("D", "D"))
    st = make_state(mk.block_rule(mode, post=True))
    out = world.run_pass(st)
    assert (out["fired"], out["posts_refused"], out["rule_errors"]) == (2, 0, 0)
    flags = {f["player_steam_ids"][0]: f for f in world.rows("SELECT * FROM flagged_matches")}
    assert set(flags) == {STEAM["C"], STEAM["D"]}
    f = flags[STEAM["C"]]
    assert list(f["player_steam_ids"]) == [STEAM["C"]] and f["match_id"] is None
    assert (f["team_match_id"] is None, f["ffa_match_id"] is None) == (mode != "2v2", mode != "ffa")
    det = se._jsonv(f["flag_details"])
    assert det["mode"] == mode and det["also_in_game"] == [STEAM[n] for n in "ABD"]
    assert det["not_separable"] == [str(world.ids["D"])]
    world.run_pass(st)                                      # a second pass opens no second flag
    assert len(world.rows("SELECT 1 FROM flagged_matches")) == 2

    monkeypatch.setenv("API_SECRET_KEY", SECRET)

    async def feed(**kw):
        async with world.sm() as db:
            return (await main.get_recent_flags(since_id=None, limit=50, x_internal_key=SECRET, db=db, **kw))["flags"]
    assert world.live.run(feed(modes=0)) == []                       # a bot that does not ask
    got = {p["players"][2]["marked"]: p for p in world.live.run(feed(modes=1))}
    p = got[True]
    assert (p["mode"], p["match_id"]) == (mode, None)
    assert [(x["steam_id"], x["marked"]) for x in p["players"]] == [(STEAM[n], n == "C") for n in "ABCD"]

    async def admin_list():
        async with world.sm() as db:
            return await main.fetch_flag_context_rows(db, "TRUE", {}, "fm.created_at DESC", 50, 0)
    assert world.live.run(admin_list()) == []                        # the in-game list shows no flag of a mode

    async def ack():
        async with world.sm() as db:
            return await main.acknowledge_recent_flag(flag_id=uuid.UUID(p["id"]), evidence_revision=1,
                                                      x_internal_key=SECRET, db=db)
    assert world.live.run(ack())["status"] == "acknowledged"
    assert len(world.live.run(feed(modes=1))) == 1


@both
def test_a_held_table_of_the_modes_leaves_the_1v1_flags_in_the_feed(world, make_state, monkeypatch, mode):
    """Another session holds a table that is read for the 2v2 and FFA flags alone. The poll answers in its time with
    the 1v1 flags it has read; the flag of the mode is still unposted and comes with the next poll."""
    monkeypatch.setattr(me, "MODE_POSTS", mk.MODES)
    monkeypatch.setattr(fn, "FN_FEED_MS", 300)
    monkeypatch.setenv("API_SECRET_KEY", SECRET)
    own_records(world, mode)
    bad_day(world, mode)
    assert world.run_pass(make_state(mk.block_rule(mode, post=True)))["fired"] == 1
    (f,) = world.rows("SELECT id FROM flagged_matches")
    one = {"id": "made-up 1v1 flag", "flag_reason": "made_up_reason"}

    async def read(*_asked):
        return [one]
    monkeypatch.setattr(main, "fetch_flag_context_rows", read)
    monkeypatch.setattr(main, "flag_payload", lambda r: r)

    async def poll(held):
        async with world.sm() as holder, world.sm() as db:
            if held:
                await holder.execute(text("LOCK TABLE ffa_lobbies IN ACCESS EXCLUSIVE MODE"))
            try:
                got = await asyncio.wait_for(main.get_recent_flags(
                    since_id=None, limit=50, modes=1, x_internal_key=SECRET, db=db), 10)       # the bot's own wait
            finally:
                await holder.rollback()
            return [p["id"] for p in got["flags"]]
    assert world.live.run(poll(True)) == [one["id"]]
    assert world.live.run(poll(False)) == [one["id"], str(f["id"])]


VOID = {("2v2", "game"): "team_matches", ("2v2", "series"): "team_series",
        ("ffa", "game"): "ffa_matches", ("ffa", "series"): "ffa_lobbies"}
# every list of the page's reads: the arguments mode_findings is given, and how many findings it holds
LISTS = {"the list": ({}, 2), "a player's list": ({"pid": "C"}, 2), "one check's": ({"rules": "block"}, 1),
         "all but one check's": ({"not_rules": "block"}, 1), "the flagged ones": ({"flags_only": True}, 2)}


@both
@pytest.mark.parametrize("void", ("game", "series"))
def test_a_game_made_invalid_after_its_findings_were_stored_is_out_of_every_list_and_count(
        world, make_state, monkeypatch, mode, void):
    """Two findings name one game, each with its flag; then the game, or its series or lobby, is made invalid. Every
    list and its total leave them out, the overview's sentence too, both checks judge the day without the game, and so
    does a second pass; the bot's feed still holds the flags and says that the game is invalid. Made valid again, all
    of it is as before."""
    monkeypatch.setattr(me, "MODE_POSTS", mk.MODES)
    monkeypatch.setenv("API_SECRET_KEY", SECRET)
    own_records(world, mode)
    bad_day(world, mode, c={"hits": 80})
    rules = (mk.block_rule(mode, post=True), mk.hit_rule(mode, post=True))
    st = make_state(*rules)
    assert world.run_pass(st)["fired"] == 2
    (game,) = {str(f["game_id"]) for f in world.findings()}
    given = {"C": str(world.ids["C"]), "block": [mk.ID_BLOCK[mode]]}

    async def read():
        out = {}
        async with world.sm() as db:
            for name, (kw, _n) in LISTS.items():
                kw = {k: given[v] if isinstance(v, str) else v for k, v in kw.items()}
                got = await cp.mode_findings(db, st.ruleset, world.now - timedelta(days=30), world.now, {}, **kw)
                out[name] = (len(got["items"]), got["total"])
            out["the overview"] = (await cp.mode_sign(db, st.ruleset, 30, world.now)).split(":")[1][:11]
            flags = (await main.get_recent_flags(since_id=None, limit=50, modes=1, x_internal_key=SECRET,
                                                 db=db))["flags"]
        out["the feed"] = [(f["game_id"], f["match_invalidated"], f["match_invalidation_reason"]) for f in flags]
        return out

    def look():
        out = world.live.run(read())
        out["judged"] = [set(world.judge(r, make_state)) for r in rules]
        return out
    valid = {**{n: (k, k) for n, (_kw, k) in LISTS.items()}, "the feed": [(game, False, None)] * 2,
             "the overview": " 2 findings", "judged": [{("C", 2)}] * 2}
    invalid = {**{n: (0, 0) for n in LISTS}, "the feed": [(game, True, "made up")] * 2,
               "the overview": " 0 findings", "judged": [set()] * 2}
    assert look() == valid, "before"
    table = VOID[mode, void]
    row = game if void == "game" else str(world.rows(
        "SELECT %s i FROM %s WHERE id = :g" % (("series_id", "team_matches") if mode == "2v2" else
                                               ("lobby_id", "ffa_matches")), g=game)[0]["i"])
    world.do("UPDATE %s SET invalidated_at = now(), invalidation_reason = 'made up' WHERE id = :i" % table, i=row)
    assert look() == invalid, "made invalid"
    again = world.run_pass(st)
    assert (again["evaluated"], again["fired"], again["rule_errors"], again["removed"]) == (2, 0, 0, 0)
    assert look() == invalid                                                      # a flagged finding is never removed
    world.do("UPDATE %s SET invalidated_at = NULL, invalidation_reason = NULL WHERE id = :i" % table, i=row)
    assert look() == valid


@both
def test_a_day_that_no_longer_holds_loses_its_finding(world, make_state, mode):
    """The game made invalid is not the one the finding names, so no list could tell; the next pass does. The
    findings of another day, one with a flag, one of an older day than the window and one of another rule stay."""
    own_records(world, mode)
    bad_day(world, mode, c={"hits": 80})
    bad_day(world, mode, c={"hits": 80}, days=4)
    st = make_state(mk.block_rule(mode), mk.hit_rule(mode))
    assert world.run_pass(st)["fired"] == 4 and len(world.findings()) == 4
    table = "team_matches" if mode == "2v2" else "ffa_matches"
    of_day = [str(r["id"]) for r in world.rows(
        "SELECT id FROM %s WHERE (ended_at AT TIME ZONE 'UTC')::date = :d ORDER BY ended_at" % table, d=world.day(2))]
    named = {str(f["game_id"]) for f in world.findings()}
    assert len(of_day) == 2 and of_day[1] in named and of_day[0] not in named
    world.do("UPDATE %s SET invalidated_at = now() WHERE id = :i" % table, i=of_day[0])
    flag = str(uuid.uuid4())
    world.do("INSERT INTO flagged_matches (id, %s, player_steam_ids, flag_reason, flag_details, auto_invalidated, "
             "restoration_required, discord_evidence_revision, created_at) VALUES (CAST(:f AS uuid), CAST(:g AS uuid), "
             "CAST(:p AS varchar[]), 'review', '{}', false, false, 1, now())" % me.FLAG_COLUMN[mode],
             f=flag, g=of_day[1], p=[STEAM["C"]])
    world.do("UPDATE seat_evidence_findings SET flag_id = CAST(:f AS uuid) WHERE rule_id = :r "
             "AND dedup_key LIKE CAST(:k AS varchar)", f=flag, r=mk.ID_HIT[mode], k="%%|%s" % world.day(2))
    kept = [(mk.ID_BLOCK[mode], 40), (mk.ID_MODE_NOTE, 2)]              # the window opens 40 days ago, in that day
    for rid, back in kept:
        world.do("INSERT INTO seat_evidence_findings (scope, domain, mode, game_id, dedup_key, rule_id, rules_rev, "
                 "details) VALUES ('sitting', 'mode', :m, CAST(:g AS uuid), :k, :r, 'made-up', '{}')", m=mode,
                 g=of_day[1], r=rid, k="mode %s|%s|%s" % (mode, uuid.uuid4(), world.day(back)))
    out = world.run_pass(st)
    assert (out["fired"], out["removed"], out["rule_errors"]) == (2, 1, 0)
    assert {(f["rule_id"], f["dedup_key"].rsplit("|", 1)[1]) for f in world.findings()} == {
        (mk.ID_HIT[mode], str(world.day(2))), (mk.ID_HIT[mode], str(world.day(4))),
        (mk.ID_BLOCK[mode], str(world.day(4)))} | {(r, str(world.day(back))) for r, back in kept}


@both
def test_a_game_made_invalid_changes_the_numbers_of_a_finding_that_names_another_game(world, make_state, mode):
    """Three games of the day; the first is made invalid. The finding still holds, names the same last game, and its
    next numbers are those of the two games left. A pass over a store nothing changed in moves no changed_at."""
    own_records(world, mode)
    bad_day(world, mode, others=("D", "E", "F"))
    st = make_state(mk.block_rule(mode))

    def stored():
        (f,) = world.findings()
        (item,) = se._jsonv(f["details"])["items"]
        return f["game_id"], item["games"], f["changed_at"]
    world.run_pass(st)
    game, games, at = stored()
    assert games == 3
    world.run_pass(st)
    assert stored() == (game, 3, at)
    table = "team_matches" if mode == "2v2" else "ffa_matches"
    world.do("UPDATE %s SET invalidated_at = now() WHERE id = (SELECT id FROM %s WHERE "
             "(ended_at AT TIME ZONE 'UTC')::date = :d ORDER BY ended_at LIMIT 1)" % (table, table), d=world.day(2))
    out = world.run_pass(st)
    now = stored()
    assert (out["fired"], out["removed"], now[:2], now[2] > at) == (1, 0, (game, 2), True)


@both
def test_a_pair_finding_is_no_days_finding(world, make_state, mode):
    """A finding about two players of one game (scope game, key 'pair ...'), of a rule the pass runs and the revision
    that is loaded: the pass leaves it, the page lists it as a game's and never as a day's, the 1v1 purge leaves it and
    the modes' own purge takes it when it is old. The last part of its key sorts after every day's date."""
    own_records(world, mode)
    bad_day(world, mode)
    st = make_state(mk.block_rule(mode))
    world.run_pass(st)
    (day,) = world.findings()
    pair = "pair %s|%s|made up|f%s" % (mode, day["game_id"], str(uuid.uuid4())[1:])
    world.do("INSERT INTO seat_evidence_findings (scope, domain, mode, game_id, dedup_key, rule_id, rules_rev, details) "
             "VALUES ('game', 'mode', :m, CAST(:g AS uuid), :k, :r, :rev, '{}')", m=mode, g=str(day["game_id"]), k=pair,
             r=day["rule_id"], rev=day["rules_rev"])

    def keys():
        return {f["dedup_key"] for f in world.findings()}
    assert world.run_pass(st)["removed"] == 0 and keys() == {day["dedup_key"], pair}

    async def page():
        async with world.sm() as db:
            got = await cp.mode_findings(db, st.ruleset, world.now - timedelta(days=30), world.now, {})
            return got, await cp.mode_sign(db, st.ruleset, 30, world.now)
    got, sign = world.live.run(page())
    # its details are empty here, so it can name nobody; what a readable one says: test_admin_cheat_team_db.py
    assert sorted((i["scope"], i["unreadable"], i["day"] is None) for i in got["items"]) == [
        ("mode_pair", True, True), ("mode_sitting", False, False)]
    assert got["total"] == 2 and ": 2 findings in" in sign
    world.do("UPDATE seat_evidence_findings SET changed_at = now() - interval '3 years' WHERE scope = 'game'")
    world.live.run(se.purge_pass(world.sm))
    assert keys() == {day["dedup_key"], pair}
    assert world.live.run(me.mode_purge_pass(world.sm)) == {"findings": 1} and keys() == {day["dedup_key"]}


def test_a_note_is_counted_and_stored_nowhere(world, make_state):
    own_records(world, "ffa")
    bad_day(world, "ffa")
    out = world.run_pass(make_state(mk.block_rule("ffa", effect="note")))
    assert (out["notes"], out["fired"]) == (1, 0) and world.findings() == []


def test_a_failing_rule_stops_no_other_and_keeps_its_findings(world, make_state, monkeypatch):
    """Each rule is one transaction: one that fails, at its statement or half way through its findings, leaves the
    store as it was for that rule, its removal included, and the other rule's answer stands."""
    own_records(world, "2v2")
    bad_day(world, "2v2")
    bad_day(world, "2v2", days=4, c={"hits": 80})
    st = make_state(mk.block_rule("2v2"), mk.hit_rule("2v2"))
    first = world.run_pass(st)
    assert (first["fired"], first["rule_errors"]) == (3, 0)
    before = world.findings()
    world.do("UPDATE team_matches SET invalidated_at = now() WHERE (ended_at AT TIME ZONE 'UTC')::date = :d",
             d=world.day(4))

    def of(rid, rows):
        return [f for f in rows if f["rule_id"] == rid]
    real, real_put = rr.Ruleset.mode_statement, me.upsert_mode_finding

    def broken(self, rule, *a, **k):
        if rule.id == mk.ID_BLOCK["2v2"]:
            raise RuntimeError("made up")
        return real(self, rule, *a, **k)

    async def half(db, mode, key, rid, *a):
        fid = await real_put(db, mode, key, rid, *a)
        if rid == mk.ID_BLOCK["2v2"]:
            await db.execute(text("UPDATE seat_evidence_findings SET rules_rev = 'half' WHERE id = :i"), {"i": fid})
            raise RuntimeError("made up")
        return fid
    monkeypatch.setattr(rr.Ruleset, "mode_statement", broken)
    out = world.run_pass(st)
    assert (out["evaluated"], out["fired"], out["removed"], out["rule_errors"]) == (1, 0, 1, 1)
    assert world.findings() == of(mk.ID_BLOCK["2v2"], before)
    monkeypatch.setattr(rr.Ruleset, "mode_statement", real)
    monkeypatch.setattr(me, "upsert_mode_finding", half)
    out = world.run_pass(st)
    assert out["rule_errors"] == 1 and world.findings() == of(mk.ID_BLOCK["2v2"], before)
    monkeypatch.setattr(me, "upsert_mode_finding", real_put)
    out = world.run_pass(st)
    assert (out["fired"], out["removed"], out["rule_errors"]) == (1, 1, 0) and len(world.findings()) == 1


def test_a_statement_ended_at_its_time_is_counted_as_cut_and_keeps_its_findings(world, make_state, monkeypatch):
    """The time limit is the server's own: one check's statement sleeps past it. The other check is judged."""
    own_records(world, "2v2")
    bad_day(world, "2v2")
    st = make_state(mk.block_rule("2v2"), mk.hit_rule("2v2"))
    world.run_pass(st)
    before = world.findings()
    assert mk.ID_BLOCK["2v2"] in {f["rule_id"] for f in before}
    real = rr.Ruleset.mode_statement
    sleeps = ("SELECT pg_sleep(30), CAST(:days_back AS int)", {})
    monkeypatch.setattr(rr.Ruleset, "mode_statement",
                        lambda self, rule: sleeps if rule.id == mk.ID_BLOCK["2v2"] else real(self, rule))
    monkeypatch.setattr(me, "STATEMENT_S", 2)
    out = world.run_pass(st)
    assert (out["evaluated"], out["cut"], out["rule_errors"], out["not_run"]) == (1, 1, 0, 0)
    assert [f for f in world.findings() if f["rule_id"] == mk.ID_BLOCK["2v2"]] == [
        f for f in before if f["rule_id"] == mk.ID_BLOCK["2v2"]]


def test_the_worker_switch_and_a_revision_without_mode_rules_leave_everything_alone(world, make_state):
    own_records(world, "2v2")
    plain = rr.State("none", types.SimpleNamespace(rev="r", mode_rules=[]))
    assert world.run_pass(plain) == world.run_pass(None) and not any(world.run_pass(None).values())
    world.do("UPDATE runtime_settings SET value = '0' WHERE key = 'seat_evidence_worker'")
    try:
        assert world.run_pass(make_state(mk.block_rule("2v2"))) == {"off": 1}
    finally:
        world.do("UPDATE runtime_settings SET value = '1' WHERE key = 'seat_evidence_worker'")


def test_the_overviews_waiting_flags_are_the_ones_the_flag_list_shows(world, make_state, monkeypatch):
    """A flag on a game of these modes is on no list of the moderators yet, so it waits for nobody there."""
    import admin_overview as ao

    def waiting():
        return world.rows(ao.SQL_WAITING)[0]["wait_flagged"]
    assert waiting() == 0
    monkeypatch.setattr(me, "MODE_POSTS", mk.MODES)
    own_records(world, "ffa")
    bad_day(world, "ffa")
    world.run_pass(make_state(mk.block_rule("ffa", post=True)))
    assert len(world.rows("SELECT 1 FROM flagged_matches")) == 1 and waiting() == 0


# -- the counting tool -------------------------------------------------------------------------------------------------

@both
def test_the_counting_tools_pinned_statement_runs_and_counts_the_same_days(world, make_state, mode):
    """review_calibrate binds a mode rule's days-back statement to the run's own instant: PostgreSQL takes the bound
    text, and it finds what the rule finds; before the games were stored it finds nothing."""
    import review_calibrate as rc
    own_records(world, mode)
    bad_day(world, mode)
    rs = make_state(mk.block_rule(mode)).ruleset
    rule = rs.rule(mk.ID_BLOCK[mode])
    sql, binds = rs.mode_statement(rule)
    pinned = rc.anchored_sitting_sql(sql)
    assert pinned is not None and "now()" not in pinned
    for at, want in ((world.now + timedelta(minutes=1), 1), (world.now - timedelta(days=30), 0)):
        rows = world.rows(pinned, **dict(binds, days_back=50, **{rc._ANCHOR_BIND: at}))
        assert len(rs.mode_items(rule, rows)) == want


# -- keeping and forgetting --------------------------------------------------------------------------------------------

def test_each_purge_removes_its_own_findings_alone(world, make_state):
    own_records(world, "2v2")
    bad_day(world, "2v2")
    world.run_pass(make_state(mk.block_rule("2v2")))
    old = "INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev, details, changed_at) " \
          "VALUES ('sitting', 'made|up|row', 'r0000c0aa', 'r', '{}', now() - interval '3 years')"
    world.do(old)
    world.do("UPDATE seat_evidence_findings SET changed_at = now() - interval '3 years'")
    world.live.run(se.purge_pass(world.sm))
    assert [f["domain"] for f in world.rows("SELECT domain FROM seat_evidence_findings")] == ["mode"]
    world.do(old)
    assert world.live.run(me.mode_purge_pass(world.sm)) == {"findings": 1}
    assert [f["domain"] for f in world.rows("SELECT domain FROM seat_evidence_findings")] == ["seat"]
    world.run_pass(make_state(mk.block_rule("2v2")))
    assert world.live.run(me.mode_purge_pass(world.sm)) == {"findings": 0}
    assert len(world.findings()) == 1


def test_a_deletion_takes_the_accounts_own_finding_and_leaves_another_players(world, make_state, monkeypatch):
    """A finding of a mode is about one player. The deletion of another player of its games leaves it as it is: it
    holds internal ids alone, never a Steam id or a name. The deletion of the player it is about takes it. Neither
    is judged again: a day with a deleted player is closed, and the next pass changes nothing."""
    import cf_asm
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    own_records(world, "ffa")
    bad_day(world, "ffa")
    world.run_pass(make_state(mk.block_rule("ffa")))
    before = world.findings()
    assert len(before) == 1
    raw = json.dumps(se._jsonv(before[0]["details"])) + before[0]["dedup_key"]
    assert not any(s in raw for s in STEAM.values()) and "Made-up" not in raw
    assert se._jsonv(before[0]["details"])["player"] == str(world.ids["C"])

    async def delete(name):
        sig = hmac.new(SECRET.encode(), ("delete:%s" % STEAM[name]).encode(), hashlib.sha256).hexdigest()
        async with world.sm() as db:
            return await main.delete_player_data(STEAM[name], cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
    for name, left in (("D", before), ("C", [])):                 # D played one of the two games of C's day
        world.live.run(delete(name))
        (p,) = world.rows("SELECT steam_id, display_name, deleted_at FROM players WHERE id = :i", i=world.ids[name])
        assert p["steam_id"].startswith("deleted_") and p["deleted_at"] is not None and name != p["display_name"][-1]
        assert world.findings() == left, name
        world.run_pass(make_state(mk.block_rule("ffa")))
        assert world.findings() == left, name
