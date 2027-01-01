"""LIVE-BETS: what stands behind the bet panels of 1v1 and 2v2.

Over inv_pg's case schema and through the real routes: the stale-series sweep
that GET /series/active runs, the "live" rule its list shares with POST /bets,
the two-point lock and the version floors.

Each scene is a function that asserts with a tag as the first element. The
mutant tests run a scene with one function's source, or one constant, changed
and expect exactly that tag, so a scene that would pass without the rule is
named here. All ids are invented.
"""

import ast
import asyncio
import hashlib
import hmac
import inspect
import os
import sys
import textwrap
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
from test_mail_case_scrub_pg import _arm  # noqa: E402


def _sig(canonical):
    return hmac.new(main.MATCH_HMAC_SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()


def mutant(fn, old, new):
    """`fn` compiled in a copy of main's namespace as it is now, with `old`,
    which stands once in its source, replaced by `new`; the route decorator is
    left off."""
    src = textwrap.dedent(inspect.getsource(fn))
    assert src.count(old) == 1, (fn.__name__, src.count(old), old)
    src = src[src.index("async def " if inspect.iscoroutinefunction(fn) else "def "):]
    ns = dict(vars(main))
    exec(compile(src.replace(old, new), "<live-bets-mutant>", "exec"), ns)
    return ns[fn.__name__]


def _tag_seen(got, name, tag):
    # pytest turns the tuple after an assert into its text; the tag stands first in it.
    assert ("('" + tag + "'") in str(got.value)[:300], (name, str(got.value)[:500])


def oid(n):
    """Invented series ids that sort in the order of n (the sweep's order)."""
    return uuid.UUID("00000000-0000-4000-8000-%012x" % (0x1222000 + n))


def _prepare(env):
    _arm(env)
    env.mp.setattr(main, "IS_REPLICA", False)


async def _bettor(env):
    (b,) = await env.players(1)
    await env.conn.execute("UPDATE players SET gold_earned = 1000, gold_spent = 0 WHERE id = $1", b.id)
    return b


async def _settled_ratings(env, ps):
    for p in ps:
        await env.conn.execute(
            "INSERT INTO glicko_ratings (player_id, rating, rating_deviation) VALUES ($1, 1500, 60)", p.id)
        await env.conn.execute(
            "INSERT INTO glicko_ratings_2v2 (player_id, rating, rating_deviation, completed_series)"
            " VALUES ($1, 1500, 60, 20)", p.id)


async def bracket(env, n, sid, status):
    """Series `sid` as a match of the case's one running tournament."""
    tid = await env.conn.fetchval("SELECT id FROM tournaments WHERE status = 'running' AND kind = 'async'")
    if tid is None:
        tid = await env.conn.fetchval(
            "INSERT INTO tournaments (id, kind, status, default_start_ts, lock_at)"
            " VALUES ($1, 'async', 'running', NOW(), NOW()) RETURNING id", uuid.uuid4())
    await env.conn.execute(
        "UPDATE ranked_series SET is_tournament = TRUE, tournament_id = $2 WHERE id = $1", sid, tid)
    await env.conn.execute(
        "INSERT INTO tournament_matches (id, tournament_id, round, bracket_side, slot_idx, status,"
        " series_id, prereq_match_ids, prereq_roles, early_ok_signup_ids, is_bye)"
        " VALUES ($1, $2, 1, 'W', $3, $4, $5, '{}', '{}', '{}', FALSE)",
        uuid.uuid4(), tid, n, status, sid)


async def ranked(env, n, *, age_min=0, active_min=None, game_min=None, room=None, in_bracket=None,
                 points=(0, 0), wins=(0, 0), ps=None, void=None, **kw):
    """One active 1v1 series, id oid(n), made `age_min` minutes ago, last
    active `active_min` ago (as old as the series when not given), with a game
    that ended `game_min` ago in `room` when given, voided with the word `void`
    when given; its two players."""
    ps = ps or await env.players(2, **kw)
    sid = oid(n)
    await env.conn.execute(
        "INSERT INTO ranked_series (id, player1_id, player2_id, p1_series_wins, p2_series_wins, status,"
        "  created_at, last_activity_at, live_p1_points, live_p2_points, is_tournament, is_private)"
        " VALUES ($1, $2, $3, $4, $5, 'active', NOW() - make_interval(mins => $6),"
        "         NOW() - make_interval(mins => $7), $8, $9, FALSE, FALSE)",
        sid, ps[0].id, ps[1].id, wins[0], wins[1], int(age_min),
        int(age_min if active_min is None else active_min), points[0], points[1])
    if game_min is not None:
        await env.conn.execute(
            "INSERT INTO matches (player1_id, player2_id, p1_rounds_won, p2_rounds_won, winner_id,"
            "  photon_room_id, series_id, ended_at)"
            " VALUES ($1, $2, 5, 1, $1, $3, $4, NOW() - make_interval(mins => $5))",
            ps[0].id, ps[1].id, room or "ranked_%d" % n, sid, int(game_min))
    if in_bracket is not None:
        await bracket(env, n, sid, in_bracket)
    if void is not None:
        await env.conn.execute(
            "UPDATE ranked_series SET invalidated_at = NOW(), invalidation_reason = $2 WHERE id = $1", sid, void)
    return sid, ps


async def stake(env, sid, on, bettor=None):
    """An unsettled wager of 100 gold, its stake already taken."""
    b = bettor or await _bettor(env)
    await env.conn.execute("UPDATE players SET gold_earned = 1000, gold_spent = 100 WHERE id = $1", b.id)
    await env.conn.execute(
        # created_at by hand: the case's table comes from the models, whose default is Python's;
        # the primary's column has the default now().
        "INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier, created_at)"
        " VALUES ($1, $2, $3, 100, 2.0, NOW())", b.id, sid, on.id)
    return b


async def money(env, sid):
    """(series status, how its one wager was settled, its bettor's gold spent,
    ledger rows of the series)."""
    r = await env.conn.fetchrow(
        "SELECT rs.status, b.settlement_kind, p.gold_spent, (b.settled_at IS NOT NULL) AS settled,"
        "       (SELECT count(*) FROM gold_transactions g WHERE g.reference_id = $2) AS ledger"
        "  FROM ranked_series rs JOIN bets b ON b.series_id = rs.id JOIN players p ON p.id = b.player_id"
        " WHERE rs.id = $1", sid, str(sid))
    assert r["settled"] == (r["settlement_kind"] is not None), dict(r)
    return r["status"], r["settlement_kind"], r["gold_spent"], r["ledger"]


UNTOUCHED = ("active", None, 100, 0)


async def poll(env, fn=None):
    """GET /series/active: the listed series by id."""
    ans = await env.ok(lambda db: (fn or main.get_active_series)(db))
    return {s["series_id"]: s for s in ans["series"]}


# -- the sweep runs at most once a minute (LIVE-BETS 1) ------------------------------

class _Clock:
    """`time` as main reads it, its monotonic() moved on by `ahead` seconds."""

    def __init__(self, real):
        self._real = real
        self.ahead = 0.0

    def monotonic(self):
        return self._real.monotonic() + self.ahead

    def __getattr__(self, name):
        return getattr(self._real, name)


def _sweeps(env, sweep):
    """The clock and the list of sweeps from here on; `sweep` runs as the
    sweep. The next poll is due."""
    clock, ran = _Clock(main.time), []

    async def counted(db):
        ran.append(1)
        return await sweep(db)
    env.mp.setattr(main, "time", clock)
    env.mp.setattr(main, "_prune_stale_series", counted)
    env.mp.setattr(main, "_series_sweep_next_mono", 0.0)
    return clock, ran


def _route(edit):
    return mutant(main.get_active_series, *edit) if edit else main.get_active_series


async def scene_once_a_minute(env, edit=None):
    _prepare(env)
    clock, ran = _sweeps(env, main._prune_stale_series)
    get = _route(edit)
    first, ps = await ranked(env, 1, age_min=40)
    await stake(env, first, ps[0])
    await poll(env, get)
    assert (len(ran), await money(env, first)) == (1, ("abandoned", "refunded", 0, 1)), (
        "LB first poll", len(ran), await money(env, first))
    later, ps = await ranked(env, 2, age_min=40)
    await stake(env, later, ps[0])
    await poll(env, get)
    assert (len(ran), await money(env, later)) == (1, UNTOUCHED), (
        "LB one sweep", len(ran), await money(env, later))
    clock.ahead += 61.0
    await poll(env, get)
    assert (len(ran), await money(env, later)) == (2, ("abandoned", "refunded", 0, 1)), (
        "LB +61 s", len(ran), await money(env, later))


async def scene_two_at_once(env, edit=None):
    """Two polls that arrive together: the second does not wait for the first
    one's sweep and does not sweep itself."""
    _prepare(env)

    async def slow(db):
        await asyncio.sleep(0.3)
    _, ran = _sweeps(env, slow)
    get = _route(edit)
    await asyncio.gather(poll(env, get), poll(env, get))
    assert len(ran) == 1, ("LB two at once", len(ran))


async def scene_failed_pass(env, edit=None):
    """A pass that fails costs the poll nothing and is tried again a minute
    later, not by the next poll."""
    _prepare(env)
    sid, _ = await ranked(env, 1)

    async def fails(db):
        await db.execute(main.text("SELECT 1 FROM no_such_table"))
    clock, ran = _sweeps(env, fails)
    get = _route(edit)
    for ahead, want in ((0.0, 1), (5.0, 1), (61.0, 2)):
        clock.ahead = ahead
        listed = await poll(env, get)
        assert str(sid) in listed, ("LB list after a failed pass", ahead)
        assert len(ran) == want, ("LB failed pass", ahead, len(ran))


@pytest.mark.parametrize("scene", [scene_once_a_minute, scene_two_at_once, scene_failed_pass],
                         ids=lambda s: s.__name__)
def test_the_sweep_runs_once_a_minute(monkeypatch, scene):
    async def body(env):
        await scene(env)
    case(monkeypatch, body, prefix="lbets")


_SET = "_series_sweep_next_mono = _now_mono + _SERIES_SWEEP_EVERY_SECONDS"
_RUN = "await _prune_stale_series(db)"
SWEEP_MUTANTS = {
    "LB.EVERY_POLL": (scene_once_a_minute, "if _now_mono >= _series_sweep_next_mono:", "if True:",
                      "LB one sweep"),
    "LB.NEVER_AGAIN": (scene_once_a_minute, _SET, "_series_sweep_next_mono = float('inf')", "LB +61 s"),
    "LB.SET_AFTER": (scene_two_at_once, _SET + "\n            " + _RUN,
                     _RUN + "\n            " + _SET, "LB two at once"),
    "LB.SET_ON_SUCCESS": (scene_failed_pass, _SET + "\n            " + _RUN,
                          _RUN + "\n            " + _SET, "LB failed pass"),
    "LB.NO_ROLLBACK": (scene_failed_pass, "await db.rollback()", "pass", None),
}


@pytest.mark.parametrize("name", sorted(SWEEP_MUTANTS))
def test_each_sweep_mutant_is_seen(monkeypatch, name):
    scene, old, new, tag = SWEEP_MUTANTS[name]

    async def body(env):
        if tag is None:                       # the list's own read dies in the failed transaction
            with pytest.raises(DBAPIError):
                await scene(env, (old, new))
            return
        with pytest.raises(AssertionError) as got:
            await scene(env, (old, new))
        _tag_seen(got, name, tag)
    case(monkeypatch, body, prefix="lbetsm")


def test_the_2v2_list_asks_for_no_rating_it_does_not_use(monkeypatch):
    """The four team averages of the 2v2 list were read and used by nobody."""
    async def body(env):
        _prepare(env)
        ps = await env.players(4)
        await _settled_ratings(env, ps)
        await env.conn.execute(
            "INSERT INTO team_series (t1a_id, t1b_id, t2a_id, t2b_id) VALUES ($1, $2, $3, $4)",
            *[p.id for p in ps])
        with env.rewriting("FROM team_series ts", "FROM team_series ts") as sent:
            ans = await env.ok(lambda db: main.get_active_team_series(db))
        assert len(ans["series"]) == 1 and len(sent) == 1, (ans, len(sent))
        assert "AVG(" not in sent[0] and "avg_r" not in sent[0], sent[0]
    case(monkeypatch, body, prefix="lbets")


# -- one refused row does not stop the sweep (LIVE-BETS 2) ------------------------------

# mode -> how a stale series of that mode is made, and its state after a refund
STALE = {
    1: (dict(age_min=40), "abandoned"),                                # no game reported
    2: (dict(age_min=100, game_min=90, wins=(1, 0)), "active"),        # stalled at 1-0
    3: (dict(age_min=100, in_bracket="forfeit"), "active"),            # decided bracket match
    4: (dict(age_min=100, void="short_duration_pattern_retro"), "active"),   # void, picked by no other mode
}


async def _service_account(env):
    """An invented account that the service check refuses."""
    (svc,) = await env.players(1)
    env.mp.setattr(main, "SPECTATE_BROADCAST_STEAM_IDS", {svc.sid})
    env.mp.setattr(main, "_service_player_uuid_cache", None)
    env.mp.setattr(main, "_service_uuid_cache_monotonic", 0.0)
    env.mp.setattr(main, "_service_uuid_cache_filled_monotonic", None)
    return svc


async def _stale_set(env, mode):
    """Two series of `mode` that the service check refuses, one by a player and
    one by a bettor, then two good ones of every mode: ({who: id}, {id: end})."""
    svc = await _service_account(env)
    how = STALE[mode][0]
    ps = await env.players(1)
    by_player, _ = await ranked(env, 1, ps=[ps[0], svc], **how)
    await stake(env, by_player, ps[0])
    by_bettor, ps = await ranked(env, 2, **how)
    await stake(env, by_bettor, ps[0], bettor=svc)
    good = {}
    for i, m in enumerate((1, 2, 3, 4, 1, 2, 3, 4)):
        sid, ps = await ranked(env, 10 + i, **STALE[m][0])
        await stake(env, sid, ps[0])
        good[sid] = (STALE[m][1], "refunded", 0, 1)
    return {"player": by_player, "bettor": by_bettor}, good


def _sweep(edit):
    return mutant(main._prune_stale_series, *edit) if edit else main._prune_stale_series


async def scene_refused_rows(env, mode, edit=None):
    _prepare(env)
    refused, good = await _stale_set(env, mode)
    ans = None
    try:
        ans = await env.call(_sweep(edit))
    except KeyError:        # a pass that looks a row's players up and does not find them
        pass
    assert ans is not None and (ans.status, ans.body) == (200, len(good)), ("LC the pass went on", mode, ans)
    for sid, end in good.items():
        assert await money(env, sid) == end, ("LC good row", mode, sid, await money(env, sid))
    for who, sid in sorted(refused.items()):
        assert await money(env, sid) == UNTOUCHED, ("LC refused by " + who, mode, await money(env, sid))


async def scene_void_stake_once(env, edit=None):
    """An open stake on a void series that no other mode picks, and a series without a game, which the
    last mode takes. The pass runs twice: both stakes are back once, and the void series stays as it was."""
    _prepare(env)
    void, ps = await ranked(env, 1, **STALE[4][0])
    await stake(env, void, ps[0])
    stale, ps = await ranked(env, 2, **STALE[1][0])
    await stake(env, stale, ps[0])
    for want in (2, 0):
        ans = None
        try:
            ans = await env.call(_sweep(edit))
        except KeyError:
            pass
        assert ans is not None and (ans.status, ans.body) == (200, want), ("LV the pass went on", want, ans)
        assert await money(env, void) == ("active", "refunded", 0, 1), (
            "LV the void series' stake", want, await money(env, void))
        assert await money(env, stale) == ("abandoned", "refunded", 0, 1), (
            "LV the tick's other refund", want, await money(env, stale))


async def scene_unread_accounts(env, edit=None):
    """The check cannot read the service accounts (503): that is about the
    pass, so nothing is refunded and the pass ends."""
    _prepare(env)
    _, good = await _stale_set(env, 2)

    async def unread(db):
        raise HTTPException(status_code=503, detail="service accounts could not be read")
    env.mp.setattr(main, "_service_player_uuids", unread)
    ans = await env.call(_sweep(edit))
    assert ans.status == 503, ("LC 503 ends the pass", ans)
    for sid in good:
        assert await money(env, sid) == UNTOUCHED, ("LC 503 no refund", sid)


async def scene_database_error(env, edit=None):
    """A failing statement is about the pass too."""
    _prepare(env)
    _, good = await _stale_set(env, 2)
    ended = False
    with env.rewriting("UPDATE bets", "UPDATE no_such_bets") as hits:
        try:
            await env.call(_sweep(edit))
        except DBAPIError:
            ended = True
    assert hits and ended, ("LC database error ends the pass", len(hits), ended)
    for sid in good:
        assert await money(env, sid) == UNTOUCHED, ("LC database error no refund", sid)


@pytest.mark.parametrize("mode", sorted(STALE))
def test_a_refused_row_is_left_and_the_others_are_refunded(monkeypatch, mode):
    async def body(env):
        await scene_refused_rows(env, mode)
    case(monkeypatch, body, prefix="lbets")


def test_an_open_stake_on_a_void_series_goes_back_once(monkeypatch):
    async def body(env):
        await scene_void_stake_once(env)
    case(monkeypatch, body, prefix="lbets")


@pytest.mark.parametrize("scene", [scene_unread_accounts, scene_database_error],
                         ids=lambda s: s.__name__)
def test_a_failure_of_the_pass_still_ends_it(monkeypatch, scene):
    async def body(env):
        await scene(env)
    case(monkeypatch, body, prefix="lbets")


def test_the_poll_lists_the_series_after_a_refused_row(monkeypatch):
    """Through the route: the refused row costs neither the refunds nor the list."""
    async def body(env):
        _prepare(env)
        refused, good = await _stale_set(env, 3)
        env.mp.setattr(main, "_series_sweep_next_mono", 0.0)
        await poll(env)
        for sid, end in good.items():
            assert await money(env, sid) == end, (sid, await money(env, sid))
        for sid in refused.values():
            assert await money(env, sid) == UNTOUCHED, sid
    case(monkeypatch, body, prefix="lbets")


_CHECK = "await _assert_no_service_subject(db, affected_player_ids=_players)"
_CAUGHT = "except (StakeRefundRefused, HTTPException) as _refusal:"
CONTAIN_MUTANTS = {
    # the old shape: only a refund's own refusal is contained
    "LC.NOT_CONTAINED_1": (scene_refused_rows, 1, _CAUGHT, "except StakeRefundRefused as _refusal:",
                           "LC the pass went on"),
    "LC.NOT_CONTAINED_2": (scene_refused_rows, 2, _CAUGHT, "except StakeRefundRefused as _refusal:",
                           "LC the pass went on"),
    "LC.NOT_CONTAINED_3": (scene_refused_rows, 3, _CAUGHT, "except StakeRefundRefused as _refusal:",
                           "LC the pass went on"),
    "LC.NOT_CONTAINED_4": (scene_refused_rows, 4, _CAUGHT, "except StakeRefundRefused as _refusal:",
                           "LC the pass went on"),
    # the players looked up in a map without the void series, as this rule was first joined
    "LV.NOT_IN_THE_MAP": (scene_void_stake_once, None, "affected_player_ids=_players)",
                          "affected_player_ids={row[0]: row[1:] for row in"
                          " (*stale_rows_a, *stale_rows_b, *stale_rows_c)}[_sid])", "LV the pass went on"),
    # the count is the number of refunded series: one more when a player's check is gone
    "LC.PLAYERS_UNCHECKED": (scene_refused_rows, 1, _CHECK, "pass", "LC the pass went on"),
    "LC.CLAIM_KEPT": (scene_refused_rows, 2, "await db.rollback()", "pass", "LC refused by bettor"),
    "LC.ANY_ANSWER": (scene_unread_accounts, None, '!= (403, "service_account_forbidden")', "== ()",
                      "LC 503 ends the pass"),
    "LC.ANY_ERROR": (scene_database_error, None, _CAUGHT, "except Exception as _refusal:",
                     "LC database error ends the pass"),
}


# For each mode the two ways in which one row has ended the pass: the players looked up in a map
# that lacks this mode's pick, and the check in front of the loop's lock, outside the helper.
_PICKS = {1: "a", 2: "b", 3: "c", 4: "d"}
for _mode, _pick in _PICKS.items():
    _others = ", ".join("*stale_rows_" + p for p in "abcd" if p != _pick)
    _lock = "_still_%s = (await db.execute(text(" % _pick
    CONTAIN_MUTANTS["LC.PICK_LEFT_OUT_%d" % _mode] = (
        scene_refused_rows, _mode, "affected_player_ids=_players)",
        "affected_player_ids={row[0]: row[1:] for row in (%s)}[_sid])" % _others, "LC the pass went on")
    CONTAIN_MUTANTS["LC.CHECK_IN_FRONT_%d" % _mode] = (
        scene_refused_rows, _mode, _lock,
        "await _assert_no_service_subject(db, affected_player_ids=(player1_id, player2_id))\n        " + _lock,
        "LC the pass went on")


@pytest.mark.parametrize("name", sorted(CONTAIN_MUTANTS))
def test_each_containment_mutant_is_seen(monkeypatch, name):
    scene, mode, old, new, tag = CONTAIN_MUTANTS[name]

    async def body(env):
        with pytest.raises(AssertionError) as got:
            await (scene(env, (old, new)) if mode is None else scene(env, mode, (old, new)))
        _tag_seen(got, name, tag)
    case(monkeypatch, body, prefix="lbetsm")


# -- one "this series is live" for the list and the bet (LIVE-BETS 3) --------------------

HOUR = 60
DAY = 24 * HOUR
# name -> (how the series is made, whether it is live)
LIVENESS = {
    "new": (dict(age_min=100), True),
    "old": (dict(age_min=3 * HOUR), False),
    "resumed": (dict(age_min=3 * DAY, active_min=5), True),
    "idle": (dict(age_min=3 * DAY, active_min=31), False),
    "recent_game": (dict(age_min=3 * DAY, game_min=100), True),
    "game_long_ago": (dict(age_min=3 * DAY, game_min=3 * HOUR), False),
    "bracket_waiting": (dict(age_min=3 * DAY, in_bracket="ready"), True),
    "bracket_forfeit": (dict(in_bracket="forfeit"), False),
    "bracket_bye": (dict(in_bracket="bye_auto"), False),
    # a 1v1 row that a misrouted 2v2 match made
    "team_room": (dict(game_min=10, room="team_1222"), False),
}


async def _bet(env, sid, on, fn=None):
    b = await _bettor(env)
    return await env.call(lambda db: (fn or main.place_bet)(
        steam_id=b.sid, series_id=str(sid), bet_on_steam_id=on.sid, amount=100,
        sig=_sig("bet:%s:%s:%s:100" % (b.sid, sid, on.sid)), db=db, request=Req(b.sid)))


async def scene_live(env, edit=None):
    """Every kind of series: the list shows it exactly when a bet is taken, at
    the list's odds; a refused bet moves nothing."""
    _prepare(env)
    env.mp.setattr(main, "_series_sweep_next_mono", float("inf"))    # the sweep is not under test
    bet = mutant(main.place_bet, *edit) if edit else main.place_bet
    made = {}
    for n, name in enumerate(LIVENESS):
        ps = await env.players(2)
        await _settled_ratings(env, ps)
        sid, _ = await ranked(env, n, ps=ps, **LIVENESS[name][0])
        made[name] = (sid, ps)
    listed = await poll(env)
    for name, (sid, ps) in made.items():
        live = LIVENESS[name][1]
        assert (str(sid) in listed) is live, ("LD list " + name, sorted(listed))
        ans = await _bet(env, sid, ps[0], bet)
        if live:
            row = listed[str(sid)]
            assert (row["bets_locked"], row["p1_bettable"]) == (False, True), ("LD open " + name, row)
            assert ans.status == 200, ("LD bet " + name, ans)
            assert ans["odds_multiplier"] == row["p1_odds"], ("LD odds " + name, ans, row["p1_odds"])
        else:
            assert (ans.status, ans.body) == (409, "Betting closed \u2014 series is no longer live"), (
                "LD bet " + name, ans)
            assert await env.conn.fetchval("SELECT count(*) FROM bets WHERE series_id = $1", sid) == 0


def test_the_list_and_the_bet_agree_on_live(monkeypatch):
    async def body(env):
        await scene_live(env)
    case(monkeypatch, body, prefix="lbets")


# A change of the constant moves both readers; the list is asked first.
LIVE_SQL_MUTANTS = {
    "LD.NO_CREATED": ("rs.created_at > NOW() - INTERVAL '2 hours'", "FALSE", "LD list new"),
    "LD.NO_ACTIVITY": ("rs.last_activity_at > NOW() - INTERVAL '30 minutes'", "FALSE", "LD list resumed"),
    "LD.NO_GAME": ("AND m2.ended_at > NOW()", "AND FALSE AND m2.ended_at > NOW()", "LD list recent_game"),
    "LD.NO_BRACKET": ("rs.is_tournament = TRUE", "FALSE", "LD list bracket_waiting"),
    "LD.NO_FORFEIT": ("('completed', 'forfeit',", "('completed',", "LD list bracket_forfeit"),
    "LD.NO_BYE": ("'double_forfeit', 'bye_auto')", "'double_forfeit')", "LD list bracket_bye"),
    "LD.NO_TEAM_ROOM": ("= 'team_'", "= 'none_'", "LD list team_room"),
}


@pytest.mark.parametrize("name", sorted(LIVE_SQL_MUTANTS))
def test_each_live_rule_mutant_is_seen(monkeypatch, name):
    old, new, tag = LIVE_SQL_MUTANTS[name]
    sql = main._RANKED_SERIES_LIVE_SQL
    assert sql.count(old) == 1, (name, sql.count(old))

    async def body(env):
        env.mp.setattr(main, "_RANKED_SERIES_LIVE_SQL", sql.replace(old, new))
        with pytest.raises(AssertionError) as got:
            await scene_live(env)
        _tag_seen(got, name, tag)
    case(monkeypatch, body, prefix="lbetsm")


def test_the_bet_with_its_old_copy_of_the_rule_is_seen(monkeypatch):
    """POST /bets as it was: its own copy, without the `team_` rooms."""
    async def body(env):
        old = 'AND """ + _RANKED_SERIES_LIVE_SQL'
        new = 'AND """ + _RANKED_SERIES_LIVE_SQL.replace("= \'team_\'", "= \'none_\'")'
        with pytest.raises(AssertionError) as got:
            await scene_live(env, (old, new))
        _tag_seen(got, "LD.OLD_COPY", "LD bet team_room")
    case(monkeypatch, body, prefix="lbetsm")


# -- the two-point lock is one number ------------------------------------------------------

async def team(env, n, points, ps=None, **kw):
    ps = ps or await env.players(4, **kw)
    await _settled_ratings(env, ps)
    sid = await env.conn.fetchval(
        "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, status, live_t1_points,"
        "  live_t2_points) VALUES ($1, $2, $3, $4, $5, 'active', $6, $7) RETURNING id",
        oid(500 + n), *[p.id for p in ps], points[0], points[1])
    return sid, ps


async def _team_bet(env, sid, side, fn=None):
    b = await _bettor(env)
    return await env.call(lambda db: (fn or main.place_team_bet)(
        Req(b.sid), steam_id=b.sid, team_series_id=str(sid), bet_on_team=side, amount=100,
        sig=_sig("team-bet:%s:%s:%d:100" % (b.sid, sid, side)), db=db))


async def scene_lock(env, edit=None):
    """Betting closes at 2 points of game 1, split or swept; and with the
    constant moved to 1 the lists and the bets of both modes move with it.
    `edit` is (route, old, new)."""
    _prepare(env)
    env.mp.setattr(main, "_series_sweep_next_mono", float("inf"))
    assert main.RANKED_BET_POINT_LOCK == 2
    for lock, points, shut in ((2, (0, 0), False), (2, (1, 0), False), (2, (1, 1), True),
                               (2, (0, 2), True), (1, (0, 0), False), (1, (1, 0), True)):
        env.mp.setattr(main, "RANKED_BET_POINT_LOCK", lock)
        fn = {edit[0]: mutant(getattr(main, edit[0]), *edit[1:])} if edit else {}
        n = env.serial
        ps = await env.players(2)
        await _settled_ratings(env, ps)
        one, _ = await ranked(env, n, ps=ps, points=points)
        two, _ = await team(env, n, points)
        at = (lock, points)
        row = (await poll(env))[str(one)]
        assert row["bets_locked"] is shut, ("LD lock 1v1 list", at, row)
        ans = await _bet(env, one, ps[0], fn.get("place_bet"))
        assert ans.status == (409 if shut else 200), ("LD lock 1v1 bet", at, ans)
        ans = await env.ok(lambda db: (fn.get("get_active_team_series") or main.get_active_team_series)(db))
        (row,) = [s for s in ans["series"] if s["series_id"] == str(two)]
        assert row["bets_locked"] is shut, ("LD lock 2v2 list", at, row)
        ans = await _team_bet(env, two, 1, fn.get("place_team_bet"))
        assert ans.status == (409 if shut else 200), ("LD lock 2v2 bet", at, ans)


def test_every_reader_closes_at_the_one_number(monkeypatch):
    async def body(env):
        await scene_lock(env)
    case(monkeypatch, body, prefix="lbets")


_OWN = ">= RANKED_BET_POINT_LOCK:"
# a route with a number of its own again
LOCK_MUTANTS = {
    "LD.OWN_1V1_BET": ("place_bet", _OWN, ">= 2:", "LD lock 1v1 bet"),
    "LD.OWN_2V2_LIST": ("get_active_team_series", ">= RANKED_BET_POINT_LOCK", ">= 2", "LD lock 2v2 list"),
    "LD.OWN_2V2_BET": ("place_team_bet", _OWN, ">= 2:", "LD lock 2v2 bet"),
}


@pytest.mark.parametrize("name", sorted(LOCK_MUTANTS))
def test_each_lock_mutant_is_seen(monkeypatch, name):
    where, old, new, tag = LOCK_MUTANTS[name]

    async def body(env):
        with pytest.raises(AssertionError) as got:
            await scene_lock(env, (where, old, new))
        _tag_seen(got, name, tag)
    case(monkeypatch, body, prefix="lbetsm")


def test_the_ffa_cutoff_uses_the_one_number(monkeypatch):
    """First to 3 closes at one point; every other target at the number."""
    assert [main._ffa_bet_cutoff_points(t) for t in (3, 5, None, "x")] == [1, 2, 2, 2]
    monkeypatch.setattr(main, "RANKED_BET_POINT_LOCK", 7)
    assert [main._ffa_bet_cutoff_points(t) for t in (3, 5, None, "x")] == [1, 7, 7, 7]


def test_the_2v2_live_points_answer_uses_the_one_number(monkeypatch):
    async def body(env):
        _prepare(env)
        sid, ps = await team(env, 1, (0, 0))

        async def post(a, b):
            ans = await env.ok(lambda db: main.update_team_live_points(
                str(sid), Req(ps[0].sid), t1_points=a, t2_points=b, reporter_steam_id=ps[0].sid,
                sig=_sig("team-live-points:%s:%s:%d:%d" % (sid, ps[0].sid, a, b)), db=db))
            return ans["bets_locked"]
        assert await post(1, 0) is False
        env.mp.setattr(main, "RANKED_BET_POINT_LOCK", 1)
        assert await post(1, 0) is True
        env.mp.setattr(main, "RANKED_BET_POINT_LOCK", 2)
        assert await post(1, 1) is True
    case(monkeypatch, body, prefix="lbets")


def test_no_reader_keeps_a_lock_number_of_its_own():
    """The functions that close betting on points name the constant and compare
    no point sum with a literal."""
    with open(main.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    named = {"_ranked_score_locked", "place_bet", "get_active_team_series", "place_team_bet",
             "update_team_live_points", "_ffa_bet_cutoff_points"}
    assert {name for name, f in funcs.items() for s in ast.walk(f)
            if isinstance(s, ast.Name) and s.id == "RANKED_BET_POINT_LOCK"} == named
    for name in sorted(named - {"_ffa_bet_cutoff_points"}):
        for s in ast.walk(funcs[name]):
            if isinstance(s, ast.Compare) and isinstance(s.left, ast.BinOp) and isinstance(s.left.op, ast.Add):
                assert not any(isinstance(c, ast.Constant) for c in s.comparators), (name, ast.unparse(s))
