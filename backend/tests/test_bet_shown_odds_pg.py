"""A bet is not taken at lower odds than the player was shown
(main._refuse_lower_odds), on the three routes that price a bet when it is
placed: /bets, /team-bets and /ffa/bets.

Through the real handlers on PostgreSQL (inv_pg's case). /lobby-bets takes a
bet before the lobby has odds, so it has no such number.
"""

import hashlib
import hmac
import os
import re
import sys
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402

SECRET = "bet-shown-odds-secret"
STAKE = 100
# The three writes of a bet that is taken: the debit, the ledger row, the bet row.
WRITES = re.compile(r"\bSET gold_spent\b|\bINTO (?:gold_transactions|bets|team_bets|ffa_bets)\b", re.I)
# Any statement that changes data, of whatever table: a refusal stands in front of the first one.
CHANGES = re.compile(r'\b(?:INSERT\s+INTO|DELETE\s+FROM|MERGE\s+INTO|UPDATE\s+(?:ONLY\s+)?[\w."]+\s+(?:(?:AS\s+)?\w+\s+)?SET)\b', re.I)


def _sig(canonical):
    return hmac.new(SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()


async def _rated(env, n, table, extra="", values=""):
    """n players of one even, well known strength in `table`."""
    out = await env.players(n)
    for p in out:
        await env.conn.execute(
            f"INSERT INTO {table} (player_id, rating, rating_deviation{extra})"
            f" VALUES ($1, 1500, 80{values})", p.id)
    return out


async def _bets(env):
    """A live 1v1 series: (the call for a bettor, the bets table)."""
    a, b = await _rated(env, 2, "glicko_ratings")
    sid = str(await env.conn.fetchval(
        # The model makes this table, and its zeros and falses are the ORM's own: a
        # row written by hand names each of them.
        "INSERT INTO ranked_series (id, player1_id, player2_id, status, p1_series_wins, p2_series_wins,"
        " live_p1_points, live_p2_points, is_tournament, is_private, created_at)"
        " VALUES ($1, $2, $3, 'active', 0, 0, 0, 0, FALSE, FALSE, NOW()) RETURNING id",
        uuid.uuid4(), a.id, b.id))
    return lambda who, kw: lambda db: main.place_bet(
        steam_id=who.sid, series_id=sid, bet_on_steam_id=a.sid, amount=STAKE,
        sig=_sig("bet:%s:%s:%s:%d" % (who.sid, sid, a.sid, STAKE)),
        db=db, request=Req(who.sid), **kw), "bets"


async def _team_bets(env):
    four = await _rated(env, 4, "glicko_ratings_2v2", ", completed_series", ", 20")
    for p in four:     # the 2v2 odds read the 1v1 row beside it
        await env.conn.execute(
            "INSERT INTO glicko_ratings (player_id, rating, rating_deviation) VALUES ($1, 1500, 80)", p.id)
    sid = str(await env.conn.fetchval(
        "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, status, created_at)"
        " VALUES ($1, $2, $3, $4, $5, 'active', NOW()) RETURNING id",
        uuid.uuid4(), *(p.id for p in four)))
    return lambda who, kw: lambda db: main.place_team_bet(
        request=Req(who.sid), steam_id=who.sid, team_series_id=sid, bet_on_team=1, amount=STAKE,
        sig=_sig("team-bet:%s:%s:1:%d" % (who.sid, sid, STAKE)), db=db, **kw), "team_bets"


async def _ffa_bets(env):
    field = await _rated(env, 4, "glicko_ratings_ffa", ", games_played", ", 20")
    lid = str(await env.conn.fetchval(
        "INSERT INTO ffa_lobbies (id, status, photon_room_id, region, player_count, member_ids,"
        "                         created_at, is_ranked, games_played)"
        " VALUES ($1, 'active', 'ffa_shownodds', 'eu', 4, $2, NOW(), TRUE, 0) RETURNING id",
        uuid.uuid4(), [p.id for p in field]))
    on = field[0].sid
    return lambda who, kw: lambda db: main.place_ffa_bet(
        request=Req(who.sid), steam_id=who.sid, lobby_id=lid, bet_on_steam_id=on, amount=STAKE,
        game_number=1, sig=_sig("ffa-bet:%s:%s:%s:%d:1" % (who.sid, lid, on, STAKE)), db=db, **kw), "ffa_bets"


async def _holdings(env, who, table):
    """What the bettor has staked: gold spent, ledger rows, bet rows."""
    return (
        await env.conn.fetchval("SELECT COALESCE(gold_spent, 0) FROM players WHERE id = $1", who.id),
        await env.conn.fetchval("SELECT count(*) FROM gold_transactions WHERE player_id = $1", who.id),
        await env.conn.fetchval(f"SELECT count(*) FROM {table} WHERE player_id = $1", who.id))


@pytest.mark.parametrize("scene", [_bets, _team_bets, _ffa_bets])
def test_lower_odds_than_shown_are_refused_before_the_stake(monkeypatch, scene):
    """Absent: taken, as before. Equal: taken. Lower than shown: 409 with the
    odds of now, no gold moved, no row. Higher than shown: taken, by the very
    player who was refused, so the refusal left nothing behind."""
    async def body(env):
        env.mp.setattr(main, "MATCH_HMAC_SECRET", SECRET)
        call, table = await scene(env)
        old, same, late = await env.players(3)
        await env.conn.execute("UPDATE players SET gold_earned = 1000 WHERE id = ANY($1::uuid[])",
                               [old.id, same.id, late.id])
        first = await env.ok(call(old, {}))
        odds = first.body["odds_multiplier"]
        assert first.body["status"] == "placed" and odds >= 1.10, first
        assert await _holdings(env, old, table) == (STAKE, 1, 1)

        got = await env.ok(call(same, {"shown_odds": odds}))
        assert got.body["odds_multiplier"] == odds, got
        assert await _holdings(env, same, table) == (STAKE, 1, 1)

        wrote, changed = [], []

        def rec(conn, cursor, statement, parameters, context, executemany):
            wrote.extend(WRITES.findall(statement))
            changed.extend([statement] if CHANGES.search(statement) else [])
        event.listen(env.engine.sync_engine, "before_cursor_execute", rec)
        got = await env.call(call(late, {"shown_odds": round(odds + 0.01, 2)}))
        assert (got.status, got.body) == (409, {"error": "odds_changed", "odds_multiplier": odds}), got
        assert (wrote, changed) == ([], []), "the refusal came after a write; the rollback alone hid it"
        assert await _holdings(env, late, table) == (0, 0, 0)

        got = await env.ok(call(late, {"shown_odds": round(odds - 0.01, 2)}))
        assert got.body["odds_multiplier"] == odds, got
        assert await _holdings(env, late, table) == (STAKE, 1, 1)
        # control: the same looks see the three writes of the bet that is taken
        assert len(set(wrote)) == 3 <= len(changed), (wrote, changed)
    case(monkeypatch, body, prefix="betodds")


@pytest.mark.parametrize("shown, mult, refused", [
    (None, 1.2, False),
    (1.95, 1.9461, False),       # the list shows 1.95 for it: the same odds
    (1.95, 1.9449, True),
    (1.9461, 1.95, False),
    (2.0, 2.4, False),
])
def test_both_numbers_are_compared_to_two_places(shown, mult, refused):
    if not refused:
        assert main._refuse_lower_odds(shown, mult) is None
        return
    with pytest.raises(HTTPException) as exc:
        main._refuse_lower_odds(shown, mult)
    assert exc.value.status_code == 409
    assert exc.value.detail == {"error": "odds_changed", "odds_multiplier": round(mult, 2)}
