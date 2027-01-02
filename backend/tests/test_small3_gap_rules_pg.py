"""Rules of the third small batch that no other test held.

THE SHOP     (a) who owns the item hears so, also with an old price on the screen;
                 another buyer hears the new price before the balance.
WAGERS       (b) the floor of 1.10 is asked of the full odds: 2v2, and a lobby's
                 wager at Start. (c) a refused bettor who LOST gets the stake back
                 too. (d) a settlement that fails inside a 1v1 report, or in the
                 end of a 2v2 series without a game, leaves the result on record
                 and every wager open. (e) a 1v1 refund goes back whole or not at all.
A SITTING    (f) a report that commits first keeps the lobby open. (g) wagers that
THAT BROKE       cannot go back do not hold the closing up. (h) a game recorded in
UP               the last six minutes keeps the lobby open. (i) a search ends
                 after half an hour, and says so.
A 2v2 GAME   (j) more than five rounds: 400, and nothing is held.
MAIL         (k) one copy that cannot be queued does not cost the next one.

The kits are those of the rules' own tests; every case runs the real routes or the
real loop on a built schema. Each planted change in MUTANTS has to turn its scene
red at the named words; the same scene then runs again on the code as it stands.
Needs CF_TEST_PG_DSN. All ids are invented.
"""
import inspect
import os
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import cf_asm  # noqa: E402
import group_ends_pg as ge  # noqa: E402
import inv_pg  # noqa: E402
import mail_discord  # noqa: E402
import main  # noqa: E402
import shop_pg as shop  # noqa: E402
import test_bet_odds_two_decimals_pg as odds  # noqa: E402
import test_ffa_broken_up_pg as up  # noqa: E402
import test_ffa_poll_cleanup_pg as poll  # noqa: E402
import test_finished_2v2_score_pg as score  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_mail_relay_owed_pg as relay  # noqa: E402
import test_qclose1_pg as q  # noqa: E402
import test_refused_bettor_pg as r7  # noqa: E402
import test_refused_bettor_rest_pg as rest  # noqa: E402
import test_report_room_kind_pg as kinds  # noqa: E402
import test_title_ladder_hooks_live as live  # noqa: E402
from inv_pg import Req  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

NEARLY = 1.0987     # 1.1 at two decimals, and below the floor

# the reds' words
OWNER = "the owner heard about a price"
PRICE_FIRST = "the balance was asked before the price"
CHEAP = "a wager below the floor was taken"
STAKE = "the refused bettor's lost stake did not go back"
GAME_LOST = "the result went with its wagers"
HALF = "a settlement that failed left a part of itself"
KEPT = "a refund that is not covered left a part of itself"
CLOSED_LATE = "a lobby was closed although a report had been first"
HELD_UP = "the lobby waits for its wagers"
TOO_SOON = "a lobby whose last game is four minutes old was closed"
NO_END = "a search of 31 minutes goes on"
ROW_STAYS = "the ended search keeps its row"
SIX = "a report of six rounds was not a plain 400"
STOPPED = "one mail that failed ended the pass"


# -- THE SHOP (a) -----------------------------------------------------------------------------

async def sc_old_price(env):
    """The artist makes the item dearer after both had it on their screens."""
    a = await shop.artist(env)
    x, y = await shop.rich(env, 2)
    sku = "gap3_title_%d" % env.serial
    iid = await shop.item(env, sku, by=a, price=100)
    assert shop.said(await env.call(shop.buy(x, sku, expected_price=100))) == (200, "purchased")
    await env.conn.execute("UPDATE shop_items SET price = 150 WHERE id = $1", iid)
    got = shop.said(await env.call(shop.buy(x, sku, expected_price=100)))
    assert got == (200, "already_owned"), (OWNER, got)
    await env.conn.execute("UPDATE players SET gold_earned = 120 WHERE id = $1", y.id)
    got = shop.said(await env.call(shop.buy(y, sku, expected_price=100)))
    assert got == (409, {"error": "price_changed", "price": 150}), (PRICE_FIRST, got)
    assert await shop.money(env, x) == (shop.GOLD, 100) and await shop.money(env, y) == (120, 0)
    assert await shop.owners(env, iid) == {x.id}


# -- WAGERS (b): the floor --------------------------------------------------------------------

async def sc_floor_2v2(env):
    odds.price(env, NEARLY)
    g = await LF.team_series(env)
    p, = await ge.bettors(env, 1)
    ans = await env.call(lambda db: main.place_team_bet(
        Req(p.sid), steam_id=p.sid, team_series_id=str(g.sid), bet_on_team=1, amount=1000,
        sig=LF._sig("team-bet:%s:%s:1:1000" % (p.sid, g.sid)), db=db))
    assert ans.status == 409 and "no meaningful profit" in ans.body, (CHEAP, ans)
    assert await env.conn.fetchval("SELECT count(*) FROM team_bets WHERE team_series_id = $1", g.sid) == 0
    assert await shop.money(env, p) == (5000, 0) and await shop.ledger(env, p) == []


async def sc_floor_at_start(env, mode):
    """A lobby's wager of 1000, bound at Start: below the floor the reason to refund it, at the floor bound."""
    p, = await ge.bettors(env, 1)
    await env.conn.execute("UPDATE players SET gold_spent = 1000 WHERE id = $1", p.id)
    lid = main.uuid.uuid4()
    if mode == "team":
        g = await LF.team_series(env)
        sides = {1: sorted(x.sid for x in g.ps[:2]), 2: sorted(x.sid for x in g.ps[2:])}
        target = ":".join(sides[1])
        ctx = {"series_id": g.sid, "roster_pids": {x.id for x in g.ps}, "sides": sides, "mults": {1: 0, 2: 0}}
    else:
        ps = await env.players(3)
        await env.conn.execute(
            "INSERT INTO ffa_lobbies (id, status, player_count, member_ids, host_player_id, created_at)"
            " VALUES ($1, 'open', 3, $2::uuid[], $3, NOW())", lid, [x.id for x in ps], ps[0].id)
        target = ps[0].sid
        ctx = {"is_ranked": True, "roster_pids": {x.id for x in ps},
               "pid_by_steam": {x.sid: x.id for x in ps}, "mults": {x.sid: 0 for x in ps}}
    bid = await env.conn.fetchval(
        "INSERT INTO lobby_bets (mode, lobby_id, player_id, amount, target_steams)"
        " VALUES ($1, $2, $3, 1000, $4) RETURNING id", mode, lid, p.id, target)
    said = []
    for mult in (NEARLY, 1.10):
        ctx["mults"] = dict.fromkeys(ctx["mults"], mult)
        async with env.sm() as db:
            said.append(await main._bind_one_lobby_bet(
                db, mode, lid, ctx, {"id": bid, "player_id": p.id, "amount": 1000, "target_steams": target}))
            await db.rollback()
    assert said == ["below_odds_floor", None], (CHEAP, mode, said)


# -- WAGERS (c): refused, and on the side that lost -------------------------------------------

async def six_on_the_loser(env, place):
    """test_refused_bettor_pg.six, the sixth wager on the loser too."""
    ps = sorted(await ge.bettors(env, 6), key=lambda p: str(p.id))
    ps = ps[1:] + ps[:1]
    return ps, [await place(p, i < 3) for i, p in enumerate(ps)]


TEAM_ENDS = {"sweep": r7.team_reconcile, "report": r7.team_report, "completion": rest.team_forfeit}


async def sc_refused_loser_2v2(env, how):
    env.mp.setattr(r7, "six", six_on_the_loser)
    got = await TEAM_ENDS[how](env)
    assert got == r7.SETTLED, (STAKE, how, got)


async def sc_refused_loser(env, mode):
    (pid, _sid), = await r7.ffa_people(env, 1)
    if mode == "1v1":
        gid = await q.ranked_with_bet(env, age_s=1800)
        p1, p2 = await env.conn.fetchrow("SELECT player1_id, player2_id FROM ranked_series WHERE id = $1", gid)
        table, bid = "bets", await ge.solo_bet(env, gid, pid, p2)
        await ge.complete_solo(env, gid, p1)
        ge.not_payable(env, pid)
        await ge.settle_solo(env, gid)
    else:
        lob = await env.lobby(4, gated=False, t=900.0, games_played=1)
        await env.conn.execute(
            "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, game_number, winner_id, ended_at)"
            " VALUES ($1, $2, $3, 4, 1, $4, clock_timestamp())",
            cf_asm.fixture_uuid("sb3-match", env.serial), lob.lid, "ffa_sb3_%d_r1" % env.serial, lob.pids[0])
        table, bid = "ffa_bets", await env.wager(lob, pid, lob.pids[1])
        ge.not_payable(env, pid)
        await r7.ffa_close(env, lob)
    got = await ge.outcome(env, table, bid)
    assert got == r7.BACK, (STAKE, mode, got)


# -- WAGERS (d): the settlement inside a completion, and inside a 1v1 report ----------------

async def sc_completion_stands(env):
    """A 2v2 series that ends without a game (a leave, a forfeit). The sixth bettor may not be paid, and 40 gold
    spent do not cover the stake that should go back: the settlement fails behind its first claim."""
    g = await LF.team_series(env, queue=False)
    ps, bids = await r7.six(env, lambda p, on: ge.team_bet(env, g.sid, p, 1 if on else 2))
    ge.not_payable(env, ps[5].id)
    await env.conn.execute("UPDATE players SET gold_spent = 40 WHERE id = $1", ps[5].id)
    async with env.sm() as db:
        await main._complete_team_series_with_ratings(db, g.sid, 1, "sb3")
        await db.commit()
    now = await env.conn.fetchval("SELECT status FROM team_series WHERE id = $1", g.sid)
    assert now == "completed", (GAME_LOST, now)
    left = await rest.states(env, "team_bets", bids)
    assert left == [r7.OPEN] * 5 + [(None, None, 4960, -100)], (HALF, left)


async def sc_report_stands(sm, mp):
    """P1 wins the series by the second report. Three wagers of 100 on P1; the second bettor may not be paid,
    and 40 gold spent do not cover the stake that should go back: the settlement fails in the middle."""
    ids, room = await kinds._players(sm), "ranked_0a1b2c3d4e5f"
    await kinds._issue(sm, room, ids[kinds.P1], ids[kinds.P2])

    async def report(suffix):
        return kinds._verdict(await live._submit(sm, main.submit_match, live._report_1v1(room + suffix)))
    assert await report("_120000_r1") == (200, "active"), "fixture"
    sid = await live._ranked_series_id(sm, ids)
    gold = {kinds.P3: (1000, 100), kinds.P4: (1000, 40), kinds.BETTOR: (1000, 100)}
    for steam, (earned, spent) in gold.items():
        await kinds._exec(sm, "UPDATE players SET gold_earned = :e, gold_spent = :s WHERE id = :p",
                          e=earned, s=spent, p=ids[steam])
        async with sm() as db:
            await live._insert(db, "bets", {"player_id": ids[steam], "series_id": sid, "amount": 100,
                                            "bet_on_player_id": ids[kinds.P1], "odds_multiplier": 2.0})
            await db.commit()
    ge.not_payable(SimpleNamespace(mp=mp), ids[kinds.P4])
    said, games = await report("_120500_r2"), await kinds._games(sm)
    assert (said, len(games)) == ((200, "completed"), 2), (GAME_LOST, said, games)
    left = await kinds._rows(sm, (
        "SELECT p.steam_id, b.payout, b.settlement_kind, b.settled_at, p.gold_earned, p.gold_spent"
        "  FROM bets b JOIN players p ON p.id = b.player_id ORDER BY p.steam_id"))
    assert left == [(steam, None, None, None, *gold[steam]) for steam in sorted(gold)], (HALF, left)
    assert await kinds._rows(sm, "SELECT reason FROM gold_transactions WHERE reason IN ('bet_win', 'refund_abandoned')"
                             ) == [], (HALF, "ledger")


def in_a_1v1_report(scene):
    live._require_live_pg()

    async def go():
        async with live._case() as (_schema, sm):
            await scene(sm)
    live._run(go())


def test_a_settlement_that_fails_inside_a_1v1_report_leaves_the_game_and_the_wagers(opened, monkeypatch):  # noqa: F811
    in_a_1v1_report(lambda sm: sc_report_stands(sm, monkeypatch))


REPORT_MUTANTS = {
    "the settlement has no savepoint": (
        "                async with db.begin_nested():\n                    await _settle_series_bets(db, series)\n",
        "                if True:\n                    await _settle_series_bets(db, series)\n", HALF),
    "its failure is the report's": ("except Exception as bex:", "except ZeroDivisionError as bex:", GAME_LOST),
}


@pytest.mark.parametrize("name", REPORT_MUTANTS)
def test_mutant_of_the_1v1_report(opened, monkeypatch, name):  # noqa: F811
    old, new, words = REPORT_MUTANTS[name]

    async def scene(sm):
        monkeypatch.setattr(main, "submit_match", LF._mutant_route(main, "submit_match", old, new))
        assert await LF.red_at(words, sc_report_stands, sm, monkeypatch), "the mutant is not red"
    in_a_1v1_report(scene)


# -- WAGERS (e): a refund goes back whole -----------------------------------------------------

async def sc_refund_whole(env):
    """Seven wagers of an abandoned 1v1 series. One bettor's 40 spent do not cover the 100."""
    s = await rest.solo_six(env, complete=False)
    await env.conn.execute("UPDATE players SET gold_spent = 40 WHERE id = $1", s.ps[5])
    said = "done"
    async with env.sm() as db:
        try:
            await main._refund_series_bets(db, s.gid)
            await db.commit()
        except main.StakeRefundRefused:
            said = "refused"
    got = await rest.states(env, "bets", s.bids)
    assert (said, got) == ("refused", [r7.OPEN] * 5 + [(None, None, 4960, -100)]), (KEPT, said, got)


# -- A SITTING THAT BROKE UP (f, g, h) --------------------------------------------------------

LEFT = (1, 2, 3, 4)


async def sc_report_first(env):
    """The pass has read the lobby. A report of its next game commits before the closing statement runs."""
    lob, bid = await up.sitting(env, LEFT)
    ask, came = main._assert_no_service_subject, []

    async def asked(db, affected_player_ids=(), affected_steam_ids=()):
        if not came and str(lob.pids[0]) in {str(p) for p in affected_player_ids or ()}:
            came.append(await env.conn.execute(
                "UPDATE ffa_lobbies SET games_played = games_played + 1 WHERE id = $1", lob.lid))
        return await ask(db, affected_player_ids=affected_player_ids, affected_steam_ids=affected_steam_ids)
    env.mp.setattr(main, "_assert_no_service_subject", asked)
    try:
        await q.tick(env, main.queue_cleanup_loop)
    finally:
        env.mp.setattr(main, "_assert_no_service_subject", ask)
    assert came == ["UPDATE 1"], ("the fixture: the pass did not come to this lobby", came)
    now = await up.state(env, lob)
    assert now == up.OPEN, (CLOSED_LATE, now)
    assert await up.stake_back(env, lob, bid) == (None, None, 4900)
    await q.tick(env, main.queue_cleanup_loop)      # the next pass reads the new count, and closes it
    assert await up.state(env, lob) == up.CLOSED


async def sc_wagers_wait(env):
    """The question about the bettors cannot be answered while the lobby closes: 503."""
    lob, bid = await up.sitting(env, LEFT)
    ask = main._refused_bettors
    ge.only_the_bettors_unreadable(env)
    try:
        await q.tick(env, main.queue_cleanup_loop)
    finally:
        env.mp.setattr(main, "_refused_bettors", ask)
    now = await up.state(env, lob)
    assert now == up.CLOSED, (HELD_UP, now)
    assert await up.stake_back(env, lob, bid) == (None, None, 4900)
    await env.conn.execute(     # the sweep of stranded wagers leaves younger ones alone
        "UPDATE ffa_bets SET created_at = clock_timestamp() - interval '11 minutes' WHERE lobby_id = $1", lob.lid)
    await q.tick(env, main.queue_cleanup_loop)
    assert await up.stake_back(env, lob, bid) == (100, "refunded", 5000)


async def sc_young_game(env):
    """Four of five have left and no sign of play came for seven minutes, but the last game was recorded
    four minutes ago."""
    lob, bid = await up.sitting(env, LEFT, ended_s=240.0)
    await q.tick(env, main.queue_cleanup_loop)
    now = await up.state(env, lob)
    assert now == up.OPEN, (TOO_SOON, now)
    assert await up.stake_back(env, lob, bid) == (None, None, 4900)
    await env.conn.execute(
        "UPDATE ffa_matches SET ended_at = ended_at - interval '3 minutes' WHERE lobby_id = $1", lob.lid)
    await q.tick(env, main.queue_cleanup_loop)
    assert await up.state(env, lob) == up.CLOSED


# -- (i) half an hour of searching ------------------------------------------------------------

async def sc_half_an_hour(env):
    pid, sid = await poll.searcher(env)

    async def after(minutes):
        await env.conn.execute(
            "UPDATE ffa_queue SET joined_at = clock_timestamp() - make_interval(mins => $2) WHERE player_id = $1",
            pid, minutes)
        a = await poll.poll_as(env, sid)
        return a["status"], a["queue_count"]
    assert await after(29) == ("searching", 0)
    got = await after(31)
    assert got == ("expired", 0), (NO_END, got)
    left = await env.conn.fetchval("SELECT count(*) FROM ffa_queue WHERE player_id = $1", pid)
    assert left == 0, (ROW_STAYS, left)
    assert (await poll.poll_as(env, sid))["status"] == "not_in_queue"


# -- A 2v2 GAME (j) ---------------------------------------------------------------------------

async def sc_six_rounds(env):
    g = await LF.team_series(env)
    ans = await env.call(ge.send2v2(ge.report2v2(g, 6, 2)))
    assert (ans.status, ans.body) == (400, "Invalid round count"), (SIX, ans)
    assert await score.held(env, g.sid) == [] and await score.written(env, g) == score.NOTHING
    ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 2)))
    assert ans.status == 200, ans


# -- MAIL (k) ---------------------------------------------------------------------------------

async def sc_next_mail(env):
    """Two mails owe a copy. The first cannot be queued in this pass either."""
    await env.conn.execute("UPDATE mail_messages SET relay_owed_at = NULL")      # of an earlier run of this scene
    first, second = [(await relay.owed(env, s))[2] for s in ("First", "Second")]
    queue = mail_discord.queue_mail_relay

    async def fails_for_the_first(db, **kw):
        return -1 if str(kw["mail_id"]) == str(first) else await queue(db, **kw)
    env.mp.setattr(mail_discord, "queue_mail_relay", fails_for_the_first)
    try:
        n = await relay.sweep(env)
    finally:
        env.mp.setattr(mail_discord, "queue_mail_relay", queue)
    got = [len(await relay.copies(env, m)) for m in (first, second)]
    assert (n, got) == (1, [0, 1]), (STOPPED, n, got)
    assert await relay.mark(env, first) is not None and await relay.mark(env, second) is None
    assert await relay.sweep(env) == 1 and len(await relay.copies(env, first)) == 1


# -- the cases --------------------------------------------------------------------------------

def _in(run, **kw):
    return lambda monkeypatch, body: run(monkeypatch, body, **kw)


SHOP, INVITES = shop.scene, _in(inv_pg.case, prefix="sb3m")
QUEUES, TEAMS = _in(q.run, prefix="sb3q"), _in(LF.lf_case, prefix="sb3t")
# scene: (its harness, the arguments it is run with)
SCENES = {
    sc_old_price: (SHOP, [()]),
    sc_floor_2v2: (TEAMS, [()]),
    sc_floor_at_start: (TEAMS, [("team",), ("ffa",)]),
    sc_refused_loser_2v2: (TEAMS, [(how,) for how in TEAM_ENDS]),
    sc_refused_loser: (QUEUES, [("1v1",), ("ffa",)]),
    sc_completion_stands: (TEAMS, [()]),
    sc_refund_whole: (QUEUES, [()]),
    sc_report_first: (QUEUES, [()]),
    sc_wagers_wait: (QUEUES, [()]),
    sc_young_game: (QUEUES, [()]),
    sc_half_an_hour: (QUEUES, [()]),
    sc_six_rounds: (TEAMS, [()]),
    sc_next_mail: (INVITES, [()]),
}


def cases(*scenes):
    return pytest.mark.parametrize("scene,args", [
        pytest.param(s, a, id="-".join((s.__name__[3:],) + a)) for s in scenes for a in SCENES[s][1]])


def run(monkeypatch, scene, args):
    async def body(env):
        await scene(env, *args)
    SCENES[scene][0](monkeypatch, body)


@cases(sc_old_price)
def test_who_owns_it_hears_so_before_any_price(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_floor_2v2, sc_floor_at_start)
def test_the_floor_is_asked_of_the_full_odds_everywhere(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_refused_loser, sc_refused_loser_2v2)
def test_a_refused_bettor_who_lost_gets_the_stake_back(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_completion_stands)
def test_a_settlement_that_fails_leaves_the_series_ended_and_the_wagers_open(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_refund_whole)
def test_a_1v1_refund_goes_back_whole_or_not_at_all(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_report_first, sc_wagers_wait, sc_young_game)
def test_the_closing_of_a_lobby_that_broke_up(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_half_an_hour)
def test_a_search_ends_after_half_an_hour(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_six_rounds)
def test_a_2v2_report_of_more_than_five_rounds_is_a_400(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


@cases(sc_next_mail)
def test_one_mail_that_fails_does_not_cost_the_next_one(monkeypatch, scene, args):
    run(monkeypatch, scene, args)


# -- mutants ----------------------------------------------------------------------------------

# name: (function, old text, new text, scene and its arguments, the red's words)
MUTANTS = {
    "the price is asked before the owner":
        ("purchase_item", "    # Before the artist's controls: whoever took",
         "    if expected_price is not None and live_price != expected_price:\n"
         "        raise HTTPException(status_code=409, detail={'error': 'price_changed', 'price': live_price})\n"
         "    # Before the artist's controls: whoever took", (sc_old_price,), OWNER),
    "the balance is asked before the price":
        ("purchase_item", "    price = live_price\n",
         "    price = live_price\n"
         "    if (player.gold_earned or 0) - (player.gold_spent or 0) < price:\n"
         "        raise HTTPException(status_code=402, detail='Insufficient gold')\n", (sc_old_price,), PRICE_FIRST),
    "2v2: the floor is asked of the shown odds":
        ("place_team_bet", "if mult < 1.10:", "if round(mult, 2) < 1.10:", (sc_floor_2v2,), CHEAP),
    "a pair's lobby wager has no floor":
        ("_bind_one_lobby_bet", "if mult < 1.10:\n            #", "if round(mult, 2) < 1.10:\n            #",
         (sc_floor_at_start, "team"), CHEAP),
    "an FFA lobby wager has no floor":
        ("_bind_one_lobby_bet", "if mult < 1.10:\n        return", "if round(mult, 2) < 1.10:\n        return",
         (sc_floor_at_start, "ffa"), CHEAP),
    "1v1: only a won wager is asked":
        ("_settle_series_bets", "if bet.player_id in left_out:", "if won and bet.player_id in left_out:",
         (sc_refused_loser, "1v1"), STAKE),
    "FFA: only a won wager is asked":
        ("_settle_ffa_bets_for_game", 'if b["player_id"] in left_out:', 'if won and b["player_id"] in left_out:',
         (sc_refused_loser, "ffa"), STAKE),
    "2v2 sweep: only a won wager is asked":
        ("_reconcile_team_series_bets", 'and b["player_id"] not in left_out:',
         'and (b["bet_on_team"] != settle_against or b["player_id"] not in left_out):',
         (sc_refused_loser_2v2, "sweep"), STAKE),
    "2v2 report: only a won wager is asked":
        ("_settle_team_report", 'if b["player_id"] in left_out:', 'if won and b["player_id"] in left_out:',
         (sc_refused_loser_2v2, "report"), STAKE),
    "2v2 end: only a won wager is asked":
        ("_complete_team_series_with_ratings", 'if b["player_id"] in left_out:',
         'if won and b["player_id"] in left_out:', (sc_refused_loser_2v2, "completion"), STAKE),
    "2v2 end: the settlement has no savepoint":
        ("_complete_team_series_with_ratings",
         "        async with db.begin_nested():\n            unsettled = (await db.execute(text(",
         "        if True:\n            unsettled = (await db.execute(text(", (sc_completion_stands,), HALF),
    "a stake that is not covered is passed over":
        ("_refund_series_bets", "    for r in sorted(claimed, key=lambda x: str(x.player_id)):\n",
         "    for r in sorted(claimed, key=lambda x: str(x.player_id)):\n"
         "        if not (await db.execute(text('SELECT gold_spent >= :a FROM players WHERE id = :p'),\n"
         "                                 {'a': r.amount, 'p': r.player_id})).scalar():\n"
         "            continue\n", (sc_refund_whole,), KEPT),
    "the count of games is not asked again":
        ("queue_cleanup_loop", "WHERE id=:lid AND status='active' AND games_played = :gp",
         "WHERE id=:lid AND status='active' AND games_played >= :gp", (sc_report_first,), CLOSED_LATE),
    "a refund that fails ends the closing":
        ("_refund_ffa_lobby_bets", "if _retryable_for_caller(ex, raise_retryable):", "if True:",
         (sc_wagers_wait,), HELD_UP),
    "the last game's time is not asked":
        ("queue_cleanup_loop",
         "WHERE m.lobby_id = l.id), l.created_at\n                           ) < NOW() - INTERVAL '6 minutes'",
         "WHERE m.lobby_id = l.id), l.created_at\n                           ) < NOW() - INTERVAL '1 minute'",
         (sc_young_game,), TOO_SOON),
    "a search has no end":
        ("_ffa_queue_poll_inner", "if _waited > 30 * 60:", "if _waited > 30 * 3600:", (sc_half_an_hour,), NO_END),
    "an ended search keeps its row":
        ("_ffa_queue_poll_inner", "if _waited > 30 * 60:\n",
         "if _waited > 30 * 60:\n            return {'status': 'expired', 'queue_count': 0}\n",
         (sc_half_an_hour,), ROW_STAYS),
    "six rounds are only an unfinished game":
        ("_settle_team_report", "if report.t1_rounds_won > 5 or report.t2_rounds_won > 5:", "if False:",
         (sc_six_rounds,), SIX),
    "the first mail that fails ends the pass":
        ("relay_owed_sweep", "                if n < 0:\n                    continue",
         "                if n < 0:\n                    return queued", (sc_next_mail,), STOPPED),
}


@pytest.mark.parametrize("name", MUTANTS)
def test_mutant(monkeypatch, name):
    fn, old, new, (scene, *args), words = MUTANTS[name]
    module = mail_discord if fn == "relay_owed_sweep" else main
    make = LF._mutant_route if inspect.getsource(getattr(module, fn)).startswith("@") else LF._mutant_fn

    async def body(env):
        with monkeypatch.context() as m:
            m.setattr(module, fn, make(module, fn, old, new))
            assert await LF.red_at(words, scene, env, *args), "the mutant is not red"
        await scene(env, *args)   # control
    SCENES[scene][0](monkeypatch, body)
