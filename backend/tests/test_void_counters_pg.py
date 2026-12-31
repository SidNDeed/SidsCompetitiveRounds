"""VOID-COUNTERS-1 against PostgreSQL: a voided game counts in no stored
counter, shows in no profile number, form or feed as played, and is marked in
the history. Each case is its own schema (cf_pg.case: every migration's DDL
replayed, then 331, 365 and 442 run whole; 442 adds a column to 331's
table, so it is held out of the replay as 365 is). CF_TEST_PG_DSN names the
database; unset and not
waived (CF_TEST_PG_OPTOUT=1), every case FAILS (cf_pg.require_live_pg).
Steam ids are synthetic (the 7656119000000xxxx form); every name is invented.

The bar, by case:
  - each void path leaves every stored counter of every touched player equal
    to the walk over valid games, takes nothing held, and grants nothing
    (admin_reverse_series end to end; the resolve "void" and the team reverse
    end to end; the retro's recount by the helper, its guard statically);
  - the recount is idempotent and never lowers the Apex best run or a tier;
  - R1: the pre-reset check grants once, when the next report extends the run
    and when it breaks it;
  - the profile (P3, by data): a voided game with the player as player1 AND
    one with the player as player2 change NO number the 12 IN statements
    feed; mutants (each red): the brackets dropped in 61, the void test
    dropped on one alias of 71, on 68's legacy arm, and in 62's offers CTE;
  - the form and the feed leave a voided series out and carry `voided_games`;
  - the history keeps a voided game with `voided` true, and the pager's total
    equals the list's rows;
  - the cards route: a voided game's
    picks, wins and offers stand in no number of its cards' rows, with and
    without each filter (steam_id; is_ranked true, false or unset); mutants
    (each red): the main body's test dropped, the offers CTE's test dropped;
  - the builds' own column assert: with 442's path pointed at a harmless
    file, cf_pg.build (default and faithful) and the ladder suite's _build
    each refuse by their own words, "442 did not land".
"""
import ast
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
import title_ladders  # noqa: E402
import cf_pg  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

INTERNAL_KEY = "void-counters-internal-key"
BASE = datetime(2026, 8, 1, tzinfo=timezone.utc)
_N = iter(range(1, 10 ** 6))


def _sid():
    return "7656119000005%04d" % next(_N)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def admin_open(monkeypatch):
    async def _ok(*a, **k):
        return None
    monkeypatch.setattr(main, "_require_admin", _ok)
    monkeypatch.setattr(main, "_verify_admin_hmac", lambda *a, **k: True)
    monkeypatch.setenv("API_SECRET_KEY", INTERNAL_KEY)


@pytest.fixture
def no_grant(monkeypatch):
    """Records every achievement and rung grant; the recount must make none."""
    calls = []

    async def _grant(db, pid, key, *a, **k):
        calls.append((str(pid), key))
        return True
    monkeypatch.setattr(main, "_grant_achievement_inline", _grant)
    monkeypatch.setattr(main, "_grant_title_item", _grant)
    return calls


# -- seeding -----------------------------------------------------------------

async def _player(db, **extra):
    pid = uuid.uuid4()
    await lh._insert(db, "players", dict({"id": pid, "steam_id": _sid(),
                                          "display_name": "Void Tester %d" % next(_N)}, **extra))
    return pid


async def _game(db, p1, p2, *, winner, r1, r2, at, ranked=False, series=None, voided=False,
                hit=None, region="eu", fps=60, cards=(), offers=()):
    """One 1v1 game; `cards` are (player_id, card_name) picks, `offers` are
    (player_id, card_name, picked) offers, each in a round of its own with two
    more cards beside it (NUMBERS-AGREE 4: a round of fewer than three cards
    is not counted)."""
    gid = uuid.uuid4()
    row = {"id": gid, "player1_id": p1, "player2_id": p2, "winner_id": winner,
           "p1_rounds_won": r1, "p2_rounds_won": r2, "is_ranked": ranked,
           "photon_room_id": "vc-%s" % gid, "created_at": at, "ended_at": at,
           "region": region, "p1_fps_avg": fps, "p2_fps_avg": fps}
    if series is not None:
        row["series_id"] = series
    if voided:
        row["invalidated_at"] = at + timedelta(days=2)
        row["invalidation_reason"] = "vc_test"
    if hit is not None:   # one number for both records
        row["p1_max_single_hit"] = row["p1_max_health"] = hit
    await lh._insert(db, "matches", row)
    for pid, name in cards:
        await lh._insert(db, "match_cards", {"match_id": gid, "player_id": pid, "card_name": name})
    for k, (pid, name, picked) in enumerate(offers):
        for card, was in ((name, picked), ("Beside One", False), ("Beside Two", False)):
            await lh._insert(db, "card_offers", {"match_id": gid, "player_id": pid, "round_number": k + 1,
                                                 "card_name": card, "was_picked": was})
    return gid


async def _series(db, p1, p2, *, winner, at, voided=False, rc=None):
    sid = uuid.uuid4()
    row = {"id": sid, "player1_id": p1, "player2_id": p2, "status": "completed", "winner_id": winner,
           "p1_series_wins": 2 if winner == p1 else 0, "p2_series_wins": 2 if winner == p2 else 0,
           "created_at": at, "completed_at": at}
    if rc is not None:
        row["p1_rating_change"] = rc
        row["p2_rating_change"] = -rc
    if voided:
        row["invalidated_at"] = at + timedelta(days=2)
        row["invalidation_reason"] = "vc_test"
    await lh._insert(db, "ranked_series", row)
    return sid


async def _val(sm, sql, **params):
    async with sm() as db:
        return (await db.execute(text(sql), params)).first()


# -- each void path ------------------------------------------------------------

def test_pg_reverse_1v1_puts_the_counters_right_and_takes_nothing(admin_open, no_grant):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcrev") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db, gold_earned=1000), await _player(db)
                admin = await _player(db)
                await lh._insert(db, "admin_users", {"steam_id": (await db.execute(text(
                    "SELECT steam_id FROM players WHERE id = :i"), {"i": admin})).scalar()})
                # two valid casual sweeps, then a ranked series of two more sweeps
                for k in range(2):
                    await _game(db, me, opp, winner=me, r1=5, r2=0, at=BASE + timedelta(hours=k), hit=50)
                s = await _series(db, me, opp, winner=me, at=BASE + timedelta(hours=5))
                for k in range(2):
                    await _game(db, me, opp, winner=me, r1=5, r2=0, at=BASE + timedelta(hours=3 + k),
                                ranked=True, series=s, hit=90 if k == 1 else 10)
                await db.execute(text(
                    "UPDATE players SET consecutive_sweeps = 4, record_max_single_hit = 90 WHERE id = :i"),
                    {"i": me})
                await lh._insert(db, "player_achievements", {"player_id": me, "achievement_key": "flawless"})
                await db.commit()
                admin_sid = (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"),
                                              {"i": admin})).scalar()
            async with sm() as db:
                got = await main.admin_reverse_series(main._AdminReverseSeriesReq(
                    admin_steam_id=admin_sid, series_id=str(s), reason="vc test"), db=db)
            assert got["status"] == "reversed"
            row = await _val(sm, "SELECT consecutive_sweeps, record_max_single_hit, gold_earned"
                                 " FROM players WHERE id = :i", i=me)
            held = await _val(sm, "SELECT COUNT(*) FROM player_achievements WHERE player_id = :i", i=me)
            return tuple(row), held[0]

    (sweeps, record, gold), held = _run(go())
    assert sweeps == 2          # the walk over the two valid sweeps
    assert record == 50         # the best valid value; the voided 90 gives way
    assert gold == 1000         # no gold moves (no transaction was planted)
    assert held == 1            # the flawless held stays
    assert no_grant == []       # the recount grants nothing


def test_pg_resolve_void_takes_back_the_count_once_and_never_completes(admin_open, no_grant):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcres") as (c, sm):
            async with sm() as db:
                ps = [await _player(db) for _ in range(4)]
                team = uuid.uuid4()
                await lh._insert(db, "team_series", {"id": team, "status": "active", "t1a_id": ps[0],
                                                     "t1b_id": ps[1], "t2a_id": ps[2], "t2b_id": ps[3]})
                tm = uuid.uuid4()
                await lh._insert(db, "team_matches", {"id": tm, "series_id": team, "t1a_id": ps[0],
                                                      "t1b_id": ps[1], "t2a_id": ps[2], "t2b_id": ps[3],
                                                      "winner_team": 1, "photon_room_id": "vc-%s" % tm})
                await lh._insert(db, "title_ladder_credits", {"player_id": ps[0], "reference_id": str(tm),
                                                              "line": "clown", "mode": "2v2", "delta": 1})
                await lh._insert(db, "title_ladder_credits", {"player_id": ps[1], "reference_id": str(tm),
                                                              "line": "colossus", "mode": "2v2"})
                await lh._insert(db, "title_ladder_progress", {"player_id": ps[0], "line": "clown",
                                                               "games": 5, "tier": 2})
                # a gold ladder's credit made before the column: nothing says its amount
                await lh._insert(db, "title_ladder_credits", {"player_id": ps[2], "reference_id": str(tm),
                                                              "line": "gold_rush", "mode": "2v2"})
                await lh._insert(db, "title_ladder_progress", {"player_id": ps[2], "line": "gold_rush",
                                                               "games": 700, "tier": 1})
                await db.commit()
            async with sm() as db:
                answer = await main.admin_resolve_team_series(str(team), action="void", winner_team=None,
                                                              x_internal_key=INTERNAL_KEY, admin_steam_id=None,
                                                              hmac_signature=None, db=db)
            gold = await _val(sm, "SELECT p.games, c.delta FROM title_ladder_progress p"
                                  " JOIN title_ladder_credits c ON c.player_id = p.player_id"
                                  " WHERE p.player_id = :i", i=ps[2])
            assert answer["status"] == "voided"
            assert (answer["ladder_credits_left"], tuple(gold)) == (1, (700, None))   # left, and said
            first = await _val(sm, "SELECT p.games, p.tier, c.delta FROM title_ladder_progress p"
                                   " JOIN title_ladder_credits c ON c.player_id = p.player_id"
                                   " WHERE p.player_id = :i AND p.line = 'clown'", i=ps[0])
            colossus = await _val(sm, "SELECT delta FROM title_ladder_credits WHERE player_id = :i", i=ps[1])
            status = await _val(sm, "SELECT status FROM team_series WHERE id = :i", i=team)
            async with sm() as db:   # a second recount is a no-op
                await main._void_recount(db, ps)
                await db.commit()
            second = await _val(sm, "SELECT games, tier FROM title_ladder_progress"
                                    " WHERE player_id = :i AND line = 'clown'", i=ps[0])
            return tuple(first), colossus[0], status[0], tuple(second)

    first, colossus, status, second = _run(go())
    assert first == (4, 2, 0)       # one game taken back, the tier kept, the credit spent
    assert colossus == 0            # a 1v1 kind on a 2v2 game counted nothing: spent at 0
    assert status != "completed"    # a voided 2v2 series is never 'completed'
    assert second == (4, 2)
    assert no_grant == []


# The staff void's steps in the order of its text. Every path of a 2v2 series
# takes the players' rows before their queue rows; the bettors come last.
VOID_STEPS = ("SELECT 1 FROM players WHERE id = :pid FOR NO KEY UPDATE",
              '_lock_queue_rows_ordered(db, "team_queue", void_queue_ids)',
              "DELETE FROM team_queue WHERE series_id=:sid",
              "_void_recount(db, _void_members)",
              '_reconcile_team_series_bets(db, sid_uuid, "admin_void")')


def _void_step_order(src):
    """The steps of VOID_STEPS as the void's branch has them, each once."""
    void = src[src.index('if action == "void":'):src.index('if action == "complete":\n        if winner_team')]
    assert [void.count(step) for step in VOID_STEPS] == [1] * len(VOID_STEPS)
    return tuple(sorted(VOID_STEPS, key=void.index))


def test_the_staff_void_takes_the_players_before_the_queue_rows():
    src = _fn_source("admin_resolve_team_series")
    assert _void_step_order(src) == VOID_STEPS


def test_the_staff_void_order_mutant_with_the_queue_rows_first_is_red():
    src = _fn_source("admin_resolve_team_series")
    lock = "        for _pid in sorted({str(p) for p in _void_members}):\n"
    queue = "        void_queue_ids = list((await db.execute(text(\n"
    recount = src.rindex("\n", 0, src.index("_void_recount(db, _void_members)")) + 1
    a, b = src.index(lock), src.index(queue)
    assert a < b < recount
    swapped = src[:a] + src[b:recount] + src[a:b] + src[recount:]
    assert _void_step_order(swapped) != VOID_STEPS


def test_pg_reverse_team_series_takes_back_and_leaves_the_series_cancelled(admin_open, no_grant):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vctrev") as (c, sm):
            async with sm() as db:
                ps = [await _player(db) for _ in range(4)]
                admin = await _player(db)
                admin_sid = (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"),
                                              {"i": admin})).scalar()
                await lh._insert(db, "admin_users", {"steam_id": admin_sid})
                team = uuid.uuid4()
                await lh._insert(db, "team_series", {"id": team, "status": "completed", "winner_team": 1,
                                                     "t1a_id": ps[0], "t1b_id": ps[1],
                                                     "t2a_id": ps[2], "t2b_id": ps[3]})
                tm = uuid.uuid4()
                await lh._insert(db, "team_matches", {"id": tm, "series_id": team, "t1a_id": ps[0],
                                                      "t1b_id": ps[1], "t2a_id": ps[2], "t2b_id": ps[3],
                                                      "winner_team": 1, "photon_room_id": "vc-%s" % tm})
                await lh._insert(db, "title_ladder_credits", {"player_id": ps[2], "reference_id": str(tm),
                                                              "line": "idiot", "mode": "2v2"})
                await lh._insert(db, "title_ladder_progress", {"player_id": ps[2], "line": "idiot",
                                                               "games": 5, "tier": 1})
                await db.commit()
            async with sm() as db:
                await main.admin_reverse_team_series(main._AdminReverseTeamSeriesReq(
                    admin_steam_id=admin_sid, series_id=str(team), reason="vc test"), db=db)
            prog = await _val(sm, "SELECT games, tier FROM title_ladder_progress WHERE player_id = :i", i=ps[2])
            cred = await _val(sm, "SELECT delta FROM title_ladder_credits WHERE player_id = :i", i=ps[2])
            status = await _val(sm, "SELECT status FROM team_series WHERE id = :i", i=team)
            return tuple(prog), cred[0], status[0]

    prog, delta, status = _run(go())
    assert prog == (4, 1)      # the past loss is taken back once, the tier kept
    assert delta == 0
    assert status != "completed"
    assert no_grant == []


# A voided 2v2 game that team 1 won and a credit of each member made before
# 442 (no stored amount): (the slot, its ladder, its count from 5 afterwards).
PAST_2V2 = ((0, "idiot", 5), (1, "decent", 4), (2, "idiot", 4), (3, "decent", 5))


async def _past_2v2_after(prefix, repair):
    """The four counts and stored amounts after two runs of `repair` on one
    and the same start."""
    async with cf_pg.case(prefix) as (c, sm):
        async with sm() as db:
            ps = [await _player(db) for _ in range(4)]
            slots = dict(zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), ps))
            team, tm = uuid.uuid4(), uuid.uuid4()
            await lh._insert(db, "team_series", dict(slots, id=team, status="cancelled"))
            await lh._insert(db, "team_matches", dict(
                slots, id=tm, series_id=team, winner_team=1, photon_room_id="vc-%s" % tm,
                invalidated_at=BASE, invalidation_reason="vc_test"))
            for i, line, _want in PAST_2V2:
                await lh._insert(db, "title_ladder_credits", {"player_id": ps[i], "reference_id": str(tm),
                                                              "line": line, "mode": "2v2"})
                await lh._insert(db, "title_ladder_progress", {"player_id": ps[i], "line": line,
                                                               "games": 5, "tier": 1})
            await db.commit()
        for _ in range(2):
            await repair(sm, ps)
        rows = [await _val(sm, "SELECT p.games, c.delta FROM title_ladder_progress p"
                               " JOIN title_ladder_credits c ON c.player_id = p.player_id"
                               " WHERE p.player_id = :i", i=pid) for pid in ps]
        return [tuple(r) for r in rows]


async def _recount_commit(sm, pids):
    async with sm() as db:
        await main._void_recount(db, pids)
        await db.commit()


def _ladder_mutant(monkeypatch, name, old, new):
    """title_ladders' function `name` with `old`, found once, replaced."""
    src = open(title_ladders.__file__, encoding="utf-8").read()
    node = next(n for n in ast.parse(src).body
                if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
    part = "".join(src.splitlines(keepends=True)[node.lineno - 1:node.end_lineno])
    assert part.count(old) == 1, "the mutant's text is not where the test expects it"
    ns = dict(vars(title_ladders))
    exec(compile(part.replace(old, new), title_ladders.__file__, "exec"), ns)
    monkeypatch.setattr(title_ladders, name, ns[name])


def test_pg_a_past_2v2_credit_is_taken_back_alike_by_the_recount_and_by_443(no_grant):
    """Winner and loser, on a ladder of wins and on one of losses, from the
    same rows: the recount and 443 write the same counts, each game once."""
    cf_pg.require_live_pg()
    want = [(count, 0) for _i, _line, count in PAST_2V2]

    async def by_443(sm, pids):
        await _run_443(sm)

    assert _run(_past_2v2_after("vcpast", _recount_commit)) == want
    assert _run(_past_2v2_after("vcpast4", by_443)) == want
    assert no_grant == []


def test_pg_a_past_2v2_loss_mutant_with_the_null_test_is_red(monkeypatch, no_grant):
    """The IS NOT NULL test back in the first arm: the 2v2 loss reads false,
    nothing is taken back, and the credit is spent all the same."""
    cf_pg.require_live_pg()
    _ladder_mutant(monkeypatch, "void_recount_ladders", "COALESCE(m.winner_id <> CAST(:pid AS uuid),",
                   "COALESCE(m.winner_id IS NOT NULL AND m.winner_id <> CAST(:pid AS uuid),")
    assert _run(_past_2v2_after("vcpastm", _recount_commit)) == [(5, 0), (4, 0), (5, 0), (5, 0)]


def test_pg_the_recount_after_a_retro_void_lowers_the_casual_streak(no_grant):
    """The retro's recount, by the helper it calls (the retro branch's guard is
    test_the_retro_branch_recounts_only_when_it_stamped below)."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcretro") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db), await _player(db)
                for k in range(3):
                    await _game(db, me, opp, winner=me, r1=5, r2=3, at=BASE + timedelta(hours=k))
                g = await _game(db, me, opp, winner=me, r1=5, r2=3, at=BASE + timedelta(hours=4))
                await db.execute(text("UPDATE players SET casual_win_streak = 4 WHERE id = :i"), {"i": me})
                await db.execute(text("UPDATE matches SET invalidated_at = NOW(),"
                                      " invalidation_reason = 'short_duration_pattern_retro' WHERE id = :g"),
                                 {"g": g})
                out = await main._void_recount(db, [me, opp])
                await db.commit()
            row = await _val(sm, "SELECT casual_win_streak FROM players WHERE id = :i", i=me)
            return row[0], out

    streak, out = _run(go())
    assert streak == 3
    assert out["casual_win_streak"] == 1
    assert no_grant == []


# (the other player's Steam id, then both runs and both records after the recount)
DELETED_OPPONENTS = {
    "the_one_row_that_stands_for_deleted_accounts": ("deleted_nameless", (2, 2, 50, 50)),
    "a_row_made_anonymous_after_the_game": ("deleted_0a1b2c3d", (0, 0, 70, 70)),
}


async def _deleted_opponent_world(sm, steam_id):
    """The account and its other opponent; the deleted one's row has this Steam id."""
    async with sm() as db:
        me, opp = await _player(db), await _player(db)
        gone = await _player(db, steam_id=steam_id, deleted_at=BASE)
        for k in range(2):
            await _game(db, me, opp, winner=me, r1=5, r2=0, at=BASE + timedelta(hours=k), hit=50)
        await _game(db, me, gone, winner=gone, r1=2, r2=5, at=BASE + timedelta(hours=3), hit=70)
        await _game(db, me, opp, winner=me, r1=5, r2=0, at=BASE + timedelta(hours=4), hit=90, voided=True)
        await db.execute(text("UPDATE players SET consecutive_sweeps = 9, casual_win_streak = 9,"
                              " record_max_single_hit = 90, record_max_health = 90 WHERE id = :i"), {"i": me})
        await db.commit()
    return me, opp


async def _runs_and_records(sm, pid):
    return tuple(await _val(sm, "SELECT consecutive_sweeps, casual_win_streak, record_max_single_hit,"
                                " record_max_health FROM players WHERE id = :i", i=pid))


@pytest.mark.parametrize("case", sorted(DELETED_OPPONENTS))
def test_pg_the_recount_leaves_out_the_games_whose_report_counted_nothing(no_grant, case):
    """Two casual sweeps, then a lost game against a deleted account with a larger hit, then a
    voided sweep that holds the records. A game told after the deletion stands against the one
    row for all of them, and its report wrote no counter (main._recorded_for_nobody): it ends no
    run and gives no record. A game from before the deletion was counted: it does both."""
    cf_pg.require_live_pg()
    steam_id, want = DELETED_OPPONENTS[case]

    async def go():
        async with cf_pg.case("vcnobody") as (c, sm):
            me, opp = await _deleted_opponent_world(sm, steam_id)
            await _recount_commit(sm, [me, opp])
            return await _runs_and_records(sm, me)

    assert _run(go()) == want
    assert no_grant == []


def test_pg_a_recount_that_raises_a_run_grants_nothing(no_grant):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcraise") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db), await _player(db)
                for k in range(6):   # six valid sweeps, a voided loss between 3 and 4
                    await _game(db, me, opp, winner=me, r1=5, r2=0, at=BASE + timedelta(hours=2 * k))
                await _game(db, me, opp, winner=opp, r1=0, r2=5, at=BASE + timedelta(hours=5), voided=True)
                await db.execute(text("UPDATE players SET consecutive_sweeps = 3 WHERE id = :i"), {"i": me})
                await main._void_recount(db, [me])
                await db.commit()
            row = await _val(sm, "SELECT consecutive_sweeps FROM players WHERE id = :i", i=me)
            held = await _val(sm, "SELECT COUNT(*) FROM player_achievements WHERE player_id = :i", i=me)
            return row[0], held[0]

    sweeps, held = _run(go())
    assert sweeps == 6 and held == 0 and no_grant == []


def test_pg_the_apex_run_is_walked_again_and_the_best_run_stays(no_grant):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcapex") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db), await _player(db)
                games = []
                for k in range(3):
                    g = await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE + timedelta(hours=k), ranked=True)
                    games.append(g)
                    await lh._insert(db, "title_ladder_credits", {
                        "player_id": me, "reference_id": str(g), "line": "apex", "mode": "1v1",
                        "credited_at": BASE + timedelta(hours=k)})
                await lh._insert(db, "title_ladder_progress", {"player_id": me, "line": "apex",
                                                               "games": 3, "tier": 1, "streak": 3})
                await db.execute(text("UPDATE matches SET invalidated_at = NOW() WHERE id = :g"),
                                 {"g": games[-1]})
                await main._void_recount(db, [me])
                await db.commit()
            row = await _val(sm, "SELECT streak, games, tier FROM title_ladder_progress WHERE player_id = :i",
                             i=me)
            return tuple(row)

    assert _run(go()) == (2, 3, 1)


async def _wear(db, pid, sku):
    await db.execute(text("UPDATE players SET active_title_id = (SELECT id FROM shop_items WHERE sku = :s)"
                          " WHERE id = :i"), {"s": sku, "i": pid})


async def _claim(db, pid, game, won):
    """The hook for one ranked 1v1 game of one player; the caller commits."""
    return await title_ladders.record_completed_games(
        db, [pid], mode="1v1", reference_id=str(game), rows={str(pid): {"won": won, "lost": not won}})


async def _claims_that_cross():
    """Two reports of one player: the first begins, the second begins, claims
    a win and commits, then the first claims a loss and commits. The Apex run
    as the hook left it, after a recount, and after 443 (another game of the
    player is voided, so that 443 walks the player)."""
    async with cf_pg.case("vccross") as (c, sm):
        async with sm() as db:
            me, opp = await _player(db), await _player(db)
            await _wear(db, me, "title_ladder_apex_1")
            await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE, voided=True)
            won = await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE + timedelta(hours=1), ranked=True)
            lost = await _game(db, me, opp, winner=opp, r1=2, r2=5, at=BASE + timedelta(hours=2), ranked=True)
            await db.commit()
        run = "SELECT streak FROM title_ladder_progress WHERE player_id = :i AND line = 'apex'"
        seen = []
        async with sm() as first, sm() as second:
            began = (await first.execute(text("SELECT NOW()"))).scalar()
            assert (await second.execute(text("SELECT NOW()"))).scalar() > began
            await _claim(second, me, won, True)
            await second.commit()
            await _claim(first, me, lost, False)
            await first.commit()
        seen.append((await _val(sm, run, i=me))[0])
        await _recount_commit(sm, [me])
        seen.append((await _val(sm, run, i=me))[0])
        await _run_443(sm)
        seen.append((await _val(sm, run, i=me))[0])
        return seen


def test_pg_the_apex_walk_reads_the_claims_in_the_order_they_were_made(no_grant):
    """The last claim is a loss, so the run is 0, whichever report began first."""
    cf_pg.require_live_pg()
    assert _run(_claims_that_cross()) == [0, 0, 0]
    assert no_grant == []


def test_pg_the_claim_order_mutant_with_the_columns_own_clock_is_red(monkeypatch, no_grant):
    cf_pg.require_live_pg()
    _ladder_mutant(monkeypatch, "record_completed_games",
                   "CAST(:delta AS integer), clock_timestamp())", "CAST(:delta AS integer), NOW())")
    assert _run(_claims_that_cross()) == [0, 1, 1]


async def _joined_run(then, *, voided=True, held=False):
    """Three worn Apex wins, a loss, three worn wins: best run 3. With `voided`
    the loss is voided and a recount joins the run to 6, past tier 2 (5). Then
    each (won, title) of `then` is claimed. After each: (best run, tier, run)
    and the skus granted so far through the hook's own events."""
    async with cf_pg.case("vcjoin") as (c, sm):
        async with sm() as db:
            me, opp = await _player(db), await _player(db)
            if held:
                await db.execute(text(
                    "INSERT INTO player_items (player_id, item_id, purchase_price)"
                    " SELECT :i, id, 0 FROM shop_items WHERE sku = 'title_ladder_apex_2'"), {"i": me})
            await _wear(db, me, "title_ladder_apex_1")
            for k in range(7):
                g = await _game(db, me, opp, winner=opp if k == 3 else me, r1=2 if k == 3 else 5,
                                r2=5 if k == 3 else 2, at=BASE + timedelta(hours=k), ranked=True,
                                voided=voided and k == 3)
                await lh._insert(db, "title_ladder_credits", {
                    "player_id": me, "reference_id": str(g), "line": "apex", "mode": "1v1",
                    "credited_at": BASE + timedelta(hours=k)})
            await lh._insert(db, "title_ladder_progress", {
                "player_id": me, "line": "apex", "games": 3, "tier": 1, "streak": 3})
            await db.commit()
        await _recount_commit(sm, [me])
        steps, granted = [], []
        for k, (won, title) in enumerate(then):
            async with sm() as db:
                await _wear(db, me, title)
                g = await _game(db, me, opp, winner=me if won else opp, r1=5 if won else 2,
                                r2=2 if won else 5, at=BASE + timedelta(days=1, hours=k), ranked=True)
                for e in await _claim(db, me, g, won):
                    granted += e["granted_skus"]
                await db.commit()
            row = await _val(sm, "SELECT games, tier, streak FROM title_ladder_progress"
                                 " WHERE player_id = :i AND line = 'apex'", i=me)
            steps.append((tuple(row), list(granted)))
        return steps


APEX_1, OTHER, PAID = "title_ladder_apex_1", "title_clown", ["title_ladder_apex_2"]
# (the games after the recount, extra keywords, the state after each game)
JOINED_RUNS = {
    "a_worn_loss_pays_it_and_the_games_after_pay_nothing": (
        [(False, APEX_1), (True, APEX_1), (False, APEX_1)], {},
        [((6, 2, 0), PAID), ((6, 2, 1), PAID), ((6, 2, 0), PAID)]),
    "another_title_keeps_it_and_the_next_worn_win_pays_it": (
        [(True, OTHER), (False, OTHER), (True, APEX_1), (True, APEX_1)], {},
        [((6, 1, 0), []), ((6, 1, 0), []), ((6, 2, 1), PAID), ((6, 2, 2), PAID)]),
    "another_title_keeps_it_and_the_next_worn_loss_pays_it": (
        [(False, OTHER), (False, APEX_1), (False, APEX_1)], {},
        [((6, 1, 0), []), ((6, 2, 0), PAID), ((6, 2, 0), PAID)]),
    "a_worn_win_pays_it_as_before": (
        [(True, APEX_1), (False, APEX_1)], {},
        [((7, 2, 7), PAID), ((7, 2, 0), PAID)]),
    "a_rung_held_already_pays_nothing": (
        [(False, APEX_1), (True, APEX_1)], {"held": True},
        [((6, 2, 0), []), ((6, 2, 1), [])]),
    "control_with_no_void_a_loss_pays_nothing": (
        [(False, APEX_1), (False, OTHER), (True, APEX_1)], {"voided": False},
        [((3, 1, 0), []), ((3, 1, 0), []), ((3, 1, 1), [])]),
}


@pytest.mark.parametrize("case", sorted(JOINED_RUNS))
def test_pg_a_run_that_a_recount_joined_pays_its_rung_once(no_grant, case):
    cf_pg.require_live_pg()
    then, how, want = JOINED_RUNS[case]
    assert _run(_joined_run(then, **how)) == want
    paid = want[-1][1]
    assert [sku for _pid, sku in no_grant] == paid   # the writer itself was called once a rung


# (old, new, the case that turns red, its states under the mutant)
JOINED_MUTANTS = {
    "a_worn_loss_keeps_the_run_but_does_not_pay_it": (
        "                \"won\": won})).one()\n",
        "                \"won\": won})).one()\n            if not won:\n                continue\n",
        "a_worn_loss_pays_it_and_the_games_after_pay_nothing",
        [((6, 1, 0), []), ((6, 2, 1), PAID), ((6, 2, 0), PAID)]),
    "a_worn_loss_forgets_the_run": (
        "\"                        title_ladder_progress.streak \"\n"
        "        \"                        + CASE WHEN CAST(:won AS boolean) THEN 1 ELSE 0 END), \"",
        "\"                        CASE WHEN CAST(:won AS boolean) \"\n"
        "        \"                             THEN title_ladder_progress.streak + 1 ELSE 0 END), \"",
        "a_worn_loss_pays_it_and_the_games_after_pay_nothing",
        [((3, 1, 0), []), ((3, 1, 1), []), ((3, 1, 0), [])]),
    "another_title_forgets_the_run": (
        "updated_at = NOW(), \"\n"
        "        \"       games = GREATEST(title_ladder_progress.games, \"\n"
        "        \"                        title_ladder_progress.streak) \"",
        "updated_at = NOW() \"",
        "another_title_keeps_it_and_the_next_worn_win_pays_it",
        [((3, 1, 0), []), ((3, 1, 0), []), ((3, 1, 1), []), ((3, 1, 2), [])]),
}


@pytest.mark.parametrize("mutant", sorted(JOINED_MUTANTS))
def test_pg_a_joined_run_mutant_is_red(monkeypatch, no_grant, mutant):
    cf_pg.require_live_pg()
    old, new, case, states = JOINED_MUTANTS[mutant]
    _ladder_mutant(monkeypatch, "record_completed_games", old, new)
    then, how, want = JOINED_RUNS[case]
    assert states != want
    assert _run(_joined_run(then, **how)) == states
    assert [sku for _pid, sku in no_grant] == states[-1][1]


def test_pg_a_late_play_gold_credit_goes_with_its_voided_game(no_grant):
    """A gold ladder's game credit (30) and its late supplement (500): the void
    of the game takes back both, once."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vclate") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db), await _player(db)
                g = await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE, ranked=True)
                for ref, d in ((str(g), 30), (title_ladders.late_reference(g, "slayer"), 500)):
                    await lh._insert(db, "title_ladder_credits", {
                        "player_id": me, "reference_id": ref, "line": "gold_rush", "mode": "1v1", "delta": d})
                await lh._insert(db, "title_ladder_progress", {"player_id": me, "line": "gold_rush",
                                                               "games": 1530, "tier": 2})
                await db.commit()
                before = []
                for _ in range(2):   # valid: nothing moves; voided: both go; again: nothing
                    await main._void_recount(db, [me])
                    before.append((await db.execute(text(
                        "SELECT games FROM title_ladder_progress WHERE player_id = :i"), {"i": me})).scalar())
                    await db.execute(text("UPDATE matches SET invalidated_at = NOW() WHERE id = :g"), {"g": g})
                await main._void_recount(db, [me])
                await db.commit()
            row = await _val(sm, "SELECT games, tier FROM title_ladder_progress WHERE player_id = :i", i=me)
            left = await _val(sm, "SELECT COUNT(*) FROM title_ladder_credits"
                                  " WHERE player_id = :i AND delta <> 0", i=me)
            return before, tuple(row), left[0]

    before, row, left = _run(go())
    assert before == [1530, 1000]
    assert row == (1000, 2) and left == 0
    assert no_grant == []


# (the other game's hit, is it voided, its cards for `me`, the record afterwards)
RECORD_CASES = {
    "a_larger_voided_game_that_never_set_it": (200, True, ("Grow",), 50),
    "a_larger_valid_game_whose_build_does_not_qualify": (200, False, ("Grow",), 50),
    "a_valid_game_of_the_same_value_whose_build_does_not_qualify": (90, False, ("Grow",), 50),
    "control_a_valid_game_holds_the_same_value": (90, False, (), 90),
}


async def _record_world(sm, case):
    hit, voided, cards, _want = RECORD_CASES[case]
    async with sm() as db:
        me, opp = await _player(db), await _player(db)
        await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE, hit=50)
        gone = await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE + timedelta(hours=1), hit=90, voided=True)
        # its ladder credit, made before the column: one game, no stored amount
        await lh._insert(db, "title_ladder_credits", {"player_id": me, "reference_id": str(gone),
                                                      "line": "clown", "mode": "1v1"})
        await lh._insert(db, "title_ladder_progress", {"player_id": me, "line": "clown", "games": 5, "tier": 2})
        await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE + timedelta(hours=2), hit=hit, voided=voided,
                    cards=[(me, n) for n in cards])
        await db.execute(text("UPDATE players SET record_max_single_hit = 90, record_max_health = 90,"
                              " casual_win_streak = 3 WHERE id = :i"), {"i": me})
        await db.commit()
    return me, opp


@pytest.mark.parametrize("case", sorted(RECORD_CASES))
def test_pg_a_record_gives_way_whatever_larger_game_never_set_it(no_grant, case):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcrec") as (c, sm):
            me, opp = await _record_world(sm, case)
            async with sm() as db:
                await main._void_recount(db, [me, opp])
                await db.commit()
            return tuple(await _val(sm, "SELECT record_max_single_hit, record_max_health FROM players"
                                        " WHERE id = :i", i=me))

    assert _run(go()) == (RECORD_CASES[case][3],) * 2


# Each mutant lets an equal value hold the record whatever the build was.
RECORD_MUTANTS = {
    "hit": ("valid AND qual AND hit >= p.record_max_single_hit",
            "valid AND (hit = p.record_max_single_hit OR (qual AND hit > p.record_max_single_hit))", (90, 50)),
    "health": ("valid AND qual AND hp >= p.record_max_health",
               "valid AND (hp = p.record_max_health OR (qual AND hp > p.record_max_health))", (50, 90)),
}


@pytest.mark.parametrize("where", ["recount", "443"])
@pytest.mark.parametrize("mutant", sorted(RECORD_MUTANTS))
def test_pg_a_record_mutant_that_forgets_the_build_is_red(monkeypatch, no_grant, mutant, where):
    cf_pg.require_live_pg()
    old, new, want = RECORD_MUTANTS[mutant]
    src = (_fn_source("_void_recount") if where == "recount"
           else _sql_file("443_void_counters_repair.sql"))
    assert src.count(old) == 1, "the mutant's text is not where the test expects it"

    async def go():
        async with cf_pg.case("vcrecm") as (c, sm):
            me, opp = await _record_world(
                sm, "a_valid_game_of_the_same_value_whose_build_does_not_qualify")
            if where == "recount":
                monkeypatch.setattr(main, "_void_recount",
                                    _compiled("_void_recount", src.replace(old, new)))
                await _recount_commit(sm, [me, opp])
            else:
                await _run_sql(sm, src.replace(old, new), "SELECT 'VC 443 rows changed: '")
            return tuple(await _val(sm, "SELECT record_max_single_hit, record_max_health FROM players"
                                        " WHERE id = :i", i=me))

    assert _run(go()) == want


# -- 443, run whole on a built case ----------------------------------------------

def _sql_file(name):
    with open(os.path.join(HERE, "..", "sql", name), encoding="utf-8") as fh:
        return fh.read()


async def _run_sql(sm, sql, report):
    """A repair file on a connection with no transaction open: all of it up to
    its report line, the report, the rest (its COMMIT). Returns the report."""
    at = sql.index(report)
    end = sql.index(";", at) + 1
    async with sm() as db:
        raw = await (await db.connection()).get_raw_connection()
        conn = raw.driver_connection
        try:
            await conn.execute(sql[:at])
            said = await conn.fetchval(sql[at:end])
            await conn.execute(sql[end:])
        except BaseException:
            await conn.execute("ROLLBACK")
            raise
    return said


async def _run_443(sm):
    return await _run_sql(sm, _sql_file("443_void_counters_repair.sql"), "SELECT 'VC 443 rows changed: '")


@pytest.mark.parametrize("case", sorted(RECORD_CASES))
def test_pg_443_writes_what_the_recount_writes_and_a_second_run_nothing(no_grant, case):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vc443") as (c, sm):
            me, opp = await _record_world(sm, case)
            got, said = [], []
            for _ in range(2):
                said.append(await _run_443(sm))
                got.append(tuple(await _val(sm, "SELECT p.casual_win_streak, p.record_max_single_hit,"
                                                " p.record_max_health,"
                                                " l.games, l.tier FROM players p JOIN title_ladder_progress l"
                                                " ON l.player_id = p.id WHERE p.id = :i", i=me)))
            async with sm() as db:
                out = await main._void_recount(db, [me, opp])
            return got, said, out

    got, said, out = _run(go())
    valid_games = 2 if not RECORD_CASES[case][1] else 1
    # one ladder game back, once; the tier stays
    assert got == [(valid_games, RECORD_CASES[case][3], RECORD_CASES[case][3], 4, 2)] * 2
    d6 = int(RECORD_CASES[case][3] != 90)
    assert said == ["VC 443 rows changed: %d (d1 0, d2 1, d3 0, d4 1, d5 1, d6 %d)" % (3 + d6, d6),
                    "VC 443 rows changed: 0 (d1 0, d2 0, d3 0, d4 0, d5 0, d6 0)"]
    assert all(out[c] == 0 for c in main._VOID_RECOUNT_COLUMNS), out   # nothing left for the recount
    assert out["count_rows"] == 0 and out["credits_spent"] == 0, out


async def _unknown_amount_world(sm):
    """A voided 1v1 game with three credits made before the column: a gold and
    a card ladder, whose amounts nothing says, and one that counts games."""
    async with sm() as db:
        me, opp = await _player(db), await _player(db)
        third = await _player(db)
        g = await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE, ranked=True, voided=True)
        h = await _game(db, me, third, winner=me, r1=5, r2=2, at=BASE + timedelta(hours=1), ranked=True,
                        voided=True)
        for pid, game, line, games in ((me, g, "gold_rush", 1530), (opp, g, "clown", 5),
                                       (third, h, "colossus", 40)):
            await lh._insert(db, "title_ladder_credits", {"player_id": pid, "reference_id": str(game),
                                                          "line": line, "mode": "1v1"})
            await lh._insert(db, "title_ladder_progress", {"player_id": pid, "line": line, "games": games,
                                                           "tier": 1})
        await db.commit()
    return [me, opp, third]


async def _ladder_state(sm, pids):
    return [tuple(await _val(sm, "SELECT p.games, c.delta FROM title_ladder_progress p"
                                 " JOIN title_ladder_credits c ON c.player_id = p.player_id"
                                 " WHERE p.player_id = :i", i=pid)) for pid in pids]


LEFT_ALONE = [(1530, None), (4, 0), (40, None)]   # gold, games, card


def test_pg_a_credit_without_an_amount_is_left_and_counted_by_the_recount(no_grant, capsys):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcleft") as (c, sm):
            pids = await _unknown_amount_world(sm)
            seen = []
            for _ in range(2):
                async with sm() as db:
                    seen.append((await main._void_recount(db, pids))["unknown"])
                    await db.commit()
            return seen, await _ladder_state(sm, pids), await _run_443(sm)

    capsys.readouterr()
    seen, state, said = _run(go())
    assert seen == [2, 2] and state == LEFT_ALONE
    assert said == "VC 443 rows changed: 0 (d1 0, d2 0, d3 0, d4 0, d5 0, d6 0)"   # 443 has nothing to add
    printed = capsys.readouterr().out
    assert printed.count(": 1 taken back") == 1     # the one amount that went, once
    assert no_grant == []


# The tables a credit's reference can name, each with its id as primary key.
ID_TABLES = {"matches", "team_matches", "ranked_series", "team_series"}


class _Kept:
    """The session a recount gets, with each statement and its values kept."""

    def __init__(self, db):
        self.db, self.kept = db, []

    async def execute(self, statement, params=None):
        self.kept.append((statement.text, params or {}))
        return await self.db.execute(statement, params or {})


def _read_whole(plan):
    """The tables of ID_TABLES that a plan reads with no condition on a key."""
    out, nodes = set(), [plan[0]["Plan"]]
    while nodes:
        node = nodes.pop()
        below = node.get("Plans", [])
        nodes += below
        if node.get("Relation Name") in ID_TABLES and not any("Index Cond" in n for n in [node] + below):
            out.add(node["Relation Name"])
    return out


async def _plan(db, sql, params):
    got = (await db.execute(text("EXPLAIN (FORMAT JSON) " + sql), params)).scalar()
    return json.loads(got) if isinstance(got, str) else got


def test_pg_the_ladder_recount_reads_no_table_of_games_whole(no_grant):
    """Each statement of the recount that joins a game or a series reaches it
    by its key. Whole reads, and the two joins that read a whole index, are
    switched off for the planner, so one that still stands in a plan stands
    there because no key can serve the join. The table of games gets 2,000 more
    first: of an almost empty one a whole index costs as little as one key."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcplan") as (c, sm):
            pids = await _unknown_amount_world(sm)
            async with sm() as db:
                await db.execute(text(
                    "INSERT INTO matches SELECT r.* FROM matches m, generate_series(1, 2000) n,"
                    " LATERAL jsonb_populate_record(m, jsonb_build_object('id', gen_random_uuid(),"
                    "                               'photon_room_id', 'vc-fill-' || n)) r"
                    " WHERE m.id = (SELECT id FROM matches LIMIT 1)"))
                await db.execute(text("ANALYZE matches"))
                kept = _Kept(db)
                await title_ladders.void_recount_ladders(kept, pids[:1])
                reads = [(sql, params) for sql, params in kept.kept if "JOIN matches m" in sql]
                for way in ("seqscan", "hashjoin", "mergejoin"):
                    await db.execute(text("SET LOCAL enable_%s = off" % way))
                found = [_read_whole(await _plan(db, sql, params)) for sql, params in reads]
                control = _read_whole(await _plan(db, "SELECT m.winner_id FROM title_ladder_credits c"
                                                      " JOIN matches m ON m.id::text = c.reference_id", {}))
                await db.rollback()
            return found, control

    found, control = _run(go())
    assert control == {"matches"}, "the reader of plans sees no whole read where one must stand"
    assert found == [set(), set()]


def test_pg_a_reference_of_another_shape_stops_no_recount(no_grant):
    """References that are no id of the server's own form are passed over: the
    recount neither fails on one nor takes it back; the late supplement of a
    voided game still goes with its game."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcshape") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db), await _player(db)
                g = await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE, ranked=True, voided=True)
                odd = ["", "a series of old", "#late-slayer", str(g)[:-1], str(g) + "0", "{%s}" % g]
                for ref in odd + [title_ladders.late_reference(g, "slayer")]:
                    await lh._insert(db, "title_ladder_credits", {
                        "player_id": me, "reference_id": ref, "line": "gold_rush", "mode": "1v1", "delta": 100})
                await lh._insert(db, "title_ladder_progress", {"player_id": me, "line": "gold_rush",
                                                               "games": 1000, "tier": 1})
                await db.commit()
            await _recount_commit(sm, [me])
            games = await _val(sm, "SELECT games FROM title_ladder_progress WHERE player_id = :i", i=me)
            left = await _val(sm, "SELECT COUNT(*) FROM title_ladder_credits"
                                  " WHERE player_id = :i AND delta = 100", i=me)
            return games[0], left[0], len(odd)

    games, left, odd = _run(go())
    assert (games, left) == (900, odd)
    assert no_grant == []


@pytest.mark.parametrize("case", sorted(DELETED_OPPONENTS))
def test_pg_443_leaves_out_the_games_whose_report_counted_nothing(no_grant, case):
    """The recount's two cases, by 443: the same values, and a second run writes nothing. The
    deleted account has a voided game of its own here, so that 443 walks its row too: the one
    row for all of them keeps its numbers, an anonymised one gets its own runs (no sweep, two
    wins)."""
    cf_pg.require_live_pg()
    steam_id, want = DELETED_OPPONENTS[case]

    async def go():
        async with cf_pg.case("vcnobody443") as (c, sm):
            me, opp = await _deleted_opponent_world(sm, steam_id)
            async with sm() as db:
                nobody = (await db.execute(text("SELECT id FROM players WHERE deleted_at IS NOT NULL"))).scalar_one()
                await _game(db, opp, nobody, winner=nobody, r1=0, r2=5, at=BASE - timedelta(hours=1))
                await _game(db, opp, nobody, winner=nobody, r1=0, r2=5, at=BASE - timedelta(hours=2), voided=True)
                await db.execute(text("UPDATE players SET consecutive_sweeps = 1, casual_win_streak = 1"
                                      " WHERE id = :i AND steam_id <> 'deleted_nameless'"), {"i": nobody})
                await db.commit()
            said = [await _run_443(sm), await _runs_and_records(sm, me), await _run_443(sm)]
            return said, (await _runs_and_records(sm, nobody))[:2]

    said, nobody = _run(go())
    first, his = (("3 (d1 1, d2 1, d3 0, d4 0, d5 0, d6 1)", (0, 0)) if steam_id == "deleted_nameless"
                  else ("5 (d1 2, d2 2, d3 0, d4 0, d5 0, d6 1)", (0, 2)))
    assert said == ["VC 443 rows changed: " + first, want,
                    "VC 443 rows changed: 0 (d1 0, d2 0, d3 0, d4 0, d5 0, d6 0)"]
    assert nobody == his
    assert no_grant == []


# -- rules that no other case holds ---------------------------------------------

def test_pg_the_bounce_record_reads_the_players_own_seat(no_grant):
    """A voided game held the bounce record (90), once from each seat; the other
    seat's number of the valid game (77) is never the player's."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcbounce") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db, record_bounce_kill=90), await _player(db, record_bounce_kill=90)
                for k, (mine, his, voided) in enumerate(((40, 77, False), (90, 90, True))):
                    g = await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE + timedelta(hours=k),
                                    voided=voided)
                    await db.execute(text("UPDATE matches SET p1_best_bounce_kill = :a, p2_best_bounce_kill = :b"
                                          " WHERE id = :g"), {"a": mine, "b": his, "g": g})
                await db.commit()
            await _recount_commit(sm, [me, opp])
            return [(await _val(sm, "SELECT record_bounce_kill FROM players WHERE id = :i", i=i))[0]
                    for i in (me, opp)]

    assert _run(go()) == [40, 77]


@pytest.mark.parametrize("repair", ["recount", "443"])
def test_pg_the_runs_begin_at_the_counters_first_day(no_grant, repair):
    """Three valid casual sweeps, the first a day before the counters existed:
    both runs are 2. 443 writes them as D1 and D2."""
    cf_pg.require_live_pg()
    since = datetime(2026, 7, 12, tzinfo=timezone.utc)     # written here, not read from the code

    async def go():
        async with cf_pg.case("vcsince") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db), await _player(db)
                for at in (since - timedelta(days=1), since, since + timedelta(days=1)):
                    await _game(db, me, opp, winner=me, r1=5, r2=0, at=at)
                await _game(db, me, opp, winner=me, r1=5, r2=0, at=since + timedelta(days=2), voided=True)
                await db.execute(text("UPDATE players SET consecutive_sweeps = 4, casual_win_streak = 4"
                                      " WHERE id = :i"), {"i": me})
                await db.commit()
            said = None
            if repair == "recount":
                await _recount_commit(sm, [me, opp])
            else:
                said = await _run_443(sm)
            return tuple(await _val(sm, "SELECT consecutive_sweeps, casual_win_streak FROM players"
                                        " WHERE id = :i", i=me)), said

    runs, said = _run(go())
    assert runs == (2, 2)
    assert said in (None, "VC 443 rows changed: 2 (d1 1, d2 1, d3 0, d4 0, d5 0, d6 0)")


def test_pg_a_credit_keyed_by_its_series_is_taken_back_and_never_below_zero(no_grant):
    """Claims made before per-game ids name the series: a voided 1v1 and a
    voided 2v2 one are taken back once, the games ladder of 1 stops at 0."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcseries") as (c, sm):
            async with sm() as db:
                ps = [await _player(db) for _ in range(4)]
                s = await _series(db, ps[0], ps[1], winner=ps[0], at=BASE, voided=True)
                team = uuid.uuid4()
                await lh._insert(db, "team_series", {
                    "id": team, "status": "cancelled", "winner_team": 1, "t1a_id": ps[0], "t1b_id": ps[1],
                    "t2a_id": ps[2], "t2b_id": ps[3], "invalidated_at": BASE})
                for pid, ref, line, mode, delta, games in (
                        (ps[0], s, "decent", "1v1", None, 5), (ps[1], s, "idiot", "1v1", None, 5),
                        (ps[2], team, "idiot", "2v2", None, 5), (ps[3], team, "clown", "2v2", 3, 1)):
                    await lh._insert(db, "title_ladder_credits", dict(
                        {"player_id": pid, "reference_id": str(ref), "line": line, "mode": mode},
                        **({} if delta is None else {"delta": delta})))
                    await lh._insert(db, "title_ladder_progress", {"player_id": pid, "line": line,
                                                                   "games": games, "tier": 1})
                await db.commit()
            for _ in range(2):
                await _recount_commit(sm, ps)
            return await _ladder_state(sm, ps)

    assert _run(go()) == [(4, 0), (4, 0), (4, 0), (0, 0)]
    assert no_grant == []


def test_pg_a_loaded_player_does_not_write_its_old_numbers_back(no_grant):
    """The session holds the player when the recount writes the row. A later
    write of the same session leaves the recounted run as it is."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcloaded") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db, consecutive_sweeps=2), await _player(db)
                for k in range(2):
                    await _game(db, me, opp, winner=me, r1=5, r2=0, at=BASE + timedelta(hours=k), voided=k == 1)
                await db.commit()
            async with sm() as db:
                row = (await db.execute(main.select(main.Player).where(main.Player.id == me))).scalar_one()
                held = row.consecutive_sweeps
                await main._void_recount(db, [me])
                seen = row.consecutive_sweeps
                row.consecutive_sweeps = seen + 1      # the next report of the same session counts on
                await db.commit()
            return held, seen, (await _val(sm, "SELECT consecutive_sweeps FROM players WHERE id = :i", i=me))[0]

    assert _run(go()) == (2, 1, 2)


def test_pg_two_reversals_at_once_take_back_once(admin_open, no_grant):
    """Two staff answers for one series on two connections: one reverses, the
    other reads the first one's result under the lock."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vctwo") as (c, sm):
            async with sm() as db:
                me, opp, admin = await _player(db), await _player(db), await _player(db)
                admin_sid = (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"),
                                              {"i": admin})).scalar()
                await lh._insert(db, "admin_users", {"steam_id": admin_sid})
                s = await _series(db, me, opp, winner=me, at=BASE)
                g = await _game(db, me, opp, winner=me, r1=5, r2=0, at=BASE, ranked=True, series=s)
                await lh._insert(db, "title_ladder_credits", {"player_id": me, "reference_id": str(g),
                                                              "line": "clown", "mode": "1v1", "delta": 1})
                await lh._insert(db, "title_ladder_progress", {"player_id": me, "line": "clown",
                                                               "games": 5, "tier": 1})
                await db.commit()

            async def reverse():
                async with sm() as db:
                    return (await main.admin_reverse_series(main._AdminReverseSeriesReq(
                        admin_steam_id=admin_sid, series_id=str(s), reason="vc test"), db=db))["status"]
            said = await asyncio.gather(reverse(), reverse())
            return sorted(said), await _ladder_state(sm, [me])

    assert _run(go()) == (["already_invalidated", "reversed"], [(4, 0)])


def test_pg_443_goes_on_past_a_credit_without_an_amount(no_grant):
    """The same rows, straight into 443, three times: it prints the two credits
    that it leaves, takes the third one back once, and never marks a credit it
    left as taken back."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcleft4") as (c, sm):
            pids = await _unknown_amount_world(sm)
            said, state = [], []
            for report in ("rows changed", "credits left", "rows changed"):
                said.append(await _run_sql(sm, _sql_file("443_void_counters_repair.sql"),
                                           "SELECT 'VC 443 %s: '" % report))
                state.append(await _ladder_state(sm, pids))
            async with sm() as db:
                left = (await main._void_recount(db, pids))["unknown"]
            return said, state, left

    said, state, left = _run(go())
    assert said == ["VC 443 rows changed: 2 (d1 0, d2 0, d3 0, d4 1, d5 1, d6 0)",
                    "VC 443 credits left: 2 (no stored amount)",
                    "VC 443 rows changed: 0 (d1 0, d2 0, d3 0, d4 0, d5 0, d6 0)"]
    assert state == [LEFT_ALONE] * 3
    assert left == 2                                # and the recount still knows them
    assert no_grant == []


def test_pg_443_keeps_a_report_that_commits_while_it_waits(no_grant):
    """A report holds the player's row and commits one more casual win while 443
    runs: the repair's walk counts that game."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcwait") as (c, sm):
            me, opp = await _record_world(sm, "control_a_valid_game_holds_the_same_value")
            async with sm() as db:
                await db.execute(text("SELECT 1 FROM players WHERE id = :i FOR NO KEY UPDATE"), {"i": me})
                await _game(db, me, opp, winner=me, r1=5, r2=2, at=BASE + timedelta(hours=3))
                await db.execute(text("UPDATE players SET casual_win_streak = casual_win_streak + 1"
                                      " WHERE id = :i"), {"i": me})
                job = asyncio.ensure_future(_run_443(sm))
                await asyncio.sleep(1.5)
                waited = not job.done()
                await db.commit()
            await job
            return waited, (await _val(sm, "SELECT casual_win_streak FROM players WHERE id = :i", i=me))[0]

    waited, streak = _run(go())
    assert waited, "443 did not wait for the report's row: the case proves nothing"
    assert streak == 3   # two valid games before, one while it waited; the voided one counts no more


def test_pg_443_rollback_puts_back_all_values_or_none(no_grant):
    """The rollback file as it stands changes nothing. A copy that holds the
    values puts them back while 443's values stand, and writes nothing when one
    of them has moved."""
    cf_pg.require_live_pg()
    back, report = _sql_file("rollback_443_void_counters_repair.sql"), "SELECT 'VC rollback 443 rows put back: '"
    mark = "-- PRIVATE COPY: INSERT INTO vc_back VALUES (...), (...);"
    assert back.count(mark) == 1

    async def go():
        async with cf_pg.case("vcback") as (c, sm):
            me, _ = await _record_world(sm, "a_larger_voided_game_that_never_set_it")

            async def state():
                return tuple(await _val(sm, "SELECT p.casual_win_streak, p.record_max_single_hit, l.games, cr.delta"
                                            " FROM players p JOIN title_ladder_progress l ON l.player_id = p.id"
                                            " JOIN title_ladder_credits cr ON cr.player_id = p.id"
                                            " WHERE p.id = :i", i=me))
            ref = (await _val(sm, "SELECT reference_id FROM title_ladder_credits WHERE player_id = :i", i=me))[0]
            rows = ("INSERT INTO vc_back VALUES ('%s', 'casual_win_streak', '', 3, 1),"
                    " ('%s', 'record_max_single_hit', '', 90, 50), ('%s', 'games', 'clown', 5, 4),"
                    " ('%s', 'delta', '%s', NULL, 0);" % (me, me, me, me, ref))
            seen, said = [await state()], []
            await _run_443(sm)
            seen.append(await state())
            said.append(await _run_sql(sm, back, report))
            seen.append(await state())
            async with sm() as db:
                await db.execute(text("UPDATE players SET casual_win_streak = 2 WHERE id = :i"), {"i": me})
                await db.commit()
            with pytest.raises(Exception, match="rollback 443: 3 of 4 values"):
                await _run_sql(sm, back.replace(mark, rows), report)
            seen.append(await state())
            async with sm() as db:
                await db.execute(text("UPDATE players SET casual_win_streak = 1 WHERE id = :i"), {"i": me})
                await db.commit()
            said.append(await _run_sql(sm, back.replace(mark, rows), report))
            seen.append(await state())
            return seen, said

    seen, said = _run(go())
    assert seen == [(3, 90, 5, None), (1, 50, 4, 0), (1, 50, 4, 0), (2, 50, 4, 0), (3, 90, 5, None)]
    assert said == ["VC rollback 443 rows put back: 0", "VC rollback 443 rows put back: 4"]


def test_pg_442_rollback_keeps_the_column_while_a_taken_back_mark_stands(no_grant):
    cf_pg.require_live_pg()
    down = _sql_file("rollback_442_void_counters_credit_delta.sql")

    async def go():
        # with_355=False: the case builds a schema of its own, never a pool one.
        async with cf_pg.case("vcdown", with_355=False) as (c, sm):
            me, _ = await _record_world(sm, "control_a_valid_game_holds_the_same_value")
            await _run_443(sm)
            with pytest.raises(Exception, match="rollback 442: 1 claim"):
                await _run_sql(sm, down, "ALTER TABLE")
            there = "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = current_schema()" \
                    " AND table_name = 'title_ladder_credits' AND column_name = 'delta'"
            seen = [(await _val(sm, there))[0]]
            async with sm() as db:
                await db.execute(text("DELETE FROM title_ladder_credits WHERE player_id = :i"), {"i": me})
                await db.commit()
            for _ in range(2):
                await _run_sql(sm, down, "ALTER TABLE")
                seen.append((await _val(sm, there))[0])
            return seen

    assert _run(go()) == [1, 0, 0]


# -- R1, the pre-reset check (no database: the writer and two Player stand-ins) --

def _writer(monkeypatch, winner_sweeps, loser_sweeps, swept_now, winner_casual=0, loser_casual=0,
            is_ranked=False):
    grants = []

    async def _grant(db, pid, key):
        grants.append((pid, key))
        return True
    monkeypatch.setattr(main, "_grant_achievement_inline", _grant)
    w = SimpleNamespace(id="W", consecutive_sweeps=winner_sweeps, casual_win_streak=winner_casual)
    lo = SimpleNamespace(id="L", consecutive_sweeps=loser_sweeps, casual_win_streak=loser_casual)
    _run(main._write_streak_counters(None, w, lo, swept_now=swept_now, is_ranked=is_ranked))
    return grants, w, lo


def test_r1_the_next_report_extends_the_run_grant_once(monkeypatch):
    grants, w, _ = _writer(monkeypatch, winner_sweeps=6, loser_sweeps=0, swept_now=True)
    assert grants == [("W", "flawless")] and w.consecutive_sweeps == 7


def test_r1_the_next_report_breaks_the_run_grant_once(monkeypatch):
    grants, w, _ = _writer(monkeypatch, winner_sweeps=6, loser_sweeps=0, swept_now=False)
    assert grants == [("W", "flawless")] and w.consecutive_sweeps == 0


def test_r1_a_casual_loss_breaks_a_run_past_a_threshold_grant_before_the_reset(monkeypatch):
    grants, _, lo = _writer(monkeypatch, 0, 0, swept_now=False, loser_casual=150)
    assert grants == [("L", "casual_century")] and lo.casual_win_streak == 0


def test_r1_mutant_without_the_pre_reset_check_is_red(monkeypatch):
    """The check removed: the break case grants nothing, so the test above is red."""
    src = _fn_source("_write_streak_counters")
    old = ("    for _reset in ((loser,) if swept_now else (winner, loser)):\n"
           "        if (_reset.consecutive_sweeps or 0) >= 5:\n"
           "            await _grant_achievement_inline(db, _reset.id, \"flawless\")\n")
    assert src.count(old) == 1
    monkeypatch.setattr(main, "_write_streak_counters", _compiled("_write_streak_counters",
                                                                  src.replace(old, "")))
    grants, _, _ = _writer(monkeypatch, winner_sweeps=6, loser_sweeps=0, swept_now=False)
    assert grants != [("W", "flawless")]


# -- the retro branch's guard (static: driving submit_match's retro takes a whole report) --

def test_the_retro_branch_recounts_only_when_it_stamped():
    tree = ast.parse(open(main.__file__, encoding="utf-8").read())
    sm = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "submit_match")
    guards = [n for n in ast.walk(sm) if isinstance(n, ast.If)
              and "retro_stamped" in ast.unparse(n.test)
              and any("_void_recount" in ast.unparse(b) for b in n.body)]
    assert len(guards) == 1
    assert ast.unparse(guards[0].test) == "ac.get('retro_stamped', 0) > 0"
    calls = [n for n in ast.walk(sm) if isinstance(n, ast.Call) and ast.unparse(n.func) == "_void_recount"]
    assert len(calls) == 1


# -- the profile by data (P3), with its mutants ----------------------------------

def _fn_source(name):
    src = open(main.__file__, encoding="utf-8").read()
    node = next(n for n in ast.parse(src).body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    return "".join(src.splitlines(keepends=True)[node.lineno - 1:node.end_lineno])


def _compiled(name, src):
    ns = dict(vars(main))
    exec(compile(src, main.__file__, "exec"), ns)
    return ns[name]


PROFILE_FIELDS = ("total_matches", "wins", "losses", "last_match", "top_cards", "casual_wins",
                  "casual_losses", "sweeps_given", "sweeps_taken", "ranked_series_wins",
                  "ranked_series_losses", "recent_form", "avg_fps", "avg_cards_per_game",
                  "worst_cards", "region_breakdown")


async def _profile_world(sm):
    """Two players with the same valid games against the same opponent; B also
    has four voided ones (as player1, as player2, a legacy ranked game, a
    voided series), each newer than every valid game."""
    async with sm() as db:
        a, b, opp = await _player(db), await _player(db), await _player(db)
        for me in (a, b):
            for k in range(4):
                cards = [(me, "Big Bullet"), (me, "Grow")] if k % 2 else [(me, "Big Bullet")]
                await _game(db, me, opp, winner=me if k != 1 else opp, r1=5 if k != 1 else 2,
                            r2=0 if k != 1 else 5, at=BASE + timedelta(hours=k), cards=cards,
                            offers=[(me, "Big Bullet", True), (me, "Shield", False)], fps=60)
            await _game(db, me, opp, winner=me, r1=5, r2=3, at=BASE + timedelta(hours=5), ranked=True,
                        cards=[(me, "Big Bullet")])
            await _series(db, me, opp, winner=me, at=BASE + timedelta(hours=6), rc=10)
        later = BASE + timedelta(days=3)
        await _game(db, b, opp, winner=b, r1=5, r2=0, at=later, voided=True, region="na", fps=144,
                    cards=[(b, "Big Bullet"), (b, "Shield")],
                    offers=[(b, "Shield", True), (b, "Big Bullet", False)])            # B as player1
        await _game(db, opp, b, winner=opp, r1=5, r2=0, at=later + timedelta(hours=1), voided=True,
                    region="na", fps=144, cards=[(b, "Shield")])                       # B as player2
        await _game(db, b, opp, winner=b, r1=5, r2=1, at=later + timedelta(hours=2), ranked=True,
                    voided=True)                                                      # legacy ranked
        await _series(db, b, opp, winner=b, at=later + timedelta(hours=3), voided=True, rc=10)
        await db.commit()
        sids = {}
        for k, pid in (("a", a), ("b", b)):
            sids[k] = (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"),
                                        {"i": pid})).scalar()
        return sids


async def _profile(sm, steam_id, fn):
    async with sm() as db:
        got = await fn(steam_id=steam_id, viewer_steam_id=None, db=db)
    d = got.model_dump() if hasattr(got, "model_dump") else dict(got)
    return {f: d.get(f) for f in PROFILE_FIELDS}


MUTANTS = {
    "brackets-dropped-61": (
        "        WHERE (m.player1_id = :pid OR m.player2_id = :pid)\n"
        "          AND m.invalidated_at IS NULL\n    \"\"\")\n    stats = ",
        "        WHERE m.player1_id = :pid OR m.player2_id = :pid\n"
        "          AND m.invalidated_at IS NULL\n    \"\"\")\n    stats = "),
    "one-alias-of-71": (
        "                    WHERE mc.player_id = :pid\n"
        "                      AND m2.invalidated_at IS NULL)::float AS total_picks,",
        "                    WHERE mc.player_id = :pid)::float AS total_picks,"),
    "legacy-arm-of-68": (
        "              AND m.series_id IS NULL\n              AND m.invalidated_at IS NULL\n        )",
        "              AND m.series_id IS NULL\n        )"),
    "offers-cte-62": (
        "            JOIN matches mo ON mo.id = co.match_id AND mo.invalidated_at IS NULL\n",
        "            JOIN matches mo ON mo.id = co.match_id\n"),
}


def _profiles(fn):
    async def go():
        async with cf_pg.case("vcprof") as (c, sm):
            sids = await _profile_world(sm)
            return await _profile(sm, sids["a"], fn), await _profile(sm, sids["b"], fn)
    return _run(go())


def test_pg_p3_voided_games_change_no_profile_number():
    cf_pg.require_live_pg()
    a, b = _profiles(main.get_player_stats)
    assert b == a


@pytest.mark.parametrize("mutant", sorted(MUTANTS))
def test_pg_p3_mutant_is_red(mutant):
    cf_pg.require_live_pg()
    old, new = MUTANTS[mutant]
    src = _fn_source("get_player_stats")
    assert src.count(old) == 1, "the mutant's text is not where the test expects it"
    a, b = _profiles(_compiled("get_player_stats", src.replace(old, new)))
    print("MUTANT %s differs in: %s" % (mutant, sorted(f for f in PROFILE_FIELDS if a[f] != b[f])))
    assert b != a


# -- the form, the feed, the history and its pager ---------------------------------

def test_pg_form_feed_history_and_pager():
    cf_pg.require_live_pg()
    now = datetime.now(timezone.utc) - timedelta(hours=1)

    async def go():
        async with cf_pg.case("vclists") as (c, sm):
            async with sm() as db:
                me, opp = await _player(db), await _player(db)
                whole = await _series(db, me, opp, winner=me, at=now - timedelta(minutes=30), rc=5)
                part = await _series(db, me, opp, winner=me, at=now - timedelta(minutes=20), rc=5)
                gone = await _series(db, me, opp, winner=me, at=now - timedelta(minutes=10), rc=5,
                                     voided=True)
                for s, voided in ((whole, (False, False)), (part, (False, True)), (gone, (True, True))):
                    for k, v in enumerate(voided):
                        await _game(db, me, opp, winner=me, r1=5, r2=1, ranked=True, series=s,
                                    at=now - timedelta(minutes=40 - k), voided=v)
                await db.commit()
                steam = (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"),
                                          {"i": me})).scalar()
            async with sm() as db:
                feed = await main.get_recent_series(minutes=600, limit=200, db=db)
            async with sm() as db:
                prof = await main.get_player_stats(steam_id=steam, viewer_steam_id=None, db=db)
            async with sm() as db:
                hist = await main.get_player_matches(steam_id=steam, limit=2000, offset=0,
                                                     name_filter=None, db=db)
            async with sm() as db:
                pager = await main.get_player_matches_summary(steam_id=steam, db=db)
            voided_ids = {r[0] for r in (await c.conn.fetch(
                "SELECT id FROM matches WHERE invalidated_at IS NOT NULL"))}
            return feed, prof, hist, pager, (str(whole), str(part), str(gone)), voided_ids

    feed, prof, hist, pager, (whole, part, gone), voided_ids = _run(go())
    entries = feed["series"] if isinstance(feed, dict) else feed
    by_id = {e["series_id"]: e for e in entries}
    assert gone not in by_id                                   # R3 (4)
    assert by_id[whole]["voided_games"] == 0 and by_id[part]["voided_games"] == 1
    assert list(by_id[part])[-1] == "voided_games"             # written last
    form = prof.recent_form
    assert len(form) == 2                                      # R3 (1): the voided series is out
    assert sorted(f["voided_games"] for f in form) == [0, 1]
    assert all(list(f)[-1] == "voided_games" for f in form)
    assert {str(e.match_id) for e in hist if e.voided} == {str(i) for i in voided_ids}   # R2
    assert all(e.voided is (e.match_id in voided_ids) for e in hist)
    total = pager["total"] if isinstance(pager, dict) else pager.total
    assert total == len(hist)                                  # the pager counts what the list lists


def test_voided_reads_as_false_when_absent():
    entry = main.MatchHistoryEntry.model_fields["voided"]
    assert entry.default is False and entry.annotation is bool
    assert list(main.MatchHistoryEntry.model_fields)[-1] == "voided"


# -- the cards route -------------------------

CARD_FIELDS = ("times_picked", "matches_appeared", "unique_players", "wins_with_card", "win_rate",
               "times_offered", "pass_rate", "sweeps_with_card", "stacked_builds")
TWIN_A, TWIN_B = "VC Twin Card A", "VC Twin Card B"
CARD_FILTERS = [(with_sid, ranked) for with_sid in (False, True) for ranked in (None, "true", "false")]


async def _cards_world(sm):
    """Two cards with the same valid games: in each valid game one player, P,
    picks A and B alike and is offered both alike. B alone also stands in two
    voided games, one casual and one ranked, picked by P and by the opponent,
    Q, and offered to both. A voided game that counted in any number would part
    B's row from A's."""
    async with sm() as db:
        p, q = await _player(db), await _player(db)
        both = [(p, TWIN_A), (p, TWIN_B)]
        offered = [(p, TWIN_A, True), (p, TWIN_B, True), (p, TWIN_A, False), (p, TWIN_B, False)]
        await _game(db, p, q, winner=p, r1=5, r2=0, at=BASE, cards=both + both,
                    offers=offered)                                      # casual sweep, stacked
        await _game(db, q, p, winner=q, r1=5, r2=2, at=BASE + timedelta(hours=1), cards=both,
                    offers=offered[:2])                                  # casual loss, P as player2
        await _game(db, p, q, winner=p, r1=5, r2=1, at=BASE + timedelta(hours=2), ranked=True,
                    cards=both, offers=offered[:2])                      # ranked win
        await _game(db, p, q, winner=q, r1=0, r2=5, at=BASE + timedelta(hours=3), ranked=True,
                    cards=both, offers=offered[2:])                      # ranked loss
        later = BASE + timedelta(days=3)
        await _game(db, p, q, winner=p, r1=5, r2=0, at=later, voided=True,
                    cards=[(p, TWIN_B), (p, TWIN_B), (q, TWIN_B)],
                    offers=[(p, TWIN_B, True), (q, TWIN_B, False)])      # voided casual sweep
        await _game(db, q, p, winner=p, r1=0, r2=5, at=later + timedelta(hours=1), ranked=True,
                    voided=True, cards=[(p, TWIN_B), (q, TWIN_B)],
                    offers=[(p, TWIN_B, True), (q, TWIN_B, True)])       # voided ranked sweep, P as player2
        await db.commit()
        return (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"), {"i": p})).scalar()


async def _card_rows(sm, fn, steam_id, is_ranked):
    """The figures by card name, from `fn` in this session. The route itself keeps
    its answers and works them out in a session of its own (_shared_answer)."""
    async with sm() as db:
        got = await fn(sort_by="card_name", order="asc", limit=200, min_picks=0,
                       steam_id=steam_id, is_ranked=is_ranked, db=db)
    rows = {}
    for e in got:
        d = e.model_dump() if hasattr(e, "model_dump") else dict(e)
        rows[d["card_name"]] = {f: d[f] for f in CARD_FIELDS}
    return rows


def _card_differences(fn):
    """[(filters, field, A's number, B's number)] for every number in which B's
    row parts from A's, with and without each filter."""
    async def go():
        async with cf_pg.case("vccards") as (c, sm):
            sid = await _cards_world(sm)
            out = []
            for with_sid, ranked in CARD_FILTERS:
                rows = await _card_rows(sm, fn, sid if with_sid else None, ranked)
                label = "steam_id=%s is_ranked=%s" % ("P" if with_sid else "-", ranked or "-")
                a, b = rows.get(TWIN_A), rows.get(TWIN_B)
                if a is None or b is None:
                    out.append((label, "row", a is not None, b is not None))
                    continue
                out += [(label, f, a[f], b[f]) for f in CARD_FIELDS if a[f] != b[f]]
            return out
    return _run(go())


def test_pg_cards_a_voided_game_stands_in_no_number_of_its_cards_rows():
    """The cards route's figures: a voided game's picks, wins and offers stand in
    no number of its cards' rows, with and without each filter, so B's row
    equals A's in every number. Before the fix picks, wins and offers counted it."""
    cf_pg.require_live_pg()
    diffs = _card_differences(main._card_stats_rows)
    for d in diffs:
        print("CARDS DIFFER | %s | %s | A %s | B %s" % d)
    assert diffs == []


# Each old text starts at a line's start ("\n" first).
CARD_MUTANTS = {
    "main-body-test": (
        "\n             WHERE m.invalidated_at IS NULL {ranked_filter}\n",
        "\n             WHERE 1=1 {ranked_filter}\n"),
    "offers-test": (
        "\n            WHERE mo.invalidated_at IS NULL {offer_filter}\n",
        "\n            WHERE 1=1 {offer_filter}\n"),
}


@pytest.mark.parametrize("mutant", sorted(CARD_MUTANTS))
def test_pg_cards_mutant_is_red(mutant):
    cf_pg.require_live_pg()
    old, new = CARD_MUTANTS[mutant]
    src = _fn_source("_card_stats_rows")
    assert src.count(old) == 1, "the mutant's text is not where the test expects it"
    diffs = _card_differences(_compiled("_card_stats_rows", src.replace(old, new)))
    print("MUTANT %s: %d numbers differ in %s" % (mutant, len(diffs), sorted({d[1] for d in diffs})))
    assert diffs != []


def test_pg_cards_the_picks_of_a_voided_game_elect_no_rarity():
    """The rarity that every answer of the cards route shows is the one most
    picks of valid games carry: here one valid pick says Rare and three of a
    voided game say Common."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("vcrarity") as (c, sm):
            async with sm() as db:
                p, q = await _player(db), await _player(db)
                for k, (rarity, picks, voided) in enumerate((("Rare", 1, False), ("Common", 3, True))):
                    gid = await _game(db, p, q, winner=p, r1=5, r2=1, at=BASE + timedelta(hours=k),
                                      ranked=True, voided=voided, cards=[(p, TWIN_A)] * picks)
                    await db.execute(text("UPDATE match_cards SET card_rarity = :r WHERE match_id = :g"),
                                     {"r": rarity, "g": gid})
                await db.commit()
            async with sm() as db:
                return await main._card_rarity(db)

    assert _run(go()) == {TWIN_A: "Rare"}


# 442 adds title_ladder_credits.delta to 331's table, so every build holds it
# out of its replays and runs it whole after 365, then asserts the column. Each
# case below points the build's own path constant at a harmless file. HELD_OUT
# and NOT_REPLAYED were made at import from the real name, so the real 442
# stays out of the replays too and the column never lands: the build's assert
# must fire. A build that passes here has lost its assert.
NO_442_SQL = "-- stands in for 442 in a build; changes nothing.\nSELECT 1;\n"
NO_442_WORDS = "442 did not land: title_ladder_credits.delta stands 0 times"


def _no_442(tmp_path):
    path = tmp_path / "no_442.sql"
    path.write_text(NO_442_SQL, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("faithful", [False, True], ids=["default", "faithful"])
def test_pg_442_cf_pg_build_refuses_a_schema_without_the_column(monkeypatch, tmp_path, faithful):
    cf_pg.require_live_pg()
    monkeypatch.setattr(cf_pg, "M442", _no_442(tmp_path))

    async def go():
        # with_355=False: the case builds a schema of its own, never a pool one.
        async with cf_pg.case("vc442", with_355=False, faithful=faithful):
            pass

    with pytest.raises(AssertionError, match=NO_442_WORDS):
        _run(go())


def test_pg_442_ladder_suite_build_refuses_a_schema_without_the_column(monkeypatch, tmp_path):
    cf_pg.require_live_pg()
    monkeypatch.setattr(lh, "MIGRATION_442", _no_442(tmp_path))
    # The ladder suite builds on its own DSN; the case runs on this file's.
    monkeypatch.setattr(lh, "DSN", cf_pg.DSN)

    async def go():
        async with cf_pg.harness.CaseSchema(cf_pg.DSN, "vc442l") as c:
            await lh._build(c)

    with pytest.raises(AssertionError, match=NO_442_WORDS):
        _run(go())
