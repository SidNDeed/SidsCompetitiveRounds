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

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cheat_modes_kit as mk  # noqa: E402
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
    ("sitting.binomial_vs_own", "dirty"): "1bb577b0e3e34257222e55dc096c9847c52d1deedd6967a62f30e35c4510d7cf",
    ("sitting.binomial_vs_own", "days_back"): "cf71edc6e1e6f2dbe2f124ff5d288a5e64aebf752e0d52f23d8e503d51542f0c",
    ("sitting.rate_vs_own", "dirty"): "d4b1133ce40aeeee5a82f8a2202b920e430d436b4b45beb15c9309a9e9556a28",
    ("sitting.rate_vs_own", "days_back"): "f49be01b74bbdae598b1a48cca4df5be984b19784bbdf72c78610a96712b2f45",
    ("sitting.step_ratio", "dirty"): "7cdfdc78df73257c1ddf74944bffdbda741c0bfd6ad58f5912b957c8a0738cc0",
    ("sitting.step_ratio", "days_back"): "7126bb920612ba1da67e04b023cc6012efcb7899bd6133a6306d2888efa895a9",
}


def _statement(op, args, mode):
    entry = rm.REGISTRY[op]
    return entry.impl[0](args, lambda n, _k: rm.REGISTRY[n], mode), rm.sitting_binds(entry, args)


@pytest.mark.parametrize("op, mode", sorted(BASE_1V1))
def test_a_1v1_statement_and_its_binds_are_unchanged(op, mode):
    sql, binds = _statement(op, ARGS_1V1[op], mode)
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
    assert ruleset.mode_horizon_days() == 40


@pytest.mark.parametrize("form", ("dirty", "days_back"))
@pytest.mark.parametrize("rid", sorted({**mk.ID_HIT}.values()) + sorted({**mk.ID_BLOCK}.values()))
def test_a_mode_statement_has_typed_binds_and_no_lateral(ruleset, rid, form):
    rule = ruleset.rule(rid)
    sql, binds = ruleset.mode_statement(rule, form)
    assert "LATERAL" not in sql.upper()
    for m in re.finditer(r"(?<!:):([a-z_]\w*)", sql):
        assert sql[:m.start()].endswith("CAST(") or "=> CAST(:" + m.group(1) in sql, m.group(0)
    used = set(re.findall(r"(?<!:):([a-z_]\w*)", sql))
    assert used == set(binds) | ({"snap"} if form == "dirty" else {"days_back"})
    word = rr.mode_word(rule)
    games = {"2v2": ("team_matches", "ffa_matches"), "ffa": ("ffa_matches", "team_matches")}[word]
    assert games[0] in sql and games[1] not in sql
    assert "review_sitting_dirty" not in sql and re.search(r"FROM matches\b", sql) is None
    if form == "dirty":
        assert "review_mode_dirty" in sql and "mode = '%s'" % word in sql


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
        assert "CAST(6 AS int)" in out and "review_mode_dirty" not in out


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
    assert set(me.FLAG_COLUMN) == set(me.FOLD_GAMES) == set(me.FOLD_SEATS) == set(me.GAME_PLAYERS) == set(mk.MODES)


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

    async def purged(_sf):
        return {"findings": 0}
    monkeypatch.setattr(me, "mode_pass", broken)
    monkeypatch.setattr(me, "mode_purge_pass", purged)
    asyncio.run(me.worker_step(None, None, True))
    assert capsys.readouterr().out.strip() == "[MODES] sittings=error: RuntimeError purge={'findings': 0}"
    monkeypatch.setattr(me, "mode_purge_pass", broken)
    asyncio.run(me.worker_step(None, None, True))
    assert "purge=error: RuntimeError" in capsys.readouterr().out
