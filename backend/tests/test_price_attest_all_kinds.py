"""PRICE-ATTEST-1 (a): POST /shop/purchase compares an attested price for EVERY kind.

Before this change purchase_item compared expected_price with the locked live
price for music albums only; for every other kind it debited the live price
whatever amount the buyer's card showed, while an artist's set-price moves the
price of any kind. Now an expected_price, when sent, must equal the locked live
price for any kind, or the route answers 409 {"error": "price_changed",
"price": <live>} before any gold moves. Absent, nothing is compared and the
live price is charged, as before.

Static half (always runs): the negative control's planted change is well formed.

Live half (A1_TEST_PG_DSN, the gate test_shop_min_client_version.py uses):

    A1_TEST_PG_DSN="postgresql+asyncpg://postgres@127.0.0.1:55432/a1test" \\
        python -m pytest backend/tests/test_price_attest_all_kinds.py

Each case builds its own schema from the ORM metadata, calls the real route
functions against it, and drops the schema afterwards. Every refusal is read
inside the refused transaction, before its rollback, so "nothing moved" also
covers writes the route would have made before raising.

The negative control builds a copy of purchase_item whose compare is limited to
music again (the shape before this change) and shows that the checks of T2 and
T4 fail on it while the checks of T1, T3 and T5 pass.
"""
import asyncio
import hashlib
import hmac
import inspect
import os
import pathlib
import re
import sys
import types
import uuid

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
API = ROOT / "backend" / "api"

sys.path.insert(0, str(API))

import main  # noqa: E402
import models  # noqa: E402
from ban_read_tables import with_ban_read_tables  # noqa: E402
from fastapi import HTTPException  # noqa: E402

DSN = os.environ.get("A1_TEST_PG_DSN")
live = pytest.mark.skipif(not DSN, reason="A1_TEST_PG_DSN unset; live-Postgres route check")

ARTIST = "76561190000000011"      # invented ids
BUYER = "76561190000000012"
FACE = "face_pa1_artist"          # an artist's item, not music
HOUSE = "title_pa1_house"         # a house item: no artist
FACE_PRICE = 750
HOUSE_PRICE = 10
NEW_PRICE = 900                   # the artist's new price in T4
GOLD = 100000
ROYALTY_PCT = 30                  # purchase_item's rate for every kind but music
VERSION = "1.41.0"

# The compare as this change writes it, and the negative control's copy of it.
COMPARE = "    if expected_price is not None and price != expected_price:\n"
MUSIC_ONLY = "    if is_music and expected_price is not None and price != expected_price:\n"


# ---------------------------------------------------------------- the negative control

def _route_source():
    src = inspect.getsource(main.purchase_item)
    return src[src.index("async def purchase_item("):]   # the decorator would register a route


def test_the_mutant_is_well_formed():
    src = _route_source()
    assert src.count(COMPARE) == 1, "the compare is not in purchase_item exactly once"
    mutated = src.replace(COMPARE, MUSIC_ONLY)
    assert mutated.count(MUSIC_ONLY) == 1
    diff = [(a, b) for a, b in zip(src.splitlines(), mutated.splitlines()) if a != b]
    assert len(diff) == 1 and len(src.splitlines()) == len(mutated.splitlines()), diff
    compile(mutated, "<purchase_item, compare limited to music>", "exec")


def _music_only_route():
    """purchase_item with the compare limited to music again. Built after
    _patch_auth, so the copy reads the same stand-ins as the real route."""
    mutated = _route_source().replace(COMPARE, MUSIC_ONLY)
    ns = dict(vars(main))
    exec(compile(mutated, "<purchase_item, compare limited to music>", "exec"), ns)
    return ns["purchase_item"]


# ---------------------------------------------------------------- live: the schema

_FILL_DEFAULTS = """
DO $fill$
DECLARE r RECORD;
BEGIN
  FOR r IN SELECT table_name AS t, column_name AS c, data_type AS d
             FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND is_nullable = 'NO' AND column_default IS NULL
  LOOP
    EXECUTE format('ALTER TABLE %I ALTER COLUMN %I SET DEFAULT %s', r.t, r.c,
      CASE WHEN r.d LIKE 'timestamp%' THEN 'NOW()'
           WHEN r.d = 'boolean' THEN 'FALSE'
           WHEN r.d IN ('integer','bigint','smallint','numeric','double precision','real') THEN '0'
           WHEN r.d = 'uuid' THEN 'gen_random_uuid()'
           WHEN r.d = 'ARRAY' THEN quote_literal('{}')
           ELSE quote_literal('') END);
  END LOOP;
END $fill$;
"""

# The columns the purchase's raw UPDATE names and the ORM deliberately omits (#346).
_ROYALTY = """
ALTER TABLE player_items
    ADD COLUMN IF NOT EXISTS royalty_paid INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS royalty_rate_pct INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS royalty_artist_steam_id TEXT,
    ADD COLUMN IF NOT EXISTS royalty_resolved BOOLEAN NOT NULL DEFAULT FALSE;
"""


def _pg_dsn():
    return DSN.replace("+asyncpg", "")


def _request(version):
    headers = {"X-Mod-Version": version} if version else {}
    return types.SimpleNamespace(headers=headers,
                                 state=types.SimpleNamespace(mod_version=version))


async def _routes(name, body):
    """Runs body(db) in a schema of its own. Each call draws a fresh suffix of
    ten hex digits for the name it is given, as other database tests here
    do (the ae_* schemas), so runs that share one DSN work in different schemas
    and do not drop each other's. A schema name cannot be a bind parameter, so
    the drawn name must match a plain shape before it is written into SQL."""
    import asyncpg
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    schema = "%s_%s" % (name, uuid.uuid4().hex[:10])
    if not re.fullmatch(r"[a-z0-9_]{1,63}", schema):
        raise ValueError("schema name %r is not of the form [a-z0-9_]{1,63}" % schema)
    conn = await asyncpg.connect(_pg_dsn())
    try:
        await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        await conn.execute('CREATE SCHEMA "%s"' % schema)
    finally:
        await conn.close()
    engine = create_async_engine(
        "postgresql+asyncpg://" + _pg_dsn().split("://", 1)[1],
        connect_args={"server_settings": {"search_path": schema}})
    session = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as c:
            await c.run_sync(models.Base.metadata.create_all,
                             tables=with_ban_read_tables([models.Player.__table__,
                                                          models.ShopItem.__table__,
                                                          models.PlayerItem.__table__,
                                                          models.GoldTransaction.__table__]))
        conn = await asyncpg.connect(_pg_dsn())
        try:
            await conn.execute('SET search_path TO "%s"' % schema)
            await conn.execute("ALTER TABLE shop_items ADD COLUMN IF NOT EXISTS "
                               "min_client_version VARCHAR(16)")
            await conn.execute(_FILL_DEFAULTS)
            await conn.execute(_ROYALTY)
            await conn.execute("CREATE TABLE artist_item_blocks (artist_steam_id TEXT,"
                               " blocked_steam_id TEXT)")
            await conn.execute(
                "INSERT INTO shop_items (sku, kind, name, description, price, rarity,"
                " catalog_ready, stock_limit, artist_steam_id, min_client_version, released_at)"
                " VALUES ($1, 'face', 'Pa1 Face', 'd', $2, 'rare', TRUE, NULL, $3, NULL, now()),"
                "        ($4, 'title', 'Pa1 House', 'd', $5, 'common', TRUE, NULL, NULL, NULL, now())",
                FACE, FACE_PRICE, ARTIST, HOUSE, HOUSE_PRICE)
            for sid in (ARTIST, BUYER):
                await conn.execute(
                    "INSERT INTO players (steam_id, display_name, mod_version, gold_earned)"
                    " VALUES ($1, $1, $2, $3)", sid, VERSION, GOLD)
        finally:
            await conn.close()
        async with session() as db:
            return await body(db)
    finally:
        await engine.dispose()
        conn = await asyncpg.connect(_pg_dsn())
        try:
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


def _patch_auth(monkeypatch):
    from soft_check_standin import SoftCheckStandIn
    _none = SoftCheckStandIn()   # admits every caller; records keywords (M3)

    async def _true(*a, **k):
        return True
    monkeypatch.setattr(main, "_check_steam_session", _none)
    monkeypatch.setattr(main, "_assert_no_service_subject", _none)
    monkeypatch.setattr(main, "_strict_steam_session_ok", _true)
    monkeypatch.setattr(main, "_artist_hmac_ok", lambda *a, **k: True)
    monkeypatch.setattr(main, "_is_artist", _true)
    monkeypatch.setattr(main, "_artist_audit", _none)
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "test-secret")


def _buy_sig(steam_id, sku):
    return hmac.new(b"test-secret", ("buy:%s:%s" % (steam_id, sku)).encode(),
                    hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- live: steps and readings

async def _buy(route, db, sku, expected):
    """One purchase by BUYER. Answers the route's return value, or
    (status, detail) for a refusal; a refusal's transaction is left OPEN for
    _look, and _done closes it."""
    token = main._current_mod_version.set(VERSION)
    try:
        return await route(request=_request(VERSION), steam_id=BUYER, sku=sku,
                           sig=_buy_sig(BUYER, sku), expected_price=expected, db=db)
    except HTTPException as e:
        return (e.status_code, e.detail)
    finally:
        main._current_mod_version.reset(token)


async def _look(db):
    """Balances, the buyer's items and every ledger row, read in the session's
    current transaction (a refused purchase's own, before its rollback)."""
    from sqlalchemy import text
    bal = dict((await db.execute(text(
        "SELECT steam_id, COALESCE(gold_earned, 0) - COALESCE(gold_spent, 0) FROM players"
    ))).all())
    owned = [tuple(r) for r in (await db.execute(text(
        "SELECT s.sku, pi.purchase_price FROM player_items pi"
        " JOIN shop_items s ON s.id = pi.item_id JOIN players p ON p.id = pi.player_id"
        " WHERE p.steam_id = CAST(:b AS VARCHAR) ORDER BY s.sku"), {"b": BUYER})).all()]
    ledger = [tuple(r) for r in (await db.execute(text(
        "SELECT reason, amount, reference_id FROM gold_transactions ORDER BY id"))).all()]
    return {"bal": bal, "owned": owned, "ledger": ledger}


async def _done(db):
    await db.rollback()


async def _listed_price(db, sku):
    token = main._current_mod_version.set(VERSION)
    try:
        items = (await main.list_shop_items(request=_request(VERSION), steam_id=None,
                                            db=db))["items"]
    finally:
        main._current_mod_version.reset(token)
    await _done(db)
    prices = {i["sku"]: i["price"] for i in items}
    assert sku in prices, sorted(prices)
    return prices[sku]


def _bought(sku, price, artist_paid):
    """The reading after BUYER bought sku at price, from a fresh schema."""
    ledger = [("purchase", -price, sku)]
    if artist_paid:
        ledger.append(("artist_royalty", artist_paid, sku))
    return {"bal": {BUYER: GOLD - price, ARTIST: GOLD + artist_paid},
            "owned": [(sku, price)], "ledger": ledger}


UNTOUCHED = {"bal": {BUYER: GOLD, ARTIST: GOLD}, "owned": [], "ledger": []}


def _royalty(price):
    return (price * ROYALTY_PCT) // 100


# ---------------------------------------------------------------- the five cases

async def _t1(route, db):
    out = await _buy(route, db, FACE, FACE_PRICE)
    return out, await _look(db)


def _check_t1(got):
    out, seen = got
    assert out == {"status": "purchased", "sku": FACE, "price": FACE_PRICE,
                   "new_balance": GOLD - FACE_PRICE}, out
    assert seen == _bought(FACE, FACE_PRICE, _royalty(FACE_PRICE)), seen


async def _t2(route, db, sku, expected):
    out = await _buy(route, db, sku, expected)
    seen = await _look(db)                 # inside the refused transaction
    await _done(db)
    return out, seen


def _check_t2(got, live_price):
    out, seen = got
    assert out == (409, {"error": "price_changed", "price": live_price}), out
    assert seen == UNTOUCHED, seen


async def _t3(route, db):
    out = await _buy(route, db, FACE, None)
    return out, await _look(db)


_check_t3 = _check_t1                      # not attested: bought as before, at the live price


async def _t4(route, db):
    painted = await _listed_price(db, FACE)               # the list the card was painted from
    set_out = await main.artist_set_price(request=_request(VERSION), steam_id=ARTIST, sku=FACE,
                                          price=NEW_PRICE, sig="x", db=db)
    stale = await _buy(route, db, FACE, painted)          # the old number
    stale_seen = await _look(db)
    await _done(db)
    fresh = await _buy(route, db, FACE, NEW_PRICE)        # a new click at the new number
    fresh_seen = await _look(db)
    return painted, set_out, stale, stale_seen, fresh, fresh_seen


def _check_t4(got):
    painted, set_out, stale, stale_seen, fresh, fresh_seen = got
    assert painted == FACE_PRICE, painted
    assert set_out == {"status": "ok", "sku": FACE, "price": NEW_PRICE}, set_out
    assert stale == (409, {"error": "price_changed", "price": NEW_PRICE}), stale
    assert stale_seen == UNTOUCHED, stale_seen
    assert fresh == {"status": "purchased", "sku": FACE, "price": NEW_PRICE,
                     "new_balance": GOLD - NEW_PRICE}, fresh
    assert fresh_seen == _bought(FACE, NEW_PRICE, _royalty(NEW_PRICE)), fresh_seen


async def _t5(route, db):
    first = await _buy(route, db, FACE, FACE_PRICE)
    again = await _buy(route, db, FACE, FACE_PRICE + 1)  # owned already, a different number
    seen = await _look(db)
    await _done(db)
    return first, again, seen


def _check_t5(got):
    first, again, seen = got
    assert first["status"] == "purchased", first
    assert again == {"status": "already_owned", "sku": FACE}, again
    assert seen == _bought(FACE, FACE_PRICE, _royalty(FACE_PRICE)), seen


T2_CASES = [(FACE, FACE_PRICE - 1, FACE_PRICE),      # an artist's item, a lower number
            (HOUSE, HOUSE_PRICE + 1, HOUSE_PRICE)]   # a house item, a higher number
T2_IDS = ["artist-face-lower", "house-title-higher"]


@live
def test_t1_attested_equal_is_bought_at_the_live_price(monkeypatch):
    _patch_auth(monkeypatch)
    _check_t1(asyncio.run(_routes("tpa1_t1", lambda db: _t1(main.purchase_item, db))))


@live
@pytest.mark.parametrize("sku,expected,live_price", T2_CASES, ids=T2_IDS)
def test_t2_attested_different_is_refused_before_anything_moves(monkeypatch, sku, expected,
                                                                  live_price):
    _patch_auth(monkeypatch)
    _check_t2(asyncio.run(_routes("tpa1_t2_%s" % sku,
                                  lambda db: _t2(main.purchase_item, db, sku, expected))),
              live_price)


@live
def test_t3_not_attested_is_bought_as_before(monkeypatch):
    _patch_auth(monkeypatch)
    _check_t3(asyncio.run(_routes("tpa1_t3", lambda db: _t3(main.purchase_item, db))))


@live
def test_t4_a_price_set_after_the_list_was_read_is_refused_then_bought_at_the_new_price(
        monkeypatch):
    _patch_auth(monkeypatch)
    _check_t4(asyncio.run(_routes("tpa1_t4", lambda db: _t4(main.purchase_item, db))))


@live
def test_t5_an_owned_item_answers_already_owned_whatever_the_number(monkeypatch):
    _patch_auth(monkeypatch)
    _check_t5(asyncio.run(_routes("tpa1_t5", lambda db: _t5(main.purchase_item, db))))


# ---------------------------------------------------------------- live: the negative control

@live
def test_negative_control_the_music_only_compare_fails_t2_and_t4_and_passes_t1_t3_t5(
        monkeypatch):
    _patch_auth(monkeypatch)
    route = _music_only_route()
    for (sku, expected, live_price), cid in zip(T2_CASES, T2_IDS):
        got = asyncio.run(_routes("tpa1_m_t2_%s" % sku, lambda db: _t2(route, db, sku, expected)))
        with pytest.raises(AssertionError):
            _check_t2(got, live_price)
        assert got[0]["status"] == "purchased", (cid, got)   # bought at the live price instead
    got = asyncio.run(_routes("tpa1_m_t4", lambda db: _t4(route, db)))
    with pytest.raises(AssertionError):
        _check_t4(got)
    assert got[2]["status"] == "purchased" and got[2]["price"] == NEW_PRICE, got[2]
    _check_t1(asyncio.run(_routes("tpa1_m_t1", lambda db: _t1(route, db))))
    _check_t3(asyncio.run(_routes("tpa1_m_t3", lambda db: _t3(route, db))))
    _check_t5(asyncio.run(_routes("tpa1_m_t5", lambda db: _t5(route, db))))
