"""The counting tool's sitting rules (DIAG-1219 Q3, need 2).

Each sitting rule is counted by its own days-back statement
(review_rules.sitting_statement(rule, "days_back")), one read-only statement
per rule in its own transaction, under its own rule id: the sittings the pass
would make of the rows, the rows, the errors, and how the read ended.

The revision is the public test kit's (review_testkit.synthetic_doc) with a
second sitting rule; every value is synthetic.
"""

import asyncio
import copy
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_review_calibrate as base  # noqa: E402
import test_review_calibrate_pages as pages  # noqa: E402
import review_testkit as kit  # noqa: E402
import review_calibrate as rc  # noqa: E402

ID_STEP2 = "r0000a006"
DAYS = 41
SEAT_U = "70000000-0000-0000-0000-00000000f5a1"
SEAT_V = "70000000-0000-0000-0000-00000000f5b2"
SEAT_W = "70000000-0000-0000-0000-00000000f5c3"
MID = "70000000-0000-0000-0000-00000000f5d4"
# The aggregate and window functions the sitting operators' statements call
# (review_measures.py); the rest of the approved shape applies unchanged.
SITTING_FUNCTIONS = frozenset({"avg", "sum", "min", "max", "nullif", "sqrt", "percentile_cont", "mode",
                               "array_agg"})


def sitting_rs(tmp):
    doc = kit.synthetic_doc()
    two = copy.deepcopy(next(r for r in doc["rules"] if r["id"] == kit.ID_STEP))
    two["id"] = ID_STEP2
    two["sitting"]["args"]["min_den"] = 19
    doc["rules"].append(two)
    draft = kit.write_draft(os.path.join(str(tmp), "draft"), doc)
    root = os.path.join(str(tmp), "root")
    os.makedirs(root, exist_ok=True)
    rev = rc.rr.build_revision(draft, root, "synthetic")
    return rc.rr.load_dir(os.path.join(root, "rules-" + rev))


@pytest.fixture(scope="module")
def rs(tmp_path_factory):
    return sitting_rs(tmp_path_factory.mktemp("sitting"))


def row(subject, opponent, d, steps):
    return {"subject": subject, "opponent": opponent, "d": d, "steps": steps, "min_ratio": 0.25,
            "max_ratio": 3.5, "last_mid": MID}


# Rule ID_STEP: three seat rows, two of them the two seats of one sitting -> two sittings.
# Rule ID_STEP2: one row -> one sitting.
ROWS = {kit.ID_STEP: [row(SEAT_U, SEAT_V, base.DAY0, 3), row(SEAT_V, SEAT_U, base.DAY0, 2),
                      row(SEAT_U, SEAT_W, base.DAY0, 4)],
        ID_STEP2: [row(SEAT_W, SEAT_V, base.DAY0, 5)]}


class SittingSession(pages.PageSession):
    """Answers each sitting rule's days-back statement (recognised by its text)
    with that rule's planted rows, or raises the planted failure."""

    texts = {}
    binds = {}
    fail = {}

    def _answer(self, sql, b):
        # the two rules share one text: a rule is its text AND its own binds
        for rid, flat in self.texts.items():
            if sql == flat and all(b.get(k) == v for k, v in self.binds[rid].items()):
                self.w.events.append(("sitting", rid, self.w.open, dict(b)))
                if rid in self.fail:
                    raise self.fail[rid]
                return [dict(r) for r in ROWS[rid]]
        return super()._answer(sql, b)


def statements(rs):
    """The revision's own days-back texts, flattened."""
    return {r.id: " ".join(rs.sitting_statement(r, "days_back")[0].split()) for r in rs.sitting_rules}


# Round 2, finding 40: every read of matches in the sent text is the matches created by the anchor,
# the four game selectors' population (written here from the text, not taken from the module). Lane DX,
# D6: the subquery names only the match columns the text reads (its m.<column>s, sorted).
BY_ANCHOR = "FROM (SELECT %s FROM matches WHERE created_at <= CAST(:calib_anchor AS timestamptz)) m"


def _bounded(s):
    cols = ", ".join(sorted(set(re.findall(r"\bm\.([a-z_][a-z0-9_]*)", s))))
    return re.sub(r"\bFROM matches m\b", lambda _m: BY_ANCHOR % cols, s)


def sent_statements(rs):
    """The texts the tool sends: the revision's, every now() bound to the anchor
    and every read of matches bounded to the matches created by it (written
    here from the text, not taken from the module)."""
    return {rid: _bounded(s.replace("now()", "CAST(:calib_anchor AS timestamptz)"))
            for rid, s in statements(rs).items()}


def walk(rs, fail=None):
    world = pages.World()

    class S(SittingSession):
        texts = sent_statements(rs)
        binds = {r.id: rs.sitting_statement(r, "days_back")[1] for r in rs.sitting_rules}

    S.fail = fail or {}
    tally = asyncio.run(rc.walk_db(rs, lambda: S(world), DAYS))
    return world, tally


def test_each_sitting_rule_is_counted_by_its_own_statement_under_its_own_id(rs):
    world, tally = walk(rs)
    lines = rc.calibrate_render(tally)
    assert ("rule %s scope=sitting class=flag sittings=2 rows=3 errors=0 read=ok" % kit.ID_STEP
            in lines), lines
    assert ("rule %s scope=sitting class=flag sittings=1 rows=1 errors=0 read=ok" % ID_STEP2
            in lines), lines
    assert "sitting rules read 2 of 2" in lines
    seen = [e for e in world.events if e[0] == "sitting"]
    assert [e[1] for e in seen] == [kit.ID_STEP, ID_STEP2]
    for _w, rid, depth, binds in seen:
        _sql, own = rs.sitting_statement(rs.rule(rid), "days_back")
        assert binds == dict(own, days_back=DAYS, calib_anchor=base.NOW_AT), (rid, binds)
        assert depth == 1                       # inside its own transaction
    # one transaction per statement: BEGIN, the statement, ROLLBACK
    sent = [i for i, (s, _b) in enumerate(world.log) if s in set(sent_statements(rs).values())]
    assert len(sent) == 2
    for i in sent:
        assert world.log[i - 1] == ("BEGIN", None) and world.log[i + 1] == ("ROLLBACK", None)


def test_a_sitting_statement_its_timeout_ends_is_that_rules_error_and_the_next_rule_is_counted(rs):
    import asyncpg
    from sqlalchemy.exc import DBAPIError
    cancel = DBAPIError("SELECT", {}, asyncpg.exceptions.QueryCanceledError("planted timeout"))
    _world, tally = walk(rs, fail={kit.ID_STEP: cancel})
    lines = rc.calibrate_render(tally)
    assert ("rule %s scope=sitting class=flag sittings=0 rows=0 errors=1 read=timeout" % kit.ID_STEP
            in lines), lines
    assert ("rule %s scope=sitting class=flag sittings=1 rows=1 errors=0 read=ok" % ID_STEP2
            in lines), lines
    assert lines[0].startswith("run whole: ")


def test_a_sitting_statement_that_fails_otherwise_says_failed(rs):
    _world, tally = walk(rs, fail={ID_STEP2: RuntimeError("planted")})
    lines = rc.calibrate_render(tally)
    assert ("rule %s scope=sitting class=flag sittings=0 rows=0 errors=1 read=failed" % ID_STEP2
            in lines), lines
    assert ("rule %s scope=sitting class=flag sittings=2 rows=3 errors=0 read=ok" % kit.ID_STEP
            in lines), lines


def test_the_sitting_statements_sent_are_read_only_and_lock_nothing(rs):
    world, _tally = walk(rs)
    flats = set(sent_statements(rs).values())
    sent = [s for s, _b in world.log if s in flats]
    assert len(sent) == 2 and len(flats) >= 1
    for s in sent:
        faults = [f for f in base.shape_faults(s)
                  if not (f.startswith("function ") and f.split()[1] in SITTING_FUNCTIONS)]
        assert faults == [], (s[:80], faults)


def test_a_deadline_between_sitting_rules_cuts_the_run_and_says_how_many_were_read(rs):
    """The deadline is checked before each sitting statement: it passes after
    the first, so the second is not read and the run says cut."""

    class F(base.FakeFetch):
        calls = 0

        async def sittings(self, rs_, rule):
            F.calls += 1
            return ("ok", [dict(r) for r in ROWS[rule.id]])
    fetch = F({})
    tally = asyncio.run(rc.calibrate_walk(rs, fetch, deadline_at=1, clock=lambda: F.calls))
    lines = rc.calibrate_render(tally)
    assert F.calls == 1 and tally.cut == "deadline"
    assert "cut sitting rules read 1 of 2" in lines, lines
    assert ("cut rule %s scope=sitting class=flag sittings=2 rows=3 errors=0 read=ok" % kit.ID_STEP
            in lines)
    assert ("cut rule %s scope=sitting class=flag sittings=0 rows=0 errors=0 read=no" % ID_STEP2
            in lines)


@pytest.mark.parametrize("deadline, cut", [(2, "deadline"), (3, None)], ids=["past", "control"])
def test_r1_45_the_last_sitting_result_processed_past_the_deadline_cuts_the_run(rs, deadline, cut):
    """r1 line 45: the clock moves while each sitting rule's rows are
    processed (inside Tally.sitting, work that does not await). With the
    deadline at 2 it passes while the LAST rule's rows are processed: both
    rules were read, and the run says cut, never whole. Control: deadline 3,
    the run is whole."""
    tick = [0]

    class T(rc.Tally):
        def sitting(self, rule, got):
            super().sitting(rule, got)
            tick[0] += 1

    class F(base.FakeFetch):
        async def sittings(self, rs_, rule):
            return ("ok", [dict(r) for r in ROWS[rule.id]])
    tally = asyncio.run(rc.calibrate_walk(rs, F({}), deadline_at=deadline, clock=lambda: tick[0],
                                          tally=T(rs)))
    lines = rc.calibrate_render(tally)
    assert tick[0] == 2 and tally.cut == cut, (tick, tally.cut)
    if cut:
        assert lines[0].startswith("run cut (deadline): "), lines[0]
        assert "cut sitting rules read 2 of 2" in lines, lines
        assert not any(ln.startswith(("run whole", "rule ", "sitting rules read")) for ln in lines)
    else:
        assert lines[0].startswith("run whole: ") and "sitting rules read 2 of 2" in lines


ANCHOR_CAST = "CAST(:calib_anchor AS timestamptz)"


def test_r1_47_each_sitting_statement_reads_the_runs_anchor_not_its_own_time(rs):
    """r1 line 47: the revision's days-back statement reads now(); the tool
    sends it with every now() bound to the run's anchor T0 (the time stamp
    the walk's first transaction read), so no sitting statement reads its
    own transaction's time. The text sent is the revision's text with that
    one change and nothing else."""
    world = pages.World()
    raw = statements(rs)
    assert all("now()" in s for s in raw.values())          # the revision's text reads the clock
    anchored = {rid: _bounded(s.replace("now()", ANCHOR_CAST)) for rid, s in raw.items()}
    sent = []

    class S(pages.PageSession):
        def _answer(self, sql, b):
            if sql in raw.values() or sql in anchored.values():
                sent.append((sql, dict(b)))
                return []
            return super()._answer(sql, b)
    tally = asyncio.run(rc.walk_db(rs, lambda: S(world), DAYS))
    assert tally.anchor == base.NOW_AT
    assert [s for s, _b in sent] == [anchored[r.id] for r in rs.sitting_rules], [s[:60] for s, _b in sent]
    for sql, b in sent:
        assert "now()" not in sql.lower()
        assert b["calib_anchor"] == base.NOW_AT, b


@pytest.mark.parametrize("planted_text", [
    "SELECT 1 AS steps WHERE clock_timestamp() > now() - make_interval(days => CAST(:days_back AS int))",
    "SELECT 1 AS steps WHERE CURRENT_DATE > (now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int)",
    "SELECT 1 AS steps WHERE CAST(:calib_anchor AS timestamptz) > now() - make_interval(days => CAST(:days_back AS int))",
], ids=["clock_timestamp", "current_date", "the-anchor-bind-taken"])
def test_r1_47_a_sitting_statement_that_still_reads_a_clock_is_not_sent(rs, monkeypatch, planted_text):
    """r1 line 47, the guard of the anchor: a statement whose text reads the
    server's clock other than through now(), or already names the anchor's
    bind, cannot be pinned to the anchor: it is not sent, and that rule's
    line says read=unpinned with one error; the other rule is counted."""
    world = pages.World()
    real = rs.sitting_statement

    def planted(rule, mode="days_back"):
        if rule.id == ID_STEP2:
            return planted_text, {}
        return real(rule, mode)

    class S(SittingSession):
        texts = {kit.ID_STEP: sent_statements(rs)[kit.ID_STEP]}
        binds = {kit.ID_STEP: rs.sitting_statement(rs.rule(kit.ID_STEP), "days_back")[1]}
    monkeypatch.setattr(rs, "sitting_statement", planted)
    tally = asyncio.run(rc.walk_db(rs, lambda: S(world), DAYS))
    lines = rc.calibrate_render(tally)
    assert ("rule %s scope=sitting class=flag sittings=0 rows=0 errors=1 read=unpinned" % ID_STEP2
            in lines), lines
    assert ("rule %s scope=sitting class=flag sittings=2 rows=3 errors=0 read=ok" % kit.ID_STEP
            in lines), lines
    assert not any(" ".join(planted_text.split()) == s for s, _b in world.log)
