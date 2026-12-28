"""TEAM-ODDS: the 2v2 odds price a player with the rating the balancer makes
teams with, and every reader of "is this 2v2 rating trusted" asks one function.

Each case is one player with a given 1v1 and 2v2 record beside three settled
ones. The real routes run over inv_pg's case schema: the lobby browser and a
lobby wager (place_lobby_bet, bound by _bind_lobby_bets as Start does), the
live panel (get_active_team_series), a bet on the series (place_team_bet) and
the queue list. All of them must give the number the balancer's rating gives.

Each assertion carries a tag as its first element. test_each_mutant_is_seen
runs one case with the product changed and expects exactly that tag, so a case
that would pass without the rule is named here.
"""

import ast
import hashlib
import hmac
import inspect
import os
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
from test_mail_case_scrub_pg import _arm  # noqa: E402

# (2v2 series, 2v2 deviation, 2v2 rating) or None for no 2v2 row; the 1v1
# rating or None for no 1v1 row; the (rating, deviation) that must be used;
# whether the 2v2 rating is the one used.
CASES = {
    "early_and_settled": ((6, 100.0, 1750.0), 1500.0, (1750.0, 100.0), True),
    "nine_series_111": ((9, 111.0, 1750.0), 1500.0, (1500.0, 111.0), False),
    "nine_series_110": ((9, 110.0, 1750.0), 1500.0, (1750.0, 110.0), True),
    "ten_series_300": ((10, 300.0, 1750.0), 1500.0, (1750.0, 300.0), True),
    "no_2v2_row": (None, 2100.0, (2100.0, 350.0), False),
    "no_1v1_row": ((20, 60.0, 1750.0), None, (1750.0, 60.0), True),
    "no_row": (None, None, (1500.0, 350.0), False),
}
OTHER = (1500.0, 60.0)          # the three others: 20 series, 1500, deviation 60


def _sig(canonical):
    return hmac.new(main.MATCH_HMAC_SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()


async def _rate(env, p, two, one):
    if one is not None:
        await env.conn.execute(
            "INSERT INTO glicko_ratings (player_id, rating, rating_deviation) VALUES ($1, $2, 60)",
            p.id, one)
    if two is not None:
        await env.conn.execute(
            "INSERT INTO glicko_ratings_2v2 (player_id, completed_series, rating_deviation, rating)"
            " VALUES ($1, $2, $3, $4)", p.id, two[0], two[1], two[2])


async def _bettors(env, n):
    ps = await env.players(n)
    await env.conn.execute(
        "UPDATE players SET gold_earned = 1000, gold_spent = 0 WHERE id = ANY($1::uuid[])",
        [p.id for p in ps])
    return ps


async def _stored_odds(env, sid, p):
    return await env.conn.fetchval(
        "SELECT odds_multiplier FROM team_bets WHERE team_series_id = $1 AND player_id = $2", sid, p.id)


async def scene(env, name):
    """One case through every reader."""
    two, one, (rating, rd), trusted = CASES[name]
    _arm(env)
    env.mp.setattr(main, "IS_REPLICA", False)
    ps = await env.players(4)
    await _rate(env, ps[0], two, one)
    for p in ps[1:]:
        await _rate(env, p, (20, OTHER[1], OTHER[0]), 1500.0)

    t1 = ((rating + OTHER[0]) / 2, (rd + OTHER[1]) / 2)
    want = {1: main._odds_multiplier(t1[0], OTHER[0], t1[1], OTHER[1]),
            2: main._odds_multiplier(OTHER[0], t1[0], OTHER[1], t1[1])}
    assert want[1] >= 1.10, ("TO the case can be bet on", want)

    # The balancer's number, from the queue row that a join wrote.
    lid = await env.create("team", ps[0])
    for p in ps[1:]:
        ans = await env.join("team", p, lid)
        assert ans.status == 200, ("TO join", ans)
    await env.fresh("team", lid)
    q = await env.conn.fetchrow(
        "SELECT rating, completed_series, fallback_rating, rating_deviation FROM team_queue"
        " WHERE player_id = $1", ps[0].id)
    balance = main._team_balance_rating(*q)
    assert balance == rating, ("TO balancer", balance, rating)

    # The lobby browser shows that rating and says whether it is the 2v2 one.
    ans = await env.ok(lambda db: main._lobby_browser_impl("team", db))
    (lobby,) = [x for x in ans["lobbies"] if x["lobby_id"] == str(lid)]
    (shown,) = [m for m in lobby["members"] if m["name"] == ps[0].name]
    assert (shown["rating"], shown["established"]) == (round(rating), trusted), ("TO browser", shown)

    # A wager on the open lobby, then the series that Start makes of it.
    early, late, other = await _bettors(env, 3)
    pair = ":".join(sorted(p.sid for p in ps[:2]))
    ans = await env.call(lambda db: main.place_lobby_bet(
        steam_id=early.sid, mode="team", lobby_id=str(lid), target_steams=pair, amount=100,
        sig=_sig("lobby-bet:%s:team:%s:%s:100" % (early.sid, lid, pair)), db=db, request=Req(early.sid)))
    assert ans.status == 200, ("TO lobby wager", ans)
    sid = await env.conn.fetchval(
        "INSERT INTO team_series (t1a_id, t1b_id, t2a_id, t2b_id, status) VALUES ($1, $2, $3, $4, 'active')"
        " RETURNING id", *[p.id for p in ps])

    async def start(db):
        await main._bind_lobby_bets(db, "team", lid, {
            "teams": {1: [ps[0].id, ps[1].id], 2: [ps[2].id, ps[3].id]}, "series_id": sid,
            "steam_by_pid": {p.id: p.sid for p in ps}})
        await db.commit()
    await env.ok(start)
    got = await env.conn.fetchrow(
        "SELECT status, resolve_reason FROM lobby_bets WHERE lobby_id = $1 AND player_id = $2", lid, early.id)
    assert tuple(got) == ("bound", "bound"), ("TO lobby bound", dict(got))
    lobby_odds = await _stored_odds(env, sid, early)
    assert lobby_odds == pytest.approx(round(want[1], 2), abs=1e-9), ("TO lobby odds", lobby_odds, want[1])     # as the panel shows them

    # The live panel.
    ans = await env.ok(lambda db: main.get_active_team_series(db))
    (row,) = [s for s in ans["series"] if s["series_id"] == str(sid)]
    assert (row["t1_odds"], row["t2_odds"]) == (round(want[1], 2), round(want[2], 2)), (
        "TO panel odds", row["t1_odds"], row["t2_odds"], want)
    assert row["t1_rating"] == round(t1[0]) and row["bets_locked"] is False, ("TO panel row", row)

    # A bet on the series: the number the panel showed and the lobby wager got.
    for p, team in ((late, 1), (other, 2)):
        if want[team] < 1.10:
            continue
        ans = await env.call(lambda db: main.place_team_bet(
            Req(p.sid), steam_id=p.sid, team_series_id=str(sid), bet_on_team=team, amount=100,
            sig=_sig("team-bet:%s:%s:%d:100" % (p.sid, sid, team)), db=db))
        assert ans.status == 200, ("TO bet", team, ans)
        odds = await _stored_odds(env, sid, p)
        assert odds == pytest.approx(round(want[team], 2), abs=1e-9), ("TO bet odds", team, odds, want[team])
        assert ans["odds_multiplier"] == row["t%d_odds" % team], ("TO bet and panel", team, ans)

    # The queue list's note "1v1 rating used" for the same record. The list leaves out a player who holds a seat
    # in a game, so the series ends first and the seat is given back.
    await env.conn.execute("UPDATE team_series SET status = 'cancelled' WHERE id = $1", sid)
    await env.conn.execute("DELETE FROM queue_leases WHERE player_id = $1", ps[0].id)
    await env.conn.execute(
        "UPDATE team_queue SET status = 'searching', series_id = NULL, last_polled = NOW()"
        " WHERE player_id = $1", ps[0].id)
    ans = await env.ok(lambda db: main.team_queue_list(db))
    (entry,) = [e for e in ans["queuers"] if e["steam_id"] == ps[0].sid]
    assert (entry["using_fallback_rating"], entry["balance_rating"]) == (not trusted, round(rating)), (
        "TO queue note", entry)


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_reader_prices_with_the_balancers_rating(monkeypatch, name):
    async def body(env):
        await scene(env, name)
    case(monkeypatch, body, prefix="todds")


def test_a_player_without_any_row_is_not_left_out(monkeypatch):
    """The odds are read from players: an id with no rating row at all, and an
    id that is no player, both answer 1500 and 350."""
    async def body(env):
        import uuid
        (p,) = await env.players(1)
        nobody = uuid.uuid4()
        ans = await env.ok(lambda db: main._team_odds_inputs(db, [p.id, nobody]))
        assert ans.body == {p.id: (1500.0, 350.0), nobody: (1500.0, 350.0)}, ans
        ans = await env.ok(lambda db: main._team_odds_inputs(db, []))
        assert ans.body == {}
    case(monkeypatch, body, prefix="todds")


# -- the rule stands once ----------------------------------------------------------

def _functions_naming(names):
    """name -> the top-level functions of main.py whose body loads it."""
    with open(main.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    out = {n: set() for n in names}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load) and sub.id in out:
                out[sub.id].add(node.name)
    return out


def test_the_trust_rule_stands_in_one_function():
    got = _functions_naming(["TEAM_TRUST_2V2_RATING_AFTER", "TEAM_TRUST_2V2_RD_BELOW",
                             "_team_rating_trusted", "_team_balance_rating"])
    assert got["TEAM_TRUST_2V2_RATING_AFTER"] == {"_team_rating_trusted"}
    assert got["TEAM_TRUST_2V2_RD_BELOW"] == {"_team_rating_trusted"}
    assert got["_team_rating_trusted"] == {"_team_balance_rating", "team_queue_list",
                                           "team_queue_poll", "_lobby_browser_impl"}
    assert "_team_odds_inputs" in got["_team_balance_rating"]


# -- mutants -----------------------------------------------------------------------

def mutant(fn, old, new):
    """`fn` compiled in a copy of main's namespace with `old`, which stands
    once in its source, replaced by `new`; the route decorator is left off."""
    src = textwrap.dedent(inspect.getsource(fn))
    assert src.count(old) == 1, (fn.__name__, src.count(old), old)
    src = src[src.index("async def " if inspect.iscoroutinefunction(fn) else "def "):]
    ns = dict(vars(main))
    exec(compile(src.replace(old, new), "<team-odds-mutant>", "exec"), ns)
    return ns[fn.__name__]


RULE = "_team_rating_trusted"
EITHER = "            or (rd is not None and rd <= TEAM_TRUST_2V2_RD_BELOW))"
# name -> (case, function, old, new, tag)
MUTANTS = {
    "TO.SERIES_GT": ("ten_series_300", RULE, "completed_series >= TEAM", "completed_series > TEAM",
                     "TO balancer"),
    "TO.RD_LT": ("nine_series_110", RULE, "rd <= TEAM", "rd < TEAM", "TO balancer"),
    "TO.NO_OR": ("early_and_settled", RULE, EITHER, "            )", "TO balancer"),
    "TO.NO_SERIES": ("ten_series_300", RULE, "completed_series >= TEAM_TRUST_2V2_RATING_AFTER", "False",
                     "TO balancer"),
    "TO.ALWAYS": ("nine_series_111", RULE, "completed_series >= TEAM_TRUST_2V2_RATING_AFTER", "True",
                  "TO balancer"),
    # the fault this order takes away: the odds with the series count alone
    "TO.ODDS_OLD": ("early_and_settled", "_team_odds_inputs",
                    'float(_team_balance_rating(r["rating"], cs, fallback, rd))',
                    'float(r["rating"] if cs >= TEAM_TRUST_2V2_RATING_AFTER else fallback)',
                    "TO lobby odds"),
    # deviation 350 for everybody: the cap on the payout falls to 1.0, the odds to 1.01, below the
    # floor of 1.10, and Start refunds the wager. Seen there, one assertion in front of the odds.
    "TO.ODDS_RD": ("early_and_settled", "_team_odds_inputs",
                   'rd = float(r["rating_deviation"] or 350.0)', "rd = 350.0", "TO lobby bound"),
    # deviation 150 for everybody: the wager binds, at 1.55 in place of 1.50
    "TO.ODDS_RD_NEAR": ("early_and_settled", "_team_odds_inputs",
                        'rd = float(r["rating_deviation"] or 350.0)', "rd = 150.0", "TO lobby odds"),
    # the price kept as it was computed: a win would pay another sum than the panel shows (878)
    "TO.ROUND_BIND": ("early_and_settled", "_bind_one_lobby_bet", '"mult": round(mult, 2)})).scalar()   # as shown',
                      '"mult": mult})).scalar()   # as shown', "TO lobby odds"),
    "TO.BROWSER_OLD": ("early_and_settled", "_lobby_browser_impl",
                       '_team_rating_trusted(int(m["completed_series"] or 0), m["rating_deviation"])',
                       'int(m["completed_series"] or 0) >= TEAM_TRUST_2V2_RATING_AFTER', "TO browser"),
    "TO.NOTE_OLD": ("early_and_settled", "team_queue_list", "not _team_rating_trusted(cs, rd)",
                    "cs < TEAM_TRUST_2V2_RATING_AFTER", "TO queue note"),
}
# name -> (case, old statement text, new, tag): a statement changed on its way
# to the database
INPUTS = "AS rating_1v1"
SQL_MUTANTS = {
    "TO.INNER_2V2": ("no_2v2_row", "LEFT JOIN glicko_ratings_2v2 g2", "JOIN glicko_ratings_2v2 g2",
                     "TO lobby odds"),
    "TO.INNER_1V1": ("no_1v1_row", "LEFT JOIN glicko_ratings g ", "JOIN glicko_ratings g ",
                     "TO lobby odds"),
}


def _tag_seen(got, name, tag):
    # pytest turns the tuple after an assert into its text; the tag stands first in it.
    assert ("('" + tag + "'") in str(got.value)[:200], (name, str(got.value)[:400])


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, name):
    which, fn, old, new, tag = MUTANTS[name]

    async def body(env):
        env.mp.setattr(main, fn, mutant(getattr(main, fn), old, new))
        with pytest.raises(AssertionError) as got:
            await scene(env, which)
        _tag_seen(got, name, tag)
    case(monkeypatch, body, prefix="toddsm")


@pytest.mark.parametrize("name", sorted(SQL_MUTANTS))
def test_each_statement_mutant_is_seen(monkeypatch, name):
    which, old, new, tag = SQL_MUTANTS[name]

    async def body(env):
        with env.rewriting(old, new, where=INPUTS) as hits:
            with pytest.raises(AssertionError) as got:
                await scene(env, which)
        assert hits, ("the mutant met no statement", name)
        _tag_seen(got, name, tag)
    case(monkeypatch, body, prefix="toddsm")
