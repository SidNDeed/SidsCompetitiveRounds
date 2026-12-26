"""Voided games in the counting tool (review_calibrate): counted, and said beside.

A game whose match was made invalid later (matches.invalidated_at is set, the test of the Cheats tab's game read) is
real play that the passes judge, so every count holds it; its result does not count, so one line says how many
games of each domain are such and how often each per-game rule fired on them.

The planted revision, its invented rules and the fakes are test_review_calibrate.py's and
test_review_calibrate_pages.py's. Each rule's check is a function, run on the real code and on a mutant of it. The
live case needs SEAT_EVIDENCE_TEST_PG_DSN and fails without it (seat_evidence_pg.require_live_pg).
"""
import os
import sys
import time

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_review_calibrate as base  # noqa: E402
import test_review_calibrate_pages as pages  # noqa: E402
from test_review_calibrate import live, planted, walked  # noqa: E402,F401  (fixtures)
import admin_cheat_page as cp  # noqa: E402
import review_calibrate as rc  # noqa: E402
import review_measures as rm  # noqa: E402

LINE = "voided (match made invalid later, counted above): card %d, identity %d, combat %d, seat %d; fired on them: %s"


def _voided_items():
    """The kit's planted games: the first card game (the duplicate rule fires on it), the first identity game (no
    rule fires) and the first combat game (the cycle rule fires) are voided."""
    items = base.planted_items()
    for domain in ("card", "identity", "combat"):
        kind, payload = items[domain][0]
        assert kind == "game"
        items[domain][0] = ("voided", payload)
    return items


def _walk(rs, items, **k):
    return base.run(rc.calibrate_walk(rs, base.FakeFetch(items), **k))


def _check_counted(rs):
    """Every count is what it is when no game is voided."""
    plain, tally = _walk(rs, base.planted_items()), _walk(rs, _voided_items())
    assert tally.domains == plain.domains and base.counts(tally) == base.counts(plain), "a voided game left a count"
    assert tally.spread == plain.spread and tally.daily == plain.daily, "a voided game left a measure or a window"
    return tally


def _check_said(rs):
    """Beside the counts: the voided games per domain, and per rule the calls that fired on them."""
    tally = _walk(rs, _voided_items())
    assert tally.voided == {"card": 1, "identity": 1, "combat": 1, "seat": 0}, "the voided games are not said"
    on = {rid: c["voided"] for rid, c in tally.counts.items() if c["voided"]}
    assert on == {base.ID_DUP: 1, base.ID_CMB: 1}, "what fired on them is not said"
    want = LINE % (1, 1, 1, 0, ", ".join("%s 1" % r.id for r in tally.rules if r.id in on))
    assert rc.calibrate_render(tally).count(want) == 1, "the report has no line of the voided games"


def test_a_voided_game_is_counted_as_every_other(planted):
    _check_counted(planted[1])


def test_the_report_says_how_many_games_are_voided_and_what_fired_on_them(planted):
    _check_said(planted[1])


def test_mutant_voided_games_left_out_of_the_counts_is_caught(planted, monkeypatch):
    real = rc._calib_walked
    monkeypatch.setattr(rc, "_calib_walked", lambda t, kind, d, p: None if kind == "voided" else real(t, kind, d, p))
    with pytest.raises(AssertionError, match="a voided game left a count"):
        _check_counted(planted[1])


def test_mutant_voided_games_counted_in_silence_is_caught(planted, monkeypatch):
    """The tool as it was: counted among the others and not said."""
    monkeypatch.setattr(rc, "_calib_walked", lambda t, kind, d, p: t.game(d, p))
    with pytest.raises(AssertionError, match="the voided games are not said"):
        _check_said(planted[1])


def test_a_run_without_a_voided_game_says_none(planted):
    assert LINE % (0, 0, 0, 0, "none") in rc.calibrate_render(_walk(planted[1], base.planted_items()))


def test_a_window_is_not_split_and_a_cut_run_says_cut(planted):
    """A card window sums many games, so what fires on one is on no voided game's account; the line of a cut run
    begins as its other lines do."""
    items = {"card": [("voided", p) for _k, p in base.window_items()["card"]]}
    tally = _walk(planted[1], items)
    assert tally.voided["card"] == 4 and tally.windows == 4
    assert tally.counts[base.ID_WIN]["evaluated"] == 4 and tally.counts[base.ID_WIN]["voided"] == 0
    fetch = base.FakeFetch(_voided_items())
    cut = base.run(rc.calibrate_walk(planted[1], fetch, deadline_at=1, clock=lambda: fetch.now))
    assert cut.cut == "deadline"
    assert "cut " + LINE % (1, 0, 0, 0, "%s 1" % base.ID_DUP) in rc.calibrate_render(cut)


# -- from the selection's row to the count ------------------------------------------------------

def _world():
    return pages.World(card=[pages.game("calibvo_c1"), dict(pages.game("calibvo_c2"), voided=True)],
                       identity=[pages.game(base.KEY_I)], combat=[dict(pages.game(base.KEY_B), voided=True)])


def _check_the_row_decides(rs):
    tally = pages.walk(rs, _world())
    assert {d: v["walked"] for d, v in tally.domains.items()} == {"card": 2, "identity": 1, "combat": 1, "seat": 0}
    assert tally.voided == {"card": 1, "identity": 0, "combat": 1, "seat": 0}, "the row's word was lost on the way"
    assert tally.counts[base.ID_CMB]["fired"] == tally.counts[base.ID_CMB]["voided"] == 1


def test_the_selections_row_says_which_game_is_voided(planted):
    _check_the_row_decides(planted[1])


def test_mutant_the_rows_word_dropped_is_caught(planted, monkeypatch):
    monkeypatch.setattr(rc, "_calib_voided", lambda item, voided: ("game", item[1]) if item[0] == "voided" else item)
    with pytest.raises(AssertionError, match="the row's word was lost on the way"):
        _check_the_row_decides(planted[1])


def test_a_voided_game_that_is_not_evaluated_is_said_under_its_own_word_only():
    for item in (("skip", "purged"), rc.AMBIGUOUS):
        assert rc._calib_voided(item, True) is item
    assert rc._calib_voided(("game", 7), False) == ("game", 7) and rc._calib_voided(("game", 7), True) == ("voided", 7)


# -- the statement ------------------------------------------------------------------------------

def _check_sql(page):
    """The Cheats tab's test (admin_cheat_page.GAME_SQL, `game_valid`), turned round, on the canonical match, and
    never a filter."""
    flat = " ".join(page.split())
    assert "(m.invalidated_at IS NOT NULL) AS voided FROM cand c" in flat, "not the test of the Cheats tab"
    assert "AS tied, n.voided FROM cand c LEFT JOIN canon n" in flat, "the canonical match's word is not returned"
    assert flat.count("invalidated_at") == 1, "voided games are filtered"


def test_the_selection_asks_the_cheats_tabs_test_and_filters_nothing():
    assert "(m.invalidated_at IS NULL) game_valid" in cp.GAME_SQL
    for domain in rc.DOMAINS:
        for after in (False, True):
            _check_sql(rc.calib_page_sql(domain, after))
        assert "invalidated_at" not in rc.calib_count_sql(domain)
    assert "m.invalidated_at IS NULL" in rm.POP_BASE      # what the module text says of the sitting and mode ones


def test_mutant_a_filter_in_the_selection_is_caught():
    page = rc.calib_page_sql("card", False)
    old = "AND m.is_ranked IS TRUE"
    assert page.count(old) == 2
    with pytest.raises(AssertionError, match="voided games are filtered"):
        _check_sql(page.replace(old, old + " AND m.invalidated_at IS NULL", 1))


# -- the database -------------------------------------------------------------------------------

def test_live_a_match_made_invalid_changes_no_count_and_is_said(live, planted, walked):  # noqa: F811
    """The kit's live planting with the combat game's match made invalid: every count is the one of the walk before
    it, and the line names one combat game and the rule that fired on it. The mark is taken off again."""
    _path, rs = planted
    room = {"r": base.LR["b1"]}

    async def go():
        async with live.sm() as db:
            n = (await db.execute(text("UPDATE matches SET invalidated_at = now() WHERE photon_room_id = :r"),
                                  room)).rowcount
            await db.commit()
        engine, factory = rc.calibrate_session_factory(60, url=live.url, extra_settings=live.settings)
        try:
            return n, await rc.walk_db(rs, factory, base.WALK_DAYS, time.monotonic() + 120)
        finally:
            await engine.dispose()
            async with live.sm() as db:
                await db.execute(text("UPDATE matches SET invalidated_at = NULL WHERE photon_room_id = :r"), room)
                await db.commit()
    n, tally = live.run(go())
    assert n == 1 and tally.cut is None
    assert base.counts(tally) == base.counts(walked.tally) and tally.domains == walked.tally.domains
    assert walked.tally.voided == {"card": 0, "identity": 0, "combat": 0, "seat": 0}
    assert LINE % (0, 0, 1, 0, "%s 1" % base.ID_CMB) in rc.calibrate_render(tally)
