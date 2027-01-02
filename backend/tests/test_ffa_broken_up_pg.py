"""GROUP-ENDS part 2: an FFA that broke up closes after minutes.

The janitor's quiet close asked the lobby's QUEUE ROWS whose mod runs. When
all but one have left, those rows are gone, so it found nobody to ask and
skipped the lobby: stakes stayed taken until the dispersed close, an hour to an
hour and a half later. It now asks the members who have not departed, and
closes a lobby with at most one of them whoever is online.

Each case runs the real leave route, one real pass of queue_cleanup_loop and
the real bet routes on a cf_pg schema, through test_qclose1_pg's harness. A
mutant is the product with one text changed; the same check fails on it.

Needs CF_TEST_PG_DSN (cf_pg.require_live_pg fails, not skips, without it).
"""

import hashlib
import hmac
import inspect
import os
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import main  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

_SECRET = "ge2-bet-secret"
CLOSED = ("completed", "quiet_close")
OPEN = ("active", None)


async def sitting(env, left, *, ping_s=420.0, ended_s=900.0):
    """Five players, two games on record (the second ended `ended_s` ago), a
    third that broke off with its last in-match sign `ping_s` ago, a stake on
    it, and the players of the slots `left` gone through the real leave route.
    A leaver's mod keeps running: they sit in the menu."""
    lob = await env.lobby(5, gated=False, t=2400.0, games_played=2)
    await env.conn.execute(
        "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, game_number, ended_at)"
        " VALUES ($1, $2, $3, 5, 2, clock_timestamp() - make_interval(secs => $4))",
        cf_asm.fixture_uuid("ge2-match", env.serial), lob.lid, "ffa_ge2_%d_r2" % env.serial,
        float(ended_s))
    if ping_s is not None:
        await q.stamp(env, "ffa", lob.lid, ping_s)
    bid, _sid = await env.bettor()
    await env.wager(lob, bid, lob.pids[0], game=3, amount=100)
    for slot in left:
        ans = await env.leave(lob, slot)
        assert ans.status == 200, ans
        main._presence_touch(lob.sids[slot])
    assert (await env.lobby_row(lob))["status"] == "active", "the leave route left it active"
    return lob, bid


async def state(env, lob):
    r = await env.lobby_row(lob)
    return (r["status"], r["dissolve_path"])


async def stake_back(env, lob, bid):
    """(the bet's payout and kind, the bettor's gold_earned - gold_spent)."""
    bet, = await env.bets(lob)
    gold = await env.conn.fetchval(
        "SELECT gold_earned - COALESCE(gold_spent, 0) FROM players WHERE id = $1", bid)
    return bet["payout"], bet["settlement_kind"], gold


def test_pg_four_of_five_left_closes_after_the_quiet_time_and_stakes_return(monkeypatch):
    async def body(env):
        lob, bid = await sitting(env, (1, 2, 3, 4))
        assert await stake_back(env, lob, bid) == (None, None, 4900)
        assert len(await env.conn.fetch(
            "SELECT 1 FROM ffa_queue WHERE series_id = $1", lob.lid)) == 0
        await q.tick(env, main.queue_cleanup_loop)
        assert await state(env, lob) == CLOSED
        assert await stake_back(env, lob, bid) == (100, "refunded", 5000)
        assert await env.refunds(lob) == 1
    q.run(monkeypatch, body, prefix="ge2")


def test_pg_the_one_who_stays_may_be_online_too(monkeypatch):
    async def body(env):
        lob, _bid = await sitting(env, (1, 2, 3, 4))
        main._presence_touch(lob.sids[0])
        await q.tick(env, main.queue_cleanup_loop)
        assert await state(env, lob) == CLOSED
        said = [ln for ln in env.lines if "Abandoned lobby closed" in ln and str(lob.lid) in ln]
        assert len(said) == 1 and "(at most one player left)" in said[0], said
    q.run(monkeypatch, body, prefix="ge2o")


# What the product must not close, and what the leavers must not decide.
def test_pg_two_still_in_keep_the_lobby_while_one_of_them_runs_the_mod(monkeypatch):
    async def body(env):
        here, _ = await sitting(env, (2, 3, 4), ping_s=None)
        main._presence_touch(here.sids[1])
        gone, _ = await sitting(env, (2, 3, 4), ping_s=None)
        await q.tick(env, main.queue_cleanup_loop)
        assert await state(env, here) == OPEN
        assert await state(env, gone) == CLOSED, "three leavers in a menu do not hold it"
    q.run(monkeypatch, body, prefix="ge2t")


def test_pg_a_recent_sign_of_play_keeps_it(monkeypatch):
    """The last ping is four minutes old: the last game's report may still be
    on its way, so the lobby waits for its own six minutes."""
    async def body(env):
        stored, bid = await sitting(env, (1, 2, 3, 4), ping_s=240.0)
        heard, _ = await sitting(env, (1, 2, 3, 4))
        main._in_match_seen[str(heard.lid)] = env.mono
        await q.tick(env, main.queue_cleanup_loop)
        assert await state(env, stored) == OPEN
        assert await stake_back(env, stored, bid) == (None, None, 4900)
        assert await state(env, heard) == OPEN
    q.run(monkeypatch, body, prefix="ge2p")


async def past_the_ceiling(env, ping_s, online):
    """A sitting more than three hours old, so that no hold is left (five
    points: 180 minutes): four of five have left, the last ping `ping_s` ago."""
    lob, bid = await sitting(env, (1, 2, 3, 4), ping_s=ping_s)
    await env.conn.execute(
        "UPDATE ffa_lobbies SET created_at = clock_timestamp() - INTERVAL '190 minutes' WHERE id = $1", lob.lid)
    if online:
        main._presence_touch(lob.sids[0])
    return lob, bid


def test_pg_past_the_ceiling_too_the_last_report_is_waited_for(monkeypatch):
    """Two ways to close, and each asks for all of its own: broken up means six
    minutes without a sign of play; the end of the hold means that nobody still
    in runs the mod. Red before: the leavers of the one with the ceiling of the
    other closed a lobby whose last game was played four minutes ago."""
    async def body(env):
        here, bid = await past_the_ceiling(env, 240.0, True)
        quiet, _ = await past_the_ceiling(env, 420.0, True)
        gone, _ = await past_the_ceiling(env, 240.0, False)
        await q.tick(env, main.queue_cleanup_loop)
        assert await state(env, here) == OPEN
        assert await stake_back(env, here, bid) == (None, None, 4900)
        assert await state(env, quiet) == CLOSED
        assert await state(env, gone) == CLOSED
    q.run(monkeypatch, body, prefix="ge2c")


# -- mutants --------------------------------------------------------------------

async def _after(env, fn, left=(1, 2, 3, 4), online=(), **kw):
    lob, _bid = await sitting(env, left, **kw)
    for slot in online:
        main._presence_touch(lob.sids[slot])
    await q.tick(env, fn)
    return await state(env, lob)


@pytest.mark.parametrize("name,make,kw,product", [
    ("only the runs-the-mod question",
     lambda: q.mutant(main.queue_cleanup_loop, 'if not qrow["broken_up"] and (', "if True and ("),
     {"online": (0,)}, CLOSED),
    ("the stored hold keeps a broken-up lobby",
     lambda: q.mutant(main.queue_cleanup_loop, _FFA_BROKEN_UP="0 = 1"), {}, CLOSED),
    ("the leavers are asked too",
     lambda: q.mutant(main.queue_cleanup_loop,
                      "AND NOT (p.id = ANY(l.departed_ids))) AS sids", ") AS sids"),
     {"left": (2, 3, 4), "ping_s": None}, CLOSED),
    ("no wait after the last sign of play",
     lambda: q.mutant(main.queue_cleanup_loop, _FFA_BROKEN_UP="0 = 0"),
     {"ping_s": 240.0}, OPEN),
    ("two still in count as broken up",
     lambda: q.mutant(main.queue_cleanup_loop,
                      "CARDINALITY(l.member_ids)) - 1 AS broken_up",
                      "CARDINALITY(l.member_ids)) - 2 AS broken_up"),
     {"left": (2, 3, 4), "ping_s": None, "online": (1,)}, OPEN),
])
def test_pg_each_rule_is_seen_by_its_mutant(monkeypatch, name, make, kw, product):
    async def body(env):
        assert await _after(env, main.queue_cleanup_loop, **kw) == product, name
        got = await _after(env, make(), **kw)
        print("RED", name, got)
        assert got != product, name
    q.run(monkeypatch, body, prefix="ge2m")


# -- the bet routes ----------------------------------------------------------------

async def bettable_sitting(env, left):
    lob = await env.lobby(5, gated=False, t=900.0, games_played=1)
    await env.conn.execute(
        "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, game_number, ended_at)"
        " VALUES ($1, $2, $3, 5, 1, clock_timestamp() - INTERVAL '2 minutes')",
        cf_asm.fixture_uuid("ge2-match", env.serial), lob.lid, "ffa_ge2_%d_r1" % env.serial)
    await env.conn.execute(
        "UPDATE ffa_lobbies SET departed_ids = CAST($2 AS uuid[]) WHERE id = $1",
        lob.lid, [lob.pids[s] for s in left])
    return lob


def route_mutant(fn, old, new):
    """A route handler with one text changed, compiled without its decorator
    (a second registration on the app would outlive the case)."""
    src = textwrap.dedent(inspect.getsource(fn))
    src = src[src.index("async def %s(" % fn.__name__):]
    assert src.count(old) == 1, (fn.__name__, old)
    ns = dict(vars(main))
    exec(compile(src.replace(old, new), "<ge2-mutant>", "exec"), ns)
    return ns[fn.__name__]


async def listed(env, lob):
    async def go():
        async with env.sm() as db:
            return await main.ffa_bettable(steam_id="", db=db)
    out = await env._call(go)
    return str(lob.lid) in {x["lobby_id"] for x in out["lobbies"]}


async def bet(env, lob, slot, place=None):
    _pid, sid = await env.bettor()
    on = lob.sids[slot]
    sig = hmac.new(_SECRET.encode(), ("ffa-bet:%s:%s:%s:100:2" % (sid, lob.lid, on)).encode(),
                   hashlib.sha256).hexdigest()

    async def go():
        async with env.sm() as db:
            return await (place or main.place_ffa_bet)(
                cf_asm.FakeRequest(), steam_id=sid, lobby_id=str(lob.lid), bet_on_steam_id=on,
                amount=100, game_number=2, sig=sig, db=db)
    ans = await env._call(go)
    return ans.status, ans.body


def test_pg_the_bet_route_and_the_listing_ask_for_two_still_in(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "MATCH_HMAC_SECRET", _SECRET)
        two = await bettable_sitting(env, (2, 3, 4))
        assert await listed(env, two) is True
        status, ans = await bet(env, two, 0)
        assert status == 200, ans
        one = await bettable_sitting(env, (1, 2, 3, 4))
        assert await listed(env, one) is False
        assert await bet(env, one, 0) == (409, "Betting closed - this sitting has ended")
        assert await env.bets(one) == []
        none = await bettable_sitting(env, (0, 1, 2, 3, 4))
        assert await listed(env, none) is False
        assert await bet(env, none, 0) == (409, "Betting closed - this sitting has ended")
        # The mutant: without the question the refusal is the odds' own, which
        # tells the bettor something else.
        blind = route_mutant(main.place_ffa_bet, "if len(live_ids) < 2:", "if False:")
        status, ans = await bet(env, one, 0, blind)
        print("RED bet-route", status, ans)
        assert (status, ans) != (409, "Betting closed - this sitting has ended")
    q.run(monkeypatch, body, prefix="ge2b")
