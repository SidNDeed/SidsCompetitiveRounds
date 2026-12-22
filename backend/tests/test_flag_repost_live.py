"""What a change of an open flag's stored details does to its Discord post, on
a real PostgreSQL 16 with migration 148's own trigger: details rewritten for a
new rule set keep the time the flag was posted, new evidence under the same
rule set is posted again, a flag never posted stays due, and an
acknowledgement that commits meanwhile is kept. The revision rises each time.

The case, the made-up rules and the helpers are test_flag_unfound_live.py's."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import text

import seat_evidence as se
from test_flag_unfound_live import (  # noqa: F401  (live, pair, trigger: the fixtures)
    REVS, RULES, _dedup, _exec, _finding, _game, _judge, _rows, _RS, live, pair, trigger)

RID = RULES["seat"][0].id
POSTED = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=3)
# the acknowledgement's own statement (main.acknowledge_recent_flag), held open by a case
ACK = ("UPDATE flagged_matches SET discord_posted_at = COALESCE(discord_posted_at, CAST(:at AS timestamptz)) "
       "WHERE id = :i AND discord_evidence_revision = :r")


async def _open_flag(sm, lo, hi, posted):
    """A game whose finding raised a flag under the first rule set, posted at
    `posted` (None: not yet)."""
    key, _mid, _room = await _game(sm, "seat", lo, hi)
    await _again(sm, key, lo, hi, REVS[0], 1)
    fid = (await _finding(sm, _dedup("seat", key, lo, hi), RID))["flag_id"]
    assert fid is not None
    if posted is not None:
        assert await _exec(sm, ACK, i=fid, r=1, at=posted) == 1
    return key, fid


async def _again(sm, key, lo, hi, rev, n):
    """One judging. Both records are there, so the game is final after the first
    one and the same rule set would not judge it again: it is opened before each."""
    rs = _RS(rev)
    rs.fire = [(RID, n)]
    await _exec(sm, "UPDATE seat_evidence_games SET signature = '', finalized_at = NULL WHERE stable_game_key = :k",
                k=key)
    await _judge(sm, "seat", key, lo, hi, rs)


async def _state(sm, fid):
    f = (await _rows(sm, "SELECT flag_details, discord_posted_at, discord_evidence_revision FROM flagged_matches "
                         "WHERE id = :i", i=fid))[0]
    d = se._jsonv(f["flag_details"])
    return d["rules_rev"], d["items"], f["discord_evidence_revision"], f["discord_posted_at"]


@pytest.mark.parametrize("n", [1, 2], ids=["same-numbers", "other-numbers"])
def test_a_new_rule_set_rewrites_a_posted_flag_without_posting_it_again(live, pair, trigger, n):  # noqa: F811
    async def go():
        key, fid = await _open_flag(live.sm, pair.lo, pair.hi, POSTED)
        before = await _state(live.sm, fid)
        await _again(live.sm, key, pair.lo, pair.hi, REVS[1], n)
        return before, await _state(live.sm, fid)
    before, after = live.run(go())
    assert before == (REVS[0], [{"n": 1}], 1, POSTED)
    assert after == (REVS[1], [{"n": n}], 2, POSTED)          # written, one revision on, not due again


def test_a_flag_never_posted_is_still_due_after_a_new_rule_set_and_is_posted_once(  # noqa: F811
        live, pair, trigger):
    async def go():
        sm = live.sm
        key, fid = await _open_flag(sm, pair.lo, pair.hi, None)
        await _again(sm, key, pair.lo, pair.hi, REVS[1], 1)
        due = await _state(sm, fid)
        assert await _exec(sm, ACK, i=fid, r=due[2], at=POSTED) == 1
        await _again(sm, key, pair.lo, pair.hi, REVS[2], 1)
        return due, await _state(sm, fid)
    due, after = live.run(go())
    assert due == (REVS[1], [{"n": 1}], 2, None)
    assert after == (REVS[2], [{"n": 1}], 3, POSTED)


def test_new_evidence_under_the_same_rule_set_is_posted_again(live, pair, trigger):  # noqa: F811
    async def go():
        sm = live.sm
        key, fid = await _open_flag(sm, pair.lo, pair.hi, POSTED)
        await _again(sm, key, pair.lo, pair.hi, REVS[0], 1)
        same = await _state(sm, fid)
        await _again(sm, key, pair.lo, pair.hi, REVS[0], 2)
        return same, await _state(sm, fid)
    same, after = live.run(go())
    assert same == (REVS[0], [{"n": 1}], 1, POSTED)            # control: the same details change nothing
    assert after == (REVS[0], [{"n": 2}], 2, None)


def test_an_acknowledgement_that_commits_meanwhile_is_kept(live, pair, trigger):  # noqa: F811
    """The acknowledgement holds the flag's row when the judging comes to it:
    the judging waits, and then sees the time it wrote."""
    async def go():
        sm = live.sm
        key, fid = await _open_flag(sm, pair.lo, pair.hi, None)
        async with sm() as ack:
            assert (await ack.execute(text(ACK), {"i": fid, "r": 1, "at": POSTED})).rowcount == 1
            pid = (await ack.execute(text("SELECT pg_backend_pid()"))).scalar()
            judging = asyncio.ensure_future(_again(sm, key, pair.lo, pair.hi, REVS[1], 1))
            for _ in range(500):                               # until the judging waits for this session
                waits = await _rows(sm, "SELECT count(*) n FROM pg_stat_activity "
                                        "WHERE CAST(:p AS int) = ANY(pg_blocking_pids(pid))", p=pid)
                if waits[0]["n"] or judging.done():
                    break
                await asyncio.sleep(0.02)
            waited = waits[0]["n"] == 1 and not judging.done()
            await ack.commit()
        await judging
        return waited, await _state(sm, fid)
    waited, after = live.run(go())
    assert waited                                              # the case is the race it names
    assert after == (REVS[1], [{"n": 1}], 2, POSTED)


def test_an_acknowledgement_of_the_older_revision_is_refused_and_changes_nothing(  # noqa: F811
        live, pair, trigger, monkeypatch):
    import main
    monkeypatch.setenv("API_SECRET_KEY", "made-up")

    async def go():
        sm = live.sm
        key, fid = await _open_flag(sm, pair.lo, pair.hi, None)
        await _again(sm, key, pair.lo, pair.hi, REVS[1], 1)
        async with sm() as db:
            with pytest.raises(HTTPException) as e:
                await main.acknowledge_recent_flag(flag_id=fid, evidence_revision=1, x_internal_key="made-up", db=db)
        return e.value.status_code, await _state(sm, fid)
    assert live.run(go()) == (409, (REVS[1], [{"n": 1}], 2, None))
