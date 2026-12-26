"""Whom a finding is about, in the four lanes judged by the game, without a
database: the word beside each item, the answer about the player an earlier
finding names, and the item that stays when only the other player is found.
Rules, levels, seats and numbers are MADE UP.

Each lane answers two values, one about the lower id and one about the higher:
HIGH fires, FINE does not, None is not known."""

import json
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_revision_kit as k  # noqa: E402
import card_measures as cm  # noqa: E402
import combat_measures as cbm  # noqa: E402
import identity_clock_fixtures as ix  # noqa: E402
import identity_clock_measures as icm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence as se  # noqa: E402
import test_no_answer_unit as nu  # noqa: E402

LEVEL, FINE = 777, 1
HIGH = LEVEL + 1
ID_PUBD, ID_DECD = "r0000e701", "r0000e702"            # about the other seat; about the seat itself
ID_RPC, ID_FILES = "r0000e703", "r0000e704"            # the same two in the identity lane
RULE = {"seat": ID_PUBD, "identity": ID_RPC, "combat": nu.ID_AIM, "card": k.ID_DUP}
LANES = tuple(sorted(RULE))
REGS = {"release": {}, "game_files": set()}
NOTE = ("One or more items are kept from an earlier judging: this time the check could not be answered for "
        "every part of the game or day that may be about the player they name.")
CUT = "The list was cut: items left out may be about the other player."
LOWER, HIGHER = "1000000000000011", "1000000000000012"      # the pair's Steam ids, the lower player id's first
NOBODY = "(about both players, or not known which) "


# -- the made-up rules and the four judgings ---------------------------------------------------------

def _rule(rid, scope, subject, name, level=LEVEL):
    return {"id": rid, "scope": scope, "subject": subject, "effect": "flag", "post": False, "post_since": None,
            "when": tk.cmp(tk.M(name), "gt", tk.V(level)), "show": [["n", name]], "line": "synthetic {n}"}


def whom_doc():
    doc = nu.aim_doc()
    doc["rules"] += [_rule(ID_PUBD, "game", "seat", "seat.published_hits"),
                     _rule(ID_DECD, "game", "seat", "seat.decided_hits"),
                     _rule(ID_RPC, "identity", "ic.seat", "ic.seat.rpc_total"),
                     _rule(ID_FILES, "identity", "ic.seat", "ic.seat.gdig_not_ok", 1)]
    return doc


def seat_payload(about_other):
    """A record that says this of the other seat's published hits."""
    return tk.rec(other_pub=None if about_other is None else [60, 45, 100, about_other, 30, 25])


def identity_payload(about_other):
    """A record that counted this many calls from the other seat."""
    return ix.base_record(rpc_o=None if about_other is None else [["RPCA_Fire", about_other]])


def identity_views(lo, hi):
    return [{"seat": "A", "other": "B", "rec": identity_payload(hi)},
            {"seat": "B", "other": "A", "rec": identity_payload(lo)}]


def whom_cases():
    reg = {"release": [], "game_files": []}
    return tk.quiet_cases() + [
        {"combat": nu.aim_records(HIGH, 0), "fire": [nu.ID_AIM]},
        {"identity": identity_views(FINE, FINE), "registries": reg, "fire": []},
        {"identity": identity_views(HIGH, FINE), "registries": reg, "fire": [ID_RPC]}]


def card_record(lo, hi):
    """The full game as the lower id recorded it (hands: own, other's, other's,
    own): a repeated slot in a player's first hand for HIGH, an unnamed one in
    their other hand for None."""
    rec = k.on_census(k.fixture_record("full_game"), k.fixture_census("full_game"))
    for v, first, other, slots in ((lo, 0, 3, [0, 1, 2, 3, 0]), (hi, 1, 2, [5, 6, 7, 5, 9])):
        if v is None:
            rec["hd"][other][6][4] = -1
        elif v > LEVEL:
            rec["hd"][first][6] = slots
    return rec


def card_rows(*records):
    """The card subjects of one game's records, each (seat, other, record)."""
    return cm.card_subjects(k.view(list(records), [k.fixture_census("full_game")]))


def cond(*names):
    """A loaded comparison over these measures."""
    return ("op", None, [("m", types.SimpleNamespace(name=n)) for n in names] + [("v", 1)])


def check(scope, subject, when):
    """A loaded check of one lane with this condition."""
    return types.SimpleNamespace(scope=scope, subject=subject, when=when, sitting=None)


@pytest.fixture(scope="module")
def judge(tmp_path_factory):
    """judge(lane, about lower, about higher) -> what one judging gave."""
    tmp = tmp_path_factory.mktemp("whom")
    store, rev = tk.build_revision(tmp, whom_doc(), whom_cases(), name="whom")
    games = rr.load_dir(os.path.join(store, "rules-" + rev))
    cards = k.load(*k.build_card_revision(tmp)).ruleset

    def seat(rs, lo, hi, tally):
        records = tk.game(seat_payload(hi), dict(seat_payload(lo), rounds=[3, 5]))
        args = records, tk.MATCH, tk.registry_of(records)
        return rs.evaluate_game(*args, None, tally), lambda: se._game_rows(rs, *args)

    def identity(rs, lo, hi, tally):
        views = identity_views(lo, hi)
        return rs.evaluate_identity(views, REGS, None, tally), lambda: icm.icm_subjects(views, REGS)

    def combat(rs, lo, hi, tally):
        records = nu.aim_records(lo, hi)
        return rs.evaluate_combat(records, None, tally), lambda: cbm.combat_subjects(cbm.pair_view(records))

    def card(rs, lo, hi, tally):
        # each player's own record says it of their own hands; the other one shows nothing
        subjects = card_rows(("a", "b", card_record(lo, FINE)), ("b", "a", k.mirror(card_record(FINE, hi))))
        rows = {ctx.i: ctx for ctxs in subjects.values() for ctx in ctxs}
        found, _notes, fired, errors = rs.evaluate_card(subjects, None, tally)
        return ([(rule, {"items": [it for _k, it in items],
                         "subject_is_lo": [rr.row_side(rule, rows[key]) for key, _it in items]})
                 for rule, items in found], fired, errors), lambda: subjects
    ways = {"seat": seat, "identity": identity, "combat": combat, "card": card}

    def go(lane, lo, hi):
        rs, tally = cards if lane == "card" else games, {}
        (findings, _fired, errors), build = ways[lane](rs, lo, hi, tally)
        assert errors == 0
        found = {rule.id: det for rule, det in findings}
        return types.SimpleNamespace(rs=rs, tally=tally, found=found, det=found.get(RULE[lane]),
                                     rule=rs.rule(RULE[lane]), rows_of=se.row_reader(rs, build))
    return go


# -- the tables ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("module", (rm, cm, icm))
def test_a_table_names_only_measures_of_its_lane_and_only_the_three_words(module):
    known = set(rm.REGISTRY) | {n for names in cm.MEASURES.values() for n in names}
    assert set(module.MEASURE_ABOUT) - known == set()
    assert set(module.MEASURE_ABOUT.values()) <= {"row", "other", "none"}
    assert len(module.MEASURE_ABOUT) > 9


@pytest.mark.parametrize("module,word,names", [
    (cm, "open", "b4.hand.n_exp b4.ph.dvp b4.pick.who b4.hand.unres"),
    (cm, "row", "b4.hand.size b4.hand.notpool b4.hand.w0 b4.hand.heldrej b4.hand.spx b4.hand.spo b4.hand.dup "
                "b4.pick.out b4.pick.slot b4.rec.unreg"),
    (icm, "open", "ic.seat.fit_photon_ppm ic.seat.fit_photon_err_ppm ic.seat.tdg_unexplained_share "
                  "ic.seat.cad_step_ratio ic.seat.cad_step_bucket ic.seat.chain_other_game_ppm "
                  "ic.point.seen_gap_max ic.point.seen_n_pk ic.point.seen_dist_start ic.point.seen_aim_first "
                  "ic.point.seen_move_first ic.point.input_after_inpos ic.point.move_after_inpos"),
    (icm, "none", "ic.seat.tdg_n ic.seat.fit_sw_points ic.seat.fit_unity_span_ms ic.seat.fit_photon_points"),
    (icm, "row", "ic.seat.fit_sw_ppm ic.seat.fit_unity_err_ppm ic.point.own_rel ic.point.seen_pub_fps "
                 "ic.point.seen_td_max ic.point.seen_td_sat ic.point.seen_in_first ic.point.seen_shot_first"),
    (icm, "other", "ic.seat.rpc_names ic.seat.rpc_total ic.seat.tdg_sat"),
    (rm, "open", "seat.cadence_interval_median seat.blocks_case_b seat.blocks_case_a_late seat.observed_hits"),
    (rm, "none", "seat.index seat.record_conflict match.refused_figures"),
    (rm, "other", "seat.blocks_case_c seat.shooter_block_faults seat.published_hits seat.published_fps")])
def test_the_word_of_a_measure(module, word, names):
    known = set(rm.REGISTRY) | {n for ns in cm.MEASURES.values() for n in ns}
    assert set(names.split()) <= known                       # control: no name is misspelt
    assert {n: module.MEASURE_ABOUT.get(n, "open") for n in names.split()} == dict.fromkeys(names.split(), word)


def test_a_relayed_measure_is_one_that_names_a_player():
    for module in (rm, icm):
        assert module.RELAYED and {module.MEASURE_ABOUT.get(n) for n in module.RELAYED} <= {"row", "other"}


OWN, SEEN, MADE, OPEN = cond("x.own"), cond("x.seen"), cond("x.made"), cond("x.unlisted")


@pytest.mark.parametrize("when,about", [
    (OWN, "row"), (SEEN, "other"), (MADE, "none"), (OPEN, "open"), (cond(), "none"),
    (cond("x.own", "x.made"), "row"), (cond("x.own", "x.seen"), "open"), (cond("x.own", "x.unlisted"), "open"),
    (("all", [OWN, MADE]), "row"), (("all", [OWN, SEEN]), "open"), (("all", [OWN, OPEN]), "open"),
    (("any", [OWN, OWN]), "row"), (("any", [OWN, SEEN]), "open"), (("any", [OWN, MADE]), "open"),
    (("any", [MADE, MADE]), "none"), (("not", SEEN), "other"), (("not", MADE), "none"),
    # not any: every part must be false, so one that names nobody is passed over; not all: any one of them is enough
    (("not", ("any", [OWN, MADE])), "row"), (("not", ("all", [OWN, MADE])), "open"),
    (("not", ("all", [OWN, OWN])), "row"), (("not", ("all", [OWN, SEEN])), "open"),
    (("not", ("not", ("all", [OWN, MADE]))), "row"), (("not", ("not", ("any", [OWN, MADE]))), "open"),
    (("any", [("not", ("any", [OWN, MADE])), OWN]), "row"), (("all", [OWN, ("not", ("all", [OWN, MADE]))]), "open"),
    (("all", [OWN, ("any", [OWN, MADE])]), "open"), (("all", [("any", [MADE, MADE]), SEEN]), "other"),
    (("any", [("all", [OWN, MADE]), OWN]), "row")])
def test_a_condition_names_a_player_only_where_every_part_says_the_same_one(when, about):
    words = {"x.own": "row", "x.seen": "other", "x.made": "none"}
    assert rr._about(when, lambda name: words.get(name, "open"), False) == about


def test_an_arm_that_names_nobody_opens_an_any_in_every_lane():
    """One row about each player in each lane."""
    records = nu.aim_records(FINE, FINE)
    seats = tk.game()
    views = identity_views(FINE, FINE)
    rows = {
        "combat": cbm.combat_subjects(cbm.pair_view(records))["combat.record"],
        "game": se._game_rows(types.SimpleNamespace(params={}), seats, tk.MATCH, set())["seat"],
        "identity": icm.icm_subjects(views, REGS)["ic.seat"],
        "card": card_rows(("a", "b", card_record(FINE, FINE)),
                          ("b", "a", k.mirror(card_record(FINE, FINE))))["card.record"]}
    about, nobody = {
        "combat": "rec.a1sum.a1s.size", "game": "seat.decided_hits", "identity": "ic.seat.gdig_not_ok",
        "card": "b4.rec.unreg"}, {"combat": "rec.caps", "game": "seat.record_conflict",
                                  "identity": "ic.seat.record_conflict", "card": "b4.rec.conflict"}
    for scope, ctxs in rows.items():
        arms = [cond(about[scope]), cond(nobody[scope])]
        got = {how: {rr.row_side(check(scope, "combat.record", (how, arms)), ctx) for ctx in ctxs}
               for how in ("all", "any")}
        assert len(ctxs) == 2 and got == {"all": {True, False}, "any": {None}}, scope


# -- (a) each item says whom it is about --------------------------------------------------------------

@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("lo,hi,sides", [(HIGH, FINE, [True]), (FINE, HIGH, [False]), (HIGH, HIGH, [False, True]),
                                         (HIGH, None, [True]), (None, HIGH, [False])])
def test_each_item_of_a_finding_says_which_player_it_is_about(judge, lane, lo, hi, sides):
    det = judge(lane, lo, hi).det
    assert sorted(det["subject_is_lo"]) == sides and len(det["items"]) == len(sides)
    assert se.whom_named(det) == set(sides)


def test_a_figure_about_the_seat_itself_names_the_seat_of_its_record(judge):
    records = tk.game(tk.rec(dec=[HIGH, 2]))
    found, _f, errors = judge("seat", FINE, FINE).rs.evaluate_game(records, tk.MATCH, tk.registry_of(records))
    det = {rule.id: d for rule, d in found}
    assert errors == 0 and det[ID_DECD]["subject_is_lo"] == [True]
    # the gap rule sets one seat's figure against the other's: about the pair
    assert det[tk.ID_GAP]["subject_is_lo"] == [None] and se.whom_named(det[tk.ID_GAP]) is None
    views = identity_views(FINE, FINE)
    views[1]["rec"]["gdig"] = [[0, "", 1, 0], [1, "", 1, 0]]
    found, _f, errors = judge("identity", FINE, FINE).rs.evaluate_identity(views, REGS)
    assert errors == 0 and [(rule.id, d["subject_is_lo"]) for rule, d in found] == [(ID_FILES, [False])]


def test_a_point_row_is_about_the_player_who_stood_there():
    """With one record there are rows of its own points, and rows of what it saw
    of the other seat's points: those are about the other seat."""
    for seat, other, own in (("A", "B", True), ("B", "A", False)):
        rows = icm.icm_subjects([{"seat": seat, "other": other, "rec": ix.base_record()}], REGS)
        assert {(r.i[0], r.is_lo) for r in rows["ic.point"]} == {("point", own), ("about_other", not own)}
        assert [r.is_lo for r in rows["ic.seat"]] == [own]
    both = icm.icm_subjects(identity_views(FINE, FINE), REGS)
    assert {(r.seat, r.is_lo) for r in both["ic.point"] + both["ic.seat"]} == {(0, True), (1, False)}


@pytest.mark.parametrize("seat,other,own", [("a", "b", True), ("b", "a", False)])
def test_a_card_row_is_about_whose_own_hand_phase_or_record_it_is(seat, other, own):
    rec = card_record(FINE, FINE)
    assert [(e[2], e[11]) for e in rec["hd"]] == [(0, 1), (1, 1), (1, 1), (0, 1)]    # control: whose hands, who sent them
    subjects = card_rows((seat, other, rec))
    assert [c.is_lo for c in subjects["card.hand"]] == [own, None, None, own]
    assert [c.is_lo for c in subjects["card.phase"]] == [own if e[1] == 0 else not own for e in rec["ph"]]
    assert {e[1] for e in rec["ph"]} == {0, 1}                       # control: phases of both players
    assert [c.is_lo for c in subjects["card.record"]] == [own]
    rec["ph"][0][1] = -1                                             # the record does not say whose phase it was
    assert card_rows((seat, other, rec))["card.phase"][0].is_lo is None


SIZE = check("card", "card.hand", cond("b4.hand.size"))


@pytest.mark.parametrize("own_slots,sizes", [(6, [0, 1, 1, 0]), (5, [1, 1, 1, 0])], ids=("own hands whole", "one short"))
def test_a_recorder_of_six_slots_does_not_name_an_opponent_of_five(own_slots, sizes):
    """Every hand is held against the recorder's own slot count, so the other
    player's hands of five differ from it in every deal."""
    rec = card_record(FINE, FINE)
    rec["ns"] = 6
    for j, more in ((0, 5), (3, 0)):
        if j == 3 or own_slots == 6:
            rec["hd"][j][5], rec["hd"][j][7] = 6, 6
            rec["hd"][j][6] = rec["hd"][j][6] + [more]
    rows = card_rows(("a", "b", rec))["card.hand"]
    assert [ctx.row["b4.hand.size"] for ctx in rows] == sizes
    assert [rr.row_side(SIZE, ctx) for ctx in rows] == [True, None, None, True]


@pytest.mark.parametrize("sent,side", [(1, True), (0, None), (-1, None)], ids=("the player", "somebody else", "not known"))
def test_a_deal_another_actor_sent_does_not_name_the_player_whose_phase_it_was(sent, side):
    """A deal opened after the last pick closes with no card in the phase's hands."""
    rec = card_record(FINE, FINE)
    rec["hd"].append([3, 1, 0, -1, 2, 0, [], 0, [], -2, -1, sent, 0, -1, -1, 0, 0, -1])
    rec["ph"][3][5] = 2
    subjects = card_rows(("a", "b", rec))
    late, phase = subjects["card.hand"][-1], subjects["card.phase"][-1]
    assert (late.row["b4.hand.size"], phase.row["b4.ph.dvp"]) == (1, 1)            # control: both values move
    assert rr.row_side(SIZE, late) is side
    assert phase.is_lo is True and rr.row_side(check("card", "card.phase", cond("b4.ph.dvp")), phase) is None


def test_a_card_check_about_the_pair_names_nobody(judge):
    rec = card_record(FINE, FINE)
    subjects = card_rows(("a", "b", rec), ("b", "a", k.mirror(rec)))
    rs = judge("card", FINE, FINE).rs
    for rid in (k.ID_PICKER, k.ID_PAIR, k.ID_SC):
        rule = rs.rule(rid)
        rows = subjects[rule.subject]
        assert rows and {rr.row_side(rule, ctx) for ctx in rows} == {None}, rid
    # control: whose hand it is, each in the player's own record
    assert [rr.row_side(rs.rule(k.ID_DUP), ctx) for ctx in subjects["card.hand"]] == [
        True, None, None, True, None, False, False, None]


# -- (a) the answer about the player a stored finding names ------------------------------------------------

def _stored(sides, word=True):
    items = [{"n": 900 + j} for j in range(len(sides))]
    return {"items": items, "subject_is_lo": list(sides)} if word else {"items": items}


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("lo,hi", [(FINE, FINE), (FINE, None), (None, FINE), (None, None)])
def test_a_flag_is_answered_for_when_the_player_it_names_was(judge, lane, lo, hi):
    got = judge(lane, lo, hi)
    assert got.det is None
    rid = RULE[lane]
    for details, answered in ((_stored([True]), lo is not None), (_stored([False]), hi is not None),
                              (_stored([True, False]), None not in (lo, hi)),
                              (_stored([None]), None not in (lo, hi)),          # about the pair
                              (_stored([True], word=False), None not in (lo, hi))):   # an older finding
        for flag, want in (("made-up flag", answered), (None, None not in (lo, hi))):
            judged = se.judged_rules(got.rs, [rid], got.tally, {rid: (json.dumps(details), flag)}, set(), got.rows_of)
            assert judged == ([rid] if want else []), (details, flag)


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("lo,hi", [(FINE, FINE), (FINE, None), (None, FINE), (None, None)])
def test_each_player_of_a_flagged_finding_is_answered_for_by_themselves(judge, lane, lo, hi):
    """Beside the rules answered for altogether: the players an item names whose every row was answered."""
    got = judge(lane, lo, hi)
    rid, known = RULE[lane], {side for side, value in ((True, lo), (False, hi)) if value is not None}

    def sides(details, flag="made-up flag", produced=(), judged=()):
        return se.judged_sides(got.rs, [rid], {rid: (json.dumps(details), flag)}, set(produced), judged, got.rows_of)
    assert got.det is None                                           # control: this judging finds nobody
    for named in ([True, False], [True], [False], [True, None], [False, None], [None]):
        want = known & set(named)
        assert sides(_stored(named)) == ({rid: want} if want else {}), named
    both = _stored([True, False])
    assert sides(both, flag=None) == sides(both, produced=[rid]) == sides(both, judged=[rid]) == {}
    assert sides(_stored([True, False], word=False)) == {}           # an older finding names nobody


def test_a_player_without_a_row_is_not_answered_for(judge):
    """One record alone answers its one row, which is about the other seat."""
    rs = judge("seat", FINE, FINE).rs
    records, tally = tk.game(seat_payload(FINE), one_sided=True), {}
    rs.evaluate_game(records, tk.MATCH, tk.registry_of(records), None, tally)
    assert se.answered_rules(tally, [ID_PUBD]) == [ID_PUBD]
    rows_of = se.row_reader(rs, lambda: se._game_rows(rs, records, tk.MATCH, tk.registry_of(records)))
    assert [se.judged_rules(rs, [ID_PUBD], tally, {ID_PUBD: (_stored([side]), "made-up flag")}, set(), rows_of)
            for side in (True, False)] == [[], [ID_PUBD]]


# -- (b) the item of the player who was not answered stays --------------------------------------------------

@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("named", (True, False), ids=("lower id", "higher id"))
def test_the_item_of_one_player_stays_while_only_the_other_is_found(judge, lane, named):
    def later(own):
        got = judge(lane, *((own, HIGH) if named else (HIGH, own)))
        assert got.det["subject_is_lo"] == [not named]             # control: found for the other player alone
        return got, lambda details, rev="one rule set", missed=(): se.with_unanswered_rows(
            {RULE[lane]: (json.dumps(details), None, "one rule set", missed)}, got.rule, got.det, got.rows_of, rev)
    got, kept = later(None)
    out = kept(_stored([named]))
    assert out["items"] == got.det["items"] + [{"n": 900}] and out["kept"] == [False, True]
    assert out["subject_is_lo"] == [not named, named] and out["notes"] == [NOTE]
    assert kept(_stored([named]), "another") == got.det            # what another rule set said does not stay
    assert kept(_stored([named]), missed={named}) == got.det       # judged by this one since, and not found
    assert kept(_stored([named]), missed={not named}) == out       # that was said of the other player
    assert kept(_stored([named], word=False)) == got.det           # an older finding: replaced, as before
    assert kept(_stored([None])) == got.det
    assert kept(_stored([not named])) == got.det
    got, kept = later(FINE)
    assert kept(_stored([named])) == got.det                       # answered, and not found: it goes
    assert se.with_unanswered_rows({}, got.rule, got.det, got.rows_of, "one rule set") == got.det


def _never(_side):
    return False


def test_kept_items_keep_their_words_and_a_second_judging_adds_nothing():
    was = {"items": [{"n": 1}, {"n": 2}], "subject_is_lo": [False, True], "at_least": [[], ["n"]],
           "relayed": [False, True], "notes": ["old"]}
    det = {"items": [{"n": 5}], "subject_is_lo": [False], "notes": ["made-up note"]}
    out = se.with_unanswered(was, det, _never, True)
    assert out == {"items": [{"n": 5}, {"n": 2}], "subject_is_lo": [False, True], "at_least": [[], ["n"]],
                   "relayed": [False, True], "kept": [False, True], "notes": ["made-up note", NOTE]}
    assert se.with_unanswered(out, det, _never, True) == out
    assert se.with_unanswered(out, det, lambda side: side is True, True) == det
    assert se.with_unanswered(was, det, _never, False) == det
    assert det == {"items": [{"n": 5}], "subject_is_lo": [False], "notes": ["made-up note"]}


def test_the_new_items_marks_stay_beside_them():
    det = {"items": [{"n": 5}], "subject_is_lo": [False], "at_least": [["n"]]}
    out = se.with_unanswered(_stored([True]), dict(det, relayed=[True]), _never, True)
    assert out["at_least"] == [["n"], []] and out["relayed"] == [True, False]


def test_a_days_finding_keeps_its_words_in_its_items():
    was, det = ({"items": [{"subject_is_lo": side, "n": n}]} for side, n in ((True, 1), (False, 2)))
    assert se.with_unanswered(was, det, _never, True) == {"items": det["items"] + was["items"], "notes": [NOTE],
                                                          "kept": [False, True]}
    assert se.with_unanswered(was, det, _never, False) == det


@pytest.mark.parametrize("sides", [[False], [None], [False, None]])
def test_only_one_rule_sets_items_are_kept_whatever_the_new_ones_name(sides):
    det = _stored(sides)
    for same in (True, False):
        out = se.with_unanswered(_stored([True]), det, _never, same)
        assert out.get("notes") == ([NOTE] if same else None)
        assert out["subject_is_lo"] == sides + ([True] if same else [])
        assert out.get("kept") == ([False] * len(sides) + [True] if same else None)


@pytest.mark.parametrize("own,rev,kept", [(None, "one rule set", True), (None, "another", False),
                                          (FINE, "one rule set", False)],
                         ids=("the same rule set", "another rule set", "the same, and answered for"))
def test_a_repeated_slot_that_both_records_show_keeps_the_other_players_item(judge, own, rev, kept):
    """The higher id's hand repeats a slot in both records; the lower id's record
    shows it as another player's hand, so that item names nobody."""
    rs = judge("card", FINE, FINE).rs
    rule, rec = rs.rule(k.ID_DUP), card_record(own, HIGH)
    subjects = card_rows(("a", "b", rec), ("b", "a", k.mirror(card_record(FINE, HIGH))))
    rows = {ctx.i: ctx for ctxs in subjects.values() for ctx in ctxs}
    found, _notes, _fired, errors = rs.evaluate_card(subjects, None, {})
    (items,) = [items for r, items in found if r.id == k.ID_DUP]
    det = {"items": [it for _k, it in items], "subject_is_lo": [rr.row_side(rule, rows[key]) for key, _it in items]}
    assert errors == 0 and det["subject_is_lo"] == [None, False]                 # control: the nameless copy is there
    out = se.with_unanswered_rows({k.ID_DUP: (_stored([True]), None, "one rule set", ())}, rule, det,
                                  se.row_reader(rs, lambda: subjects), rev)
    assert out["subject_is_lo"] == [None, False] + ([True] if kept else []) and ("notes" in out) is kept


# -- a list that is too long ---------------------------------------------------------------------------

def _long(n, side):
    return {"items": [{"n": j, "text": "x" * 90} for j in range(n)], "subject_is_lo": [side] * n}


def test_a_list_that_was_cut_stays_cut():
    det = {"items": [{"n": 5}], "subject_is_lo": [False]}
    out = se.with_unanswered(dict(_stored([True]), truncated=True), det, _never, True)
    assert out["truncated"] is True and se.whom_named(out) is None


def test_a_cut_takes_the_kept_items_first_and_leaves_their_line():
    det = {"items": [{"n": 5}, {"n": 6}], "subject_is_lo": [False, False]}
    cut = se.with_unanswered(_long(60, True), det, _never, True)
    assert cut["items"][:2] == det["items"] and 2 < len(cut["items"]) < 62
    assert cut["kept"] == [False] * 2 + [True] * (len(cut["items"]) - 2)
    assert cut["subject_is_lo"] == [False] * 2 + [True] * (len(cut["items"]) - 2)
    assert cut["notes"] == [NOTE] and cut["truncated"] is True
    assert len(json.dumps(cut, separators=(",", ":"))) <= 2048 and se.bounded_details(cut) is cut


def test_a_cut_that_takes_every_kept_item_takes_their_line_too():
    det = dict(_long(60, False), notes=["made-up note"])
    cut = se.bounded_details(se.with_unanswered(_stored([True]), det, _never, True))
    assert "kept" not in cut
    assert cut["truncated"] is True and 0 < len(cut["items"]) < 60 and cut["items"] == det["items"][:len(cut["items"])]
    assert cut["notes"] == ["made-up note"] and set(cut["subject_is_lo"]) == {False}


def test_a_cut_finding_keeps_its_notes_unless_they_leave_no_room_for_an_item():
    cut = se.bounded_details(dict(_long(60, True), notes=["made-up note"]))
    assert cut["truncated"] is True and cut["notes"] == ["made-up note"] and cut["items"]
    cut = se.bounded_details(dict(_long(60, True), notes=["y" * 2040]))
    assert cut["truncated"] is True and "notes" not in cut and len(cut["items"]) > 1


# -- what a flag tells its reader ----------------------------------------------------------------------

def test_the_line_of_a_flag_says_that_an_item_was_kept(judge):
    got = judge("seat", None, HIGH)
    det = se.with_unanswered(_stored([True]), got.det, _never, True)
    out = se.review_flag_payload(got.rs, got.rule, 1, det)
    assert out["line"].splitlines() == ["synthetic 778", "(kept from an earlier judging) synthetic 900", NOTE]
    assert out["subject_is_lo"] == [False, True] and out["kept"] == [False, True] and "about_steam_ids" not in out
    named = se.review_flag_payload(got.rs, got.rule, 1, det, (LOWER, HIGHER))
    assert named["line"].splitlines() == [
        "(about player %s%s) synthetic 778" % (HIGHER, FROM_THE_OTHER),
        "(kept from an earlier judging; about player %s%s) synthetic 900" % (LOWER, FROM_THE_OTHER), NOTE]


FEED = 700                                                          # the letters of a text that the feed shows


def test_a_kept_item_is_among_the_lines_shown_and_says_so_where_the_feed_still_shows_it(judge):
    """More new items than the text has lines for, and a long text of each."""
    got = judge("seat", HIGH, HIGH)
    det = se.with_unanswered(dict(_stored([True, True]), items=[{"n": 901}, {"n": 902}]),
                             {"items": [{"n": j} for j in range(8)], "subject_is_lo": [False] * 8}, _never, True)

    class Wordy:
        rev = got.rs.rev

        def render_line(self, _rule, items):
            return "synthetic %s %s" % (items[0]["n"], "x" * 90)
    line = se.review_flag_payload(Wordy(), got.rule, 1, det, (LOWER, HIGHER))["line"]
    lines = line.splitlines()
    assert [said.split("synthetic ")[1].split()[0] for said in lines[:-1]] == ["0", "901", "902", "1", "2", "3"]
    assert [said.startswith("(kept from an earlier judging; about player %s" % LOWER) for said in lines[:-1]] == [
        False, True, True, False, False, False]
    assert lines[-1] == NOTE and "(kept from an earlier judging; about player %s" % LOWER in line[:FEED]
    assert "about player %s" % HIGHER in line[:FEED]
    # with nothing kept the first six stand in their own order
    plain = se.review_flag_payload(Wordy(), got.rule, 1, {"items": det["items"][:8], "subject_is_lo": [False] * 8},
                                   (LOWER, HIGHER))["line"]
    assert [said.split("synthetic ")[1].split()[0] for said in plain.splitlines()] == list("012345")


@pytest.mark.parametrize("sides,kept,order", [
    ([False] * 3, [False] * 3, [0, 1, 2]), ([False] * 3 + [True], [False] * 3 + [True], [0, 3, 1, 2]),
    ([None, None, True, True, False], [False] * 2 + [True] * 3, [0, 2, 4, 3, 1]), ([], [], [])])
def test_the_lines_show_a_new_item_then_a_kept_one_of_each_player(sides, kept, order):
    assert se._line_order(sides, kept) == order


def test_a_cut_flag_names_the_players_of_the_items_that_are_there_and_says_it_was_cut(judge):
    got = judge("seat", HIGH, FINE)
    out = se.review_flag_payload(got.rs, got.rule, 1, dict(got.det, truncated=True), (LOWER, HIGHER))
    assert out["about_steam_ids"] == [LOWER] and out["truncated"] is True
    assert out["line"].splitlines() == [CUT, "(about player %s%s) synthetic 778" % (LOWER, FROM_THE_OTHER)]
    whole = se.review_flag_payload(got.rs, got.rule, 1, got.det, (LOWER, HIGHER))
    assert CUT not in whole["line"]


def test_a_card_windows_flag_says_whose_hands_were_counted_and_names_nobody(judge):
    import card_evidence
    rs = judge("card", FINE, FINE).rs
    rule, det = rs.rule(k.ID_WIN), {"items": [{"hands": 5, "games": 2}], "subject_is_lo": [None]}
    out = se.review_flag_payload(rs, rule, 1, det, (LOWER, HIGHER), HIGHER)
    assert out["about_steam_ids"] == [None]
    assert out["line"] == "(the hands of player %s were counted) synthetic window 5 over 2" % HIGHER
    cut = se.review_flag_payload(rs, rule, 1, dict(det, truncated=True), (LOWER, HIGHER), HIGHER)["line"]
    assert cut.splitlines()[0] == "The list was cut." and "about" not in cut
    # whose they were stands in the key the card pass writes, and in no other key
    key = card_evidence.window_key("made-up-id", "one", "paired", "p", "2026-12-18")
    assert se.window_player(key) == "made-up-id"
    assert [se.window_player(other) for other in (card_evidence.game_key("key1", "a", "b"), "a|b|2026-12-18",
                                                  "combat " + key, "", None)] == [None] * 5


FROM_THE_OTHER = "; a value is from the other player's record"


@pytest.mark.parametrize("lane,whose", [("seat", FROM_THE_OTHER), ("identity", FROM_THE_OTHER), ("combat", ""), ("card", "")])
def test_a_flag_names_the_player_of_each_item_by_steam_id(judge, lane, whose):
    got = judge(lane, HIGH, HIGH)
    out = se.review_flag_payload(got.rs, got.rule, 1, got.det, (LOWER, HIGHER))
    want = [LOWER if side else HIGHER for side in got.det["subject_is_lo"]]
    assert out["about_steam_ids"] == want and sorted(want) == [LOWER, HIGHER]
    plain = se.review_flag_payload(got.rs, got.rule, 1, got.det)
    assert out["line"].split("\n") == ["(about player %s%s) %s" % (sid, whose, said)
                                       for said, sid in zip(plain["line"].split("\n"), want)]
    assert {key: v for key, v in out.items() if key not in ("line", "about_steam_ids")} == {
        key: v for key, v in plain.items() if key != "line"}                   # nothing an older reader takes is gone


def test_a_flag_about_both_players_says_so(judge):
    rs = judge("seat", FINE, FINE).rs
    out = se.review_flag_payload(rs, rs.rule(tk.ID_GAP), 1, {"items": [{"decided": 9, "received": 1}],
                                                             "subject_is_lo": [None]}, (LOWER, HIGHER))
    assert out["about_steam_ids"] == [None] and out["line"] == NOBODY + "synthetic gap 9 against 1"


def test_a_days_flag_about_the_opponent_says_whose_games_were_counted():
    class Rules:
        rev = "made-up"

        def render_line(self, _rule, items):
            return "synthetic %s" % items[0]["n"]
    rule = types.SimpleNamespace(id="r0", sitting=(types.SimpleNamespace(name="sitting.binomial_vs_own"), {}))
    items = [{"subject_is_lo": True, "n": 1}, {"subject_is_lo": False, "n": 2}]
    out = se.review_flag_payload(Rules(), rule, 1, {"items": items}, (LOWER, HIGHER))
    assert out["about_steam_ids"] == [HIGHER, LOWER] and out["items"] == items
    assert out["line"].split("\n") == [
        "(about player %s; the games counted are the other player's) synthetic %d" % said
        for said in ((HIGHER, 1), (LOWER, 2))]


def test_a_step_flag_names_nobody_and_says_why(judge):
    """The updates a player received: either player's connection moves them."""
    rs = judge("seat", FINE, FINE).rs
    items = [{"subject_is_lo": side, "d": "2026-10-01", "steps": 1, "lo": 0.25, "hi": 0.5} for side in (True, False)]
    out = se.review_flag_payload(rs, rs.rule(tk.ID_STEP), 1, {"items": items}, (LOWER, HIGHER))
    assert out["about_steam_ids"] == [None, None] and out["items"] == items
    assert out["line"].split("\n") == [
        "(this can come from either player's connection) synthetic step 2026-10-01: 1 (0.25..0.50)"] * 2
    # the check of the same signal within one game says the same
    assert rm.MEASURE_ABOUT.get("seat.cadence_interval_median", "open") == "open"
    assert icm.MEASURE_ABOUT.get("ic.seat.cad_step_ratio", "open") == "open"


@pytest.mark.parametrize("name,sides", [("sitting.rate_vs_own", [True, False]), ("sitting.step_ratio", [None, None]),
                                        ("sitting.binomial_vs_own", [False, True]), ("sitting.made_up", [None, None])])
def test_a_days_sides_are_turned_where_the_check_is_about_the_opponent(name, sides):
    rule = types.SimpleNamespace(sitting=(types.SimpleNamespace(name=name), {}))
    det = {"items": [{"subject_is_lo": True}, {"subject_is_lo": False}, {"n": 1}]}
    assert se.flag_sides(rule, det) == sides + [None]
    assert ("the games counted" in se.about_words(rule, LOWER, False)) is (sides == [False, True])


def test_the_page_and_the_flags_agree_whom_a_day_check_is_about():
    import admin_cheat_page as cp
    assert rm.SITTING_ABOUT == {kind: words["about"] for kind, words in cp.SITTING_KINDS.items()}
    assert set(rm.SITTING_ABOUT) == {n for n, e in rm.REGISTRY.items() if e.kind in ("sitting", "mode_sitting")}
