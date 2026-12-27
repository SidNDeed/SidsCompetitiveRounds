"""The 2v2 and FFA lane without a database: the vocabulary's statements, the
rule scope mode_sitting, and what the pass module's text promises. Rules, ids
and levels are MADE UP (cheat_modes_kit). The statements' answers are
test_cheat_modes_sql_pg.py's."""

import copy
import hashlib
import inspect
import json
import os
import re
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cheat_modes_kit as mk  # noqa: E402
import day_sums_old_form as old_sums  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402

# -- the 1v1 statements are the ones the lane started from -------------------------------------------------------------
# sha256 over each 1v1 sitting statement and its binds, computed from review_measures.py as it stood BEFORE the lane
# (md5 eff3109a5350118bf77e0f68d90c5c9b), with the made-up arguments below.

ARGS_1V1 = {
    "sitting.rate_vs_own": {
        "num": "side.shots_hit", "den": "side.shots_fired",
        "filters": ["pop.completed_series", "pop.reporter_is_player"], "window_days": 11,
        "elig_min_den": 3, "quantile": 0.61, "min_games": 2, "min_q_games": 1, "other_min": 4, "margin": 0.07},
    "sitting.binomial_vs_own": {
        "trials": "side.blocks_activated", "successes": "side.blocks_successful",
        "stratify": "side.opponent_ping_avg", "edges": [31, 47], "strata_label": "ping",
        "filters": ["pop.completed_series"], "window_days": 13, "min_games": 2, "min_trials": 6,
        "base_min": 9, "z": -1.3},
    "sitting.step_ratio": {
        "num": "reporter.observed_batches", "den": "row.duration_s", "filters": ["pop.reporter_is_player"],
        "window_days": 9, "min_den": 17, "pre_rows": 2, "post_rows": 2, "low": 0.41, "high": 2.3},
}
BASE_1V1 = {
    ("sitting.binomial_vs_own", "days_back"): "cf71edc6e1e6f2dbe2f124ff5d288a5e64aebf752e0d52f23d8e503d51542f0c",
    ("sitting.rate_vs_own", "days_back"): "f49be01b74bbdae598b1a48cca4df5be984b19784bbdf72c78610a96712b2f45",
    ("sitting.step_ratio", "days_back"): "7126bb920612ba1da67e04b023cc6012efcb7899bd6133a6306d2888efa895a9",
}


def _statement(op, args, mode):
    entry = rm.REGISTRY[op]
    return entry.impl[0](args, lambda n, _k: rm.REGISTRY[n], mode), rm.sitting_binds(entry, args)


@pytest.mark.parametrize("op, mode", sorted(BASE_1V1))
def test_a_1v1_statement_and_its_binds_are_unchanged(op, mode):
    sql, binds = _statement(op, ARGS_1V1[op], mode)
    if op == "sitting.binomial_vs_own":      # its sums are made another way; test_day_sums_pg.py compares the two
        sql = old_sums.old_form(sql)
    body = sql + "\n" + json.dumps(binds, sort_keys=True)
    assert hashlib.sha256(body.encode()).hexdigest() == BASE_1V1[op, mode]


def test_the_1v1_operators_are_the_three_measured_above():
    assert {n for n, e in rm.REGISTRY.items() if e.kind == "sitting"} == set(ARGS_1V1)
    assert {n for n, e in rm.REGISTRY.items() if e.kind == "mode_sitting"} == {
        "mode.rate_vs_own_days", "mode.opponents_shortfall"}


# -- the statements' form ----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def ruleset(tmp_path_factory):
    store, rev = tk.build_revision(tmp_path_factory.mktemp("modes"), mk.mode_doc())
    return rr.load_dir(os.path.join(store, "rules-" + rev))


def test_a_revision_with_mode_rules_builds_and_keeps_them_apart_from_the_1v1_ones(ruleset):
    ids = {r.id for r in ruleset.mode_rules}
    assert ids == set(mk.ID_HIT.values()) | set(mk.ID_BLOCK.values())
    assert not ids & {r.id for r in ruleset.sitting_rules}
    assert [r.id for r in ruleset.sitting_rules] == [tk.ID_STEP]


@pytest.mark.parametrize("rid", sorted({**mk.ID_HIT}.values()) + sorted({**mk.ID_BLOCK}.values()))
def test_a_mode_statement_has_typed_binds_and_no_lateral(ruleset, rid):
    rule = ruleset.rule(rid)
    sql, binds = ruleset.mode_statement(rule)
    assert "LATERAL" not in sql.upper()
    for m in re.finditer(r"(?<!:):([a-z_]\w*)", sql):
        assert sql[:m.start()].endswith("CAST(") or "=> CAST(:" + m.group(1) in sql, m.group(0)
    used = set(re.findall(r"(?<!:):([a-z_]\w*)", sql))
    assert used == set(binds) | {"days_back"}
    word = rr.mode_word(rule)
    games = {"2v2": ("team_matches", "ffa_matches"), "ffa": ("ffa_matches", "team_matches")}[word]
    assert games[0] in sql and games[1] not in sql
    assert "review_sitting_dirty" not in sql and re.search(r"FROM matches\b", sql) is None


@pytest.mark.parametrize("mode, wants", (
    ("2v2", ("m.is_ranked IS TRUE", "m.invalidated_at IS NULL", "s.status = 'completed'",
             "s.invalidated_at IS NULL")),
    ("ffa", ("m.is_ranked IS TRUE", "m.invalidated_at IS NULL", "l.invalidated_at IS NULL",
             "NOT t.absent AND NOT t.left_early"))))
def test_the_population_is_the_vocabularys_and_no_rule_can_leave_it_out(ruleset, mode, wants):
    for rid in (mk.ID_HIT[mode], mk.ID_BLOCK[mode]):
        sql, _ = ruleset.mode_statement(ruleset.rule(rid))
        assert all(w in sql for w in wants), [w for w in wants if w not in sql]
    for op in ("mode.rate_vs_own_days", "mode.opponents_shortfall"):
        assert "filters" not in {n for n, _k in rm.REGISTRY[op].args}


def test_no_statement_turns_a_missing_counter_into_a_number(ruleset):
    for rule in ruleset.mode_rules:
        sql, _ = ruleset.mode_statement(rule)
        assert sql.count("COALESCE") == 1 and "<= f, false) ok" in sql


def test_the_tuning_form_writes_every_value_in(tmp_path):
    store, rev = tk.build_revision(tmp_path, mk.mode_doc())
    for rid in (mk.ID_HIT["2v2"], mk.ID_BLOCK["ffa"]):
        out = rr.literal(os.path.join(store, "rules-" + rev), rid, 6)
        assert re.search(r"(?<!:):[a-z_]\w*", out) is None
        assert "CAST(6 AS int)" in out


def test_the_block_operators_words_say_what_the_sum_runs_over():
    doc = " ".join(inspect.getdoc(rm.mode_opponents_shortfall).split())
    assert "z sums over ALL counted opponents, so one who did better than his own record weighs against" in doc


# -- what the loader refuses -------------------------------------------------------------------------------------------

def _refused(tmp_path, doc):
    with pytest.raises(rr.Refused) as e:
        tk.build_revision(tmp_path, doc)
    return e.value.cls


@pytest.mark.parametrize("show", (
    [["d", "d"], ["rate", "rate"]],
    [["seat", "seat"], ["d", "d"]],
    [["d", "d"], ["place", "seat"]],
    [["d", "d"], ["seat", "games"]]))
def test_a_mode_rule_that_does_not_end_on_the_players_place_is_refused(tmp_path, show):
    line = "synthetic " + " ".join("{%s}" % s[0] for s in show)
    assert _refused(tmp_path, mk.mode_doc(mk.hit_rule("2v2", show=show, line=line))) == "malformed"


def test_an_operator_of_one_scope_is_refused_in_the_other(tmp_path):
    a = mk.hit_rule("2v2")
    b = copy.deepcopy(a)
    b["scope"] = "sitting"
    assert _refused(tmp_path, mk.mode_doc(b)) in ("malformed", "vocabulary")
    c = copy.deepcopy([r for r in tk.synthetic_doc()["rules"] if r["id"] == tk.ID_STEP][0])
    c.update(id="r0000c009", scope="mode_sitting", show=c["show"] + [["seat", "seat"]])
    assert _refused(tmp_path, mk.mode_doc(c)) in ("malformed", "vocabulary")


@pytest.mark.parametrize("args", ({"mode": "counter.shots_fired"}, {"num": "side.shots_hit"}, {"num": "mode.2v2"},
                                  {"window_days": 0}, {"min_games": -1}, {"extra": 1}))
def test_a_mode_rules_arguments_are_checked(tmp_path, args):
    assert _refused(tmp_path, mk.mode_doc(mk.with_args(mk.hit_rule("ffa"), **args))) in ("malformed", "vocabulary")


def test_a_rule_that_asks_for_posting_loads_with_the_whole_rule_set(tmp_path):
    """The post is refused where it would happen (mode_evidence), not at the load: refusing the load would stop the
    1v1 judging with it."""
    store, rev = tk.build_revision(tmp_path, mk.mode_doc(mk.hit_rule("2v2", post=True)))
    rs = rr.load_dir(os.path.join(store, "rules-" + rev))
    assert rs.rule(mk.ID_HIT["2v2"]).post is True and rs.rule(tk.ID_STEP) is not None


def test_the_self_test_reads_every_mode_rules_binds(tmp_path, monkeypatch):
    real = rm.sitting_binds
    monkeypatch.setattr(rm, "sitting_binds",
                        lambda e, a: {k: v for k, v in real(e, a).items() if k != "short_z"})
    with pytest.raises(rr.Refused) as e:
        tk.build_revision(tmp_path, mk.mode_doc())
    assert (e.value.cls, str(e.value)) == ("selftest", "selftest: mode sitting binds")


# -- one row becomes one finding ---------------------------------------------------------------------------------------

def test_a_finding_names_the_player_the_place_and_the_day(ruleset):
    rule = ruleset.rule(mk.ID_BLOCK["2v2"])
    p, q, g = ("%s0000000-0000-0000-0000-00000000000%d" % (c, i) for c, i in (("a", 1), ("b", 2), ("c", 3)))
    row = {"subject": p, "last_mid": g, "d": "2026-01-05", "games": 3, "opponents": 4, "short": 2, "trials": 80,
           "successes": 9, "expected": 31.5, "z": -4.0, "seat": 2, "not_separable": [q]}
    ((mode, key, game, details),) = ruleset.mode_items(rule, [row])
    assert (mode, key, game) == ("2v2", "mode 2v2|%s|2026-01-05" % p, g)
    assert details["player"] == p and details["not_separable"] == [q]
    (item,) = details["items"]
    assert list(item)[-1] == "seat" and item["seat"] == 2
    assert "seat 2" in ruleset.render_line(rule, details["items"])
    hit = ruleset.rule(mk.ID_HIT["ffa"])
    row = {"subject": p, "last_mid": g, "d": "2026-01-05", "games": 2, "trials": 90, "successes": 60, "rate": 0.6,
           "own_rate": 0.2, "own_games": 4, "own_trials": 200, "z": 5.0, "seat": 1}
    ((mode, _k, _g, details),) = ruleset.mode_items(hit, [row])
    assert mode == "ffa" and details["not_separable"] == []


# -- the pass module ---------------------------------------------------------------------------------------------------

def test_no_mode_may_post():
    import mode_evidence as me
    assert me.MODE_POSTS == ()
    assert set(me.FLAG_COLUMN) == set(me.GAME_PLAYERS) == set(mk.MODES)


def test_the_worker_runs_the_mode_pass_last_on_the_published_state():
    import main
    src = inspect.getsource(main.review_worker_pass)
    assert src.count("_mode.worker_step(session_factory, state, purge)") == 1
    after = src[src.index("_mode.worker_step("):]
    assert not re.search(r"_pass\(session_factory", after), "a pass stands after the mode pass"


def test_a_failure_of_the_mode_pass_stays_inside_it(monkeypatch, capsys):
    import asyncio

    import mode_evidence as me

    async def broken(*_a, **_k):
        raise RuntimeError("made up")

    async def purged(_sf, _end):
        return {"findings": 0}
    monkeypatch.setattr(me, "mode_pass", broken)
    monkeypatch.setattr(me, "mode_purge_pass", purged)
    asyncio.run(me.worker_step(None, None, True))
    assert capsys.readouterr().out.strip() == "[MODES] sittings=error: RuntimeError purge={'findings': 0}"
    monkeypatch.setattr(me, "mode_purge_pass", broken)
    asyncio.run(me.worker_step(None, None, True))
    assert "purge=error: RuntimeError" in capsys.readouterr().out


class PassSession:
    """A session of the pass: answers by a piece of the statement, and writes down what was sent, committed, undone."""

    def __init__(self, log, answers):
        self.log, self.answers = log, answers

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def commit(self):
        self.log.append("commit")

    async def rollback(self):
        self.log.append("rollback")

    async def execute(self, clause, params=None):
        sql = " ".join(str(clause).split())
        word, got = next((w, g) for w, g in self.answers if w in sql)
        self.log.append(word)
        got = got(params) if callable(got) else got
        if isinstance(got, Exception):
            raise got
        return types.SimpleNamespace(
            scalar=lambda: got, first=lambda: got, rowcount=got, scalars=lambda: types.SimpleNamespace(all=list),
            mappings=lambda: types.SimpleNamespace(all=lambda: got, first=lambda: got))


def test_what_one_pass_sends(tmp_path, monkeypatch):
    """One look at the switch; then per rule the days with a deleted player (none here), its own statement, the look
    for the flag's columns (this session has none), two for each finding (its row, and the look at whether it may be
    posted), the removal, and at the end whether a deletion runs and those days again, in one transaction, a time
    limit before each. A rule that fails is undone alone."""
    import asyncio

    import mode_evidence as me
    store, rev = tk.build_revision(tmp_path, mk.mode_doc(
        mk.block_rule("2v2"), mk.block_rule("ffa", post=True), mk.hit_rule("ffa", effect="note")))
    rs = rr.load_dir(os.path.join(store, "rules-" + rev))
    row = {"subject": "p", "d": "2026-03-09", "games": 2, "trials": 9, "successes": 1, "expected": 5.0, "opponents": 2,
           "short": 2, "rate": 0.1, "own_rate": 0.4, "seat": 1, "last_mid": "g", "not_separable": None}
    asked, fail = [], []

    def judged(params):
        asked.append(params["days_back"])
        return RuntimeError("made up") if len(asked) in fail else [row, dict(row, subject="q")]
    stored = []

    def put(params):
        stored.append(params["rid"])
        return (len(stored),)

    def gone(params):
        assert params["produced"] == ["mode %s|%s|2026-03-09" % (rr.mode_word(rs.rule(params["rid"])), p) for p in "pq"]
        assert params["days_back"] == rs.rule(params["rid"]).sitting[1]["window_days"] - 1
        return 1
    answers = (("set_config('statement_timeout'", None), ("WITH gm AS", judged), ("INSERT INTO", put),
               ("FOR UPDATE", lambda p: {"rule_id": stored[-1], "mode": rr.mode_word(rs.rule(stored[-1]))}),
               ("DELETE FROM", gone), ("FROM pg_attribute", False), ("pg_try_advisory", True), ("SELECT", "1"))
    log = []

    def run():
        monkeypatch.setitem(me._TURN, "next", None)
        del log[:], asked[:]
        return asyncio.run(me.mode_pass(lambda: PassSession(log, answers), rr.State(rev, rs)))
    limit = "set_config('statement_timeout'"
    one = [limit, "SELECT", limit, "WITH gm AS"]
    kept = one + [limit, "FROM pg_attribute"] + [limit, "INSERT INTO", limit, "FOR UPDATE"] * 2 + [
        limit, "DELETE FROM", limit, "pg_try_advisory", limit, "SELECT", "commit"]
    order = [one if r.effect == "note" else kept for r in rs.mode_rules]
    assert sorted(map(len, order)) == [4, 21, 21]
    assert run() == {"evaluated": 3, "fired": 4, "notes": 2, "removed": 2, "rule_errors": 0, "cut": 0, "not_run": 0,
                     "posts_refused": 2}
    assert log == [limit, "SELECT"] + [w for part in order for w in part] and asked == [39] * 3
    fail.append(1 + order.index(kept))
    out = run()
    order[order.index(kept)] = one + ["rollback"]
    assert log == [limit, "SELECT"] + [w for part in order for w in part]
    assert (out["evaluated"], out["fired"], out["removed"], out["rule_errors"]) == (2, 2, 1, 1)


class Cut(Exception):
    sqlstate = "57014"


class SlowSession:
    """A session whose statements take the seconds `took` says, on a clock of the test's own; the server ends a
    statement at the limit set before it. No day has a deleted player and no deletion runs."""

    def __init__(self, world):
        self.w, self.limit, self.rule = world, None, None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False

    async def commit(self):
        self.w.log.append("commit")
        self.w.judged.append(self.rule)

    async def rollback(self):
        self.w.log.append("rollback")

    async def execute(self, clause, params=None):
        w, sql = self.w, " ".join(str(clause).split())
        if "statement_timeout" in sql:
            self.limit = int(params["ms"]) / 1000.0
            return None
        rule = params.get("rule")
        self.rule = rule or self.rule
        took = w.took.get(rule, 0) if rule else w.took.get("P", 0) if "changed_at <" in sql else 0
        assert self.limit is not None and self.limit <= 60
        w.log.append((rule or sql.split()[0], self.limit))
        w.now += min(took, self.limit)
        if took > self.limit:
            raise Cut("made up")
        got = [] if rule else 1
        return types.SimpleNamespace(first=lambda: "1", scalar=lambda: "pg_try_advisory" in sql, rowcount=got,
                                     scalars=lambda: types.SimpleNamespace(all=list),
                                     mappings=lambda: types.SimpleNamespace(all=lambda: got))


@pytest.fixture
def slow(monkeypatch):
    import mode_evidence as me
    w = types.SimpleNamespace(now=1000.0, log=[], judged=[], took={}, me=me)
    monkeypatch.setattr(me, "_clock", lambda: w.now)
    monkeypatch.setitem(me._TURN, "next", None)
    rules = [types.SimpleNamespace(id=n, effect="flag", sitting=(None, {"window_days": 9})) for n in "ABCD"]
    w.rules = rules
    rs = types.SimpleNamespace(rev="r", mode_rules=rules, mode_items=lambda _r, _rows: [],
                               mode_statement=lambda r: ("SELECT a statement of a check", {"rule": r.id}))
    w.state = types.SimpleNamespace(ruleset=rs)

    def step(purge=False, **took):
        import asyncio
        w.took, w.log[:], w.judged[:] = took, [], []
        at = w.now
        asyncio.run(me.worker_step(lambda: SlowSession(w), w.state, purge))
        w.spent = w.now - at
        return [x[0] for x in w.log if x[0] in tuple("ABCD")]
    w.step = step
    return w


def _line(capsys):
    return capsys.readouterr().out.strip()


def _bad_rows(slow, monkeypatch, bad):
    def items(rule, _rows):
        if rule.id in bad:
            raise RuntimeError("made up")
        return []
    monkeypatch.setattr(slow.state.ruleset, "mode_items", items)


def test_the_step_takes_no_more_than_its_time_and_says_what_it_left(slow, capsys):
    """A is ended at a statement's limit, B is judged, C is ended at what is left of the step, D never begins."""
    assert slow.step(A=500, B=40, C=500) == ["A", "B", "C"]
    assert slow.spent == slow.me.STEP_S == 120
    out = _line(capsys)
    assert "'evaluated': 1" in out and "'rule_errors': 0, 'cut': 2, 'not_run': 1" in out
    assert slow.log.count("rollback") == 2 and slow.judged == ["B"]


def test_an_error_a_cut_and_a_check_never_begun_are_told_apart(slow, monkeypatch, capsys):
    _bad_rows(slow, monkeypatch, "A")
    assert slow.step(A=50, B=20, C=500) == ["A", "B", "C"]
    out = _line(capsys)
    assert "'evaluated': 1" in out and "'rule_errors': 1, 'cut': 1, 'not_run': 1" in out
    assert slow.log.count("rollback") == 2 and slow.log.count("commit") == 1


def test_the_purge_comes_first_inside_the_same_time_and_says_when_it_was_cut(slow, capsys):
    assert slow.step(purge=True, P=20) == list("ABCD")
    assert [x[0] for x in slow.log if x != "commit"][:3] == ["SELECT", "DELETE", "SELECT"]
    assert _line(capsys).endswith("purge={'findings': 1}")
    slow.me._TURN["next"] = None
    assert slow.step(purge=True, P=500, A=500, B=500) == ["A", "B"]
    assert slow.spent == 120 and dict(x for x in slow.log if x != "rollback")["DELETE"] == slow.me.PURGE_S == 30
    out = _line(capsys)
    assert out.endswith("purge={'cut': 1}") and "'cut': 2, 'not_run': 2" in out


def test_a_check_that_is_cut_every_time_stops_no_other(slow, capsys):
    """Whichever two checks take all their time in every round, the other two are judged within any three rounds, and
    those two each come first in some round."""
    for bad in ("AB", "AC", "AD", "BC", "BD", "CD"):
        slow.me._TURN["next"] = None
        began, judged = [], []
        for _ in range(8):
            began.append(slow.step(**{b: 500 for b in bad})[0])
            judged.append(set(slow.judged))
        assert all(set().union(*judged[i:i + 3]) == set("ABCD") - set(bad) for i in range(6)), (bad, judged)
        assert set(began) >= set(bad), (bad, began)


def test_the_beginning_moves_on(slow):
    """Nothing cut: every check runs, and the next one begins. Else the first that waits begins, whatever stands
    between."""
    assert [slow.step() for _ in range(5)] == [list("ABCD"), list("BCDA"), list("CDAB"), list("DABC"), list("ABCD")]
    slow.me._TURN["next"] = None
    assert slow.step(C=500, D=500) == list("ABCD") and slow.step() == list("CDAB")
