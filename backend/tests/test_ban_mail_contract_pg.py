"""BAN-MAIL-1 on PostgreSQL: the ban session's routes, their statuses and keys (RULING-BAN-MAIL-T0 section 5, M1).

Through main.app (its middlewares included, the database dependency bound to the case schema of inv_pg), with
real admin signatures for the bans. Steam is a stand-in for main._steam_ticket_check (ALT-BAN-1's helper, which
the mint calls for its verification), and ALT-BAN-1's recording, main._ban_ticket_seen, a recorder.

Step 3, the mint, POST /api/v1/auth/steam/banned:
  200 ban_token, expires_in, reason, banned_at, ban_expires_at, ban_seconds_left in that order, no-store; the
      token stored as its sha256 only, bound to the ban's id, one row per account; expires_in bounded by the
      ban's seconds left; with STEAM_AUTH_ENFORCE on and off.
  400 bad_ticket, 503 ban_session_unavailable (no Steam key, also when the helper says no_key), 409 not_banned
      (before Steam, and again under the identity key), 429 within 60 s of the last mint (before Steam, and again
      under the key), 401 ticket_verification_failed, 502 steam_unavailable (no answer from Steam), 410 account_deleted.
  _ban_ticket_seen: one call site, in the route, after _ban_mint; called with no transaction open, after the
      verification only, on 200 and 410 (and the outcomes after the key); a stand-in that raises leaves 200 and
      410 as they were.
  _ban_caller: no header, an unknown token, an expired one, one bound to an earlier ban: 401
      ban_session_required with no Cache-Control mark; a session token is not a ban token.
Every case that builds its world runs with STEAM_AUTH_ENFORCE on and off. Each refusal a handler of the four routes
decides writes the one line `[BAN-GATE] refused route=<template>` and names no account, token, ticket or player;
the framework's 422 before the handler and a middleware's refusal before routing write none.
Every mutant has its negative control in the same test.

CF_TEST_PG_DSN names the lane database (cf_pg.require_live_pg).
"""

import ast
import contextlib
import hashlib
import inspect
import os
import re
import sys
import textwrap
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import main  # noqa: E402
from test_ban_record_pg import _admin, _ban, _client  # noqa: E402

from ban_mail_kit import (MINT_KEYS, ME, ME_KEYS, APPEAL, appeal as _appeal, bh, sh, session,  # noqa: E402
                          admin_with_session, banned as _banned)
from ban_mail_kit import steam as _steam, seen as _seen, world as _world, mint as _mint, detail as _detail  # noqa: E402


async def _row(env, sid):
    return await env.conn.fetchrow("SELECT * FROM ban_sessions WHERE steam_id = $1", sid)


async def _age(env, sid, seconds=61):
    await env.conn.execute("UPDATE ban_sessions SET issued_at = issued_at - make_interval(secs => $2)"
                           " WHERE steam_id = $1", sid, float(seconds))


# -- the 200 --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("enforce", [False, True])
def test_the_mint_answers_the_contracts_keys_in_order_and_stores_the_hash_alone(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        steam, seen = _steam(env), _seen(env)
        admin = await _admin(env)
        p = await env.player("Mint Account")
        async with _client(env) as c:
            ban = await _ban(c, admin, p.sid, reason="mint-reason", duration_minutes=600)
            r = await _mint(c, p.sid)
            out["r"] = (r.status_code, list(r.json()), r.json(), r.headers.get("cache-control"))
            out["row"] = dict(await _row(env, p.sid))
            out["ban_id"] = await env.conn.fetchval(
                "SELECT id FROM player_bans WHERE steam_id = $1 AND unbanned_at IS NULL", p.sid)
            out["steam"], out["seen"], out["ban"] = list(steam), list(seen), ban
            out["sid"] = p.sid
    case(monkeypatch, body, prefix="bmail")
    status, keys, answer, cc = out["r"]
    assert status == 200 and keys == MINT_KEYS and cc == "no-store", out["r"]
    assert answer["reason"] == "mint-reason" and answer["banned_at"].endswith("Z")
    assert answer["ban_expires_at"].endswith("Z") and 0 < answer["ban_seconds_left"] <= 600 * 60
    assert answer["expires_in"] == answer["ban_seconds_left"], answer      # under 86400: the ban's seconds left
    row = out["row"]
    assert row["token_hash"] == hashlib.sha256(answer["ban_token"].encode()).hexdigest()
    assert answer["ban_token"] not in str(row) and row["ban_id"] == out["ban_id"]
    assert out["steam"] == [out["sid"]] and [(s, o) for s, o, _p in out["seen"]] == [(out["sid"], False)]
    assert out["seen"][0][2]["result"] == "OK"


_TOKEN_READ = re.compile(r"FROM ban_sessions WHERE token_hash = (\$\d+|%\(th\)s|:th) AND expires_at > clock_timestamp\(\)")


@pytest.mark.parametrize("mutant", [None, "the token's hash compared always true"])
@pytest.mark.parametrize("enforce", [False, True])
def test_a_long_ban_gives_a_day_and_a_later_mint_replaces_the_row_and_ends_the_old_token(monkeypatch, enforce,
                                                                                          mutant):
    """FIX2 section 5 (MEDIUM 4): after the second mint the FIRST token is presented to GET /api/v1/ban/me and
    is refused (401 ban_session_required); the second token, in the same case, answers 200. MUTANT: _ban_caller's
    `token_hash = :th` made always true (a statement rewrite): the first token is admitted, the case red."""
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        admin = await _admin(env)
        p = await env.player("Mint Twice")
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            t = time.monotonic()
            first = (await _mint(c, p.sid)).json()
            out["took"] = [time.monotonic() - t]
            out["early"] = await _mint(c, p.sid)
            await _age(env, p.sid)
            t = time.monotonic()
            second = (await _mint(c, p.sid)).json()
            out["took"].append(time.monotonic() - t)
            out["rows"] = await env.conn.fetchval("SELECT count(*) FROM ban_sessions WHERE steam_id = $1", p.sid)
            out["hash"] = (await _row(env, p.sid))["token_hash"]
            out["first"], out["second"] = first, second
            with contextlib.ExitStack() as stack:
                hits = []
                if mutant:
                    hits = stack.enter_context(env.rewriting(
                        _TOKEN_READ, r"FROM ban_sessions WHERE (token_hash = \1 OR TRUE) AND expires_at > clock_timestamp()"))
                r = await c.get(ME, headers=bh(first["ban_token"]))
                out["old"] = (r.status_code, _detail(r))
                out["new"] = (await c.get(ME, headers=bh(second["ban_token"]))).status_code
                out["hits"] = len(hits)
    case(monkeypatch, body, prefix="bmail")
    assert out["new"] == 200, out
    if mutant:
        assert out["hits"] >= 1 and out["old"][0] == 200, out    # the mutant reached the statement: red
        return
    assert out["old"] == (401, "ban_session_required"), out["old"]
    # The session's end is written by the same clock after the ban's read: a day, or less by what the call took at most.
    for ans, took in zip((out["first"], out["second"]), out["took"]):
        assert 86400 - int(took) - 1 <= ans["expires_in"] <= 86400, (ans["expires_in"], took)
    r = out["early"]
    assert r.status_code == 429 and r.json()["error"] == "rate_limited", (r.status_code, r.text)
    assert 0 < r.json()["retry_after"] <= 60 and r.headers.get("retry-after") == str(r.json()["retry_after"])
    assert 0 < r.json()["retry_after"] <= main.BAN_MINT_SPACING_S
    assert out["rows"] == 1 and out["first"]["ban_token"] != out["second"]["ban_token"]
    assert out["hash"] == hashlib.sha256(out["second"]["ban_token"].encode()).hexdigest()


# -- the refusals before Steam ---------------------------------------------------------------------------------

@pytest.mark.parametrize("enforce", [False, True])
def test_the_refusals_before_steam(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        steam, seen = _steam(env), _seen(env)
        admin = await _admin(env)
        p = await env.player("Mint Refused")
        q = await env.player("Mint Not Banned")
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            out["hex"] = await _mint(c, p.sid, ticket="zz-not-hex")
            out["not_banned"] = await _mint(c, q.sid)
            _world(env, key=False, enforce=enforce)
            out["no_key"] = await _mint(c, p.sid)
            _world(env, enforce=enforce)
            _steam(env, verdict="no_key")
            out["helper_no_key"] = await _mint(c, p.sid)
            out["steam"], out["seen"] = list(steam), list(seen)
            out["rows"] = await env.conn.fetchval("SELECT count(*) FROM ban_sessions")
    case(monkeypatch, body, prefix="bmail")
    for name, status, detail in (("hex", 400, "bad_ticket"), ("not_banned", 409, "not_banned"),
                                 ("no_key", 503, "ban_session_unavailable"),
                                 ("helper_no_key", 503, "ban_session_unavailable")):
        r = out[name]
        assert (r.status_code, _detail(r)) == (status, detail), (name, r.status_code, r.text)
        assert "Banned" not in r.text, (name, r.text)
    assert out["steam"] == [] and out["seen"] == [] and out["rows"] == 0, out


@pytest.mark.parametrize("enforce", [False, True])
def test_steam_not_ok_is_401_no_answer_from_steam_is_502_and_both_record_nothing(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        admin = await _admin(env)
        p = await env.player("Mint Steam No")
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            seen = _seen(env)
            out["words"] = {}
            for word in ("not_ok", "bad_ticket", "busy", "TimeoutError", "HTTPError"):
                _steam(env, verdict=word)
                r = await _mint(c, p.sid)
                out["words"][word] = (r.status_code, _detail(r), r.headers.get("cache-control"))
            out["seen"], out["rows"] = list(seen), await env.conn.fetchval("SELECT count(*) FROM ban_sessions")
    case(monkeypatch, body, prefix="bmail")
    for word, got in out["words"].items():
        want = (401, "ticket_verification_failed", None) if word in ("not_ok", "bad_ticket") else (502, "steam_unavailable", None)
        assert got == want, (word, got)
    assert out["seen"] == [] and out["rows"] == 0


# -- the refusals under the identity key -------------------------------------------------------------------------

@pytest.mark.parametrize("enforce", [False, True])
def test_a_ban_lifted_during_the_wait_is_409_under_the_key_and_the_recording_still_runs(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        admin = await _admin(env)
        p = await env.player("Mint Lifted")

        async def lift():
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", p.sid)
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            _steam(env, during=lift)
            seen = _seen(env)
            r = await _mint(c, p.sid)
            out["r"] = (r.status_code, _detail(r))
            out["seen"], out["rows"] = list(seen), await env.conn.fetchval("SELECT count(*) FROM ban_sessions")
    case(monkeypatch, body, prefix="bmail")
    assert out["r"] == (409, "not_banned") and out["rows"] == 0
    assert [(s, o) for s, o, _p in out["seen"]] and all(o is False for _s, o, _p in out["seen"]), out["seen"]


@pytest.mark.parametrize("enforce", [False, True])
def test_a_mint_landing_during_the_wait_is_429_under_the_key(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        admin = await _admin(env)
        p = await env.player("Mint Raced")
        ban_id = {}

        async def other_mint():
            await env.conn.execute(
                "INSERT INTO ban_sessions (steam_id, token_hash, ban_id, issued_at, expires_at)"
                " VALUES ($1, $2, $3, NOW(), NOW() + INTERVAL '1 day')", p.sid, "0" * 64, ban_id["id"])
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            ban_id["id"] = await env.conn.fetchval("SELECT id FROM player_bans WHERE steam_id = $1", p.sid)
            _steam(env, during=other_mint)
            seen = _seen(env)
            r = await _mint(c, p.sid)
            out["r"] = (r.status_code, r.json(), r.headers.get("retry-after"))
            out["hash"] = (await _row(env, p.sid))["token_hash"]
            out["seen"] = list(seen)
    case(monkeypatch, body, prefix="bmail")
    status, answer, ra = out["r"]
    assert status == 429 and answer["error"] == "rate_limited" and ra == str(answer["retry_after"]), out["r"]
    assert 0 < answer["retry_after"] <= main.BAN_MINT_SPACING_S, out["r"]
    assert out["hash"] == "0" * 64 and len(out["seen"]) == 1


async def _mint_moved(env, enforce, name, move):
    """One mint that answers 200, then `move(sid)` (ONE UPDATE of that row's issued_at), then a mint again.
    Returns (the first answer, the second response)."""
    _world(env, enforce=enforce)
    _steam(env), _seen(env)
    admin = await _admin(env)
    p = await env.player(name)
    async with _client(env) as c:
        await _ban(c, admin, p.sid)
        first = await _mint(c, p.sid)
        assert first.status_code == 200, (first.status_code, first.text)
        await move(p.sid)
        return first.json(), await _mint(c, p.sid)


@pytest.mark.parametrize("enforce", [False, True])
def test_a_mint_stored_after_the_readers_start_waits_at_most_the_spacing(monkeypatch, enforce):
    """A mint's issued_at is the clock at its write, and the wait is read from the clock; a clock that was set back
    in between puts the stored one ahead. The case stores issued_at one hour after its UPDATE and pins the bound of
    _ban_mint_wait to the second: 429 rate_limited with retry_after equal to BAN_MINT_SPACING_S and the header
    Retry-After its string."""
    out = {}

    async def body(env):
        async def move(sid):
            await env.conn.execute(
                "UPDATE ban_sessions SET issued_at = NOW() + interval '1 hour' WHERE steam_id = $1", sid)
        _first, r = await _mint_moved(env, enforce, "Mint Stored Later", move)
        out["r"] = (r.status_code, r.json(), r.headers.get("retry-after"))
    case(monkeypatch, body, prefix="bmail")
    status, answer, ra = out["r"]
    assert status == 429 and answer["error"] == "rate_limited", out["r"]
    assert answer["retry_after"] == main.BAN_MINT_SPACING_S and ra == str(answer["retry_after"]), out["r"]


@pytest.mark.parametrize("enforce", [False, True])
def test_a_mint_thirty_seconds_from_its_spacing_end_waits_at_most_thirty_seconds(monkeypatch, enforce):
    """The stored issued_at moved back by the spacing less 30 seconds: 429 rate_limited with
    16 <= retry_after <= 30 and the header Retry-After its string. Pins the spacing the statement is given from
    above within the seconds the case itself takes (a longer one answers more than 30) and from below within 15
    seconds (one shorter by 15 seconds or more answers 15 or less); with the right code it passes only while the
    case takes under 15 seconds between its UPDATE and its request."""
    out = {}

    async def body(env):
        async def move(sid):
            await _age(env, sid, main.BAN_MINT_SPACING_S - 30)
        _first, r = await _mint_moved(env, enforce, "Mint Thirty Left", move)
        out["r"] = (r.status_code, r.json(), r.headers.get("retry-after"))
    case(monkeypatch, body, prefix="bmail")
    status, answer, ra = out["r"]
    assert status == 429 and answer["error"] == "rate_limited", out["r"]
    assert 16 <= answer["retry_after"] <= 30 and ra == str(answer["retry_after"]), out["r"]


@pytest.mark.parametrize("enforce", [False, True])
def test_a_mint_five_seconds_past_its_spacing_end_is_admitted(monkeypatch, enforce):
    """The stored issued_at moved back by the spacing plus 5 seconds: 200 with a new token. Pins the spacing the
    statement is given from above within 5 seconds plus the seconds the case itself takes (one longer by more
    than that answers 429). The right code can never fail this case, so its distance is the smallest that
    holds."""
    out = {}

    async def body(env):
        async def move(sid):
            await _age(env, sid, main.BAN_MINT_SPACING_S + 5)
        first, r = await _mint_moved(env, enforce, "Mint Past Spacing", move)
        out["r"] = (r.status_code, r.text)
        out["tokens"] = (first["ban_token"], r.json().get("ban_token") if r.status_code == 200 else None)
    case(monkeypatch, body, prefix="bmail")
    assert out["r"][0] == 200, out["r"]
    old, new = out["tokens"]
    assert new and new != old, out["tokens"]


class _WaitDb:
    """A stand-in for the database session of _ban_mint_wait: it answers `stored` as the statement's scalar,
    and refuses any statement text other than main._BAN_MINT_WAIT_SQL and any parameters other than
    {"sid": the id it was given, "spacing": main.BAN_MINT_SPACING_S}."""
    def __init__(self, sid, stored):
        self.sid, self.stored, self.asked = sid, stored, 0

    async def execute(self, stmt, params=None):
        assert getattr(stmt, "text", None) == main._BAN_MINT_WAIT_SQL, ("another statement", stmt)
        assert params == {"sid": self.sid, "spacing": main.BAN_MINT_SPACING_S}, ("other parameters", params)
        self.asked += 1
        stored = self.stored

        class _Result:
            def scalar(self):
                return stored
        return _Result()


@pytest.mark.parametrize("spacing,stored,want", [
    pytest.param(None, None, 0, id="shipped-None"),
    pytest.param(None, 0, 0, id="shipped-0"),
    pytest.param(None, -5, 0, id="shipped-minus5"),
    pytest.param(None, 1, 1, id="shipped-1"),
    pytest.param(None, 30, 30, id="shipped-30"),
    pytest.param(None, 59, 59, id="shipped-59"),
    pytest.param(None, 60, 60, id="shipped-60"),
    pytest.param(None, 61, 60, id="shipped-61"),
    pytest.param(None, 3660, 60, id="shipped-3660"),
    pytest.param(None, 2 ** 62, 60, id="shipped-2pow62"),
    pytest.param(90, 61, 61, id="s90-61"),
    pytest.param(90, 100, 90, id="s90-100"),
    pytest.param(1.5, 5, 2, id="s1.5-5"),
    pytest.param(1.5, 1, 1, id="s1.5-1"),
    pytest.param(0.5, 5, 1, id="s0.5-5"),
    pytest.param(0, 5, 1, id="s0-5"),
    pytest.param(0, 0, 0, id="s0-0"),
])
def test_the_mint_wait_answers_at_least_one_and_at_most_the_spacing_rounded_up(monkeypatch, spacing, stored, want):
    """No database: _ban_mint_wait with a stand-in session that answers `stored` as the statement's value. Pins
    what the function answers for each row of this table: 0 for none, zero or below, otherwise at least 1 and at
    most the larger of 1 and the spacing rounded up to a whole second; with the spacing as shipped (shipped-*)
    and as set here (s<spacing>-*). The stand-in refuses another statement or other parameters, so each row also
    pins the spacing the statement is given. The row shipped-30 holds with and without the bound. Every expected
    value is a literal of this table."""
    import asyncio
    if spacing is not None:
        monkeypatch.setattr(main, "BAN_MINT_SPACING_S", spacing)
    db = _WaitDb("the-case-account", stored)
    got = asyncio.run(main._ban_mint_wait(db, "the-case-account"))
    assert db.asked == 1 and type(got) is int and got == want, (spacing, stored, got, want)


@pytest.mark.parametrize("enforce", [False, True])
@pytest.mark.parametrize("raises", [False, True])
def test_a_deleted_account_under_an_active_ban_is_410_and_recorded(monkeypatch, enforce, raises):
    """The 410 and the 200, each with the recording a recorder (raises=False) and a stand-in that raises
    (raises=True): the same statuses and the same 200 keys both ways."""
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env)
        seen = _seen(env, raises=raises)
        admin = await _admin(env)
        p = await env.player("Mint Deleted")
        live = await env.player("Mint Kept")
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            await _ban(c, admin, live.sid)
            await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ($1)",
                                   main._hash_steam_id(p.sid))
            r = await _mint(c, p.sid)
            out["gone"] = (r.status_code, _detail(r))
            r = await _mint(c, live.sid)
            out["ok"] = (r.status_code, list(r.json()))
            out["seen"] = [(s, o) for s, o, _p in seen]
            out["rows"] = sorted(x["steam_id"] for x in await env.conn.fetch("SELECT steam_id FROM ban_sessions"))
            out["sids"] = (p.sid, live.sid)
    case(monkeypatch, body, prefix="bmail")
    gone_sid, live_sid = out["sids"]
    assert out["gone"] == (410, "account_deleted") and out["ok"] == (200, MINT_KEYS), out
    assert out["seen"] == [(gone_sid, False), (live_sid, False)] and out["rows"] == [live_sid], out


# -- the one call site of the recording ----------------------------------------------------------------------------

def _calls_in(fn, name):
    """The calls of `name` (or main.name) in fn's source. Any other reference to the name -- passed uncalled,
    through partial or to_thread, a getattr by its string, an alias import -- fails, naming it (FIX2 section 4)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(inspect.unwrap(fn))))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) in (name, "main." + name)]
    funcs = {id(c.func) for c in calls} | {id(c.func.value) for c in calls if isinstance(c.func, ast.Attribute)}
    other = [ast.unparse(n) for n in ast.walk(tree) if id(n) not in funcs and (
        (isinstance(n, ast.Name) and n.id == name) or (isinstance(n, ast.Attribute) and n.attr == name)
        or (isinstance(n, ast.Constant) and n.value == name) or (isinstance(n, ast.alias) and n.name == name))]
    assert not other, ("_calls_in: %s is named other than by a call" % name, other)
    return calls


def test_the_recording_has_one_call_site_in_the_route_after_the_mint():
    src = open(main.__file__, encoding="utf-8").read()
    tree = ast.parse(src)
    callers = sorted({f.name for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                      for n in ast.walk(f) if isinstance(n, ast.Call) and ast.unparse(n.func) == "_ban_ticket_seen"})
    assert callers == ["_alt_ban_refused", "steam_auth_banned"], callers
    (route,) = [f for f in ast.walk(tree) if isinstance(f, ast.AsyncFunctionDef) and f.name == "steam_auth_banned"]
    order = [ast.unparse(n.func) for n in ast.walk(route) if isinstance(n, ast.Call)
             and ast.unparse(n.func) in ("_ban_mint", "_ban_ticket_seen")]
    lines = {ast.unparse(n.func): n.lineno for n in ast.walk(route) if isinstance(n, ast.Call)}
    assert sorted(order) == ["_ban_mint", "_ban_ticket_seen"] and lines["_ban_mint"] < lines["_ban_ticket_seen"]
    assert _calls_in(main._ban_mint, "_ban_ticket_seen") == [] and len(_calls_in(main._ban_mint, "_steam_ticket_check")) == 1


# -- _ban_caller ---------------------------------------------------------------------------------------------

class _Req:
    def __init__(self, headers):
        self.headers = headers


@pytest.mark.parametrize("enforce", [False, True])
def test_ban_caller_refuses_every_token_but_the_live_one_of_the_ban_that_stands(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        admin = await _admin(env)
        p = await env.player("Caller Account")
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            token = (await _mint(c, p.sid)).json()["ban_token"]
        session_token = "a-session-token-of-the-account"
        await env.conn.execute(
            "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at)"
            " VALUES ($1, $2, TRUE, NOW(), NOW() + INTERVAL '1 day')",
            p.sid, hashlib.sha256(session_token.encode()).hexdigest())

        async def ask(headers):
            async with env.sm() as db:
                try:
                    got = await main._ban_caller(_Req(headers), db)
                    return ("ok", got["steam_id"], got["ban"] is not None)
                except main.HTTPException as ex:
                    return (ex.status_code, ex.detail, getattr(ex, "headers", None))
        out["live"] = await ask({"X-Ban-Token": token})
        out["none"] = await ask({})
        out["empty"] = await ask({"X-Ban-Token": ""})
        out["unknown"] = await ask({"X-Ban-Token": "not-a-token"})
        out["session_as_ban"] = await ask({"X-Ban-Token": session_token})
        out["ban_as_session"] = await ask({"X-Session-Token": token})
        await env.conn.execute("UPDATE ban_sessions SET expires_at = NOW() - INTERVAL '1 second'")
        out["expired"] = await ask({"X-Ban-Token": token})
        await env.conn.execute("UPDATE ban_sessions SET expires_at = NOW() + INTERVAL '1 day'")
        out["again"] = await ask({"X-Ban-Token": token})
        await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", p.sid)
        out["lifted"] = await ask({"X-Ban-Token": token})
        await env.conn.execute(
            "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
            " VALUES (gen_random_uuid(), $1, 'a later ban', $2, NOW(), NOW() + INTERVAL '1 day')", p.sid, admin)
        out["new_ban"] = await ask({"X-Ban-Token": token})
        out["sid"] = p.sid
    case(monkeypatch, body, prefix="bmail")
    refused = (401, "ban_session_required", None)
    assert out["live"] == ("ok", out["sid"], True) and out["again"] == out["live"], out
    assert out["lifted"] == ("ok", out["sid"], False), out["lifted"]      # no ban stands: the caller, no ban
    for name in ("none", "empty", "unknown", "session_as_ban", "ban_as_session", "expired", "new_ban"):
        assert out[name] == refused, (name, out[name])


def test_ban_caller_reads_one_header_and_one_table():
    """MUTANT with its control: the source of _ban_caller names X-Ban-Token and ban_sessions and no other
    credential (X-Session-Token, steam_sessions, _strict_steam_session_ok, _check_steam_session); a copy reading
    steam_sessions is told apart by the same reading."""
    def names(src):
        return {w for w in ("X-Ban-Token", "ban_sessions", "X-Session-Token", "steam_sessions",
                            "_strict_steam_session_ok", "_check_steam_session") if w in src}
    src = inspect.getsource(main._ban_caller)
    assert names(src) == {"X-Ban-Token", "ban_sessions"}, names(src)
    mutant = src.replace("FROM ban_sessions WHERE", "FROM steam_sessions WHERE")
    assert mutant != src and names(mutant) != {"X-Ban-Token", "ban_sessions"}


# -- step 4: GET /api/v1/ban/me ------------------------------------------------------------------------------

@pytest.mark.parametrize("enforce", [False, True])
def test_ban_me_answers_the_six_keys_while_banned_and_banned_false_after(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        admin = await _admin(env)
        async with _client(env) as c:
            p, token = await _banned(env, c, admin, "Me Account", reason="me-reason", duration_minutes=90)
            r = await c.get(ME, headers=bh(token))
            out["during"] = (r.status_code, list(r.json()), r.json())
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", p.sid)
            r = await c.get(ME, headers=bh(token))
            out["after"] = (r.status_code, list(r.json()), r.json())
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NULL, expires_at = NOW() - INTERVAL '1 s'"
                                   " WHERE steam_id = $1", p.sid)
            r = await c.get(ME, headers=bh(token))
            out["ended"] = (r.status_code, r.json())
    case(monkeypatch, body, prefix="bmail")
    status, keys, answer = out["during"]
    assert status == 200 and keys == ME_KEYS, out["during"]
    assert answer["banned"] is True and answer["reason"] == "me-reason" and answer["appeal_rev"] == 0
    assert answer["banned_at"].endswith("Z") and answer["ban_expires_at"].endswith("Z")
    assert 0 < answer["ban_seconds_left"] <= 90 * 60
    for name in ("after", "ended"):
        got = out[name][-1]
        assert out[name][0] == 200 and got == {"banned": False, "reason": None, "banned_at": None,
                                               "ban_expires_at": None, "ban_seconds_left": None,
                                               "appeal_rev": 0}, (name, got)
    assert out["after"][1] == ME_KEYS


@pytest.mark.parametrize("enforce", [False, True])
def test_ban_me_refuses_401_with_no_cache_mark(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        admin = await _admin(env)
        async with _client(env) as c:
            p, token = await _banned(env, c, admin, "Me Refused")
            stoken = await session(env, p)
            for label, headers in (("none", {}), ("unknown", bh("not-a-ban-token")), ("session", bh(stoken)),
                                   ("as_session", sh(token)), ("ok", bh(token))):
                r = await c.get(ME, headers=headers)
                out[label] = (r.status_code, _detail(r), r.headers.get("cache-control"))
    case(monkeypatch, body, prefix="bmail")
    assert out.pop("ok")[0] == 200                     # negative control: the ban token passes
    for label, got in out.items():
        assert got == (401, "ban_session_required", None), (label, got)


# -- step 5: POST /api/v1/ban/appeal: its statuses -----------------------------------------------------------

@pytest.mark.parametrize("enforce", [False, True])
def test_the_appeal_answers_id_and_accepted_and_each_refusal_of_its_request_its_code(monkeypatch, enforce):
    """FIX2 section 5: the name states what this case judges: the key, subject, body, censored and not_banned
    refusals of the request. 401 (test_the_three_routes_refuse_...), 429 (test_ban_mail_limits_pg) and 400
    appeal_unavailable / 503 (test_an_account_with_no_live_row_...) are judged in their own cases."""
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        admin = await _admin(env)
        async with _client(env) as c:
            p, token = await _banned(env, c, admin, "Appeal Statuses")
            # a chat mute does not stop an appeal (doubt 5)
            await env.conn.execute("INSERT INTO chat_mutes (steam_id, channel, expires_at) VALUES ($1, NULL, NOW() + INTERVAL '1 day')", p.sid)  # noqa: E501
            r = await _appeal(c, token)
            out["ok"] = (r.status_code, list(r.json()), r.json())
            for label, kw in (("key_bad", {"key": "not-a-key"}),
                              ("key_reserved", {"key": "00000000000000000000000000000001"}),
                              ("subject_empty", {"subject": ""}), ("body_empty", {"body": ""}),
                              ("subject_long", {"subject": "s" * (main.MAIL_SUBJECT_MAX + 1)}),
                              ("body_long", {"body": "b" * (main.MAIL_BODY_MAX + 1)})):
                r = await _appeal(c, token, **kw)
                out[label] = (r.status_code, _detail(r))
            env.mp.setattr(main, "_chat_censor_hit", lambda s: "word" if "CENSORME" in s else None)
            r = await _appeal(c, token, body="CENSORME please")
            out["censored"] = (r.status_code, _detail(r))
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", p.sid)
            r = await _appeal(c, token)
            out["not_banned"] = (r.status_code, _detail(r), "Banned" in r.text)
            out["rows"] = await env.conn.fetchval("SELECT count(*) FROM mail_messages WHERE kind = 'ban_appeal'")
    case(monkeypatch, body, prefix="bmail")
    status, keys, answer = out["ok"]
    assert status == 200 and keys == ["id", "accepted"] and answer["accepted"] is True, out["ok"]
    assert out["key_bad"][0] == 400 and out["key_reserved"] == (400, "idempotency_key_invalid")
    for label in ("subject_empty", "body_empty", "subject_long", "body_long"):
        st, code = out[label]
        assert st == 400 and str(code).startswith(label.split("_")[0] + "_"), (label, out[label])
    assert out["censored"] == (400, "censored")
    assert out["not_banned"] == (409, "not_banned", False)
    assert out["rows"] == 1


@pytest.mark.parametrize("enforce", [False, True])
def test_an_account_with_no_live_row_is_400_and_no_admin_left_is_503(monkeypatch, enforce):
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        admin = await _admin(env, "Only Admin")
        async with _client(env) as c:
            env.serial += 1
            ghost = str(main_steam_base() + 900000 + env.serial)
            await _ban(c, admin, ghost)                     # an id ban: no players row
            r = await _mint(c, ghost)
            out["ghost_mint"] = r.status_code
            r = await _appeal(c, r.json()["ban_token"])
            out["ghost"] = (r.status_code, _detail(r))
            r = await c.get(ME, headers=bh((await _mint_after(env, c, ghost))))
            out["ghost_me"] = (r.status_code, r.json().get("appeal_rev"))
            p, token = await _banned(env, c, admin, "Lonely Account")
            await env.conn.execute(
                "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
                " VALUES (gen_random_uuid(), $1, 'admin banned', $1, NOW(), NOW() + INTERVAL '1 day')", admin)
            r = await _appeal(c, token)
            out["no_admin"] = (r.status_code, _detail(r))
            out["rows"] = await env.conn.fetchval("SELECT count(*) FROM mail_messages WHERE kind = 'ban_appeal'")
            out["posts"] = await env.conn.fetchval("SELECT count(*) FROM pending_channel_posts")
    case(monkeypatch, body, prefix="bmail")
    assert out["ghost_mint"] == 200 and out["ghost"] == (400, "appeal_unavailable"), out
    assert out["ghost_me"] == (200, 0)
    assert out["no_admin"] == (503, "appeal_no_admin") and out["rows"] == 0 and out["posts"] == 0, out


def main_steam_base():
    from inv_pg import STEAM_BASE
    return STEAM_BASE


async def _mint_after(env, c, sid):
    """A fresh mint past the spacing: the token of the newest row."""
    await _age(env, sid)
    r = await _mint(c, sid)
    assert r.status_code == 200, r.text
    return r.json()["ban_token"]


@pytest.mark.parametrize("enforce", [False, True])
def test_the_three_routes_refuse_401_with_no_cache_mark_and_no_route_takes_the_other_token(monkeypatch, enforce):
    """ban_session_required, with no Cache-Control header (the client's read gate takes a no-store 401 holding
    "session_required" as its own refusal: RULING section 1 e), for no header, an unknown token and a session
    token; the mint's 401 carries none either. Negative control: the same requests with the ban token pass."""
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        admin = await _admin(env)
        async with _client(env) as c:
            p, token = await _banned(env, c, admin, "Refused Account")
            stoken = await session(env, p)
            calls = (("GET", ME, None), ("GET", APPEAL, None),
                     ("POST", APPEAL, {"subject": "s", "body": "b", "idempotency_key": "%032x" % 1}))
            for label, headers in (("none", {}), ("unknown", bh("not-a-ban-token")), ("session", bh(stoken)),
                                   ("as_session", sh(token)), ("ok", bh(token))):
                for method, path, js in calls:
                    r = await c.request(method, path, json=js, headers=headers)
                    out[(label, method, path)] = (r.status_code, _detail(r), r.headers.get("cache-control"))
            _steam(env, verdict="not_ok")
            await _age(env, p.sid)       # past the spacing, so the ticket decides
            r = await _mint(c, p.sid)
            out["mint401"] = (r.status_code, r.headers.get("cache-control"))
    case(monkeypatch, body, prefix="bmail")
    for (label, method, path), got in [(k, v) for k, v in out.items() if isinstance(k, tuple)]:
        if label == "ok":
            assert got[0] != 401, (label, method, path, got)
        else:
            assert got == (401, "ban_session_required", None), (label, method, path, got)
    assert out["mint401"] == (401, None)


# -- the refusal line (contract C13, BAN-R12) ------------------------------------------------------------------

_GATE_PREFIX = "[BAN-GATE] "


@pytest.mark.parametrize("enforce", [False, True])
@pytest.mark.parametrize("mutant", [False, True])
def test_every_refusal_class_of_the_four_routes_writes_the_one_gate_line(monkeypatch, capsys, enforce, mutant):
    """Each refusal a handler of the four routes decides (its status, route by route) writes exactly one line
    `[BAN-GATE] refused route=<template>`, and no line of that request names the account, the token, the ticket
    or the player's name; a 200 writes no such line (control). Outside the bound, and asserted: the framework's
    422 before the handler (a mint whose body lacks ticket_hex) writes none; a middleware's refusal before routing
    writes none either. MUTANT: main._ban_gate_refused a no-op turns every refusal case red, and no 200 case."""
    out = {}

    async def body(env):
        _world(env, enforce=enforce)
        _steam(env), _seen(env)
        if mutant:
            env.mp.setattr(main, "_ban_gate_refused", lambda request=None: None)
        admin = await _admin(env)
        p = await env.player("Gate Line Account")
        q = await env.player("Gate Line Free")
        d = await env.player("Gate Line Deleted")
        got = {}
        secrets_ = [p.sid, q.sid, d.sid, "Gate Line Account", "Gate Line Free", "Gate Line Deleted", "0a1b2c3d4e5f"]

        async def ask(label, template, coro):
            capsys.readouterr()
            r = await coro
            text = capsys.readouterr().out
            got[label] = (r.status_code, template, [ln for ln in text.splitlines() if ln.startswith(_GATE_PREFIX)],
                          [w for w in secrets_ if w in text])
            return r
        mint_t, me_t, appeal_t = "/api/v1/auth/steam/banned", ME, APPEAL
        async with _client(env) as c:
            await _ban(c, admin, p.sid)
            await _ban(c, admin, d.sid)
            await ask("mint 422", mint_t, c.post(mint_t, json={"steam_id": p.sid}))   # no ticket_hex: no handler
            await ask("mint 400", mint_t, _mint(c, p.sid, ticket="zz-not-hex"))
            await ask("mint 409", mint_t, _mint(c, q.sid))
            ok = await ask("mint 200", mint_t, _mint(c, p.sid))
            token = ok.json()["ban_token"]
            secrets_.append(token)
            await ask("mint 429", mint_t, _mint(c, p.sid))
            await _age(env, p.sid)
            _steam(env, verdict="not_ok")
            await ask("mint 401", mint_t, _mint(c, p.sid))
            _steam(env)
            _world(env, key=False, enforce=enforce)
            await ask("mint 503", mint_t, _mint(c, p.sid))
            _world(env, enforce=enforce)
            await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ($1)",
                                   main._hash_steam_id(d.sid))
            await ask("mint 410", mint_t, _mint(c, d.sid))
            await ask("me 401", me_t, c.get(ME))
            await ask("me 200", me_t, c.get(ME, headers=bh(token)))
            await ask("appeal 401", appeal_t, _appeal(c, "not-a-ban-token"))
            await ask("appeal 400", appeal_t, _appeal(c, token, subject=""))
            await ask("appeal 200", appeal_t, _appeal(c, token))
            await ask("appeal 429", appeal_t, _appeal(c, token))
            await ask("thread 401", appeal_t, c.get(APPEAL))
            await ask("thread 400", appeal_t, c.get(APPEAL, params={"cursor": "!!"}, headers=bh(token)))
            await ask("thread 200", appeal_t, c.get(APPEAL, headers=bh(token)))
            env.serial += 1
            ghost = str(main_steam_base() + 910000 + env.serial)
            secrets_.append(ghost)
            await _ban(c, admin, ghost)
            gtoken = (await _mint(c, ghost)).json()["ban_token"]
            secrets_.append(gtoken)
            await ask("appeal 400 unavailable", appeal_t, _appeal(c, gtoken))
            lonely, ltoken = await _banned(env, c, admin, "Gate Line Lonely")
            secrets_.extend([lonely.sid, "Gate Line Lonely", ltoken])
            await env.conn.execute(
                "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
                " VALUES (gen_random_uuid(), $1, 'admin banned', $1, NOW(), NOW() + INTERVAL '1 day')", admin)
            await ask("appeal 503", appeal_t, _appeal(c, ltoken))
            await env.conn.execute("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = $1", p.sid)
            await ask("appeal 409", appeal_t, _appeal(c, token))
            await ask("thread 401 after", appeal_t, c.get(APPEAL, headers=bh(token)))
        out["got"] = got
    case(monkeypatch, body, prefix="bmail")
    got = out["got"]
    shape = got.pop("mint 422")
    assert (shape[0], shape[2], shape[3]) == (422, [], []), shape     # the framework's refusal: no gate line
    for label, (status, _t, _g, _n) in got.items():
        assert status == int(label.split()[1]), (label, status)      # each case reached its class
    assert {(label.split()[0], int(label.split()[1])) for label in got if not label.endswith(" 200")} == {
        ("mint", 400), ("mint", 409), ("mint", 429), ("mint", 401), ("mint", 503), ("mint", 410), ("me", 401),
        ("appeal", 401), ("appeal", 400), ("appeal", 429), ("appeal", 503), ("appeal", 409), ("thread", 401),
        ("thread", 400)}
    assert all(named == [] for _s, _t, _g, named in got.values()), got
    wrong = sorted(label for label, (status, template, lines, _n) in got.items()
                   if lines != ([] if status == 200 else ["[BAN-GATE] refused route=%s" % template]))
    if mutant:
        assert wrong == sorted(label for label, v in got.items() if v[0] != 200), wrong
    else:
        assert wrong == [], [(label, got[label]) for label in wrong]
