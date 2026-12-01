"""BAN-MAIL-1 on PostgreSQL: the limits (RULING-BAN-MAIL-T0 section 5, M4).

The appeal: one per 10 minutes and five per day, counted on the sender's own ban_appeal rows under the sender
lock; 429 with detail {error: appeal_rate_limited, retry_after} and a Retry-After header. Two sends of one
account at once: one message (the identity lock serialises them; the sender lock stands under it).
A retried key sends once (the derived key, the texts compared); the same key with another text is 400
idempotency_key_reused; one account's key is not another's.
The mint: 60 s from the last successful mint (test_ban_mail_contract_pg).

Mutants, each in memory and each with its control (the unmutated case, parameter None): the spacing at 0
minutes, the day's count unbounded, the send unserialised (the identity lock and the sender lock both taken
out: the identity lock alone also serialises two sends of one account), the derived key drawn afresh on each
send. Each turns its own case red.

The rate statement's clock (FIX2 ADDITION 1): it reads clock_timestamp() once, when it runs under the sender's
lock, never NOW() (the transaction's start). A fixed-order case on two connections: A begins, B writes an
appeal and commits, A runs the statement; its mutant puts NOW() back.

CF_TEST_PG_DSN names the lane database (cf_pg.require_live_pg).
"""
import asyncio
import os
import re
import sys

import pytest
from sqlalchemy import text as sa_text

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
import ban_mail_kit as K  # noqa: E402


def _count(env, pid):
    return env.conn.fetchval("SELECT count(*) FROM mail_messages WHERE sender_id = $1 AND kind = 'ban_appeal'", pid)


def test_ten_minutes_then_five_a_day(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        admin = await K._admin(env)
        async with K._client(env) as c:
            p, token = await K.banned(env, c, admin, "Limit Account")
            out["first"] = (await K.appeal(c, token)).status_code
            r = await K.appeal(c, token)
            out["spaced"] = (r.status_code, K.detail(r), r.headers.get("retry-after"))
            for n in range(4):
                await K.age_appeals(env, p.id, 11)
                out["more%d" % n] = (await K.appeal(c, token)).status_code
            await K.age_appeals(env, p.id, 11)
            r = await K.appeal(c, token)
            out["day"] = (r.status_code, K.detail(r), r.headers.get("retry-after"))
            out["n"] = await _count(env, p.id)
    case(monkeypatch, body, prefix="bmail")
    assert out["first"] == 200 and [out["more%d" % n] for n in range(4)] == [200] * 4, out
    st, det, ra = out["spaced"]
    assert st == 429 and det["error"] == "appeal_rate_limited" and 500 < det["retry_after"] <= 600, out["spaced"]
    assert ra == str(det["retry_after"])
    st, det, ra = out["day"]
    # five within the day: the wait is the oldest's day end, longer than the spacing
    assert st == 429 and det["error"] == "appeal_rate_limited" and 600 < det["retry_after"] <= 86400, out["day"]
    assert ra == str(det["retry_after"]) and out["n"] == 5


def test_two_sends_at_once_write_one_message(monkeypatch):
    """Two appeals of one account with two keys, on two connections at once: the identity lock and the sender
    lock serialise them,
    the second counts the first, one 200 and one 429. With one key: one message and both answers its id."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        admin = await K._admin(env)
        async with K._client(env) as c:
            p, token = await K.banned(env, c, admin, "Race Account")
            two = await asyncio.gather(K.appeal(c, token, body="first text"), K.appeal(c, token, body="other text"))
            out["two"] = sorted(r.status_code for r in two)
            out["n_two"] = await _count(env, p.id)
            await K.age_appeals(env, p.id, 11)
            key = K.new_key()
            same = await asyncio.gather(K.appeal(c, token, key=key), K.appeal(c, token, key=key))
            out["same"] = [(r.status_code, r.json().get("id")) for r in same]
            out["n_same"] = await _count(env, p.id)
    case(monkeypatch, body, prefix="bmail")
    assert out["two"] == [200, 429] and out["n_two"] == 1, out
    (s1, i1), (s2, i2) = out["same"]
    assert s1 == s2 == 200 and i1 == i2 and out["n_same"] == 2, out


def test_a_retried_key_sends_once_and_another_text_under_it_is_refused(monkeypatch):
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        admin = await K._admin(env)
        async with K._client(env) as c:
            p, token = await K.banned(env, c, admin, "Retry Account")
            q, qtoken = await K.banned(env, c, admin, "Other Account")
            key = K.new_key()
            first = await K.appeal(c, token, key=key)
            again = await K.appeal(c, token, key=key)              # inside the spacing: the replay answers
            other = await K.appeal(c, token, key=key, body="another text")
            theirs = await K.appeal(c, qtoken, key=key)            # another account's key space
            out["answers"] = [(r.status_code, K.detail(r) if r.status_code != 200 else r.json()["id"])
                              for r in (first, again, other, theirs)]
            out["n"] = (await _count(env, p.id), await _count(env, q.id))
            out["keys"] = [r["idempotency_key"].hex for r in await env.conn.fetch(
                "SELECT idempotency_key FROM mail_messages WHERE kind = 'ban_appeal'")]
            out["posts"] = await env.conn.fetchval("SELECT count(*) FROM pending_channel_posts"
                                                   " WHERE channel_id = $1", main.MAIL_ADMIN_CHANNEL_ID)
    case(monkeypatch, body, prefix="bmail")
    (s1, id1), (s2, id2), (s3, d3), (s4, id4) = out["answers"]
    assert s1 == s2 == 200 and id1 == id2, out["answers"]
    assert (s3, d3) == (400, "idempotency_key_reused") and s4 == 200 and id4 != id1, out["answers"]
    assert out["n"] == (1, 1) and out["posts"] == 2, out
    assert len(set(out["keys"])) == 2 and all(k[12] == "0" for k in out["keys"]), out["keys"]   # the reserved space


# -- mutants, each with its control ---------------------------------------------------------------------------

REAL_RATE = main._ban_appeal_rate_or_raise
REAL_KEY = main._ban_appeal_key
REAL_IDENTITIES = main._mail_lock_identities
REAL_SENDER_LOCK = main._mail_lock_sender


def _paired_rate(arrived):
    """The rate check, then a bounded wait for the other send to pass the same check. Under the account's locks
    the other send waits at the identity lock, the wait runs out and the first send writes before the other
    counts; without them both count before either writes. The wait is 1 s shorter than the identity lock's own
    bound (FORMATION_LOCK_TIMEOUT_MS, 2500 ms, then 503), so the waiting send still gets its lock."""
    wait_s = main.FORMATION_LOCK_TIMEOUT_MS / 1000.0 - 1.0

    async def rate(db, sender_id):
        await REAL_RATE(db, sender_id)
        arrived.append(sender_id)
        for _ in range(max(1, int(wait_s / 0.05))):
            if len(arrived) >= 2:
                return
            await asyncio.sleep(0.05)
    return rate


async def _no_lock(db, sender_id):
    return None


async def _unlocked_identities(db, *steam_ids, **_):
    """The identity rows read with no advisory lock and no row lock."""
    out = {}
    for sid in steam_ids:
        row = (await db.execute(sa_text("SELECT id, steam_id, deleted_at FROM players WHERE steam_id = :sid"),
                                {"sid": sid})).mappings().first()
        out[sid] = dict(row)
    return out


# The cases each mutant turns red, and no other: at 0 minutes the second of two sends at once is also let through.
MUTANT_RED = {None: set(), "no_spacing": {"spacing", "race"}, "no_day_max": {"day"}, "unserialised": {"race"},
              "fresh_key": {"retry"}}


@pytest.mark.parametrize("mutant", [None, "no_spacing", "no_day_max", "unserialised", "fresh_key"])
def test_each_limit_mutant_turns_its_case_red(monkeypatch, mutant):
    """Four cases, each on its own banned account: two sends in a row (200 then 429), a sixth send within the
    day (429), two sends at once past the rate check (one 200, one 429, one row), a retried key (200 twice, one
    id). Control (None): all four hold. Each mutant turns exactly the cases MUTANT_RED names red."""
    out = {}

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        arrived = []
        env.mp.setattr(main, "_ban_appeal_rate_or_raise", _paired_rate(arrived))
        if mutant == "no_spacing":
            env.mp.setattr(main, "BAN_APPEAL_SPACING_MIN", 0)
        elif mutant == "no_day_max":
            env.mp.setattr(main, "BAN_APPEAL_DAY_MAX", 10 ** 6)
        elif mutant == "fresh_key":
            env.mp.setattr(main, "_ban_appeal_key", lambda sender_id, key: REAL_KEY(sender_id, K.new_key()))
        admin = await K._admin(env)
        async with K._client(env) as c:
            main._RL_BUCKETS.clear()
            p, token = await K.banned(env, c, admin, "Mutant Spacing")
            arrived.append(None)                                   # one send at a time: no wait
            out["spacing"] = [(await K.appeal(c, token)).status_code for _ in range(2)]
            main._RL_BUCKETS.clear()
            p, token = await K.banned(env, c, admin, "Mutant Day")
            sixth = []
            for n in range(6):
                if n:
                    await K.age_appeals(env, p.id, 11)
                sixth.append((await K.appeal(c, token)).status_code)
            out["day"] = sixth
            main._RL_BUCKETS.clear()
            p, token = await K.banned(env, c, admin, "Mutant Race")
            if mutant == "unserialised":                           # the two appeals only, not the ban routes
                env.mp.setattr(main, "_mail_lock_identities", _unlocked_identities)
                env.mp.setattr(main, "_mail_lock_sender", _no_lock)
            arrived.clear()
            two = await asyncio.gather(K.appeal(c, token, body="first text"), K.appeal(c, token, body="other text"))
            out["race"] = (sorted(r.status_code for r in two), await _count(env, p.id))
            out["race_detail"] = [K.detail(r) for r in two]               # for the message only
            env.mp.setattr(main, "_mail_lock_identities", REAL_IDENTITIES)
            env.mp.setattr(main, "_mail_lock_sender", REAL_SENDER_LOCK)
            arrived.append(None)
            main._RL_BUCKETS.clear()
            p, token = await K.banned(env, c, admin, "Mutant Retry")
            key = K.new_key()
            again = [await K.appeal(c, token, key=key) for _ in range(2)]
            out["retry"] = ([r.status_code for r in again], len({r.json().get("id") for r in again}),
                            await _count(env, p.id))
    case(monkeypatch, body, prefix="bmail")
    held = {"spacing": out["spacing"] == [200, 429],
            "day": out["day"] == [200] * 5 + [429],
            "race": out["race"] == ([200, 429], 1),
            "retry": out["retry"] == ([200, 200], 1, 1)}
    # control (None): every case holds; a mutant: exactly its own cases are red
    assert {k for k, v in held.items() if not v} == MUTANT_RED[mutant], (mutant, out)


# -- FIX2 ADDITION 1: the rate statement judges by the clock when it runs -------------------------------------

def test_the_rate_statement_reads_the_clock_once_and_never_the_transactions_start():
    """One clock_timestamp() reading for the three comparisons, no NOW(), no LATERAL, the spacing bind typed."""
    sql = main._BAN_APPEAL_RATE_SQL
    low = sql.lower()
    assert sql.count("clock_timestamp()") == 1 and low.startswith("with c as materialized (select clock_timestamp()")
    assert "now()" not in low and "current_timestamp" not in low and "lateral" not in low, sql
    assert low.count("c.now") == 3 and "cast(:spacing as integer)" in low, sql


def _for_asyncpg(sql):
    return re.sub(r":spacing\b", "$2", re.sub(r":sid\b", "$1", sql))


@pytest.mark.parametrize("mutant", [None, "the clock reading back to NOW()"])
def test_a_send_that_began_first_and_counts_second_is_judged_by_the_clock_when_it_runs(monkeypatch, mutant):
    """Two connections in a fixed order, no race: A (a second session) begins its transaction and reads its start;
    50 ms later B (the route, through its own session) writes an appeal for the same sender and commits; A then
    runs the rate statement, at spacing 0 and at the real spacing. The stored created_at is later than A's start
    (the precondition, asserted). Control: at spacing 0 no wait, at the real spacing a wait within one second of
    the spacing. MUTANT, the reading back to NOW() (A's start): a wait of 1 at spacing 0, and the spacing plus
    one at the real spacing; both halves red."""
    out = {}
    sql = main._BAN_APPEAL_RATE_SQL if mutant is None else main._BAN_APPEAL_RATE_SQL.replace("clock_timestamp()",
                                                                                               "NOW()")

    async def body(env):
        K.world(env)
        K.steam(env), K.seen(env)
        admin = await K._admin(env)
        a = await env.side()
        async with K._client(env) as c:
            p, token = await K.banned(env, c, admin, "Clock Account")
            tr = a.transaction()
            await tr.start()
            try:
                out["a_start"] = await a.fetchval("SELECT NOW()")
                await asyncio.sleep(0.05)
                out["b"] = (await K.appeal(c, token)).status_code
                q = _for_asyncpg(sql)
                out["zero"] = dict(await a.fetchrow(q, p.id, 0))
                out["real"] = dict(await a.fetchrow(q, p.id, main.BAN_APPEAL_SPACING_MIN))
                out["created"] = await a.fetchval(
                    "SELECT created_at FROM mail_messages WHERE sender_id = $1 AND kind = 'ban_appeal'", p.id)
            finally:
                await tr.rollback()
    case(monkeypatch, body, prefix="bmail")
    assert out["b"] == 200 and out["created"] > out["a_start"], out
    assert out["zero"]["per_day"] == out["real"]["per_day"] == 1, out
    spacing_s = main.BAN_APPEAL_SPACING_MIN * 60
    held = {"zero": int(out["zero"]["spacing_wait"]) <= 0,
            "real": spacing_s - 1 < int(out["real"]["spacing_wait"]) <= spacing_s}
    assert {k for k, v in held.items() if not v} == (set() if mutant is None else {"zero", "real"}), (mutant, out)
