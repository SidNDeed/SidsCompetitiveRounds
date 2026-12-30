"""Records stored while no rule set is loaded are judged by the next one, against
a real PostgreSQL 16 and with the worker's own pass.

Set A is loaded and a pass runs. The pointer is moved to the none target under
the running loader and three passes run, two of them with the purge. Records are
stored in that gap. Then the pointer is moved to set B, another revision, and
two passes run. What each game's row and findings must hold then is WANT.

The tables review_cursor, review_seen and review_sitting_dirty decide nothing:
the api has no statement for them. What marks a game as judged is its own row
(evaluated_rev with finalized_at; judged_signature for an FFA game), so the
planted fault `cursor` sets those columns by hand on the games of the gap. The
planted fault `limit` sets the age limits of the purge to nought days for the
passes in the gap. SCR_GAP_FAULT=cursor or =limit plants one in the main case,
which must then fail; two cases plant them and hold what is missing.

Every level, player and game is MADE UP. Each 1v1 game has seat, identity, card
and combat records; FFA records and one day of 1v1 games stand beside them.
Movement records are not here: nothing judges them. The ready lag is nought here,
so that a game can end inside a gap of seconds. Each case prints one line that
begins with [GAP].

Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1
(seat_evidence_pg.require_live_pg)."""

import ast
import asyncio
import os
import re
import sys
import types

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_evidence as cev  # noqa: E402
import card_revision_kit as ck  # noqa: E402
import combat_evidence as cbev  # noqa: E402
import combat_evidence_fixtures as cfx  # noqa: E402
import identity_clock_evidence as ice  # noqa: E402
import identity_clock_fixtures as ifx  # noqa: E402
import identity_clock_pg as ip  # noqa: E402
import main  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import rule_pair as rp  # noqa: E402
import seat_evidence as se  # noqa: E402
import seat_evidence_fixtures as sfx  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
import team_attach as ta  # noqa: E402
import test_combat_evidence_live as cbl  # noqa: E402
import test_identity_clock_unit as tu  # noqa: E402
import test_seat_evidence_live as sev  # noqa: E402
import test_team_attach_pg as tap  # noqa: E402

FAULT = os.environ.get("SCR_GAP_FAULT") or None
ID_AIM, ID_CARD = "r0000c002", "r0000d001"
LEVEL_A, LEVEL_B = 70, 7                   # the gap rule's; a marked game stands at 20
NO_SET = "[REVIEW] pass rev=absent evaluated=0 fired=0 errors=0"
DEAD = ("review_cursor", "review_seen", "review_sitting_dirty")

# game -> whether set B marks it
WANT = {
    "before": True,                        # judged under A, whose seat rule does not mark it
    "just": True,                          # stored after A's last pass
    "marked": True,
    "clean": False,
    "ends": False,                         # its first record stored before the gap, its end and second record in it
    "young": True,                         # an hour younger than the purge's limit; its match comes after the gap
    "oldtied": True,                       # an hour older than the limit, with its match
}
OF_THE_GAP = [name for name in WANT if name != "before"]

# lane -> (its game row: judged under which set, final, and a value that only a judging writes; the key's prefix;
# the rule that marks). A seat, identity or card game's signature names its match only when a pass with a set wrote it,
# and a combat game's record_faults name a seat only then.
SIGNED = ("SELECT evaluated_rev, finalized_at, match_id, split_part(signature, '|', 1) = CAST(match_id AS text) AS done "
          "  FROM {} WHERE stable_game_key = :k")
LANES = {
    "seat": (SIGNED.format("seat_evidence_games"), "", tk.ID_GAP),
    "identity": (SIGNED.format("identity_clock_games"), ice.NAMESPACE, tu.ID_PT),
    "card": (SIGNED.format("card_games"), "card ", ID_CARD),
    "combat": ("SELECT evaluated_rev, finalized_at, match_id, record_faults <> '{}'::jsonb AS done "
               "  FROM combat_games WHERE stable_game_key = :k", cbev.DEDUP_PREFIX, cbl.ID_COMBAT),
}
RECORDS = {"seat": "seat_evidence", "identity": "identity_clock_evidence", "card": "card_evidence",
           "combat": "combat_evidence"}
GAMES = ("seat_evidence_games", "identity_clock_games", "card_games", "combat_games")
JUDGED = len(LANES) * len(WANT) + len(("team new", "team young", "day"))      # what _missing looks at

# the worker's lines -> how many counts each holds (without the purge, with it)
PARTS = {"[SEAT-EVIDENCE]": (2, 3), "[IDENTITY-CLOCK]": (1, 2), "[CARD-EVIDENCE]": (1, 2), "[MOVEMENT-EVIDENCE]": (1, 1),
         "[COMBAT]": (1, 2), "[MODES]": (1, 2), "[PAIRS]": (2, 3)}
COUNTS = re.compile(r"\{[^{}]*\}")
# counts that must be nought or absent, beside every one whose name begins with "error"
BAD = ("rule_errors", "off", "skipped", "no_table", "cut", "left", "not_run", "not_put_off", "fault", "fault_unrecorded",
       "operational", "deterministic", "parked")


def _trouble(said, purge) -> list:
    """What the lines of one pass say went wrong, in any lane: a line or one of
    its counts that is not there, an error, a part that did not run."""
    out = []
    for lane, parts in PARTS.items():
        lines = [x for x in said.splitlines() if x.startswith(lane + " ")]
        counts = [ast.literal_eval(c) for x in lines for c in COUNTS.findall(x)]
        if len(lines) != 1 or len(counts) != parts[bool(purge)]:
            out.append("%s %d lines, %d counts" % (lane, len(lines), len(counts)))
        out += ["%s %s=%s" % (lane, k, v) for c in counts for k, v in c.items()
                if v and (k in BAD or k.startswith("error"))]
    return out


def _doc(level):
    """The combat lane's made-up rules with the seat gap rule at `level`, without
    its negation (which marks every quiet game), one rule each for identity and
    card records, and one for FFA pairs."""
    doc = cbl._combat_doc()
    doc["measure_params"]["params.ic_point"] = {"rung": 1}
    doc["rules"] += [r for r in tu.identity_doc()["rules"] if r["id"] == tu.ID_PT]
    doc["rules"] += [dict(r, id=ID_CARD) for r in ck.card_doc()["rules"] if r["id"] == ck.ID_DUP]
    doc["rules"] = [r for r in doc["rules"] if r["id"] != tk.ID_NOT_GAP]
    (gap,) = [r for r in doc["rules"] if r["id"] == tk.ID_GAP]
    gap["when"] = tk.cmp({"abs": {"sub": [tk.M("seat.decided_hits"), tk.M("seat.other_received_hits")]}},
                         "gt", tk.V(level))
    doc["rules"].append({
        "id": ID_AIM, "scope": "combat", "subject": "combat.aim", "effect": "flag", "post": False, "post_since": None,
        "when": tk.cmp(tk.M("b1.hist.meas_volleys"), "gt", tk.V(49)),
        "show": [["volleys", "b1.hist.meas_volleys"]], "line": "synthetic aim {volleys}"})
    return doc


def _cases(level):
    return ([tk.case(tk.game(), []), tk.case(tk.game(tk.rec(dec=[level + 40, 2])), [tk.ID_GAP])]
            + [c for c in cbl._cases() if "combat" in c]
            + [c for c in tu.identity_cases() if c["fire"] in ([], [tu.ID_PT])]
            + [ck.card_case([("a", "b", ck.fixture_record("full_game"))], []),
               ck.card_case([("a", "b", ck.dup_record())], [ID_CARD])])


async def _identity_on(sm):
    """372 whole. The schema's build replays the tables of 372 and not its
    switches, which are rows; without them the identity pass answers `off`."""
    async with sm() as db:
        raw = (await (await db.connection()).get_raw_connection()).driver_connection
        await raw.execute(ip.read_372())


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    loop = asyncio.new_event_loop()
    cm = tap._case()
    sm, _snaps = loop.run_until_complete(cm.__aenter__())
    try:
        loop.run_until_complete(_identity_on(sm))
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm)
    finally:
        loop.run_until_complete(cm.__aexit__(None, None, None))
        loop.close()


@pytest.fixture(scope="module")
def sets(tmp_path_factory):
    """Sets A and B in one store, which is the review root of these cases."""
    tmp = tmp_path_factory.mktemp("gap-review")
    store, a = tk.build_revision(tmp, _doc(LEVEL_A), _cases(LEVEL_A), name="a")
    _store, b = tk.build_revision(tmp, _doc(LEVEL_B), _cases(LEVEL_B), name="b")
    assert a != b
    return types.SimpleNamespace(store=store, a=a, b=b)


class Gap:
    """One run: its own players and keys, the loader's state and the steps."""

    runs = 0

    def __init__(self, live, sets, monkeypatch, capsys):
        Gap.runs += 1
        self.n, self.sets, self.mp, self.capsys = Gap.runs, sets, monkeypatch, capsys
        self.w = tap.World(live)
        self.run, self.sm = live.run, live.sm
        self.seats = ["10000000000099%02d" % (self.n * 4 + i) for i in range(4)]
        self.ids = self.run(sev._players(self.sm, *self.seats))
        self.tokens = [self.run(sev._session(self.sm, s)) for s in self.seats[:2]]
        monkeypatch.setenv(rr.ROOT_ENV, sets.store)
        monkeypatch.setattr(rr, "_KEY", None)
        monkeypatch.setattr(rr, "_STATE", rr.State("absent"))
        monkeypatch.setattr(se, "READY_LAG_S", 0)
        monkeypatch.setattr(ice, "ICE_READY_LAG_S", 0)

    def tell(self, case, words):
        """One line of the result, shown also when the case is green."""
        with self.capsys.disabled():
            print("\n[GAP] %s: %s" % (case, words), flush=True)

    def key(self, name):
        return "ranked_gap%d%s_000001" % (self.n, name)

    def store(self, name, who=(0, 1), marks=False):
        """The seat, identity, card and combat records of a game, by the four routes."""
        key, (a, b) = self.key(name), self.seats[:2]
        seat = (sev._body(a, b, key, **({"dec": [40, 2]} if marks else {})), sev._body(b, a, key, rounds=[3, 5]))
        clocks, deal = (ifx.base_record(), ifx.base_record(proc=ifx.PROC_B)), ck.fixture_record("full_game")
        if marks:
            clocks[1]["pt_o"][0][5] = [980, 1200, -1, -1]         # the other seat seen in position late
        cards = (ck.dup_record() if marks else deal, ck.mirror(deal))
        pairs = ((a, b), (b, a))
        identity = [ifx.envelope(clocks[i], seat=s, other=o, stable=key) for i, (s, o) in enumerate(pairs)]
        card = [ck.envelope(cards[i], seat=s, other=o, stable=key, rounds=8, key=sfx.KEY)
                for i, (s, o) in enumerate(pairs)]
        own, seen = cfx.a24_pair() if marks else (cfx.empty_record(), cfx.empty_record())
        combat = (cfx.envelope(own, seat=a, other=b, stable=key, rounds=8),
                  cfx.envelope(seen, seat=b, other=a, stable=key, rounds=8))
        for i in who:
            self.mp.setattr(main, "MATCH_HMAC_SECRET", sfx.KEY)
            for body, route in ((seat[i], main.submit_seat_evidence), (card[i], main.submit_card_evidence),
                                (identity[i], main.submit_identity_clock_evidence)):
                want = {"status": "recorded"} | ({"takes": ["dll_id"]} if route is main.submit_seat_evidence else {})
                assert self.run(sev._post(self.sm, body, self.tokens[i], route)) == (200, want), route
            self.mp.setattr(main, "MATCH_HMAC_SECRET", cfx.KEY)
            assert self.run(cbl._post(self.sm, combat[i], self.tokens[i]))[0] == 200

    def match(self, name, **cols):
        self.run(sev._match(self.sm, self.ids, *self.seats[:2], self.key(name) + "_r8", **cols))

    def age(self, table, column, key, hours):
        """Sets a record's time of storing to the limit's 14 days and `hours` ago."""
        assert self.w.do("UPDATE " + table + " SET received_at = now() - interval '14 days' "
                         "- make_interval(hours => CAST(:h AS int)) WHERE " + column + " = :k", h=hours, k=key) > 0

    def aged(self, name, hours):
        self.store(name, marks=True)
        for table in RECORDS.values():
            self.age(table, "stable_game_key", self.key(name), hours)

    def team(self, name, hours=None):
        gid = self.w.game("ffa", "ffa_%s_r7" % name)
        self.w.combat("ffa", "ffa_%s_000007" % name, tap.HIT)
        if hours is not None:
            self.age("team_evidence", "evidence_key", "ffa_%s_000007" % name, hours)
        return gid

    def pointed(self, target):
        """The pointer moved under the running loader, as the play moves it."""
        tk.point(self.sets.store, target)

    def worker(self, word, purge=False):
        """One pass of the worker, which must name `word` and no error in any lane."""
        self.capsys.readouterr()
        assert self.run(main.review_worker_pass(self.sm, purge))[0] == word
        self.said = said = self.capsys.readouterr().out
        (line,) = [x for x in said.splitlines() if x.startswith("[REVIEW] pass ")]
        assert line.startswith("[REVIEW] pass rev=%s " % word) and line.endswith(" errors=0"), said
        assert _trouble(said, purge) == [], said
        return line

    def game(self, lane, name):
        """(the game's row or None, its findings as (rule, set))."""
        sql, prefix, _rule = LANES[lane]
        rows = self.w.rows(sql, k=self.key(name))
        found = self.w.rows("SELECT rule_id, rules_rev FROM seat_evidence_findings WHERE scope = 'game' "
                            "AND strpos(dedup_key, CAST(:p AS text)) = 1 ORDER BY rule_id",
                            p=prefix + self.key(name) + "|")
        return (rows[0] if rows else None), [(f["rule_id"], f["rules_rev"]) for f in found]

    def day(self):
        found = self.run(sev._sitting_found(self.sm, self.ids, *self.seats[2:], tk.ID_STEP))
        return [f["rules_rev"] for f in found]

    def dead(self):
        return [self.w.one("SELECT count(*) FROM " + t) for t in DEAD]


def _import_list(gap, rev):
    """B's list for FFA games: the aim rule, one other player's record enough."""
    rs = rr.load_dir(os.path.join(gap.sets.store, "rules-" + rev))
    doc = {"rules_rev": rev, "pairs": [{"rule_id": ID_AIM, "kind": "combat", "mode": "ffa", "about": "owner",
                                        "need": 1, "most": 0.6}]}

    async def go():
        async with gap.sm() as db:
            return await rp.import_rule_pair(db, rs, doc)
    assert gap.run(go())["status"] == "imported"


def _stamp(gap, teams):
    """The planted fault: the rows of the gap's games say that B judged them."""
    keys = [gap.key(name) for name in OF_THE_GAP]
    for table in GAMES:
        assert gap.w.do("UPDATE " + table + " SET evaluated_rev = :b, finalized_at = now() "
                        "WHERE stable_game_key = ANY(CAST(:k AS varchar[]))", b=gap.sets.b, k=keys) == len(keys)

    async def entries():
        async with gap.sm() as db:
            return await rp.read_list(db, gap.sets.b)
    ev = ta.judged_as(gap.sets.b, gap.run(entries()))
    assert gap.w.do("UPDATE team_evidence_games SET evaluated_rev = :ev, judged_signature = signature "
                    "WHERE game_id = ANY(CAST(:g AS uuid[]))", ev=ev, g=teams) == len(teams)


def _through(live, sets, monkeypatch, capsys, fault):
    """The whole way: A, the gap, B. Returns the run and what it left."""
    gap = Gap(live, sets, monkeypatch, capsys)
    gap.pointed("rules-" + sets.a)
    gap.store("before", marks=True)
    gap.match("before")
    gap.store("ends", who=(0,))
    gap.worker(sets.a)
    # A judged its game in every lane; its seat rule is too high to mark it, the other three rules are B's own
    for lane, (_sql, _prefix, rule) in LANES.items():
        row, found = gap.game(lane, "before")
        assert row["evaluated_rev"] == sets.a and row["finalized_at"] is not None and row["done"], (lane, row)
        assert found == ([] if lane == "seat" else [(rule, sets.a)]), (lane, found)
    gap.store("just", marks=True)
    gap.match("just")

    gap.pointed(rr.NONE_TARGET)
    assert gap.worker("absent") == NO_SET and rr.health_word() == "absent"
    for name in ("marked", "clean"):
        gap.store(name, marks=WANT[name])
        gap.match(name)
    gap.store("ends", who=(1,))
    gap.match("ends", minutes_ago=0, duration_seconds=1800)
    gap.aged("young", -1)
    gap.aged("oldtied", 1)
    gap.match("oldtied")
    gap.aged("old", 1)
    teams = {"new": gap.team("gapn"), "young": gap.team("gapy", -1), "old": gap.team("gapo", 1)}
    gap.run(sev._step_sitting(gap.sm, gap.ids, *gap.seats[2:], 1, "gap%d" % gap.n))
    with monkeypatch.context() as limits:
        if fault == "limit":
            for module, name in ((se, "GAME_EXPIRY_DAYS"), (ice, "ICE_GAME_EXPIRY_DAYS"), (cbev, "GAME_EXPIRY_DAYS"),
                                 (ta, "GAME_DAYS")):
                limits.setattr(module, name, 0)
            limits.setitem(cev.CARD_LIMITS, "expiry_days", 0)
        for _pass in range(2):
            assert gap.worker("absent", purge=True) == NO_SET
    in_gap = {(lane, name): gap.game(lane, name) for lane in LANES for name in OF_THE_GAP}
    in_gap_day, in_gap_teams = gap.day(), gap.w.findings()

    if fault == "cursor":
        _import_list(gap, sets.b)
        _stamp(gap, [teams["new"], teams["young"]])
    elif fault == "tables":
        gap.w.do("INSERT INTO review_cursor (name, rules_rev) VALUES ('sitting', :b)", b=sets.b)
        gap.w.do("INSERT INTO review_seen (match_id, created_at) SELECT id, created_at FROM matches")
    was = gap.dead()
    for name in ("young", "old"):
        gap.match(name)
    if fault != "cursor":
        _import_list(gap, sets.b)
    gap.pointed("rules-" + sets.b)
    for _pass in range(2):
        gap.worker(sets.b)
    return types.SimpleNamespace(gap=gap, in_gap=in_gap, in_gap_day=in_gap_day, in_gap_teams=in_gap_teams,
                                 teams=teams, dead=(was, gap.dead()))


def _missing(out, case) -> set:
    """What set B should have judged and did not, or judged otherwise than WANT;
    told in the case's line."""
    gap, b, bad = out.gap, out.gap.sets.b, set()
    for lane, (_sql, _prefix, rule) in LANES.items():
        for name, marks in WANT.items():
            row, found = gap.game(lane, name)
            if row is None or row["evaluated_rev"] != b or row["finalized_at"] is None or not row["done"]:
                bad.add("%s %s: not judged" % (lane, name))
            elif found != ([(rule, b)] if marks else []):
                bad.add("%s %s: %s" % (lane, name, found))
    for name in ("new", "young"):
        gid = out.teams[name]
        row = gap.w.row(gid)
        found = [(f["rule_id"], f["rules_rev"], gap.w.name[f["details"]["player"]])
                 for f in gap.w.findings() if str(f["game_id"]) == gid]
        if not (row["evaluated_rev"] or "").startswith(b + "|") or not (row["judged"] or {}).get("combat"):
            bad.add("team %s: not judged" % name)
        elif found != [(ID_AIM, b, "B")]:
            bad.add("team %s: %s" % (name, found))
    if gap.day() != [b]:
        bad.add("day: %s" % gap.day())
    gap.tell(case, "missing %d of %d%s" % (len(bad), JUDGED, "".join("; " + x for x in sorted(bad))))
    return bad


def test_an_error_in_any_part_of_a_passs_lines_is_seen(live, sets, monkeypatch, capsys):
    """The lines of one real pass with the purge, each count in turn changed for
    one that names an error or a part that did not run."""
    gap = Gap(live, sets, monkeypatch, capsys)
    gap.pointed(rr.NONE_TARGET)
    gap.worker("absent", purge=True)
    lines, n = gap.said.splitlines(), 0
    for i, line in enumerate(lines):
        if line.split(" ")[0] not in PARTS:
            continue
        for m in COUNTS.finditer(line):
            n += 1
            for planted in ("{'rule_errors': 1}", "{'error': 'Boom'}", "{'error:Boom': 1}", "{'off': 1}", "error: Boom"):
                changed = line[:m.start()] + planted + line[m.end():]
                assert _trouble("\n".join(lines[:i] + [changed] + lines[i + 1:]), True), (line, planted)
    gap.tell("errors in the lines", "%d counts, each error seen" % n)
    assert n == sum(with_purge for _without, with_purge in PARTS.values())


def test_records_stored_without_a_set_are_judged_by_the_next_one(live, sets, monkeypatch, capsys):
    out = _through(live, sets, monkeypatch, capsys, FAULT)
    missing = _missing(out, "main, fault %s" % FAULT)
    # the gap's passes judged nothing at all
    if FAULT is None:
        for (lane, name), (row, found) in out.in_gap.items():
            assert row is not None and row["evaluated_rev"] is None and row["finalized_at"] is None, (lane, name, row)
            assert found == [] and (row["match_id"] is None) == (name == "young"), (lane, name, row)
    assert out.in_gap_day == [] and out.in_gap_teams == []
    assert missing == set()
    assert out.dead == ([0, 0, 0], [0, 0, 0])


def test_a_record_past_the_purges_limit_goes_unless_it_is_tied(live, sets, monkeypatch, capsys):
    """The server cannot store such a record: a record's age counts from the
    time it was stored. Here that time is set back by hand."""
    out = _through(live, sets, monkeypatch, capsys, None)
    gap = out.gap
    for lane, table in RECORDS.items():
        left = {name: gap.w.one("SELECT count(*) FROM " + table + " WHERE stable_game_key = :k", k=gap.key(name))
                for name in ("old", "oldtied", "young")}
        assert left == {"old": 0, "oldtied": 2, "young": 2}, lane
        assert gap.game(lane, "old") == (None, [])                   # gone with its row; its match came later
    # an FFA game's old records go although the game is there: that step purges before it ties
    left = {name: gap.w.one("SELECT count(*) FROM team_evidence WHERE evidence_key = :k", k="ffa_%s_000007" % name)
            for name in ("gapn", "gapy", "gapo")}
    assert left == {"gapn": 4, "gapy": 4, "gapo": 0}
    assert gap.w.row(out.teams["old"])["evaluated_rev"] is None
    gap.tell("past the purge's limit", "%s: gone untied, kept tied" % ", ".join(RECORDS))


def test_the_planted_cursor_is_seen(live, sets, monkeypatch, capsys):
    out = _through(live, sets, monkeypatch, capsys, "cursor")
    # The identity lane looks again at a judged game with a seat record that its judging did not read.
    lost = {"%s %s: not judged" % (lane, name) for lane in LANES for name in OF_THE_GAP} - {"identity ends: not judged"}
    assert _missing(out, "planted cursor") == lost | {"team new: not judged", "team young: not judged"}


def test_the_planted_limit_is_seen(live, sets, monkeypatch, capsys):
    out = _through(live, sets, monkeypatch, capsys, "limit")
    assert _missing(out, "planted limit") == ({"%s young: not judged" % lane for lane in LANES}
                                              | {"team new: not judged", "team young: not judged"})


def test_the_three_tables_decide_nothing(live, sets, monkeypatch, capsys):
    """A row for set B in review_cursor and every match in review_seen."""
    try:
        out = _through(live, sets, monkeypatch, capsys, "tables")
        assert _missing(out, "rows in the three tables") == set()
        was, now = out.dead
        assert was == now and was[0] == 1 and was[1] > 0 and was[2] == 0
    finally:
        w = tap.World(live)
        for table in DEAD:
            w.do("DELETE FROM " + table)


def _half(live, sets, monkeypatch, capsys):
    """A game judged from one record under A in every lane; its second record
    comes while no set is loaded, and two passes of this api see it there."""
    gap = Gap(live, sets, monkeypatch, capsys)
    gap.pointed("rules-" + sets.a)
    gap.store("half", who=(0,), marks=True)
    gap.match("half")
    gap.worker(sets.a)
    for lane in LANES:
        row, _found = gap.game(lane, "half")
        assert row["evaluated_rev"] == sets.a and row["finalized_at"] is None, (lane, row)
    was = _combat(gap)
    assert (was["seats_judged"], was["records_n"]) == (1, 1), was
    gap.pointed(rr.NONE_TARGET)
    gap.store("half", who=(1,), marks=True)
    for _pass in range(2):
        assert gap.worker("absent") == NO_SET
    # the passes saw the second record and left the signature of the judging as it was
    now = _combat(gap)
    assert (now["seats_judged"], now["records_n"]) == (1, 2) and now["readiness_sig"] == was["readiness_sig"], now
    return gap


def _combat(gap):
    """The game's combat row; record_faults names each seat that its last judging read."""
    (row,) = gap.w.rows("SELECT readiness_sig, records_n, finalized_at, evaluated_rev, "
                        "       (SELECT count(*) FROM jsonb_object_keys(record_faults)) AS seats_judged "
                        "  FROM combat_games WHERE stable_game_key = :k", k=gap.key("half"))
    return row


def _final(gap):
    return {lane: gap.game(lane, "half")[0]["finalized_at"] is not None for lane in LANES}


def _the_older_api_saw_it(gap):
    """What the api before set 5 writes at such a pass and this one does not: the
    readiness signature with both records, although nothing was judged. Its other
    columns are the ones that this api's passes have written."""
    async def go():
        async with gap.sm() as db:
            g = (await db.execute(text("SELECT match_id, pair_lo, pair_hi FROM combat_games "
                                       "WHERE stable_game_key = :k"), {"k": gap.key("half")})).mappings().one()
            rows = (await db.execute(text("SELECT id, conflict_at FROM combat_evidence WHERE stable_game_key = :k "
                                          "ORDER BY id"), {"k": gap.key("half")})).mappings().all()
            sig = await cbev._readiness(db, gap.key("half"), g["pair_lo"], g["pair_hi"], rows, {"id": g["match_id"]})
            await db.execute(text("UPDATE combat_games SET readiness_sig = :s WHERE stable_game_key = :k"),
                             {"s": sig, "k": gap.key("half")})
            await db.commit()
    was = _combat(gap)["readiness_sig"]
    gap.run(go())
    assert _combat(gap)["readiness_sig"] != was


def test_the_same_set_back_in_judges_a_half_judged_combat_game(live, sets, monkeypatch, capsys):
    """A game judged from one record under A, whose second record this api saw
    while no set was loaded, is judged from both when A comes back, in all four
    lanes; and once more by set B."""
    gap = _half(live, sets, monkeypatch, capsys)
    gap.pointed("rules-" + sets.a)
    for _pass in range(2):
        gap.worker(sets.a)
    final = _final(gap)
    gap.tell("the same set back", "final under A again: %s" % final)
    assert final == dict.fromkeys(LANES, True)
    row = _combat(gap)
    assert row["evaluated_rev"] == sets.a and row["seats_judged"] == 2, row
    gap.pointed("rules-" + sets.b)
    gap.worker(sets.b)
    for lane in LANES:
        row, _found = gap.game(lane, "half")
        assert row["evaluated_rev"] == sets.b and row["finalized_at"] is not None, (lane, row)


@pytest.mark.parametrize("ends", ["another set", "14 days"])
def test_a_second_record_that_the_older_api_saw_waits_under_the_same_set(live, sets, monkeypatch, capsys, ends):
    """The api before set 5 wrote the new readiness signature at a pass without a
    set. Then the combat game stays judged from one record when A comes back, until
    another set comes or the game is 14 days old. The other three lanes judge theirs."""
    gap = _half(live, sets, monkeypatch, capsys)
    _the_older_api_saw_it(gap)
    gap.pointed("rules-" + sets.a)
    for _pass in range(2):
        gap.worker(sets.a)
    final = _final(gap)
    gap.tell("the older api saw it", "final under A again: %s" % final)
    assert final == {"seat": True, "identity": True, "card": True, "combat": False}
    row = _combat(gap)
    assert row["evaluated_rev"] == sets.a and row["seats_judged"] == 1, row
    if ends == "another set":
        rev = sets.b
        gap.pointed("rules-" + rev)
    else:
        rev = sets.a
        assert gap.w.do("UPDATE combat_games SET first_seen_at = now() "
                        "- make_interval(days => CAST(:d AS int), hours => 1) WHERE stable_game_key = :k",
                        d=cbev.GAME_EXPIRY_DAYS, k=gap.key("half")) == 1
    gap.worker(rev)
    row = _combat(gap)
    gap.tell("the older api saw it", "%s: judged from %d records" % (ends, row["seats_judged"]))
    assert row["evaluated_rev"] == rev and row["finalized_at"] is not None and row["seats_judged"] == 2, row
