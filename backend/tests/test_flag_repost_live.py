"""What a change of an open flag's stored details does to its Discord post, on
a real PostgreSQL 16 with migration 148's own trigger: details rewritten for a
new rule set keep the time the flag was posted, new evidence under the same
rule set is posted again, a flag never posted stays due, and an
acknowledgement that commits meanwhile is kept; a record that came between two
rule sets is new evidence too. The revision rises each time. The card lane's
windows and its games' own flags are in test_card_evidence_live.py.

The case, the made-up rules and the helpers are test_flag_unfound_live.py's."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import text

import card_evidence as cev
import combat_evidence as cbe
import identity_clock_evidence as ice
import seat_evidence as se
from test_flag_unfound_live import (  # noqa: F401  (live, pair, trigger: the fixtures)
    LANES, REVS, RULES, TABLE, _dedup, _exec, _finding, _game, _judge, _record, _rows, _RS, live, pair, trigger)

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


def test_a_games_posted_flag_is_posted_again_when_its_finding_names_another_match(live, pair, trigger):  # noqa: F811
    """The caller says that nothing is new, and the flag stays posted while the finding names the same match. Then the
    finding names another match of the same pair, and the one before is still there and valid, as a day's flag would
    need to stay: a game's flag goes to the other match and is due all the same, once."""
    lo, hi = pair.lo, pair.hi

    async def go():
        sm, out = live.sm, []
        _key, fid = await _open_flag(sm, lo, hi, POSTED)
        _other, mid, _room = await _game(sm, "seat", lo, hi)
        (f,) = await _rows(sm, "SELECT id FROM seat_evidence_findings WHERE flag_id = :i", i=fid)

        async def post():
            async with sm() as db:
                assert await se.post_finding(db, f["id"], _RS(REVS[1]), True) == "updated"
                await db.commit()
            (g,) = await _rows(sm, "SELECT match_id, discord_posted_at AS at, discord_evidence_revision AS rev "
                                   "FROM flagged_matches WHERE id = :i", i=fid)
            out.append((str(g["match_id"]) == str(mid), g["rev"], g["at"]))
        await post()
        assert await _exec(sm, "UPDATE seat_evidence_findings SET match_id = :m WHERE id = :i", m=mid, i=f["id"]) == 1
        await post()
        assert await _exec(sm, ACK, i=fid, r=3, at=POSTED) == 1
        await post()
        return out
    assert live.run(go()) == [(False, 2, POSTED), (True, 3, None), (True, 3, POSTED)]


async def _visit_without_a_rule_set(sm, lane, key, lo, hi):
    """What a lane's pass does with a waiting game while no rule set is loaded."""
    async with sm() as db:
        if lane == "seat":
            out = await se.evaluate_one(db, key, lo, hi, await se._registry(db), None)
        elif lane == "identity":
            out = await ice.ice_evaluate_one(db, key, lo, hi, await ice.ice_registries(db), None)
        else:
            out = await cbe.evaluate_game(db, key, lo, hi, None)
        await db.commit()
    assert out[0] == "attached" and out[3] is False, (lane, out)


@pytest.mark.parametrize("lane", LANES)
def test_a_record_that_came_between_two_rule_sets_is_posted_again_and_once(live, pair, trigger, lane):  # noqa: F811
    """A flag raised from one record and posted. The other seat's record comes
    and is seen while no rule set is loaded; the next rule set judges the game
    from both and the flag is due again. The rule set after that reads the same
    two records: the flag keeps its time."""
    lo, hi, rid = pair.lo, pair.hi, RULES[lane][0].id

    async def go():
        sm, out = live.sm, []

        async def judged(rev):
            rs = _RS(rev)
            rs.fire = [(rid, 1)]
            await _judge(sm, lane, key, lo, hi, rs)
            fid = (await _finding(sm, _dedup(lane, key, lo, hi), rid))["flag_id"]
            rules_rev, _items, revision, at = await _state(sm, fid)
            out.append((rules_rev, revision, at))
            return fid, revision
        key, _mid, room = await _game(sm, lane, lo, hi, both=False)
        fid, revision = await judged(REVS[0])
        assert await _exec(sm, ACK, i=fid, r=revision, at=POSTED) == 1
        await _record(sm, lane, key, room, hi, lo, first=False)
        await _visit_without_a_rule_set(sm, lane, key, lo, hi)
        fid, revision = await judged(REVS[1])
        assert await _exec(sm, ACK, i=fid, r=revision, at=POSTED) == 1
        await judged(REVS[2])
        return out
    assert live.run(go()) == [(REVS[0], 1, None), (REVS[1], 2, None), (REVS[2], 3, POSTED)]


async def _derivation_raises(sm, key, lo, hi, rev):
    """A visit of the combat lane in which the derivation of the game itself raises."""
    rs = _RS(rev)

    def boom(*_a, **_k):
        raise ValueError("made up")
    rs.evaluate_combat = boom
    async with sm() as db:
        out = await cbe.evaluate_game(db, key, lo, hi, rs)
        await db.commit()
    assert out[1:] == (0, 1, False), out                      # control: a fault, and nothing was judged


@pytest.mark.parametrize("lane", LANES)
def test_a_record_read_behind_the_start_of_its_judging_is_not_new_to_the_flag(live, pair, trigger, lane):  # noqa: F811
    """The judging's transaction has begun when the other seat's record comes, and it reads both: the record's own time
    lies behind the finding's. The flag is raised from both and posted. The next rule sets read the same two: it keeps
    its time, and the finding its own, though it holds which records those were."""
    lo, hi, rid = pair.lo, pair.hi, RULES[lane][0].id

    class Begun:
        """A session that _judge takes as its own."""

        def __init__(self, db):
            self.db = db

        async def __aenter__(self):
            return self.db

        async def __aexit__(self, *_exc):
            return False

    async def go():
        sm, out = live.sm, []

        async def judged(rev, factory=sm):
            rs = _RS(rev)
            rs.fire = [(rid, 1)]
            await _judge(factory, lane, key, lo, hi, rs)
            f = await _finding(sm, _dedup(lane, key, lo, hi), rid)
            out.append((await _state(sm, f["flag_id"]))[::3])
            return f
        key, _mid, room = await _game(sm, lane, lo, hi, both=False)
        async with sm() as db:
            await db.execute(text("SELECT now()"))
            await _record(sm, lane, key, room, hi, lo, first=False)
            await _exec(sm, "UPDATE %s SET received_at = clock_timestamp() WHERE stable_game_key = :k "
                            "AND seat_player_id = :s" % TABLE[lane], k=key, s=hi)
            f = await judged(REVS[0], lambda: Begun(db))
        assert await _exec(sm, ACK, i=f["flag_id"], r=1, at=POSTED) == 1
        records = await _rows(sm, "SELECT id, received_at AS at FROM %s WHERE stable_game_key = :k ORDER BY id"
                              % TABLE[lane], k=key)
        for rev in REVS[1:3]:
            await judged(rev)
        return out, [r["id"] for r in records], records[-1]["at"] > f["computed_at"], se._jsonv(f["details"])
    out, ids, behind, details = live.run(go())
    assert behind and len(ids) == 2                           # control: the case is the order it names
    assert out == [(REVS[0], None), (REVS[1], POSTED), (REVS[2], POSTED)]
    assert details[se.JUDGED_WITH] == ids


@pytest.mark.parametrize("upsert", [se.upsert_finding, cbe._upsert_combat_finding, cev.upsert_card_finding],
                         ids=["seat-and-identity", "combat", "card"])
def test_the_same_words_from_other_records_do_not_change_a_finding(live, pair, upsert):  # noqa: F811
    async def go():
        key, out = "%s|made up" % uuid.uuid4().hex, []
        for n, ids in ((1, [1]), (1, [1, 2]), (2, [1, 2])):
            async with live.sm() as db:
                await upsert(db, "game", key, RID, REVS[0], None, se.judged_with({"items": [{"n": n}]},
                                                                                 [{"id": i} for i in ids]))
                await db.commit()
            (f,) = await _rows(live.sm, "SELECT details, changed_at = computed_at AS changed FROM seat_evidence_findings "
                                        "WHERE dedup_key = :k", k=key)
            out.append((se._jsonv(f["details"])[se.JUDGED_WITH], f["changed"]))
        return out
    assert live.run(go()) == [([1], True), ([1, 2], False), ([1, 2], True)]


@pytest.mark.parametrize("came", ["second-record", "second-record-begun-before", "no-new-record",
                                  "record-of-another-report"])
@pytest.mark.parametrize("lane,between", [(lane, how) for lane in LANES for how in ("check-raises", "not-found")]
                         + [("combat", "derivation-raises")])
def test_a_record_the_check_did_not_find_it_with_posts_the_flag_once(  # noqa: F811
        live, pair, trigger, lane, between, came):
    """A flag raised from one record and posted. At the next visit its check
    raises or finds nothing, or the derivation raises, and that visit is the first
    to read the other seat's record. The rule set after it finds the flag again,
    from both records: due, once, though the game was judged with both before.
    Without that record the flag keeps its time throughout, and so it does where
    the record names another report than the match's: no judging of this game
    reads it. The record's own time can lie before the finding's: its transaction
    had begun before that judging and ended behind it."""
    news = came.startswith("second-record")
    lo, hi, rid = pair.lo, pair.hi, RULES[lane][0].id

    async def go():
        sm, out = live.sm, []

        async def judged(rev, fire=((rid, 1),), errors=0):
            rs = _RS(rev)
            rs.fire, rs.errors = list(fire), errors
            await _judge(sm, lane, key, lo, hi, rs)

        async def seen():
            fid = (await _finding(sm, _dedup(lane, key, lo, hi), rid))["flag_id"]
            rules_rev, _items, revision, at = await _state(sm, fid)
            out.append((rules_rev, revision, at))
            if at is None:
                assert await _exec(sm, ACK, i=fid, r=revision, at=POSTED) == 1
        key, _mid, room = await _game(sm, lane, lo, hi, both=False)
        await judged(REVS[0])
        await seen()
        if came != "no-new-record":
            await _record(sm, lane, key, room if news else room + "x", hi, lo, first=False)
            if came != "second-record-begun-before":         # that one keeps the time _record gives, hours ago
                assert await _exec(sm, "UPDATE %s SET received_at = now() WHERE stable_game_key = :k "
                                       "AND seat_player_id = :s" % TABLE[lane], k=key, s=hi) == 1
        if between == "derivation-raises":
            await _derivation_raises(sm, key, lo, hi, REVS[1])
        else:
            await judged(REVS[1], fire=(), errors=int(between == "check-raises"))
        await seen()
        for rev in (REVS[2], "r478dddd"):
            await judged(rev)
            await seen()
        return out
    raised, untouched, again, last = live.run(go())
    assert raised == (REVS[0], 1, None)
    assert untouched == (REVS[0], 1, POSTED)                  # control: the visit between wrote nothing to the flag
    assert again == (REVS[2], 2, None if news else POSTED)
    assert last == ("r478dddd", 3, POSTED)


@pytest.mark.parametrize("lane", LANES)
def test_a_record_the_same_rule_set_did_not_find_it_with_posts_the_flag_once(live, pair, trigger, lane):  # noqa: F811
    """A flag raised from one record and posted. The rule set that raised it reads
    the other seat's record too and does not find it any more: of that finding
    nothing is kept (stored_findings), but the time it was last found stands. The
    next rule set finds it from both records: due, and once."""
    lo, hi, rid = pair.lo, pair.hi, RULES[lane][0].id

    async def go():
        sm, out = live.sm, []
        key, _mid, room = await _game(sm, lane, lo, hi, both=False)
        for rev, fire in ((REVS[0], ((rid, 1),)), (REVS[0], ()), (REVS[1], ((rid, 1),)), (REVS[2], ((rid, 1),))):
            rs = _RS(rev)
            rs.fire = list(fire)
            await _judge(sm, lane, key, lo, hi, rs)
            f = await _finding(sm, _dedup(lane, key, lo, hi), rid)
            rules_rev, _items, revision, at = await _state(sm, f["flag_id"])
            async with sm() as db:
                known = (await se.stored_findings(db, _dedup(lane, key, lo, hi)))[rid][2]
            out.append((rules_rev, known, revision, at))
            if at is None:
                assert await _exec(sm, ACK, i=f["flag_id"], r=revision, at=POSTED) == 1
            if len(out) == 1:
                await _record(sm, lane, key, room, hi, lo, first=False)
                assert await _exec(sm, "UPDATE %s SET received_at = now() WHERE stable_game_key = :k "
                                       "AND seat_player_id = :s" % TABLE[lane], k=key, s=hi) == 1
        return out
    assert live.run(go()) == [(REVS[0], REVS[0], 1, None), (REVS[0], None, 1, POSTED),
                              (REVS[1], REVS[1], 2, None), (REVS[2], REVS[2], 3, POSTED)]


@pytest.mark.parametrize("what", ["late-seat-record", "no-new-record", "seat-record-purged"])
def test_a_late_seat_record_is_new_to_an_identity_flag_under_the_next_rule_set(live, pair, trigger, what):  # noqa: F811
    """RED BEFORE (late-seat-record): the identity lane reads the builds from the seat lane's records, and one that came
    after the flag was posted left the time as it was under the next rule set, because only the identity records were
    compared. It makes the flag due, once. With no new record, and with one that the retention took, the time stays."""
    lo, hi, rid = pair.lo, pair.hi, RULES["identity"][0].id

    async def go():
        sm, out = live.sm, []
        key, _mid, room = await _game(sm, "identity", lo, hi)
        await _record(sm, "seat", key, room, lo, hi)
        if what == "seat-record-purged":
            await _record(sm, "seat", key, room, hi, lo, first=False)
        for rev in REVS:
            rs = _RS(rev)
            rs.fire = [(rid, 1)]
            await _judge(sm, "identity", key, lo, hi, rs)
            fid = (await _finding(sm, _dedup("identity", key, lo, hi), rid))["flag_id"]
            rules_rev, _items, revision, at = await _state(sm, fid)
            out.append((rules_rev, revision, at))
            if at is None:
                assert await _exec(sm, ACK, i=fid, r=revision, at=POSTED) == 1
            if len(out) == 1 and what == "late-seat-record":
                await _record(sm, "seat", key, room, hi, lo, first=False)
            if len(out) == 1 and what == "seat-record-purged":
                assert await _exec(sm, "DELETE FROM seat_evidence WHERE stable_game_key = :k AND seat_player_id = :s",
                                   k=key, s=hi) == 1
        return out
    due = None if what == "late-seat-record" else POSTED
    assert live.run(go()) == [(REVS[0], 1, None), (REVS[1], 2, due), (REVS[2], 3, POSTED)]
