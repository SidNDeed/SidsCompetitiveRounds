"""team_pairs: the 1v1 record of a pair out of a team record, the listed rules
over it, and the merge of the pairs into one answer per player.

Every player id, every record edit, every rule and every number here is made
up for these tests. Nothing here is a level or a rule that a server runs.

Each check that stands for a rule of the module has a row in MUTANTS: the
module's source with exactly that rule taken out is executed, and the check
must then fail by its own assertion."""

import copy
import json
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_measures as cm  # noqa: E402
import card_revision_kit as kit  # noqa: E402
import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cbm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import team_evidence as te  # noqa: E402
import team_evidence_fixtures as tef  # noqa: E402
import team_pairs as tp  # noqa: E402

SOURCE = os.path.join(HERE, "..", "api", "team_pairs.py")
P = ["1000000000002%03d" % n for n in range(1, 12)]
TEAMS = {P[0]: 1, P[1]: 1, P[2]: 2, P[3]: 2}


# -- made-up rules ---------------------------------------------------------------

AIM, REFUSED, COOL, OPEN, TOP, DUP, UNDONE, PAIRED, NAN, RAISES = (
    "r0000e%03d" % n for n in range(1, 11))


def _rule(rid, scope, subject, measure, level, show=None):
    bind = rr._Binder((), build=True)
    r = rr.Rule()
    r.id, r.scope, r.subject, r.effect = rid, scope, subject, "flag"
    r.when = rr._compile_pred(kit.cmp(kit.M(measure), "gt", kit.V(level)), bind, subject, {})
    r.show = [("value", show or rr._compile_expr(kit.M(measure), bind, subject)[1])]
    return r


def _raises(ctx, p):
    raise RuntimeError("made up")


def ruleset():
    aim = ("combat", "combat.aim", "b1.hist.meas_volleys", 40.37)
    rs = rr.Ruleset()
    rs.rules = [
        _rule(AIM, *aim),
        _rule(REFUSED, "combat", "combat.refused", "b5.refused.cd", 70.37),
        _rule(COOL, "combat", "combat.block", "b5.ctl.cd", 70.37),
        _rule(OPEN, "combat", "combat.block", "b5.pair.d_open", 7.37),
        _rule(TOP, "combat", "combat.top", "b3.top.speed", 70.37),
        _rule(DUP, "card", "card.hand", "b4.hand.dup", 0.37),
        _rule(UNDONE, "card", "card.phase", "b4.ph.notdone", 0.37),
        _rule(PAIRED, "card", "card.pair", "b4.pair.slot", 0.37),
        _rule(NAN, *aim, show=rm.Entry("measure", "made.up.nan", (lambda ctx, p: float("nan"),),
                                       subject="combat.aim")),
        _rule(RAISES, *aim, show=rm.Entry("measure", "made.up.raises", (_raises,),
                                          subject="combat.aim")),
    ]
    return rs


def listed(rid, need=1, mode="ffa", about="owner"):
    kind = "card" if rid in (DUP, UNDONE, PAIRED) else "combat"
    return {"rule_id": rid, "kind": kind, "mode": mode, "about": about, "need": need}


def run(players, records, rules, mode="ffa", most=0.6, **kw):
    return tp.judge_game(mode, players, records, ruleset(), rules, most=most, **kw)


def answer(out, rid, player):
    (one,) = [a for a in out["answers"] if a["rule"] == rid and a["player"] == player]
    return one


def result(out, rid, player):
    return answer(out, rid, player)["result"]


def found(out):
    return [(f["rule"], f["player"]) for f in out["findings"]]


# -- made-up records ----------------------------------------------------------------

# Contract 4.3, written out: the places of the two split rows on each side.
SPLIT = {"b5_tot": {"s": (0, 2, 3), "o": (1, 4, 5, 6, 7)},
         "r_tot": {"s": (0, 2, 3, 4, 6), "o": (1, 5, 7)}}


def split_combat(recs):
    """The team record of a seat out of its 1v1 records against each other
    player in slot order; its own part is the first record's."""
    def part(rec, side):
        out = {}
        for key in te._combat_order(side):
            if key[:-2] in SPLIT:
                out[key] = [rec[key[:-2]][i] for i in SPLIT[key[:-2]][side]]
            elif key == "omit":
                mine = te.COMBAT_SELF if side == "s" else te.COMBAT_OTHER
                out[key] = {name: v if name in mine else 0 for name, v in rec[key].items()}
            else:
                out[key] = copy.deepcopy(rec[key])
        if cbm.amended(rec):
            for key in te.COMBAT_A1_SELF if side == "s" else te.COMBAT_A1_OTHER:
                out[key] = copy.deepcopy(rec[key])
        return out
    return {"schema": 1, "s": part(recs[0], "s"), "o": [part(r, "o") for r in recs],
            "x": {"late": 0}}


def sent(kind, seat, players, rec):
    return {"kind": kind, "seat": seat, "others": [p for p in players if p != seat], "rec": rec}


def combat_game(players, hits=(), refused=(), cool=(), opened=(), top=()):
    """One combat record per player. `hits`, `opened` and `top` hold (measuring
    player, player measured); `refused` and `cool` players state it themselves."""
    out = []
    for seat in players:
        recs = []
        for other in (p for p in players if p != seat):
            rec = fx.empty_record()
            if (seat, other) in hits:
                rec["a1m"][0] = 50
            if seat in refused:
                rec["b5_r"] = [fx.named_row("b5_r", cd=77)]
            if seat in cool:
                rec["b5_s"] = [fx.named_row("b5_s", tb=500, cd=77)]
                rec["tb"] = [fx.point()]                         # the point the block lies in
                rec["tb_tot"] = fx.tb_tot_of(rec["tb"])
            if (seat, other) in opened:
                rec["b5_o"] = [fx.named_row("b5_o", tb=500, open_c=50)]
            if (seat, other) in top:
                rec["p3top"] = [fx.named_row("p3top", pid=3, speed=77)]
            recs.append(rec)
        out.append(sent("combat", seat, players, split_combat(recs)))
    return out


def team_card(rec, k, own_only=False):
    """A 1v1 card record in the team form for `k` others (its other is slot 1)."""
    out = copy.deepcopy(rec)
    out["held0"] += [None] * (k - 1)
    out["tot"] += [[0] * 7 for _ in range(k - 1)]
    out["omit"]["held0"] += [0] * (k - 1)
    if own_only:
        out["hd"] = [row for row in out["hd"] if row[2] == 0]
    out["x"] = {"late": 0}
    return out


def quiet_card():
    return dict(kit.fixture_record("full_game"), po=[], ph=[], hd=[], ap=[])


def turned_keys(v):
    """The same value with every object's members in the opposite order, as a
    store that keeps no key order may return it."""
    if isinstance(v, dict):
        return {key: turned_keys(v[key]) for key in reversed(list(v))}
    return [turned_keys(x) for x in v] if isinstance(v, list) else v


def built(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except Exception as ex:               # noqa: BLE001 -- a raise is a failed check here
        raise AssertionError("raised %r" % (ex,))


# -- 1. the record comes back -----------------------------------------------------------

def _client_record(name):
    with open(os.path.join(HERE, "fixtures", "combat_evidence_a1", name), encoding="ascii") as f:
        return json.loads(f.read())


def check_a_combat_record_comes_back():
    records = [_client_record("seat1.rec.txt"), _client_record("seat2.rec.txt"),
               *fx.a24_pair(), *fx.a24_pair("trimmed"), *fx.r_sections_pair(),
               fx.amend(fx.r_sections_pair()[0]), fx.empty_record()]
    for rec in records:
        cbm.check_record(rec)
        team = split_combat([rec])
        te._check_combat(team, 1, "ffa")                   # it is a team record of this contract
        back = built(tp.rebuild_combat, turned_keys(team), 1)
        assert cbm.dumps(back) == cbm.dumps(rec)
    # the store's own fixture splitter agrees with the one written out above
    assert cbm.dumps(built(tp.rebuild_combat, tef.combat_record(1), 1)) == cbm.dumps(records[0])


def check_a_card_record_comes_back():
    full = kit.fixture_record("full_game")
    cut = dict(copy.deepcopy(full), omit=dict(full["omit"], held0=[2, 3], hd=4))
    ended = {}
    for key, v in full.items():
        ended[key] = v
        if key == "g":
            ended["end"] = "left"
    for rec in (full, cut, ended, kit.mirror(full)):
        cm.check_record(rec)
        team = team_card(rec, 1)
        te._check_card(team, 1, "2v2")
        assert cm.dumps(built(tp.rebuild_card, turned_keys(team), 1)) == cm.dumps(rec)
    two = tef.card_record(1, schema=2)
    te._check_card(two, 1, "2v2")
    assert cm.dumps(built(tp.rebuild_card, two, 1)) == cm.dumps(full)


def check_every_shared_vector_gives_a_record_for_each_slot():
    with open(tef.VECTORS_PATH, encoding="utf-8") as f:
        vectors = [v for v in json.load(f)["vectors"] if v["kind"] in ("card", "combat")]
    assert {v["kind"] for v in vectors} == {"card", "combat"}
    for v in vectors:
        rec = v["inputs"]["record"]
        rebuild = tp.rebuild_card if v["kind"] == "card" else tp.rebuild_combat
        for slot in range(1, v["fighters"]):
            built(rebuild, rec, slot)


# -- 2. a third player's row is removed and counted --------------------------------------

def check_a_third_players_combat_row_is_counted():
    rec = fx.amend(fx.r_sections_pair()[0])
    team = split_combat([rec, rec, rec])
    team["s"]["bsel"] = [fx.named_row("bsel", pid=9, s_init=1, stamp=n, target=n, d_self=900,
                                      los_self=1, d_other=1400, los_other=1) for n in range(5)]
    ix, rows = cbm.IX_A1["bd_s"], []
    for n, sender in enumerate((-1, 0, 1, 2, 3)):
        row = list(rec["bd_s"][0])
        row[ix["ord"]] = n
        if sender >= 0:
            for field, v in (("pid", 9), ("s_init", 1), ("cord", 0), ("snd", sender), ("age", 5)):
                row[ix["f1_" + field]] = v
        rows.append(row)
    team["s"]["bd_s"] = rows
    team["s"]["r_tot_s"] = [1, 0, 5, 1, 5]     # pushes, changes, 5 bounces, chains, 5 deaths
    te._check_combat(team, 3, "ffa")
    back = built(tp.rebuild_combat, team, 2)
    b = cbm.IX["bsel"]
    # targets 0 none, 1 self, 3 slot 2; slots 1 and 3 are third players
    assert [(r[b["stamp"]], r[b["target"]], r[b["d_other"]], r[b["los_other"]])
            for r in back["bsel"]] == [(0, 0, -1, -1), (1, 1, -1, -1), (3, 2, 1400, 1)]
    assert [(r[ix["ord"]], r[ix["f1_snd"]]) for r in back["bd_s"]] == [(0, -1), (1, 0), (3, 1)]
    assert (back["omit"]["bsel"], back["omit"]["bd_s"]) == (2, 2)
    assert (cbm.list_gap(back, "bsel"), cbm.list_gap(back, "bd_s")) == ("trimmed", "trimmed")
    # listed plus omitted is still the whole-game count
    assert not {"bsel", "bd_s"} & set(cbm.section_faults(back))
    # what names nobody stays: the push and the chain do not say whose shot it was
    assert (len(back["push_s"]), len(back["ch_s"])) == (1, 1)
    assert team["s"]["omit"]["bsel"] == 0                                    # the input is not written


def _third_hand_game():
    """2v2 with a repeated card in P0's hand, seen by P0 and P1, and a hand
    of P2 in both of their records."""
    dup = kit.dup_record()
    recs = [team_card(dup, 3), team_card(kit.mirror(dup), 3), team_card(quiet_card(), 3),
            team_card(quiet_card(), 3)]
    for rec in recs[:2]:
        third = copy.deepcopy(rec["hd"][1])
        third[0], third[2], third[3] = 9, 2, 2
        rec["hd"].append(third)
        te._check_card(rec, 3, "2v2")
    return [sent("card", p, P[:4], r) for p, r in zip(P, recs)]


def check_a_third_players_hand_makes_the_hand_measures_not_run():
    out = run(P[:4], _third_hand_game(), [listed(DUP, 0, "2v2")], "2v2", teams=TEAMS)
    assert out["findings"] == []
    assert [result(out, DUP, p) for p in P[:4]] == ["not_run"] * 4
    rec = _third_hand_game()[0]["rec"]
    back = built(tp.rebuild_card, rec, 1)
    assert back["omit"]["hd"] == 1 and len(back["hd"]) == len(rec["hd"]) - 1


def check_a_list_named_uncounted_is_removed_and_not_counted():
    out = run(P[:4], _third_hand_game(), [listed(DUP, 1, "2v2")], "2v2", teams=TEAMS,
              uncounted=("hd",))
    assert found(out) == [(DUP, P[0])]
    assert (answer(out, DUP, P[0])["witnesses"], answer(out, DUP, P[0])["own"]) == ([P[1]], True)


# -- 3. which pairs are judged ----------------------------------------------------------------

def check_teammates_are_no_combat_pair():
    every = {(a, b) for a in P[:4] for b in P[:4] if a != b}
    out = run(P[:4], combat_game(P[:4], hits=every), [listed(AIM, 2, "2v2")], "2v2", teams=TEAMS)
    assert {p: answer(out, AIM, p)["asked"] for p in P[:4]} == {
        P[0]: [P[2], P[3]], P[1]: [P[2], P[3]], P[2]: [P[0], P[1]], P[3]: [P[0], P[1]]}
    # a player of no known team is in no combat pair, and the output says so
    some = {p: t for p, t in TEAMS.items() if p != P[1]}
    out = run(P[:4], combat_game(P[:4]), [listed(AIM, 1, "2v2")], "2v2", teams=some)
    assert result(out, AIM, P[1]) == "not_run"
    assert {"word": "team.unknown", "kind": "combat", "players": [P[1]]} in out["faults"]
    assert answer(out, AIM, P[2])["asked"] == [P[0]]


def check_an_ffa_card_record_is_judged_alone():
    quiet = kit.fixture_record("full_game")
    recs = [kit.dup_record()] + [quiet] * 4
    game = [sent("card", p, P[:5], team_card(r, 4, own_only=True)) for p, r in zip(P, recs)]
    for r in game:
        te._check_card(r["rec"], 4, "ffa")
    out = run(P[:5], game, [listed(DUP, 0), listed(UNDONE, 0)])
    assert found(out) == [(DUP, P[0])]
    (one,) = out["findings"]
    assert (one["own"], one["witnesses"], one["asked"]) == (True, [], [])
    assert one["items"] == [{"show": {"value": 1}, "with": [], "n": 1}]
    # another player's phases are taken out, so the phase measures do not run
    assert [result(out, UNDONE, p) for p in P[:5]] == ["not_run"] * 5
    out = run(P[:5], game, [listed(DUP, 1)])                      # one witness is asked for
    assert out["findings"] == [] and result(out, DUP, P[0]) == "below_need"
    # control: with one other player nothing is taken out and the phases run
    two = [sent("card", p, P[:2], team_card(quiet, 1, own_only=True)) for p in P[:2]]
    out = run(P[:2], two, [listed(UNDONE, 0)])
    assert [result(out, UNDONE, p) for p in P[:2]] == ["none", "none"]


def check_2v2_card_records_confirm_each_other():
    dup = kit.dup_record()
    recs = [dup, kit.mirror(dup), quiet_card(), quiet_card()]
    game = [sent("card", p, P[:4], team_card(r, 3)) for p, r in zip(P, recs)]
    out = run(P[:4], game, [listed(DUP, 1, "2v2")], "2v2", teams=TEAMS)
    assert found(out) == [(DUP, P[0])]
    (one,) = out["findings"]
    assert (one["own"], one["witnesses"], one["asked"]) == (True, [P[1]], [P[1]])
    # a comparison of the two records names the dealer and rests on both
    other = kit.mirror(kit.fixture_record("full_game"))
    game[1] = sent("card", P[1], P[:4], team_card(other, 3))
    out = run(P[:4], game, [listed(PAIRED, 1, "2v2")], "2v2", teams=TEAMS)
    assert found(out) == [(PAIRED, P[0])]
    assert (out["findings"][0]["own"], out["findings"][0]["witnesses"]) == (False, [P[1]])


# -- 4. only a listed rule runs -----------------------------------------------------------------

def check_only_a_listed_rule_runs():
    game = combat_game(P[:5], hits={(P[1], P[0]), (P[2], P[0])}, refused={P[3]})
    assert found(run(P[:5], game, [listed(AIM), listed(REFUSED, 0)])) == [(AIM, P[0]), (REFUSED, P[3])]
    assert found(run(P[:5], game, [listed(AIM)])) == [(AIM, P[0])]
    out = run(P[:5], game, [])
    assert (out["findings"], out["answers"]) == ([], [])
    # a rule listed for the other mode is not listed for this one
    assert run(P[:5], game, [listed(AIM, 1, "2v2")])["answers"] == []


def check_an_entry_that_cannot_run_leaves_a_word():
    game = combat_game(P[:3], hits={(P[1], P[0])})
    bad = [dict(listed(AIM), need=-1), dict(listed(AIM), need=True), dict(listed(AIM), about="x"),
           dict(listed(AIM), kind="seat"), dict(listed(AIM), kind="card"), listed("r0000ffff")]
    for entry in bad:
        out = run(P[:3], game, [entry])
        assert out["answers"] == [] and len(out["faults"]) == 1
        assert out["faults"][0]["word"] in ("rule.entry", "rule.not_in_set")
    out = run(P[:3], game, [listed(RAISES), listed(AIM)])
    assert found(out) == [(AIM, P[0])]
    assert out["counts"]["rule_errors"] == 1 and out["faults"][0]["word"] == "rule.failed"


# -- 5. a finding names its player from the row ----------------------------------------------------

def check_every_row_type_names_its_player():
    assert set(tp.NAMED_BY) == set(rm.COMBAT_SUBJECTS)
    seen = set()
    for pair in (fx.a24_pair(), fx.r_sections_pair(),
                 (_client_record("seat1.rec.txt"), _client_record("seat2.rec.txt"))):
        view = [{"seat": P[0], "other": P[1], "rec": pair[0]},
                {"seat": P[1], "other": P[0], "rec": pair[1]}]
        for subject, _ctx, who in tp._subjects("combat", view, ruleset(), {}):
            seen.add(subject)
            assert who in P[:2], subject
    assert {"combat.top", "combat.cycle", "combat.block", "combat.push", "combat.chain",
            "combat.death", "combat.bounce", "combat.aim", "combat.record"} <= seen


def check_a_bullet_a_seat_measured_is_named_by_its_owner():
    """A record's `p3top` holds the OTHER player's bullets: each seat's record
    names the other player, alone, beside the other record in either order, and
    after the two players have exchanged their seats."""
    def record(speed):
        rec = fx.empty_record()
        rec["p3top"] = [fx.named_row("p3top", pid=3, speed=speed)]
        return rec
    one, two = record(71), record(72)

    def sent_by(seat, other, rec):
        return {"seat": seat, "other": other, "rec": rec}
    for view, want in (
            ([sent_by(P[0], P[1], one)], {71: P[1]}), ([sent_by(P[1], P[0], two)], {72: P[0]}),
            ([sent_by(P[0], P[1], one), sent_by(P[1], P[0], two)], {71: P[1], 72: P[0]}),
            ([sent_by(P[1], P[0], two), sent_by(P[0], P[1], one)], {71: P[1], 72: P[0]}),
            ([sent_by(P[1], P[0], one), sent_by(P[0], P[1], two)], {71: P[0], 72: P[1]})):
        assert {ctx.row["speed"]: who for subject, ctx, who in tp._subjects("combat", view, ruleset(), {})
                if subject == "combat.top"} == want
    # in a game of four the seat that measured the bullet is its owner's witness
    out = run(P[:4], combat_game(P[:4], top={(P[1], P[0]), (P[0], P[2])}), [listed(TOP)])
    assert found(out) == [(TOP, P[0]), (TOP, P[2])] and out["counts"]["unnamed"] == 0
    assert [(f["witnesses"], f["own"]) for f in out["findings"]] == [([P[1]], False), ([P[0]], False)]
    assert [result(out, TOP, p) for p in (P[1], P[3])] == ["not_run"] * 2


def check_a_row_that_names_nobody_is_a_finding_about_nobody():
    # a hand whose dealer the record does not know
    rec = kit.dup_record()
    rec["hd"][0][2] = -1
    out = run(P[:2], [sent("card", P[0], P[:2], team_card(rec, 1))], [listed(DUP, 0, "2v2")], "2v2",
              one_sided=True)
    assert out["findings"] == [] and out["counts"]["unnamed"] == 1


def check_about_partner_names_the_other_player_of_the_pair():
    out = run(P[:2], combat_game(P[:2], hits={(P[1], P[0])}), [listed(AIM, 0, about="partner")])
    assert found(out) == [(AIM, P[1])] and result(out, AIM, P[0]) == "none"


# -- 6. the merge ---------------------------------------------------------------------------------------

def check_asked_witnesses_and_need():
    game = combat_game(P[:5], hits={(P[1], P[0]), (P[2], P[0])})
    out = run(P[:5], game, [listed(AIM, 2)])
    assert found(out) == [(AIM, P[0])]
    (one,) = out["findings"]
    assert (one["asked"], one["witnesses"], one["own"], one["own_asked"]) == (
        P[1:5], P[1:3], False, False)
    assert one["items"] == [{"show": {"value": 50}, "with": P[1:3], "n": 2}]
    assert result(out, AIM, P[1]) == "none"
    out = run(P[:5], game, [listed(AIM, 3)])
    assert out["findings"] == [] and out["counts"]["below_need"] == 1
    assert answer(out, AIM, P[0]) == {"kind": "combat", "rule": AIM, "player": P[0], "asked": P[1:5],
                                      "witnesses": P[1:3], "own": False, "own_asked": False,
                                      "result": "below_need"}


def check_a_players_own_record_is_no_witness():
    game = combat_game(P[:5], refused={P[0]})
    out = run(P[:5], game, [listed(REFUSED, 1)])
    assert out["findings"] == [] and out["counts"]["below_need"] == 1
    out = run(P[:5], game, [listed(REFUSED, 0)])
    (one,) = out["findings"]
    assert (one["player"], one["own"], one["witnesses"], one["asked"]) == (P[0], True, [], [])


def check_a_statement_repeated_in_every_pair_is_still_one_players_own():
    """The block row exists only with both records; the cooldown in it is the
    blocker's own statement, the opening difference needs the other seat."""
    out = run(P[:4], combat_game(P[:4], cool={P[0]}, opened={(P[1], P[0])}),
              [listed(COOL, 0), listed(OPEN, 1)])
    assert found(out) == [(COOL, P[0]), (OPEN, P[0])]
    cool, opened = out["findings"]
    assert (cool["own"], cool["witnesses"], cool["asked"]) == (True, [], [])
    assert (opened["own"], opened["witnesses"], opened["asked"]) == (False, [P[1]], [P[1]])


def check_a_seat_that_fires_alone_at_most_is_turned_round():
    out = run(P[:5], combat_game(P[:5], hits={(P[4], P[n]) for n in range(3)}), [listed(AIM)])
    assert out["findings"] == [] and out["counts"]["turned"] == 3
    assert [result(out, AIM, p) for p in P[:4]] == ["turned", "turned", "turned", "none"]
    assert out["faults"] == [{"word": "seat.turned", "kind": "combat", "rule": AIM, "seat": P[4],
                              "players": P[:3]}]
    # where another seat agrees the finding stands, without the turned seat
    hits = {(P[4], P[n]) for n in range(3)} | {(P[1], P[0])}
    out = run(P[:5], combat_game(P[:5], hits=hits), [listed(AIM)], most=0.5)
    assert found(out) == [(AIM, P[0])]
    (one,) = out["findings"]
    assert (one["witnesses"], one["asked"], one["items"][0]["with"]) == ([P[1]], P[1:4], [P[1]])


def check_two_of_four_is_not_most():
    out = run(P[:5], combat_game(P[:5], hits={(P[4], P[0]), (P[4], P[1])}), [listed(AIM)])
    assert found(out) == [(AIM, P[0]), (AIM, P[1])] and out["faults"] == []


def check_one_player_fired_at_is_never_a_turned_seat():
    out = run(P[:2], combat_game(P[:2], hits={(P[1], P[0])}), [listed(AIM)])
    assert found(out) == [(AIM, P[0])] and out["faults"] == []


# -- 7. sizes, missing and unreadable records ----------------------------------------------------------

def check_two_to_ten_players():
    for n in range(2, 11):
        out = run(P[:n], combat_game(P[:n], hits={(P[1], P[0])}), [listed(AIM)])
        assert found(out) == [(AIM, P[0])] and out["faults"] == []
        assert answer(out, AIM, P[0])["asked"] == P[1:n]
        assert out["records"] == {p: {"card": "missing", "combat": "given"} for p in P[:n]}
    for n in (1, 11):
        out = run(P[:n], [], [listed(AIM)])
        assert (out["answers"], out["faults"]) == ([], [{"word": "players"}])


def check_a_third_mode_is_refused():
    for mode in ("1v2", "1v1", None):
        out = run(P[:3], combat_game(P[:3], hits={(P[1], P[0])}), [listed(AIM, 0, mode)], mode)
        assert (out["findings"], out["answers"], out["faults"]) == ([], [], [{"word": "mode"}])


HITS = {(P[1], P[0]), (P[3], P[0])}


def check_a_missing_record_is_not_a_clean_result():
    game = [r for r in combat_game(P[:5], hits=HITS) if r["seat"] != P[2]]
    out = run(P[:5], game, [listed(AIM)])
    assert {p: s["combat"] for p, s in out["records"].items()} == {
        P[0]: "given", P[1]: "given", P[2]: "missing", P[3]: "given", P[4]: "given"}
    assert result(out, AIM, P[2]) == "not_run" and result(out, AIM, P[4]) == "none"
    assert out["faults"] == [{"word": "pair.left_out", "kind": "combat", "players": sorted([P[2], p]),
                              "why": {P[2]: "missing"}} for p in (P[0], P[1], P[3], P[4])]
    (one,) = out["findings"]
    assert (one["player"], one["asked"]) == (P[0], [P[1], P[3], P[4]])
    # the caller may ask for such a pair to be judged from the one record
    out = run(P[:5], game, [listed(AIM)], one_sided=True)
    assert result(out, AIM, P[2]) == "none"
    assert answer(out, AIM, P[2])["asked"] == [P[0], P[1], P[3], P[4]]
    assert {f["word"] for f in out["faults"]} == {"pair.one_sided"}
    assert out["records"][P[2]]["combat"] == "missing"


def check_the_records_are_reported_with_no_rule_listed():
    game = combat_game(P[:3])[:2]
    out = run(P[:3], game + [dict(game[0], kind="seat")], [])
    assert out["records"] == {P[0]: {"card": "missing", "combat": "given"},
                              P[1]: {"card": "missing", "combat": "given"},
                              P[2]: {"card": "missing", "combat": "missing"}}


def check_a_missing_record_is_a_count_with_its_possible_causes():
    game = [r for r in combat_game(P[:5]) if r["seat"] in (P[0], P[1])]
    out = run(P[:5], game, [listed(AIM, 0)], one_sided=True,
              absent={P[2]: {"combat": "not_attached"}, P[3]: {"combat": "not_recording"},
                      P[0]: {"combat": "left_early"}})         # P0's record is here: not missing
    combat = [m for m in out["missing"] if m["kind"] == "combat"]
    assert combat == [
        {"kind": "combat", "player": P[2], "cause": "not_attached", "possible": ["not_attached"]},
        {"kind": "combat", "player": P[3], "cause": "not_recording", "possible": ["not_recording"]},
        {"kind": "combat", "player": P[4], "cause": "not_known",
         "possible": ["never_sent", "lost", "not_attached", "not_recording"]}]
    assert out["counts"]["missing"] == {
        "card": {"not_known": 5}, "combat": {"not_attached": 1, "not_recording": 1, "not_known": 1}}
    assert out["findings"] == []                         # not even with no witness asked for
    # a cause the stored data cannot show is not taken from the caller
    for word in ("never_sent", "lost", 5, ["x"]):
        out = built(run, P[:5], game, [listed(AIM)], absent={P[4]: {"combat": word}})
        assert out["counts"]["missing"]["combat"] == {"not_known": 3}
        assert {"word": "absent.entry", "kind": "combat", "player": P[4]} in out["faults"]


def check_an_unreadable_record_leaves_out_its_own_pairs_only():
    good = combat_game(P[:5], hits=HITS)
    whole = good[2]["rec"]
    shapes = [None, {}, [], 7, "x", {"s": {}, "o": []}, dict(whole, o=whole["o"][:3]),
              dict(whole, o=[None] * 4), dict(whole, s=dict(whole["s"], b5_tot_s=[0])),
              dict(whole, s=dict(whole["s"], consts="1"))]
    for bad in shapes:
        game = good[:2] + [dict(good[2], rec=bad)] + good[3:]
        out = built(run, P[:5], game, [listed(AIM)])
        assert out["records"][P[2]]["combat"] == "malformed"
        assert [f["why"] for f in out["faults"]] == [{P[2]: "malformed"}] * 4
        (one,) = out["findings"]
        assert (one["player"], one["witnesses"], one["asked"]) == (P[0], [P[1], P[3]], [P[1], P[3], P[4]])
    # one unreadable part: that pair only
    parts = list(whole["o"])
    parts[1] = {}
    out = built(run, P[:5], good[:2] + [dict(good[2], rec=dict(whole, o=parts))] + good[3:], [listed(AIM)])
    assert [f["players"] for f in out["faults"]] == [[P[1], P[2]]]
    assert out["records"][P[2]]["combat"] == "malformed"
    assert answer(out, AIM, P[0])["asked"] == P[1:5]
    # entries that are no record at all, and one of a player outside the game
    junk = [None, 5, {}, {"kind": "combat"}, dict(good[0], seat=P[9])]
    out = built(run, P[:5], good + junk, [listed(AIM)])
    assert found(out) == [(AIM, P[0])]
    assert sorted(f["word"] for f in out["faults"]) == ["record.player"] + ["record.unreadable"] * 4


def check_a_record_sent_twice_is_not_read():
    good = combat_game(P[:3], hits={(P[1], P[0]), (P[2], P[0])})
    out = run(P[:3], good + [good[1]], [listed(AIM)])
    assert out["records"][P[1]]["combat"] == "twice"
    assert answer(out, AIM, P[0])["witnesses"] == [P[2]]


def check_a_slot_that_is_no_player_of_the_game_is_not_judged():
    game = combat_game(P[:4], hits={(P[1], P[0]), (P[2], P[0])})
    game[1]["others"][0] = None                                     # P1's slot for P0
    out = run(P[:4], game, [listed(AIM)])
    assert answer(out, AIM, P[0])["witnesses"] == [P[2]]
    assert out["records"][P[1]]["combat"] == "given"
    assert [f["why"] for f in out["faults"]] == [{P[1]: "no_slot"}]


# -- 8. the output is plain, finite and stable ---------------------------------------------------------------

def check_the_output_is_plain_data_and_finite():
    out = run(P[:3], combat_game(P[:3], hits={(P[1], P[0])}), [listed(NAN)])
    assert out["findings"][0]["items"] == [{"show": {"value": None}, "with": [P[1]], "n": 1}]
    text = json.dumps(out)
    assert "NaN" not in text and "Infinity" not in text and json.loads(text) == out
    assert tp._plain({"a": (float("inf"), {2, 1}), 3: 1.5}) == {"a": [None, [1, 2]], "3": 1.5}


def check_the_order_of_the_input_does_not_matter():
    game = combat_game(P[:5], hits=HITS | {(P[3], P[1])}, refused={P[2]})
    rules = [listed(AIM), listed(REFUSED, 0)]
    first = run(P[:5], game, rules)
    assert len(first["findings"]) == 3
    again = run(P[4::-1], [turned_keys(r) for r in reversed(game)], rules[::-1])
    assert json.dumps(again) == json.dumps(first)


def check_the_input_is_not_written():
    game = _third_hand_game() + combat_game(P[:4], hits={(P[2], P[0])})
    before = copy.deepcopy(game)
    run(P[:4], game, [listed(DUP, 0, "2v2"), listed(AIM, 1, "2v2")], "2v2", teams=TEAMS)
    assert game == before


CHECKS = {name[len("check_"):]: fn for name, fn in list(globals().items())
          if name.startswith("check_")}


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_pairs(name):
    CHECKS[name]()


# -- the mutants: (name, the rule's text, what replaces it, the check that must fail) ----------------------------

MUTANTS = [
    ("omit-self-only", "s[key][name] + o[key][name]", "s[key][name]", "a_combat_record_comes_back"),
    ("held-omit-lost", "0 if slot is None else omit[\"held0\"][slot]", "0", "a_card_record_comes_back"),
    ("bounce-not-counted", "out[\"omit\"][\"bsel\"] += 1", "pass",
     "a_third_players_combat_row_is_counted"),
    ("death-not-counted", "out[\"omit\"][key] += 1", "pass", "a_third_players_combat_row_is_counted"),
    ("nearest-other-kept", "if k != 1 and target != 1:", "if False:",
     "a_third_players_combat_row_is_counted"),
    ("hand-not-counted", "omit[key] += 0 if key in uncounted else 1", "pass",
     "a_third_players_hand_makes_the_hand_measures_not_run"),
    ("uncounted-ignored", "omit[key] += 0 if key in uncounted else 1", "omit[key] += 1",
     "a_list_named_uncounted_is_removed_and_not_counted"),
    ("teammates-paired", " and teams[a] != teams[b]", "", "teammates_are_no_combat_pair"),
    ("ffa-cards-paired", "if kind == \"card\" and mode == \"ffa\":", "if False:",
     "an_ffa_card_record_is_judged_alone"),
    ("2v2-cards-alone", "if kind == \"card\" and mode == \"ffa\":", "if kind == \"card\":",
     "2v2_card_records_confirm_each_other"),
    ("every-rule-runs", "return {kind: sorted(rows, key=lambda row: row[0].id) for kind, rows in by_kind.items()}",
     "return {kind: [(r, \"owner\", 0) for r in rs.rules if r.scope == kind] for kind in KINDS}",
     "only_a_listed_rule_runs"),
    ("other-mode-runs", "if entry.get(\"mode\") != mode:", "if False:", "only_a_listed_rule_runs"),
    ("top-names-the-measurer", "\"combat.top\": \"subject\"", "\"combat.top\": \"measuring_seat\"",
     "a_bullet_a_seat_measured_is_named_by_its_owner"),
    ("top-names-nobody", "\"combat.top\": \"subject\"", "\"combat.top\": None",
     "a_bullet_a_seat_measured_is_named_by_its_owner"),
    ("nobody-not-counted", "out[\"counts\"][\"unnamed\"] += whole[rule.id].get(None, nothing)[1]", "pass",
     "a_row_that_names_nobody_is_a_finding_about_nobody"),
    ("partner-ignored", "if about == \"partner\":", "if False:",
     "about_partner_names_the_other_player_of_the_pair"),
    ("need-ignored", "len(answer[\"witnesses\"]) >= need", "True", "asked_witnesses_and_need"),
    ("own-is-a-witness", "cell[\"own\"] |= own[1] > 0", "cell[\"witnesses\"].add(x)",
     "a_players_own_record_is_no_witness"),
    ("sides-not-asked", "if rule.subject in TWO_RECORD_ROWS:", "if False:",
     "a_statement_repeated_in_every_pair_is_still_one_players_own"),
    ("never-turned", "if len(alone) >= TURNED_LEAST and len(alone) >= most * len(asked):", "if False:",
     "a_seat_that_fires_alone_at_most_is_turned_round"),
    ("most-ignored", " and len(alone) >= most * len(asked):", ":", "two_of_four_is_not_most"),
    ("turned-at-one", "TURNED_LEAST = 2", "TURNED_LEAST = 1",
     "one_player_fired_at_is_never_a_turned_seat"),
    ("nine-at-most", "PLAYERS_MAX = te.OTHERS_MAX + 1", "PLAYERS_MAX = te.OTHERS_MAX",
     "two_to_ten_players"),
    ("any-mode", "if mode not in MODES:", "if False:", "a_third_mode_is_refused"),
    ("missing-reads-clean", "\"result\": \"not_run\"}", "\"result\": \"none\"}",
     "a_missing_record_is_not_a_clean_result"),
    ("missing-cause-dropped", "absent.get(p, {}).get(kind, \"not_known\")", "\"not_known\"",
     "a_missing_record_is_a_count_with_its_possible_causes"),
    ("any-cause-taken", "known = isinstance(said, str) and said in ABSENT", "known = True",
     "a_missing_record_is_a_count_with_its_possible_causes"),
    ("given-counted-missing", "if out[\"records\"][p][kind] != \"missing\":", "if False:",
     "a_missing_record_is_a_count_with_its_possible_causes"),
    ("one-sided-always", "judged = bool(built) and one_sided", "judged = bool(built)",
     "a_missing_record_is_not_a_clean_result"),
    ("malformed-reads-given", "state[seat][kind] = \"malformed\"", "state[seat][kind] = \"given\"",
     "an_unreadable_record_leaves_out_its_own_pairs_only"),
    ("second-record-ignored", "state[seat][kind] = \"twice\"\n            taken.pop((kind, seat), None)",
     "pass", "a_record_sent_twice_is_not_read"),
    ("not-finite-kept", "return v if math.isfinite(v) else None", "return v",
     "the_output_is_plain_data_and_finite"),
    ("input-order-kept", "players = sorted({str(p) for p in players})",
     "players = list(dict.fromkeys(str(p) for p in players))",
     "the_order_of_the_input_does_not_matter"),
    ("a-row-type-unnamed", "\"combat.regen\": \"owner\", ", "",
     "every_row_type_names_its_player"),
    ("wrong-slot-read", "return None, \"no_slot\"", "slot = 1",
     "a_slot_that_is_no_player_of_the_game_is_not_judged"),
    ("input-written", "omit = out[\"omit\"] = {name: rec[\"omit\"][name] for name in cm.W[\"omit_keys\"]}",
     "omit = out[\"omit\"] = rec[\"omit\"]", "the_input_is_not_written"),
    ("entry-not-checked", "need < 0 or ", "", "an_entry_that_cannot_run_leaves_a_word"),
    ("records-only-with-rules", "_take_records(records, out)\n    if", "_take_records(records if rules else [], out)\n    if",
     "the_records_are_reported_with_no_rule_listed"),
]


@pytest.mark.parametrize("name,old,new,check", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_mutant_is_caught(monkeypatch, name, old, new, check):
    with open(SOURCE, encoding="utf-8") as f:
        source = f.read()
    assert source.count(old) == 1, "the mutant's text is not in the module exactly once"
    CHECKS[check]()                                                  # green on the module itself
    mutant = types.ModuleType("team_pairs_mutant")
    exec(compile(source.replace(old, new), "team_pairs_mutant.py", "exec", dont_inherit=True),
         mutant.__dict__)
    monkeypatch.setattr(sys.modules[__name__], "tp", mutant)
    with pytest.raises(AssertionError):
        CHECKS[check]()
