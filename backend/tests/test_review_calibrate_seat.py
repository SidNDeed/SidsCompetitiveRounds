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
