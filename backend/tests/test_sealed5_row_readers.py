"""A function the read-set analysis (card_read_sets) does not follow may read a
measure only where it is shown to change no row: card_subjects, which hands the
rows on, is the one there is. Each case is an edited copy of the module."""

import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import card_measures as cm  # noqa: E402
import card_read_sets as crs  # noqa: E402
import card_revision_kit as k  # noqa: E402

LOOP = "    for name, rows in named.items():\n"
HAND_ON = "CardCtx((name, j), r, None if who"
HEAD = "def card_subjects(view, windows=()) -> dict:\n"
EACH = '    for r, _m in view.get("hands", ()):\n'
HELPER = ("def _recast(r):\n    for key in list(r):\n        r[key] = 0\n\n\n")
REBUILT = ("def _recast(r):\n    out = {}\n    for key in list(r):\n        out[key] = 0\n    return out\n\n\n")
SAME = "def _same_cards(facts, per_rec_rows, two, series_sc) -> dict:\n"
SAME_NONE = "    if series_sc is None:\n        return out\n    if series_sc == WORD[\"off\"]:\n"
NOT_KNOWN = "def _not_known():\n    return {\"b4.sc.norule\": None, \"b4.sc.open\": None, \"b4.sc.k\": None}\n\n\n"


def _source():
    with open(crs.SOURCE, encoding="utf-8") as f:
        return f.read()


def _edited(*edits):
    src = _source()
    for old, new in edits:
        assert src.count(old) == 1, old
        src = src.replace(old, new)
    return src


CHANGES = [
    ("a key that is computed", [(LOOP, EACH + "        for key in list(r):\n            r[key] = 0\n" + LOOP)]),
    ("a key held by a name", [(LOOP, EACH + '        key = "b4." + "hand.n"\n        r[key] = 0\n' + LOOP)]),
    ("a deletion", [(LOOP, EACH + "        for key in list(r):\n            del r[key]\n" + LOOP)]),
    ("a merge into the row", [(LOOP, EACH + "        r.update(view)\n" + LOOP)]),
    ("a merge by its operator", [(LOOP, EACH + "        r |= view\n" + LOOP)]),
    ("a method that empties it", [(LOOP, EACH + "        r.clear()\n" + LOOP)]),
    ("a copy with other values", [(HAND_ON, HAND_ON.replace(" r,", " {**r, **view},"))]),
    ("a copy under its own keys", [(HAND_ON, HAND_ON.replace(" r,", " {key: 0 for key in r},"))]),
    ("a copy by dict", [(HAND_ON, HAND_ON.replace(" r,", " dict(r),"))]),
    ("a helper that changes it", [(HEAD, HELPER + HEAD), (LOOP, EACH + "        _recast(r)\n" + LOOP)]),
    ("a helper that builds another", [(HEAD, REBUILT + HEAD), (HAND_ON, HAND_ON.replace(" r,", " _recast(r),"))]),
    ("a row built and handed on", [(LOOP, "    box = {}\n    for key in list(view):\n        box[key] = 0\n"
                                          '    out["card.game"] = [CardCtx(("card.game", 0), box)]\n' + LOOP)]),
    ("a row under a computed name", [(HAND_ON, HAND_ON.replace(" r,", " {name: 0},"))]),
    ("a row of a helper that is followed elsewhere", [
        (SAME, NOT_KNOWN + SAME), (SAME_NONE, SAME_NONE.replace("return out", "return _not_known()")),
        (HAND_ON, HAND_ON.replace(" r,", " _not_known(),"))]),
    ("a helper that builds one from the module's measure names", [
        (HEAD, "def _blank():\n    return {key: 0 for key in HAND_RULES}\n\n\n" + HEAD),
        (HAND_ON, HAND_ON.replace(" r,", " _blank(),"))]),
    ("a row from a tuple with a measure's name", [
        (HEAD, '_OWN = ("seen", "b4.hand.n")\n\n\n' + HEAD),
        (HAND_ON, HAND_ON.replace(" r,", " {key: 0 for key in _OWN},"))]),
    ("a row from a tuple that is bound twice", [
        (HEAD, '_OWN = ("seen",)\n_OWN += HAND_RULES\n\n\n' + HEAD),
        (HAND_ON, HAND_ON.replace(" r,", " {key: 0 for key in _OWN},"))]),
    ("a row from a tuple under a computed key", [
        (HAND_ON, HAND_ON.replace(" r,", ' {"b4." + key: 0 for key in CARD_SUBJECTS},'))]),
    ("a row under what the objects say", [
        (HAND_ON, HAND_ON.replace(" r,", " {rf.seat: 0 for rf in facts.values()},"))]),
    ("a row under what the objects say, by a name", [
        (LOOP, "    box = {rf.seat: 0 for rf in facts.values()}\n" + LOOP),
        (HAND_ON, HAND_ON.replace(" r,", " box,"))]),
]


@pytest.mark.parametrize("edits", [c[1] for c in CHANGES], ids=[c[0] for c in CHANGES])
def test_a_reader_that_could_change_a_row_has_to_be_reachable(edits):
    src = _edited(*edits)
    compile(src, "edited", "exec")
    with pytest.raises(crs.Unsupported, match="card_subjects names a measure and is not reachable"):
        crs.analyze(src)


@pytest.mark.parametrize("edits", [
    [],
    [(LOOP, EACH + '        _n = (r["b4.hand.n"], [key for key in sorted(r)])\n' + LOOP)],
    [(LOOP, "    held = {rf.seat: rf for rf in facts.values()}\n    _n = [held[s] for s in held.keys()]\n" + LOOP)],
    [(LOOP, "    _n = {s: 0 for s in CARD_SUBJECTS}\n" + LOOP)],
    [(HEAD, "def _least(r):\n    return min(r.values())\n\n\n" + HEAD), (LOOP, EACH + "        _least(r)\n" + LOOP)],
], ids=["as it is", "another reading", "a map that is only read", "a map under the module's own words",
         "a helper that reads"])
def test_a_reader_that_changes_no_row_need_not_be(edits):
    crs.analyze(_edited(*edits))


@pytest.mark.parametrize("line,shown", [
    ('r["b4.hand.n"] = 0', False), ('r["seen"] = 0', True),
    ('del r["b4.hand.n"]', False), ('del r["seen"]', True),
    ('r = {"b4.hand.n": 0}', False), ('r = {"seen": 0}', True),
    ('r = {len(r): 0}', False), ('_n = r["b4.hand.n"]', True)])
def test_a_function_that_writes_a_measures_name_is_not_shown_to_change_no_row(line, shown):
    src = _edited((HEAD, "def _given(r):\n    " + line + "\n    return r\n\n\n" + HEAD))
    assert crs.Analysis(src)._changes_no_row("_given") is shown


def test_card_subjects_hands_on_the_very_rows_unchanged():
    rec = k.fixture_record("full_game")
    view = k.view([("a", "b", rec), ("b", "a", k.mirror(rec))], [k.fixture_census("full_game")])
    before = copy.deepcopy({part: view[part] for part in ("hands", "phases", "records", "pairs", "game")})
    out = cm.card_subjects(view)
    for subject, part in (("card.hand", "hands"), ("card.phase", "phases"), ("card.record", "records"),
                          ("card.pair", "pairs")):
        assert view[part] and [id(c.row) for c in out[subject]] == [id(r) for r, _m in view[part]], subject
    assert out["card.game"][0].row is view["game"]
    assert {part: view[part] for part in before} == before
