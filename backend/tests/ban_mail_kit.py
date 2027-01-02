"""Shared pieces of BAN-MAIL-1's PostgreSQL tests (no test of its own).

The case harness (inv_pg.case) stands recorders in for main._mail_caller and main._check_steam_session;
`world` puts the real _mail_caller back so the mail routes answer through main.app as deployed, by a verified
session row (`session`). Steam is a stand-in for main._steam_ticket_check (`steam`), ALT-BAN-1's recording a
recorder (`seen`). Every id is invented by the harness (inv_pg.STEAM_BASE plus a serial)."""
import hashlib
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import main  # noqa: E402
from test_ban_record_pg import _admin, _ban, _client, _open  # noqa: E402,F401

REAL_MAIL_CALLER = main._mail_caller
assert (REAL_MAIL_CALLER.__module__, REAL_MAIL_CALLER.__name__) == ("main", "_mail_caller")

MINT = "/api/v1/auth/steam/banned"
ME = "/api/v1/ban/me"
APPEAL = "/api/v1/ban/appeal"
TICKET = "0a1b2c3d4e5f"
MINT_KEYS = ["ban_token", "expires_in", "reason", "banned_at", "ban_expires_at", "ban_seconds_left"]
ME_KEYS = ["banned", "reason", "banned_at", "ban_expires_at", "ban_seconds_left", "appeal_rev"]
ITEM_KEYS = ["id", "from", "subject", "body", "created_at"]


def steam(env, verdict="OK", during=None):
    """main._steam_ticket_check's stand-in: Steam's params for the claimed id, or None and `verdict`.
    `during` runs inside the wait, as another connection's work would."""
    calls = []

    async def fake(ticket_hex, steam_id, socket_s=6.0, wait_s=None):
        calls.append(steam_id)
        if during is not None:
            await during()
        if verdict == "OK":
            return {"result": "OK", "steamid": steam_id, "ownersteamid": steam_id}, "OK"
        return None, verdict
    env.mp.setattr(main, "_steam_ticket_check", fake)
    return calls


def seen(env, raises=False):
    """main._ban_ticket_seen's recorder: (steam_id, a transaction open?, params)."""
    calls = []

    async def fake(db, request, steam_id, params):
        calls.append((steam_id, db.in_transaction(), params))
        if raises:
            raise RuntimeError("the recording's stand-in raises")
    env.mp.setattr(main, "_ban_ticket_seen", fake)
    return calls


def world(env, *, key=True, enforce=False):
    """Admin signatures, the deletion ledger's secret, the Steam key (or none), STEAM_AUTH_ENFORCE, the real
    mail caller, empty rate buckets."""
    _open(env)
    main._RL_BUCKETS.clear()
    if key:
        env.mp.setenv("STEAM_WEB_API_KEY", "ban-mail-steam-key")
    else:
        env.mp.delenv("STEAM_WEB_API_KEY", raising=False)
    env.mp.setenv("STEAM_AUTH_ENFORCE", "1" if enforce else "")
    env.mp.setattr(main, "_mail_caller", REAL_MAIL_CALLER)


async def mint(c, sid, ticket=TICKET):
    return await c.post(MINT, json={"steam_id": sid, "ticket_hex": ticket, "mod_version": "1.41.1"})


async def banned(env, c, admin, name="Banned Account", **ban_fields):
    """A player, banned by `admin`, and the ban token of a mint (the Steam stand-in in place)."""
    p = await env.player(name)
    await _ban(c, admin, p.sid, **ban_fields)
    r = await mint(c, p.sid)
    assert r.status_code == 200, (r.status_code, r.text)
    return p, r.json()["ban_token"]


def token_of(p):
    return "mail-session-%s" % p.sid


async def session(env, p):
    """A verified session row for `p`; its token is token_of(p)."""
    await env.conn.execute(
        "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at)"
        " VALUES ($1, $2, TRUE, NOW() - INTERVAL '1 hour', NOW() + INTERVAL '1 day')",
        p.sid, hashlib.sha256(token_of(p).encode()).hexdigest())
    return token_of(p)


async def admin_with_session(env, name):
    sid = await _admin(env, name)
    row = await env.conn.fetchrow("SELECT id, steam_id, display_name FROM players WHERE steam_id = $1", sid)

    class _A:
        pass
    a = _A()
    a.id, a.sid, a.name = row["id"], row["steam_id"], row["display_name"]
    await session(env, a)
    return a


def bh(token):
    return {"X-Ban-Token": token}


def sh(p_or_token):
    return {"X-Session-Token": p_or_token if isinstance(p_or_token, str) else token_of(p_or_token)}


def new_key():
    return uuid.uuid4().hex


async def appeal(c, token, subject="My appeal", body="Please look at my ban again.", key=None):
    return await c.post(APPEAL, json={"subject": subject, "body": body, "idempotency_key": key or new_key()},
                        headers=bh(token))


async def reply(c, admin, mid, body="An answer from the admins.", all=False):
    return await c.post("/api/v1/mail/%s/reply" % mid,
                        json={"body": body, "all": all, "idempotency_key": str(uuid.uuid4())}, headers=sh(admin))


async def thread(c, token, **params):
    return await c.get(APPEAL, params=params or {"limit": 50}, headers=bh(token))


async def age_appeals(env, pid, minutes):
    await env.conn.execute(
        "UPDATE mail_messages SET created_at = created_at - make_interval(mins => $2)"
        " WHERE sender_id = $1 AND kind = 'ban_appeal'", pid, int(minutes))


def detail(r):
    try:
        return r.json().get("detail")
    except Exception:
        return None


def route_mutant(env, method, path, old, new):
    """A mutant of one route's handler: its source with `old` (standing once) replaced by `new`, compiled with
    main's globals (so every stand-in set on main still applies), and set as the callable the route's dependant
    calls for the rest of the case (env.mp restores it). Returns the mutant."""
    import inspect
    import textwrap
    found = [r for r in main.app.routes
             if getattr(r, "path", None) == path and method in (getattr(r, "methods", None) or ())]
    assert len(found) == 1, (method, path, found)
    fn = found[0].dependant.call
    src = textwrap.dedent(inspect.getsource(fn))
    assert src.count(old) == 1, (fn.__name__, old)
    lines = src.replace(old, new).splitlines(True)
    while lines and lines[0].lstrip().startswith("@"):
        lines.pop(0)
    ns = {}
    exec(compile("".join(lines), "<mutant of %s>" % fn.__name__, "exec"), main.__dict__, ns)
    env.mp.setattr(found[0].dependant, "call", ns[fn.__name__])
    return ns[fn.__name__]


async def copy_of(env, mid, pid):
    return await env.conn.fetchval(
        "SELECT delivery FROM mail_recipients WHERE message_id = $1::uuid AND recipient_id = $2", mid, pid)


async def player_reads(c, p, ids):
    """Every GET mail read of the route table (a sweep, not a list), with the player's session; each template
    with {message_id} filled with each of `ids`. {path: (status, text)}."""
    templates = sorted({r.path for r in main.app.routes if "GET" in (getattr(r, "methods", None) or ())
                        and r.path.startswith("/api/v1/mail")})
    paths = [t.replace("{message_id}", x) for t in templates for x in ids
             if "{message_id}" in t] + [t for t in templates if "{" not in t]
    reads = {}
    for path in paths:
        r = await c.get(path, headers=sh(p))
        reads[path] = (r.status_code, r.text)
    return templates, reads


async def revision(env, *mids):
    """The appeal_rev of a page that shows exactly these messages: the newest one's microsecond plus their number."""
    return len(mids) + await env.conn.fetchval(
        "SELECT CAST(EXTRACT(EPOCH FROM MAX(created_at)) * 1000000 AS bigint) FROM mail_messages WHERE id = ANY($1::uuid[])",
        list(mids))
