"""A mail whose Discord copy could not be queued, on PostgreSQL (mail_discord.queue_mail_relay and relay_owed_sweep).

The mail stands, is marked in its own transaction, and the janitor's pass queues the copy from the mark:
  RO1  the queue fails: the mail is sent, no copy is queued, the mail is marked; one line names it;
  RO2  the pass queues it once and takes the mark off;
  RO3  a mail nobody owes a copy is never picked up, also when its recipient turns the copy on later;
  RO4  the recipient turned it off before the pass: no copy, no mark;
  RO5  the pass fails too: the mark keeps its first time, and after a day the mail is not tried again;
  RO6  a recipient's row that somebody holds: the pass does not wait, and queues at the next one;
  RO7  an invite that has ended is not announced;
  RO8  a database without the column (the api first, or the schema rolled back): the mail is sent as before."""
import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case  # noqa: E402

import mail_discord  # noqa: E402
from mail_watch_kit import mutant, red  # noqa: E402

FANOUT = ("INSERT INTO pending_dms", "INSERT INTO pending_dms_that_is_not_there")


async def linked(env, p, on=True):
    await env.conn.execute("UPDATE players SET discord_id = $2, mail_discord_relay = $3 WHERE id = $1",
                           p.id, "9000000000%s" % p.sid[-7:], on)


async def copies(env, mid):
    return [r["content"] for r in await env.conn.fetch(
        "SELECT content FROM pending_dms WHERE mail_id = $1::uuid ORDER BY id", str(mid))]


async def mark(env, mid):
    return await env.conn.fetchval("SELECT relay_owed_at FROM mail_messages WHERE id = $1::uuid", str(mid))


async def owed(env, subject="Hello"):
    """A mail whose copy could not be queued: (sender, recipient, its id)."""
    a, b = await env.players(2)
    await linked(env, b)
    with env.rewriting(*FANOUT) as hits:
        ans = await env.mail(a, [b], subject=subject)
    assert len(hits) == 1 and ans.status == 200, ("RO1", hits, ans)
    return a, b, ans["id"]


async def sweep(env):
    return await asyncio.wait_for(mail_discord.relay_owed_sweep(env.sm), 20)     # it waits for nobody


async def failed_queue(env):
    a, b, mid = await owed(env)
    assert await copies(env, mid) == [], ("RO1", "a copy")
    assert await mark(env, mid) is not None, ("RO1", "not marked")
    fine = await env.mail(a, [b], subject="Second")
    assert len(await copies(env, fine["id"])) == 1 and await mark(env, fine["id"]) is None, ("RO1", "the second mail")


async def queued_once(env):
    _a, _b, mid = await owed(env, "Owed subject")
    assert await sweep(env) == 1, ("RO2", "not queued")
    got = await copies(env, mid)
    assert len(got) == 1 and "Owed subject" in got[0] and mail_discord.RELAY_CODE_RE.search(got[0]), ("RO2", got)
    assert await mark(env, mid) is None and await sweep(env) == 0, ("RO2", "the mark stayed")
    assert len(await copies(env, mid)) == 1, ("RO2", "queued twice")


async def switched_on_later(env):
    a, b = await env.players(2)
    await linked(env, b, on=False)
    ans = await env.mail(a, [b])
    assert ans.status == 200 and await mark(env, ans["id"]) is None, ("setup", ans)
    await linked(env, b)
    assert await sweep(env) == 0 and await copies(env, ans["id"]) == [], ("RO3", "an old mail was announced")


async def switched_off_meanwhile(env):
    _a, b, mid = await owed(env)
    await linked(env, b, on=False)
    assert await sweep(env) == 0 and await copies(env, mid) == [], ("RO4", "a copy")
    assert await mark(env, mid) is None, ("RO4", "still marked")


async def fails_again(env):
    _a, _b, mid = await owed(env)
    first = await mark(env, mid)
    with env.rewriting(*FANOUT) as hits:
        assert await sweep(env) == 0, ("RO5", "queued")
    assert len(hits) == 1 and await mark(env, mid) == first, ("RO5", "the mark's time moved", first, await mark(env, mid))
    await env.conn.execute("UPDATE mail_messages SET relay_owed_at = NOW() - INTERVAL '25 hours' WHERE id = $1::uuid", mid)
    assert await sweep(env) == 0 and await copies(env, mid) == [], ("RO5", "tried after a day")


async def row_held(env):
    """The relay's OFF switch holds the recipient's row (RELAY_OFF_GATE_BY_ID_SQL): it has read no copy to withdraw yet."""
    _a, b, mid = await owed(env)
    side = await env.side()
    tx = side.transaction()
    await tx.start()
    try:
        await side.execute("SELECT steam_id FROM players WHERE id = $1 FOR UPDATE", b.id)
        assert await sweep(env) == 0 and await copies(env, mid) == [], ("RO6", "queued beside the switch")
        assert await mark(env, mid) is not None, ("RO6", "the mark is gone")
    finally:
        await tx.rollback()
    assert await sweep(env) == 1 and len(await copies(env, mid)) == 1, ("RO6", "not queued afterwards")


async def ended_invite(env):
    lid, (host,) = await env.lobby("team")
    guests = await env.players(2)
    ids = []
    for g in guests:
        await linked(env, g)
        with env.rewriting(*FANOUT):
            ids.append(await env.invite(host, g, "team", lid))
    mids = [await env.mail_of(i) for i in ids]
    assert None not in [await mark(env, m) for m in mids], ("RO7 setup", mids)
    assert (await env.cancel(host, ids[0])).status == 200, "RO7 setup"
    assert await sweep(env) == 1, ("RO7", "not exactly the standing invite")
    assert [len(await copies(env, m)) for m in mids] == [0, 1], ("RO7", "which one")
    assert [await mark(env, m) for m in mids] == [None, None], ("RO7", "a mark stayed")


async def no_column(env):
    a, b = await env.players(2)
    await linked(env, b)
    with env.rewriting("relay_owed_at", "relay_owed_at_not_there") as none, env.rewriting(*FANOUT) as hits:
        ans = await env.mail(a, [b])
    assert len(hits) == 1 and none and ans.status == 200, ("RO8", ans)
    assert await env.delivery(ans["id"], b) == "delivered", ("RO8", "the mail is gone")


SCENES = {"RO1": failed_queue, "RO2": queued_once, "RO3": switched_on_later, "RO4": switched_off_meanwhile,
          "RO5": fails_again, "RO6": row_held, "RO7": ended_invite, "RO8": no_column}


@pytest.mark.parametrize("tag", sorted(SCENES))
def test_a_copy_that_could_not_be_queued_is_queued_later(monkeypatch, tag):
    case(monkeypatch, SCENES[tag], prefix="mrowed")


def test_the_failed_queue_writes_one_line_that_names_the_mail(monkeypatch, capsys):
    async def body(env):
        capsys.readouterr()
        _a, _b, mid = await owed(env)
        lines = [ln for ln in capsys.readouterr().out.splitlines() if "[MAIL-RELAY]" in ln]
        assert len(lines) == 1 and "QUEUE FAILED mail=%s" % mid in lines[0], lines
        assert lines[0].endswith("marked, tried again by the sweep"), lines
    case(monkeypatch, body, prefix="mrowed")


MUTANTS = {
    # the rule taken out: (the case that must turn red, module constant or function, old, new)
    "the mail is not marked": ("RO1", "_RELAY_OWE_SQL", "WHERE id =", "WHERE FALSE AND id ="),
    "the mark stays": ("RO2", "_RELAY_OWED_DONE_SQL", "WHERE id =", "WHERE FALSE AND id ="),
    "every mail without a copy is due": (
        "RO3", "_RELAY_OWED_DUE_SQL", " WHERE relay_owed_at > NOW() - make_interval(hours => CAST(:hours AS integer))",
        " WHERE CAST(:hours AS integer) > 0 AND NOT EXISTS (SELECT 1 FROM pending_dms d WHERE d.mail_id = mail_messages.id)"),
    "the mark takes the time of the last try": (
        "RO5", "_RELAY_OWE_SQL", "COALESCE(relay_owed_at, clock_timestamp())", "clock_timestamp()"),
    "a mark never ends": ("RO5", "_RELAY_OWED_DUE_SQL", "relay_owed_at > NOW() - make_interval(hours => CAST(:hours AS integer))",
                          "relay_owed_at IS NOT NULL AND CAST(:hours AS integer) > 0"),
    "the people are not held": ("RO6", "_RELAY_OWED_HOLD_SQL", " FOR KEY SHARE OF p SKIP LOCKED", ""),
    "an ended invite is announced": ("RO7", "_RELAY_OWED_TAKE_SQL", "(m.kind <> 'invite' OR", "(TRUE OR"),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, name):
    tag, attr, old, new = MUTANTS[name]

    async def body(env):
        sql = getattr(mail_discord, attr)
        assert sql.count(old) == 1, (attr, old)
        env.mp.setattr(mail_discord, attr, sql.replace(old, new))
        if name == "every mail without a copy is due":      # and the take must admit it
            take = mail_discord._RELAY_OWED_TAKE_SQL
            env.mp.setattr(mail_discord, "_RELAY_OWED_TAKE_SQL", take.replace(" AND m.relay_owed_at IS NOT NULL", ""))
        with red(tag):
            await SCENES[tag](env)
    case(monkeypatch, body, prefix="mrowed")


def test_the_mutant_whose_savepoint_is_gone_loses_the_mail(monkeypatch):
    """The mark is written inside a savepoint: without one, a database without the column loses the mail itself (RO8)."""
    async def body(env):
        mutant(env.mp, mail_discord, "queue_mail_relay", [(
            "            async with db.begin_nested():\n                await db.execute(text(_RELAY_OWE_SQL), {\"mid\": str(mail_id)})\n",
            "            await db.execute(text(_RELAY_OWE_SQL), {\"mid\": str(mail_id)})\n")])
        with pytest.raises(Exception) as got:
            await no_column(env)
        assert "RO1" not in str(got.value), got.value
    case(monkeypatch, body, prefix="mrowed")
