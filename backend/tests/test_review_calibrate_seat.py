"""The counting tool's game rules over the seat evidence (DIAG-1219 Q3, need 1).

Domain `seat`: the games of seat_evidence selected with the seat pass's
canonical match, each game's records read as seat_evidence.evaluate_one reads
them but with NO row lock and NO write of any kind, and every game rule
evaluated alone (review_rules evaluate_game in a one-rule ruleset).

The revision is the public test kit's (review_testkit.synthetic_doc); the
expected counts are the kit's own self-test cases (quiet_cases): a quiet game
fires only the negation rule, a game with a large two-seat gap fires the gap
rule and the negation. Every value is synthetic.
"""

import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_review_calibrate as base  # noqa: E402
import test_review_calibrate_pages as pages  # noqa: E402
import review_testkit as kit  # noqa: E402
import review_calibrate as rc  # noqa: E402

KEY_QUIET = "calibkeyQX7251seatq"
KEY_GAP = "calibkeyQX7251seatg"
KEY_PURGED = "calibkeyQX7251seatp"
KEY_STRAY = "calibkeyQX7251seats"
ROOM_S = "calibroomZQ9137seat"
MATCH_S = "70000000-0000-0000-0000-0000000fa0c4"
GAME_RULES = (kit.ID_PUB, kit.ID_GAP, kit.ID_NOT_GAP, kit.ID_NOTE)


@pytest.fixture(scope="module")
def rs(tmp_path_factory):
    tmp = str(tmp_path_factory.mktemp("seat"))
    draft = kit.write_draft(os.path.join(tmp, "draft"))
    root = os.path.join(tmp, "root")
    os.makedirs(root, exist_ok=True)
    rev = rc.rr.build_revision(draft, root, "synthetic")
    return rc.rr.load_dir(os.path.join(root, "rules-" + rev))


def records_of(key):
    if key == KEY_GAP:
        return kit.game(kit.rec(dec=[40, 2]))
    recs = kit.game()
    if key == KEY_PURGED:
        # the retention purge takes every list together (one list gone alone is outside the stored shape)
        recs[0]["rec"] = {k: v for k, v in recs[0]["rec"].items() if k not in rc.se.LIST_ORDER}
    return recs


def flat(name):
    """The tool's statement `name` in one-space form (None: the tool has none)."""
    stmt = getattr(rc, name, None)
    return None if stmt is None else " ".join(stmt.text.split())


class SeatSession(pages.PageSession):
    """Seat games: the selection names MATCH_S; the rows are the kit's records
    (a stray game's records carry another attach key); the release registry
    holds the records' builds."""

    def _answer(self, sql, b):
        if sql.startswith("WITH cand AS") and " seat_evidence e " in sql[:400]:
            return [dict(r, mid=MATCH_S) for r in super()._answer(sql, b)]
        if sql == flat("_SEAT_ROWS"):
            recs = records_of(b["k"])
            room = "calibroomZQ9137other" if b["k"] == KEY_STRAY else ROOM_S
            self.w.events.append(("seat rows", b["k"], self.w.open))
            return [{"id": i + 1, "seat_player_id": r["seat"], "other_player_id": r["other"],
                     "attach_key": room, "payload": r["rec"], "header_mod_version": r["header_version"],
                     "conflict_at": None} for i, r in enumerate(recs)]
        if sql == flat("_SEAT_MATCH"):
            assert b == {"mid": MATCH_S}
            return [dict(kit.MATCH, ended_at=base.ENDED, photon_room_id=ROOM_S)]
        if "FROM mod_release_digests" in sql:
            return [{"version": v, "variant": a, "commit_sha": c, "dll_sha256": d}
                    for v, a, c, d in sorted(kit.registry_of(kit.game()))]
        return super()._answer(sql, b)


def walk(rs, keys, monkeypatch):
    world = pages.World(seat=[pages.game(k) for k in keys])

    def never(*_a, **_k):
        raise AssertionError("a writing seat pass function was called")
    for name in ("evaluate_one", "upsert_finding", "post_finding", "games_pass", "sitting_pass",
                 "_mark_dirty"):
        monkeypatch.setattr(rc.se, name, never)
    tally = asyncio.run(rc.walk_db(rs, lambda: SeatSession(world), 41))
    return world, tally


def test_each_game_rule_is_counted_alone_over_the_seat_games(rs, monkeypatch):
    _world, tally = walk(rs, [KEY_QUIET, KEY_GAP], monkeypatch)
    got = base.counts(tally)
    assert {r: got.get(r) for r in GAME_RULES} == {
        kit.ID_PUB: (2, 0, 0), kit.ID_GAP: (2, 1, 0), kit.ID_NOT_GAP: (2, 2, 0), kit.ID_NOTE: (2, 0, 0)}
    lines = rc.calibrate_render(tally)
    assert base._has_rule_line(lines, "rule %s scope=game class=flag evaluated=2 fired=2 errors=0"
                               % kit.ID_NOT_GAP)
    assert base._has_rule_line(lines, "rule %s scope=game class=note evaluated=2 fired=0 errors=0"
                               % kit.ID_NOTE)
    assert "domain seat walked=2 skipped=0" in lines
    assert tally.totals.get("seat") == 2


def test_the_seat_domain_sends_no_write_and_no_row_lock(rs, monkeypatch):
    world, tally = walk(rs, [KEY_QUIET, KEY_GAP], monkeypatch)
    assert tally.domains.get("seat", {}).get("walked") == 2, tally.domains
    seat = [s for s, _b in world.log if " seat_evidence " in " %s " % s or "mod_release_digests" in s
            or s == flat("_SEAT_MATCH")]
    assert any(s == flat("_SEAT_ROWS") for s in seat), seat
    for s in seat:
        assert base.shape_faults(s) == [], (s[:100], base.shape_faults(s))
    assert all(s not in ("COMMIT",) for s, _b in world.log)
    # the rows were read inside a page transaction that ended before evaluation
    assert [e[2] for e in world.events if e[0] == "seat rows"] == [1, 1]
    assert world.open == 0


def test_a_seat_game_with_a_purged_or_unnamed_record_is_skipped_by_its_word(rs, monkeypatch):
    _world, tally = walk(rs, [KEY_PURGED, KEY_STRAY, KEY_QUIET], monkeypatch)
    assert tally.domains.get("seat") == {"walked": 1, "skipped": {"purged": 1, "unnamed": 1}}
    assert base.counts(tally).get(kit.ID_NOT_GAP) == (1, 1, 0)


def test_the_seat_statements_are_pinned_to_the_anchor(rs, monkeypatch):
    world, _tally = walk(rs, [KEY_QUIET], monkeypatch)
    rows = [b for s, b in world.log if s == flat("_SEAT_ROWS")]
    sel = [b for s, b in world.log if s.startswith("WITH cand AS") and " seat_evidence e " in s[:400]]
    assert rows and sel and all(b["t0"] == pages.NOW for b in rows + sel), (rows, sel)
    assert pages.RECEIVED_FILTER in (flat("_SEAT_ROWS") or "")


# -- the units the tool builds are the evaluator's own subjects ------------------------------------------------

def _built_units(tally, call):
    """The subjects `call` hands the tally's unit count, built once: ([rules], subjects)."""
    got = []
    tally._units = lambda build, rules: got.append((rules, build()))
    call()
    ((rules, subjects),) = got
    return rules, subjects


def _slots(ctx, but=()):
    return {n: getattr(ctx, n) for n in type(ctx).__slots__ if n not in but}


def test_the_tool_holds_the_measure_modules_the_evaluator_holds():
    assert rc.rm is rc.rr.rm and rc.icm is rc.rr.icm and rc.cbm is rc.rr.cbm


def test_the_seat_units_are_one_per_record_and_one_for_the_game(rs):
    records, match, registry = kit.game(), dict(kit.MATCH), kit.registry_of(kit.game())
    assert len(records) == 2
    tally = rc.Tally(rs)
    rules, got = _built_units(tally, lambda: tally._seat((records, match, registry)))
    assert [r.id for r in rules] == [r.id for r in rs.game_rules] and rules
    assert sorted(got) == ["game", "seat"] and (len(got["seat"]), len(got["game"])) == (2, 1)
    every = got["seat"] + got["game"]
    assert all(type(c) is rc.rr.rm.Ctx for c in every)
    assert all(c.cache is every[0].cache for c in every) and every[0].cache == {}      # one cache for the game
    for i, c in zip((0, 1, None), every):
        assert _slots(c) == _slots(rc.rr.rm.Ctx(records, i, match, registry, rs.params, {})), i
        assert c.i is None if i is None else c.r is records[i]
        assert c.records is records and c.match is match and c.registry is registry and c.params is rs.params


def test_the_identity_units_are_the_evaluators_subject_rows(tmp_path):
    root, rev = base.build_planted(tmp_path)
    irs = rc.rr.load_dir(os.path.join(root, "rules-" + rev))
    views, regs = base.id_pair(), base.regs(True)
    tally = rc.Tally(irs)
    rules, got = _built_units(tally, lambda: tally._identity((views, regs)))
    assert [r.id for r in rules] == [r.id for r in irs.identity_rules] and rules
    want = rc.rr.icm.icm_subjects(views, regs)
    assert sorted(got) == sorted(want) == ["ic.point", "ic.seat"]
    assert [[_slots(c) for c in got[k]] for k in sorted(got)] == [[_slots(c) for c in want[k]] for k in sorted(want)]
    assert [(c.seat, c.r is views[c.seat], c.regs is regs) for c in got["ic.seat"]] == [(0, True, True), (1, True, True)]


def test_each_rules_inputs_are_the_units_that_hold_its_measures(rs, tmp_path):
    """A unit build that fails gives no unit and no error, so the count itself is held: over one seat game and
    one identity game, `inputs` equals the units of the evaluator's own subjects on which every measure the
    rule reads is present, and some rule of each lane has one."""
    root, rev = base.build_planted(tmp_path)
    irs = rc.rr.load_dir(os.path.join(root, "rules-" + rev))
    records, match, registry = kit.game(), dict(kit.MATCH), kit.registry_of(kit.game())
    cache = {}
    seat_units = {"seat": [rc.rr.rm.Ctx(records, i, match, registry, rs.params, cache) for i in (0, 1)],
                  "game": [rc.rr.rm.Ctx(records, None, match, registry, rs.params, cache)]}
    views, regs = base.id_pair(), base.regs(False)
    for the_rs, scope, units, payload in ((rs, "game", seat_units, ("_seat", (records, match, registry))),
                                          (irs, "identity", rc.rr.icm.icm_subjects(views, regs),
                                           ("_identity", (views, regs)))):
        tally = rc.Tally(the_rs)
        getattr(tally, payload[0])(payload[1])
        want = {}
        for r in tally._scope(scope):
            def held(ctx):
                try:
                    return all(rc.rr._measure_value(m, ctx, {}, the_rs) is not None for m in tally.reads[r.id])
                except Exception:             # noqa: BLE001 -- a measure that raises was not present
                    return False
            want[r.id] = sum(1 for ctx in units[r.subject] if held(ctx))
        assert {rid: tally.counts[rid]["inputs"] for rid in want} == want, scope
        assert max(want.values()) >= 1, (scope, want)


@pytest.mark.parametrize("n", [1, 3])
def test_the_seat_units_follow_the_number_of_records(rs, n):
    """One unit a record, whatever their number. The note over seat.record_conflict reads a measure every
    record has: its `inputs` is the number of records."""
    records, match = kit.game(one_sided=(n == 1)), dict(kit.MATCH)
    if n == 3:
        records.append(dict(records[0], seat="70000000-0000-0000-0000-0000000fa0c9"))
    registry = kit.registry_of(records)
    tally = rc.Tally(rs)
    _rules, got = _built_units(tally, lambda: tally._seat((records, match, registry)))
    assert [c.i for c in got["seat"]] == list(range(n)) and [c.i for c in got["game"]] == [None]
    for i, c in enumerate(got["seat"]):
        assert _slots(c) == _slots(rc.rr.rm.Ctx(records, i, match, registry, rs.params, {})), i
    counted = rc.Tally(rs)
    counted._seat((records, match, registry))
    assert (len(records), counted.counts[kit.ID_NOTE]["inputs"]) == (n, n)


def test_an_identity_game_whose_subjects_cannot_be_built_counts_no_unit(tmp_path):
    """The subjects are built inside _units, which counts none when that raises: a record of no shape ends as
    the rule's own error, never as an exception of the walk."""
    root, rev = base.build_planted(tmp_path)
    irs = rc.rr.load_dir(os.path.join(root, "rules-" + rev))
    with pytest.raises(KeyError):
        rc.icm.icm_subjects([{}], {})
    tally = rc.Tally(irs)
    assert tally._identity(([{}], {})) is None
    row = tally.counts[base.ID_IDB]
    assert (row["evaluated"], row["errors"], row["inputs"]) == (1, 1, 0)
    assert all(sp["present"] == 0 for sp in tally.spread.values())
