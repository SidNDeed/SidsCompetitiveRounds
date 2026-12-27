"""A flagged finding that a later judging does not find again, on a real
PostgreSQL 16: the seat, identity and combat lanes' own per-game functions
write the mark and take it back; a failed check leaves no rule set in it; the
flag and its review stand; a reviewed flag keeps its details, and any change
of a flag's stored details raises discord_evidence_revision; the reader tells
the states from stored facts, purged lists included, in the cheat page and in
the admin flag list; and the migration runs twice, rolls back, and an api of
this tree works without its columns.

The case, its marker and its skip rule are test_admin_cheat_page_db.py's
(`live`). The card lane's writer is tested in test_card_evidence_live.py, the
sitting pass in test_seat_evidence_live.py. Rules, players, keys and rooms are
MADE UP; Steam ids are synthetic 16-digit ids (no Steam account has 16
digits)."""

import asyncio
import json
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import card_evidence as cev
import combat_evidence as cbe
import combat_evidence_fixtures as cfx
import flag_evidence
import flag_now as fn
import flag_unfound_pg as fuf
import identity_clock_evidence as ice
import identity_clock_fixtures as icf
import seat_evidence as se
import seat_evidence_fixtures as sfx
import test_admin_cheat_page_db as dbt
import test_admin_cheat_page_r2_A_db as r2a
import test_title_ladder_hooks_live as lh
from test_admin_cheat_page_db import live  # noqa: F401  (the suite's own case and skip rule)

S_A, S_B = "1000000000009471", "1000000000009472"
REVS = ("r478aaaa", "r478bbbb", "r478cccc")


def _rule(rid, scope):
    return dbt._Rule(id=rid, scope=scope, post=True, when=dbt._cmp("ic.seat.gdig_not_ok", "gt", 0),
                     show=[("n", dbt._m("ic.seat.gdig_not_ok"))])


# two rules a lane: the first is the one the cases follow, the second fires or not beside it
RULES = {"seat": (_rule("r478s001", "game"), _rule("r478s002", "game")),
         "identity": (_rule("r478i001", "identity"), _rule("r478i002", "identity")),
         "combat": (_rule("r478c001", "combat"), _rule("r478c002", "combat"))}
LANES = tuple(sorted(RULES))


class _RS:
    """A rule set whose answers the case writes: `fire` is what the next
    judging returns, (rule id, n) pairs, `errors` its count of failed checks.
    Every check answers both rows of a judging, except as `counts` says: rule
    id -> (rows, answered)."""
    params = {}

    def __init__(self, rev, rules=None):
        self.rev = rev
        self.rules = [r for lane in LANES for r in RULES[lane]] if rules is None else rules
        self.fire, self.errors, self.counts = [], 0, {}

    def rule(self, rid):
        return next((r for r in self.rules if r.id == rid), None)

    def _answer(self, *a):
        for r in self.rules:                                # the last argument is the caller's tally
            rows, answered = self.counts.get(r.id, (2, 2))
            a[-1][r.id] = {"rows": rows, "answered": answered, "broken": 0}
        return ([(self.rule(rid), {"items": [{"n": n}]}) for rid, n in self.fire], len(self.fire), self.errors)

    evaluate_game = evaluate_identity = evaluate_combat = _answer

    def render_line(self, rule, items):
        return "made-up line of %s: %s" % (rule.id, [i["n"] for i in items])


@pytest.fixture(scope="module")
def pair(live):  # noqa: F811
    async def go():
        import main
        async with live.sm() as db:
            ids = [(await main.get_or_create_player(db, s, "Made-up " + s[-1])).id for s in (S_A, S_B)]
            await db.commit()
        return sorted(ids, key=str)
    lo, hi = live.run(go())
    return types.SimpleNamespace(lo=lo, hi=hi)


TRIGGER = "trg_flag_discord_evidence_revision"


@pytest.fixture(scope="module")
def trigger(live):  # noqa: F811
    """The trigger that raises a flag's revision, made by migration 148's own
    statement: the harness replays that file's tables, columns and functions,
    and passes over the DO block that makes the trigger."""
    made = [s for s in lh._split_sql(fuf.read("148_cosmetic_placement_and_macro_evidence.sql"))
            if "CREATE TRIGGER " + TRIGGER in s]
    assert len(made) == 1, len(made)

    async def go():
        await live.case.conn.execute(made[0])
        return await live.case.conn.fetchval(
            "SELECT count(*) FROM pg_trigger WHERE tgrelid = to_regclass('flagged_matches') AND tgname = $1", TRIGGER)
    assert live.run(go()) == 1


async def _rows(sm, sql, **p):
    async with sm() as db:
        return [dict(r) for r in (await db.execute(text(sql), p)).mappings().all()]


async def _exec(sm, sql, **p):
    async with sm() as db:
        n = (await db.execute(text(sql), p)).rowcount
        await db.commit()
    return n


TABLE = {"seat": "seat_evidence", "identity": "identity_clock_evidence", "combat": "combat_evidence",
         "card": "card_evidence"}


async def _record(sm, lane, key, room, seat, other, first=True):
    """One stored record of a lane, whole enough for its pass to read."""
    payload = {"seat": sfx.base_record, "identity": icf.base_record, "card": dict,
               "combat": lambda: cfx.a24_pair()[0 if first else 1]}[lane]()
    p = json.dumps(payload)
    cols = {"stable_game_key": key, "attach_key": room, "seat_player_id": seat, "other_player_id": other,
            "header_mod_version": "1.41.0", "payload_sha256": dbt._sha(p),
            "received_at": datetime.now(timezone.utc) - timedelta(hours=2)}
    if lane == "card":
        cols["deal_profile"] = "made_up"
        del cols["header_mod_version"]
    names = sorted(cols)
    async with sm() as db:
        await db.execute(text("INSERT INTO %s (%s, payload) VALUES (%s, CAST(:payload AS jsonb))" % (
            TABLE[lane], ", ".join(names), ", ".join(":" + n for n in names))), dict(cols, payload=p))
        await db.commit()


async def _judge(sm, lane, key, lo, hi, rs):
    """One run of the lane's own per-game function, in its own transaction."""
    async with sm() as db:
        if lane == "seat":
            out = await se.evaluate_one(db, key, lo, hi, await se._registry(db), rs)
        elif lane == "identity":
            out = await ice.ice_evaluate_one(db, key, lo, hi, await ice.ice_registries(db), rs)
        else:
            out = await cbe.evaluate_game(db, key, lo, hi, rs)
        await db.commit()
    assert out[3] is True, (lane, out)                      # control: the game was judged
    return out


def _dedup(lane, key, lo, hi):
    return {"seat": "%s|%s|%s" % (key, lo, hi), "identity": ice.ice_dedup_key(key, lo, hi),
            "combat": cbe.dedup_key(key, lo, hi), "card": "card %s|%s|%s" % (key, lo, hi)}[lane]


async def _finding(sm, dedup, rule_id):
    got = await _rows(sm, "SELECT id, rules_rev, unfound_rev, unfound_at, computed_at, details, flag_id "
                          "FROM seat_evidence_findings WHERE scope = 'game' AND dedup_key = :k AND rule_id = :r",
                      k=dedup, r=rule_id)
    assert len(got) <= 1
    return got[0] if got else None


async def _flag(sm, fid):
    return (await _rows(sm, "SELECT flag_details, reviewed_at, review_action, discord_evidence_revision rev "
                            "FROM flagged_matches WHERE id = :i", i=fid))[0]


async def _said(sm, fid, rs):
    async def run(sql, binds):
        return await _rows(sm, sql, **binds)
    got = await fn.fn_read(run, [fid], rs, datetime.now(timezone.utc).date())
    return got.get(str(fid), {}).get("state")


async def _game(sm, lane, lo, hi, both=True):
    key = "r478_%s_%s" % (lane, uuid.uuid4().hex[:8])
    mid, room = await r2a._game(sm, lo, hi)
    await _record(sm, lane, key, room, lo, hi)
    if both:
        await _record(sm, lane, key, room, hi, lo, first=False)
    return key, mid, room


# -- the three lanes that share the per-game form --------------------------------------------

@pytest.mark.parametrize("lane", LANES)
def test_each_lane_marks_a_flagged_finding_it_no_longer_finds_and_clears_it_again(live, pair, lane):  # noqa: F811
    lo, hi, main_rule, other = pair.lo, pair.hi, RULES[lane][0].id, RULES[lane][1].id

    async def go():
        sm = live.sm
        key, _mid, _room = await _game(sm, lane, lo, hi)
        dk = _dedup(lane, key, lo, hi)
        out = []
        for rev, fire in zip(REVS, ([(main_rule, 1)], [(other, 1)], [(main_rule, 1)])):
            rs = _RS(rev)
            rs.fire = fire
            await _judge(sm, lane, key, lo, hi, rs)
            f, o = await _finding(sm, dk, main_rule), await _finding(sm, dk, other)
            out.append((f, o, await _said(sm, f["flag_id"], rs), await _flag(sm, f["flag_id"])))
        return out
    (f1, _o1, s1, g1), (f2, o2, s2, g2), (f3, o3, s3, _g3) = live.run(go())
    assert f1["flag_id"] is not None                                             # control: it raised a flag
    assert (f1["rules_rev"], f1["unfound_rev"], f1["unfound_at"], s1) == (REVS[0], None, None, "found")
    # the second rule set judged the game and does not find it
    assert (f2["rules_rev"], f2["unfound_rev"], s2) == (REVS[0], REVS[1], "not_found")
    assert f2["unfound_at"] > f2["computed_at"]
    assert (o2["rules_rev"], o2["unfound_rev"], o2["unfound_at"]) == (REVS[1], None, None)   # what it did find
    # the flag stands as it was
    assert f2["flag_id"] == f1["flag_id"] and g2 == g1 and g2["reviewed_at"] is None
    # the third finds it again: no mark is left, and now the other one has it
    assert (f3["rules_rev"], f3["unfound_rev"], f3["unfound_at"], s3) == (REVS[2], None, None, "found")
    assert o3["unfound_rev"] == REVS[2]


@pytest.mark.parametrize("lane", LANES)
def test_a_judging_with_a_failed_check_names_no_rule_set(live, pair, lane):  # noqa: F811
    lo, hi, main_rule = pair.lo, pair.hi, RULES[lane][0].id

    async def go():
        sm = live.sm
        out = []
        for errors in (1, 0):                               # the second is the control
            key, _mid, _room = await _game(sm, lane, lo, hi)
            rs = _RS(REVS[0])
            rs.fire = [(main_rule, 1)]
            await _judge(sm, lane, key, lo, hi, rs)
            rs = _RS(REVS[1])
            rs.errors = errors
            await _judge(sm, lane, key, lo, hi, rs)
            f = await _finding(sm, _dedup(lane, key, lo, hi), main_rule)
            out.append((f["unfound_rev"], f["unfound_at"] is not None, await _said(sm, f["flag_id"], rs)))
        return out
    assert live.run(go()) == [(None, True, "no_answer"), (REVS[1], True, "not_found")]


# the column in which a lane's game keeps what it was last judged on
JUDGED_ON = {"seat": "signature", "identity": "signature", "combat": "readiness_sig"}


@pytest.mark.parametrize("lane", LANES)
def test_what_a_rule_set_did_not_find_in_a_game_stays_so_until_it_is_found_again(live, pair, lane):  # noqa: F811
    """A game's flagged finding: not found by its own rule set, then a judging without an answer, one with a failed
    check, one of another rule set with an answer and one without. The page says each time what the last one said;
    that the finding's own rule set did not find it stays in the mark, and stored_findings goes by that. Found
    again, nothing of it is left."""
    lo, hi, rid = pair.lo, pair.hi, RULES[lane][0].id
    fires, none, open_row = [(rid, 1)], [], {rid: (2, 1)}
    steps = [(REVS[0], fires, {}, 0), (REVS[0], none, {}, 0), (REVS[0], none, open_row, 0), (REVS[0], none, {}, 1),
             (REVS[1], none, {}, 0), (REVS[1], none, open_row, 0), (REVS[1], fires, {}, 0),
             (REVS[1], none, open_row, 0)]

    async def go():
        sm, out = live.sm, []
        key, _mid, _room = await _game(sm, lane, lo, hi)
        dk = _dedup(lane, key, lo, hi)
        for rev, fire, counts, errors in steps:
            await _exec(sm, "UPDATE %s SET %s = '', finalized_at = NULL WHERE stable_game_key = :k"
                        % (GAMES[lane], JUDGED_ON[lane]), k=key)      # one rule set judges only an open game again
            rs = _RS(rev)
            rs.fire, rs.counts, rs.errors = fire, counts, errors
            await _judge(sm, lane, key, lo, hi, rs)
            f = await _finding(sm, dk, rid)
            async with sm() as db:
                known = (await se.stored_findings(db, dk))[rid][2]
            out.append((f["unfound_rev"], known, await _said(sm, f["flag_id"], rs)))
        return out
    one, two = REVS[0], REVS[1]
    assert live.run(go()) == [
        (None, one, "found"), (one, None, "not_found"), ("~", None, "no_answer"), ("~", None, "no_answer"),
        (two + "~", None, "not_found"), ("~", None, "no_answer"), (None, two, "found"), (None, two, "no_answer")]


def test_the_same_rule_set_with_the_second_record_does_not_go_on_saying_found(live, pair):  # noqa: F811
    lo, hi, rid = pair.lo, pair.hi, RULES["seat"][0].id

    async def go():
        sm = live.sm
        key, _mid, room = await _game(sm, "seat", lo, hi, both=False)
        rs = _RS(REVS[0])
        rs.fire = [(rid, 1)]
        await _judge(sm, "seat", key, lo, hi, rs)
        dk = _dedup("seat", key, lo, hi)
        one = await _finding(sm, dk, rid)
        said1 = await _said(sm, one["flag_id"], rs)
        await _record(sm, "seat", key, room, hi, lo, first=False)
        rs.fire = []
        await _judge(sm, "seat", key, lo, hi, rs)
        two = await _finding(sm, dk, rid)
        said2 = await _said(sm, two["flag_id"], rs)
        # a judging by an api that does not know the columns finds it once more
        await _exec(sm, "UPDATE seat_evidence_findings SET computed_at = clock_timestamp() WHERE id = :i", i=two["id"])
        return said1, said2, two["rules_rev"], await _said(sm, two["flag_id"], rs)
    assert live.run(go()) == ("found", "not_found", REVS[0], "found")


def test_an_unflagged_finding_is_removed_as_before_and_never_marked(live, pair):  # noqa: F811
    lo, hi, rid = pair.lo, pair.hi, "r478s009"
    quiet = dbt._Rule(id=rid, scope="game", post=False, when=dbt._cmp("ic.seat.gdig_not_ok", "gt", 0), show=[])

    async def go():
        sm = live.sm
        key, _mid, _room = await _game(sm, "seat", lo, hi)
        dk = _dedup("seat", key, lo, hi)
        rs = _RS(REVS[0], [quiet])
        rs.fire = [(rid, 1)]
        await _judge(sm, "seat", key, lo, hi, rs)
        before = await _finding(sm, dk, rid)
        await _judge(sm, "seat", key, lo, hi, _RS(REVS[1], [quiet]))
        return before, await _finding(sm, dk, rid)
    before, after = live.run(go())
    assert before["flag_id"] is None and after is None


# -- the details of a flag and its revision ------------------------------------------------------

def test_every_change_of_a_flags_details_raises_its_revision_reviewed_or_not(live, pair, trigger):  # noqa: F811
    """The database does it, for every writer (migration 148's trigger): the
    review call asks for a refresh when the revision has moved."""
    lo, hi, rid = pair.lo, pair.hi, RULES["seat"][0].id

    async def go():
        sm = live.sm
        key, _mid, _room = await _game(sm, "seat", lo, hi)
        rs = _RS(REVS[0])
        rs.fire = [(rid, 1)]
        await _judge(sm, "seat", key, lo, hi, rs)
        fid = (await _finding(sm, _dedup("seat", key, lo, hi), rid))["flag_id"]
        revs = [(await _flag(sm, fid))["rev"]]
        await _exec(sm, "UPDATE flagged_matches SET reviewed_at = now(), review_action = 'made_up' WHERE id = :i",
                    i=fid)
        revs.append((await _flag(sm, fid))["rev"])                          # a review is not a change of details
        await _exec(sm, "UPDATE flagged_matches SET flag_details = flag_details WHERE id = :i", i=fid)
        revs.append((await _flag(sm, fid))["rev"])                          # the same details
        await _exec(sm, "UPDATE flagged_matches SET flag_details = CAST(:d AS jsonb) WHERE id = :i",
                    i=fid, d=json.dumps({"made_up": 2}))
        revs.append((await _flag(sm, fid))["rev"])                          # other details, reviewed flag
        return revs
    assert live.run(go()) == [1, 1, 1, 2]


def test_a_reviewed_flag_keeps_the_details_its_verdict_was_given_on(live, pair, trigger):  # noqa: F811
    lo, hi, rid = pair.lo, pair.hi, RULES["seat"][0].id

    async def go():
        sm = live.sm
        key, _mid, _room = await _game(sm, "seat", lo, hi)
        dk = _dedup("seat", key, lo, hi)
        got = []
        for i, rev in enumerate(REVS):
            if i == 2:
                await _exec(sm, "UPDATE flagged_matches SET reviewed_at = now(), review_action = 'made_up' "
                                "WHERE id = :i", i=got[0][1]["flag_id"])
            rs = _RS(rev)
            rs.fire = [(rid, 10 + i)]
            await _judge(sm, "seat", key, lo, hi, rs)
            f = await _finding(sm, dk, rid)
            got.append((await _flag(sm, f["flag_id"]), f))
        return got
    (g1, _f1), (g2, _f2), (g3, f3) = live.run(go())
    said = [se._jsonv(g["flag_details"])["items"] for g in (g1, g2, g3)]
    assert said == [[{"n": 10}], [{"n": 11}], [{"n": 11}]]                  # open: rewritten; reviewed: kept
    assert (g1["rev"], g2["rev"], g3["rev"]) == (1, 2, 2)
    assert se._jsonv(f3["details"])["items"] == [{"n": 12}]                 # the finding itself moves on


# -- what is said of a flag ----------------------------------------------------------------------

async def _by_hand(sm, lane, lo, hi, rule_id, rev, purged=False, scope="game", dedup=None, evidence=None):
    """A flagged finding as an earlier rule set left it, with its lane's record. `evidence`: what both hold."""
    key, mid, _room = await _game(sm, lane, lo, hi)
    if purged:
        assert await _exec(sm, "UPDATE %s SET lists_purged_at = now() WHERE stable_game_key = :k "
                               "AND seat_player_id = :s" % TABLE[lane], k=key, s=lo) == 1
    async with sm() as db:
        fid = (await lh._insert(db, "flagged_matches", {
            "match_id": mid, "player_steam_ids": [S_A, S_B], "flag_reason": "review",
            "flag_details": evidence or '{"n": 1}', "created_at": datetime.now(timezone.utc)}))["id"]
        await db.execute(text(
            "INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev, match_id, details, flag_id) "
            "VALUES (:s, :k, :r, :rev, :m, CAST(:d AS jsonb), :f)"),
            {"s": scope, "k": dedup or _dedup(lane, key, lo, hi), "r": rule_id, "rev": rev, "m": mid, "f": fid,
             "d": evidence or "{}"})
        await db.commit()
    return fid, mid


@pytest.mark.parametrize("lane", ("seat", "identity", "combat", "card"))
def test_purged_lists_of_the_findings_own_lane_read_as_too_old(live, pair, lane):  # noqa: F811
    rule = _rule("r478p001", lane)

    async def go():
        sm, rs = live.sm, _RS(REVS[1], [rule])
        out = []
        for purged in (True, False):                        # the second is the control
            fid, _mid = await _by_hand(sm, lane, pair.lo, pair.hi, rule.id, REVS[0], purged=purged)
            out.append(await _said(sm, fid, rs))
        return out
    assert live.run(go()) == ["too_old", "no_answer"]


def test_a_flag_without_a_finding_or_without_a_rule_set_has_no_sentence(live, pair):  # noqa: F811
    async def go():
        sm = live.sm
        fid, mid = await _by_hand(sm, "seat", pair.lo, pair.hi, RULES["seat"][0].id, REVS[0],
                                  evidence='{"items": [{"n": 1}]}')
        async with sm() as db:
            bare = (await lh._insert(db, "flagged_matches", {
                "match_id": mid, "player_steam_ids": [S_A, S_B], "flag_reason": "made_up_reason",
                "created_at": datetime.now(timezone.utc)}))["id"]
            await db.commit()
        rs = _RS(REVS[0])
        return await _said(sm, fid, rs), await _said(sm, fid, None), await _said(sm, bare, rs)
    assert live.run(go()) == ("found", None, None)


def test_the_cheat_page_and_the_admin_list_say_the_same_of_a_flag(live, pair, monkeypatch):  # noqa: F811
    import main
    rid = RULES["identity"][0].id
    gone = "The check that raised this flag is no longer used to raise flags."
    rs = _RS(REVS[1], [RULES["identity"][1]])               # the flag's own check is not in this set

    async def flag():
        return await _by_hand(live.sm, "identity", pair.lo, pair.hi, rid, REVS[0])
    fid, mid = live.run(flag())
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", rs, None)
    try:
        answers = {"game": dbt._get(live, "game", match_id=str(mid).replace("-", "")[:12]),
                   "player": dbt._get(live, "player", id=S_A)}
    finally:
        live.state["rules"] = saved
    for read, (st, body) in answers.items():
        assert st == 200, (read, body)
        mine = [f for f in body["flags"] if f["id"] == str(fid)]
        assert [f["now"] for f in mine] == [{"state": "gone", "words": gone}], (read, mine)

    async def no_check(*_a, **_k):
        return None
    monkeypatch.setattr(main, "_require_admin", no_check)
    monkeypatch.setattr(main._review_rules, "current_rules", lambda: types.SimpleNamespace(ruleset=rs))

    async def panel():
        async with live.sm() as db:
            row = (await flag_evidence.fetch_flag_context_rows(
                db, "fm.id = :i", {"i": fid}, "fm.created_at DESC", 1, 0))[0]
            own = flag_evidence.flag_payload(row)["evidence_summary"]
            return own, await main.admin_list_flagged(admin_steam_id=S_A, hmac_signature=None, include_reviewed=False,
                                                      limit=200, offset=0, db=db)
    own, answer = live.run(panel())
    got = [f for f in answer["flags"] if f["id"] == str(fid)]
    assert len(got) == 1 and got[0]["now"] == {"state": "gone", "words": gone}
    # the first line of the text today's clients print, and the text itself unchanged after it
    assert own and got[0]["evidence_summary"] == gone + "\n" + own


# -- a finding that another session holds ----------------------------------------------------------

HOLD = "SELECT 1 FROM seat_evidence_findings WHERE id = :i FOR UPDATE"


async def _while_held(sm, finding_id, work, hold=HOLD):
    """What `work` begins answers while another session holds the finding's row, or the one `hold` names
    by :i; the word "waits" when it does not end."""
    async with sm() as holder:
        assert (await holder.execute(text(hold), {"i": finding_id})).scalar() == 1
        try:
            return await asyncio.wait_for(work(), 20)
        except asyncio.TimeoutError:
            return "waits"
        finally:
            await holder.rollback()


async def _flagged(sm, lane, lo, hi, rid):
    """A game judged once, with its one flagged finding: (key, finding)."""
    key, _mid, _room = await _game(sm, lane, lo, hi)
    rs = _RS(REVS[0])
    rs.fire = [(rid, 1)]
    await _judge(sm, lane, key, lo, hi, rs)
    f = await _finding(sm, _dedup(lane, key, lo, hi), rid)
    assert f["flag_id"] is not None
    return key, f


@pytest.mark.parametrize("lane", LANES)
def test_a_judging_does_not_wait_without_an_end_for_a_held_finding(live, pair, lane, monkeypatch):  # noqa: F811
    monkeypatch.setattr(se, "JUDGING_LOCK_MS", 300)
    lo, hi, rid = pair.lo, pair.hi, RULES[lane][0].id

    async def go():
        sm = live.sm
        key, f = await _flagged(sm, lane, lo, hi, rid)

        async def again():
            try:
                await _judge(sm, lane, key, lo, hi, _RS(REVS[1]))
            except DBAPIError as ex:
                return "lock timeout" in str(ex)
            return "judged"
        held = await _while_held(sm, f["id"], again)
        between = await _finding(sm, _dedup(lane, key, lo, hi), rid)
        return held, between == f, await again(), await _finding(sm, _dedup(lane, key, lo, hi), rid)
    held, unchanged, free, after = live.run(go())
    assert held is True and unchanged
    assert free == "judged" and after["unfound_rev"] == REVS[1]            # the next pass judges it


def test_a_held_finding_costs_the_pass_one_game(live, pair, monkeypatch):  # noqa: F811
    """The game after the held one is judged, and the held one is counted."""
    monkeypatch.setattr(se, "JUDGING_LOCK_MS", 300)
    lo, hi, rid = pair.lo, pair.hi, RULES["seat"][0].id

    async def on(*_a, **_k):
        return "1"

    async def go():
        sm = live.sm
        (k1, f1), (k2, _f2) = await _flagged(sm, "seat", lo, hi, rid), await _flagged(sm, "seat", lo, hi, rid)
        monkeypatch.setattr(se, "setting", on)
        monkeypatch.setattr(se, "_CANDIDATES", text(
            "SELECT stable_game_key, pair_lo, pair_hi, now() FROM seat_evidence_games "
            "WHERE stable_game_key IN ('%s', '%s') AND CAST(:rev AS varchar) IS NOT NULL "
            "AND CAST(:fk AS text[]) IS NOT NULL AND CAST(:ft AS timestamptz[]) IS NOT NULL "
            "ORDER BY stable_game_key = '%s' DESC LIMIT CAST(:lim AS int)" % (k1, k2, k1)))
        state = types.SimpleNamespace(ruleset=_RS(REVS[1]))
        got = await _while_held(sm, f1["id"], lambda: se.games_pass(sm, state))
        return got, [(await _finding(sm, _dedup("seat", k, lo, hi), rid))["unfound_rev"] for k in (k1, k2)]
    got, marks = live.run(go())
    assert got != "waits" and got["evaluated"] == 1, got
    assert sum(n for k, n in got.items() if k.startswith("error:")) == 1, got
    assert marks == [None, REVS[1]]


# -- the order of the games whose visit failed, and rows that another session holds ----------------

# a lane's module, its switch, its one visit and its pass
PASS = {"seat": (se, "setting", "evaluate_one", se.games_pass),
        "identity": (ice, "ice_setting", "ice_evaluate_one", ice.ice_games_pass),
        "combat": (cbe, "setting", "evaluate_game", cbe.games_pass),
        "card": (cev, "setting", "evaluate_card_game", cev.games_pass)}
GAMES = {"seat": "seat_evidence_games", "identity": "identity_clock_games", "combat": "combat_games",
         "card": "card_games"}


@pytest.fixture
def fresh(monkeypatch):
    """The memory of failed visits as a new process has it; called, it is emptied again."""
    def empty():
        monkeypatch.setattr(se, "_FAILED_GAMES", {})
    empty()
    return empty


async def _switched_on(*_a, **_k):
    return "1"


async def _first_games(sm, lane, lo, hi, days, n=2):
    """`n` games nobody judged, received `days` days ago and each one a day later than the one before: older
    than every other one of the lane, so they are the first of a pass, in this order."""
    keys = []
    for ago in range(days, days - n, -1):
        key, _mid, _room = await _game(sm, lane, lo, hi)
        await _exec(sm, "UPDATE %s SET received_at = now() - make_interval(days => CAST(:d AS int)) "
                        "WHERE stable_game_key = :k" % TABLE[lane], d=ago, k=key)
        keys.append(key)
    return keys


async def _waiting(sm, lane):
    """How many games of the lane wait for work under the made-up rule set."""
    query = {"seat": se._CANDIDATES, "identity": ice._ICE_CANDIDATES, "combat": cbe._CANDIDATES}[lane]
    async with sm() as db:
        return len((await db.execute(query, dict(se.failed_games(lane), lim=100000, rev=REVS[1]))).all())


def _made_up_visits(monkeypatch, lane):
    """The lane's pass with a made-up visit that ends as an unfinished game's does: it writes the visit's time
    and the game goes on waiting for work. Returned: a function that runs a pass of `limit` games and returns
    the keys it asked for, and the set of the keys whose visit fails."""
    mod, setting, visit, games_pass = PASS[lane]
    asked, failing = [], set()

    async def made_up(db, key, lo, hi, *_a):
        asked.append(key)
        if key in failing:
            raise ValueError("made up")
        await db.execute(text(
            "INSERT INTO %s (stable_game_key, pair_lo, pair_hi, processed_at) VALUES (:k, :lo, :hi, now()) "
            "ON CONFLICT (stable_game_key, pair_lo, pair_hi) DO UPDATE SET processed_at = now()" % GAMES[lane]),
            {"k": key, "lo": lo, "hi": hi})
        return "made_up", 0, 0, False

    async def round_of(sm, limit):
        asked.clear()
        await games_pass(sm, types.SimpleNamespace(ruleset=_RS(REVS[1])), limit)
        return list(asked)
    monkeypatch.setattr(mod, setting, _switched_on)
    monkeypatch.setattr(mod, visit, made_up)
    return round_of, failing


def test_the_time_of_a_failed_visit_is_kept_until_a_visit_ends_whatever_its_age(fresh):
    def kept(lane):
        binds = se.failed_games(lane)
        assert set(binds) == {"fk", "ft"} and len(binds["fk"]) == len(binds["ft"])
        return dict(zip(binds["fk"], binds["ft"]))
    now, day = datetime.now(timezone.utc), timedelta(days=1)
    assert kept("made up") == {}                            # a lane nobody has named before
    for n in range(3000):                                   # no cap by count
        se.visit_failed("made up", n)
    se.visit_failed("made up", "a", 1, 2), se.visit_failed("another", "a", 1, 2)
    assert len(kept("made up")) == 3001 and list(kept("another")) == ["a|1|2"]
    times = se._FAILED_GAMES["made up"]
    times["0"] = times["1"] = now - 400 * day               # as old as a slow queue makes it: it stands
    se.visit_failed("made up", 1)                           # it fails again: the time is the new visit's
    se.visit_ended("made up", 3), se.visit_ended("made up", "of no failed game")
    got = kept("made up")
    assert len(got) == 3000 and "3" not in got and got["0"] == now - 400 * day
    assert got["1"] >= now


@pytest.mark.parametrize("lane", LANES)
def test_a_failed_game_does_not_come_before_its_turn_when_the_queue_takes_long(live, pair, fresh, lane,  # noqa: F811
                                                                               monkeypatch):
    """The queue took more than a week to come round: a game whose visit ended nine days ago and one whose visit
    failed a day after it. The next pass takes the first of the two, the one behind it the other."""
    round_of, failing = _made_up_visits(monkeypatch, lane)

    async def go():
        sm = live.sm
        good, bad = await _first_games(sm, lane, pair.lo, pair.hi, 35)
        failing.add(bad)
        await round_of(sm, 100000)                          # every game of the lane has been visited now
        await _exec(sm, "UPDATE %s SET processed_at = now() - make_interval(days => 9) "
                        "WHERE stable_game_key = :k" % GAMES[lane], k=good)
        kept = se._FAILED_GAMES[lane]
        assert list(kept) == ["%s|%s|%s" % (bad, pair.lo, pair.hi)]
        kept[list(kept)[0]] = datetime.now(timezone.utc) - timedelta(days=8)
        return good, bad, await round_of(sm, 1), await round_of(sm, 1)
    good, bad, first, second = live.run(go())
    assert (first, second) == ([good], [bad])


@pytest.mark.parametrize("lane", LANES)
def test_a_failed_game_is_asked_again_within_the_promised_passes(live, pair, fresh, lane,  # noqa: F811
                                                                 monkeypatch):
    """Among games that never fail and never finish, more of them than a pass takes. The number of passes is the
    one failed_games promises: the games that wait for work, by those a pass takes, rounded up."""
    round_of, failing = _made_up_visits(monkeypatch, lane)

    async def go():
        sm = live.sm
        await round_of(sm, 100000)                          # every game there is has been visited now
        first, *others = await _first_games(sm, lane, pair.lo, pair.hi, 20, 4)
        failing.add(first)
        passes = -(-await _waiting(sm, lane) // 2)
        return first, others, await round_of(sm, 2), [await round_of(sm, 2) for _n in range(passes)]
    first, others, begun, later = live.run(go())
    assert begun == [first, others[0]] and len(later) >= 2
    assert first in [key for asked in later for key in asked]
    assert later[0] == others[1:]                           # and it does not come before its turn


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("more", (0, 2500))
def test_failing_games_do_not_keep_a_good_one_out(live, pair, fresh, lane, more, monkeypatch):  # noqa: F811
    """Five older games that fail every time, a pass of two, and one younger game that does not. All six are asked
    within the promised number of passes, also when `more` other games fail after each pass."""
    round_of, failing = _made_up_visits(monkeypatch, lane)

    async def go():
        sm = live.sm
        *bad, good = await _first_games(sm, lane, pair.lo, pair.hi, 30, 6)
        failing.update(bad)
        asked = []
        for _n in range(-(-await _waiting(sm, lane) // 2)):
            asked += await round_of(sm, 2)
            for i in range(more):
                se.visit_failed(lane, "another%d" % i, pair.lo, pair.hi)
        return good, asked
    good, asked = live.run(go())
    assert good in asked and failing <= set(asked), asked


@pytest.mark.parametrize("lane", LANES)
def test_a_restart_forgets_the_order_and_every_failed_game_is_asked_again(live, pair, fresh, lane,  # noqa: F811
                                                                          monkeypatch):
    """What a restart costs: the failing games fill the next pass once more, and only that one."""
    round_of, failing = _made_up_visits(monkeypatch, lane)

    async def go():
        sm = live.sm
        other, _mid, _room = await _game(sm, lane, pair.lo, pair.hi)
        failing.update(await _first_games(sm, lane, pair.lo, pair.hi, 40))
        out = [await round_of(sm, 2), await round_of(sm, 500)]
        fresh()                                             # the list as a new process has it
        return other, out + [await round_of(sm, 2), await round_of(sm, 1)]
    other, (before, behind, again, after) = live.run(go())
    assert set(before) == failing and set(behind[-2:]) == failing and other in behind
    assert again == before                                  # both asked again, none lost
    assert after and after[0] not in failing


@pytest.mark.parametrize("lane", LANES)
def test_a_held_game_row_costs_the_pass_one_game_in_its_own_time(live, pair, fresh, lane, monkeypatch):  # noqa: F811
    """Another session holds the row the visit locks first. The next game is judged, the held one is
    counted, and it is judged once its row is free."""
    monkeypatch.setattr(se, "JUDGING_LOCK_MS", 300)
    mod, setting, _visit, games_pass = PASS[lane]
    monkeypatch.setattr(mod, setting, _switched_on)
    lo, hi, table = pair.lo, pair.hi, GAMES[lane]

    async def go():
        sm = live.sm
        first, second = await _first_games(sm, lane, lo, hi, 50)
        await _exec(sm, "INSERT INTO %s (stable_game_key, pair_lo, pair_hi) VALUES (:k, :lo, :hi)" % table,
                    k=first, lo=lo, hi=hi)
        state = types.SimpleNamespace(ruleset=_RS(REVS[1]))
        got = await _while_held(sm, first, lambda: games_pass(sm, state, 2),
                                "SELECT 1 FROM %s WHERE stable_game_key = :i FOR UPDATE" % table)
        under = [[r["evaluated_rev"] for r in await _rows(
            sm, "SELECT evaluated_rev FROM %s WHERE stable_game_key = :k" % table, k=k)] for k in (first, second)]
        failed = se.failed_games(lane)["fk"]
        await _judge(sm, lane, first, lo, hi, _RS(REVS[1]))
        return got, under, failed == ["%s|%s|%s" % (first, lo, hi)]
    got, under, behind = live.run(go())
    assert got != "waits" and got["evaluated"] == 1, got
    assert sum(n for k, n in got.items() if k.startswith("error:")) == 1, got
    assert under == [[None], [REVS[1]]] and behind


@pytest.mark.parametrize("lane", LANES + ("card",))
def test_a_pass_filled_by_new_games_alone_says_so_and_no_other_does(live, pair, fresh, lane,  # noqa: F811
                                                                    monkeypatch, capsys):
    """Two new games fill a pass of two: one line, with the lane and the count. One new game and one visited before:
    none, and none for a pass that takes every game there is."""
    monkeypatch.setattr(cev, "_PARKED", dict(cev._PARKED))
    round_of, _failing = _made_up_visits(monkeypatch, lane)

    def said():
        return [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[REVIEW-QUEUE]")]

    async def go():
        sm = live.sm
        await _first_games(sm, lane, pair.lo, pair.hi, 90, 1)
        said()
        out = [(await round_of(sm, 100000), said())]                # every game there is has been visited now
        new = await _first_games(sm, lane, pair.lo, pair.hi, 80)
        out.append((await round_of(sm, 2), said()))
        one = await _first_games(sm, lane, pair.lo, pair.hi, 70, 1)
        out.append((await round_of(sm, 2), said()))
        return new, one, out
    new, one, ((_every, first), (filled, line), (mixed, none)) = live.run(go())
    assert first == []
    assert filled == new and line == [
        "[REVIEW-QUEUE] %s: this pass is filled by 2 new games alone, none visited before has a turn" % lane]
    assert len(mixed) == 2 and mixed[0] == one[0] and none == []


def test_a_card_game_whose_failure_cannot_be_recorded_does_not_keep_the_others_out(live, pair, fresh,  # noqa: F811
                                                                                   monkeypatch):
    """Another session holds the game row of the first card game, so its visit fails and the failure cannot be
    recorded on it either. The next pass begins with the other game. Once the row is free the first one is visited
    in its turn and nothing is remembered of it."""
    monkeypatch.setattr(se, "JUDGING_LOCK_MS", 300)
    monkeypatch.setattr(cev, "setting", _switched_on)
    monkeypatch.setattr(cev, "_PARKED", dict(cev._PARKED))
    asked = []
    monkeypatch.setattr(cev, "_VISIT_HOOK", asked.append)
    lo, hi = pair.lo, pair.hi

    async def go():
        sm = live.sm
        first, second = await _first_games(sm, "card", lo, hi, 60)
        await _exec(sm, "INSERT INTO card_games (stable_game_key, pair_lo, pair_hi) VALUES (:k, :lo, :hi)",
                    k=first, lo=lo, hi=hi)

        async def two():
            return [await cev.games_pass(sm, None, 1), await cev.games_pass(sm, None, 1)]
        got = await _while_held(sm, first, two, "SELECT 1 FROM card_games WHERE stable_game_key = :i FOR UPDATE")
        under, kept = list(asked), se.failed_games("card")["fk"]
        await cev.games_pass(sm, None, 500)
        return first, second, got, under, kept == ["%s|%s|%s" % (first, lo, hi)], asked[len(under):]
    first, second, got, under, remembered, later = live.run(go())
    assert got != "waits" and got[0].get("fault_unrecorded") == 1 and "fault_unrecorded" not in got[1], got
    assert under == [first, second] and remembered
    assert first in later and se.failed_games("card")["fk"] == []


@pytest.mark.parametrize("look", ["feed", "list", "marks"])
@pytest.mark.parametrize("held", [True, False], ids=["held", "free"])
def test_a_look_beside_the_flags_ends_in_its_own_time_and_leaves_no_limit_behind(live, monkeypatch, look,  # noqa: F811
                                                                                 held):
    """Another session holds a table the look reads. The flags come as they were read, and in both cases the
    transaction has the limits it had before. "marks": the list's look for beta versions."""
    monkeypatch.setattr(fn, "FN_LIST_MS" if look == "list" else "FN_FEED_MS", 300)     # each has a limit of its own
    flag = {"id": "made-up flag", "match_id": "made-up game", "flag_reason": "review",
            "flag_details": {"line": "made-up line"}, "p1_steam_id": "1", "p1_name": "One", "p2_steam_id": "2",
            "p2_name": "Two"}
    said = {"state": "gone", "words": "made-up words"}

    async def read(run, answer):
        await run("SELECT count(*) n FROM seat_evidence", {})
        return answer

    async def beta(run, _ids, _team_ids=()):
        return await read(run, {"made-up game": {"2"}})

    async def now(run, _ids, _rs, _today, shown=None):
        return await read(run, {"made-up flag": said})
    monkeypatch.setattr(fn._fn_ob, "ob_beta", beta)
    payload = {"id": flag["id"], "evidence_summary": "made-up text"}
    if look == "marks":                          # with no rule set the other look sends nothing
        payload = dict(flag, evidence_summary="made-up text", suspect_steam_ids=["2"])
    else:
        monkeypatch.setattr(fn, "fn_read", now)
    monkeypatch.setattr(fn, "_fn_flag_payload", lambda r: dict(payload))
    limits = text("SELECT current_setting('lock_timeout') lt, current_setting('statement_timeout') st")

    async def go():
        async with live.sm() as holder, live.sm() as db:
            before = tuple((await db.execute(limits)).one())
            if held:
                await holder.execute(text("LOCK TABLE seat_evidence IN ACCESS EXCLUSIVE MODE"))
            try:
                out = await asyncio.wait_for(
                    fn.fn_beta_feed(db, [flag]) if look == "feed" else fn.fn_admin_payloads(db, [flag], None), 20)
            finally:
                await holder.rollback()
            return out, before == tuple((await db.execute(limits)).one())
    (out,), as_before = live.run(go())
    if look == "feed":
        assert out == (flag if held else dict(flag, beta_words="Beta version, run by Two"))
    elif look == "marks":
        mark = {"who": "player", "words": "beta version, run by Two", "steam_ids": ["2"]}
        assert out == dict(payload, now=None, **({} if held else {"beta": mark}))
    else:
        assert (out["now"], out["evidence_summary"]) == (
            (None, "made-up text") if held else (said, "made-up words\nmade-up text"))
    assert as_before


PURGE = {"seat": (se, "setting", se.purge_pass),
         "identity": (ice, "ice_setting", ice.ice_purge_pass),
         "combat": (cbe, "setting", cbe.purge_pass),
         "card": (cev, "setting", cev.purge_pass)}


@pytest.mark.parametrize("lane", sorted(PURGE))
def test_a_purge_that_meets_a_held_row_ends_in_its_own_time_and_names_it(live, pair, lane, monkeypatch):  # noqa: F811
    """Nothing is raised, so the worker goes on to the next lane. It is told once that a purge failed, and the next purge
    removes what this one left."""
    monkeypatch.setitem(se._PURGES, "failed", False)
    monkeypatch.setattr(se, "JUDGING_LOCK_MS", 300)
    mod, setting, purge = PURGE[lane]
    monkeypatch.setattr(mod, setting, _switched_on)
    hold = "SELECT 1 FROM %s WHERE stable_game_key = :i FOR UPDATE" % TABLE[lane]

    async def go():
        sm = live.sm
        key, _mid, _room = await _game(sm, lane, pair.lo, pair.hi, both=False)
        await _exec(sm, "UPDATE %s SET received_at = now() - make_interval(days => 130) WHERE stable_game_key = :k"
                    % TABLE[lane], k=key)

        async def left():
            return [r["lists_purged_at"] for r in await _rows(
                sm, "SELECT lists_purged_at FROM %s WHERE stable_game_key = :k" % TABLE[lane], k=key)]
        held = await _while_held(sm, key, lambda: purge(sm), hold)
        told = [se.purges_failed(), se.purges_failed()]
        return held, told, await left(), await purge(sm), await left()
    held, told, during, free, after = live.run(go())
    assert set(held) == {"error"} and held["error"].endswith(" 55P03") and during == [None], held
    assert told == [True, False] and se.purges_failed() is False
    assert free["lists"] >= 1 and "error" not in free and after == [], free


class _DayRS(_RS):
    """A rule set with one day rule, whose statement finds nothing."""
    def __init__(self, rev, rule):
        super().__init__(rev, [rule])
        self.sitting_rules = [rule]

    def sitting_statement(self, _rule, _name):
        return "SELECT 1 AS n WHERE CAST(:days_back AS int) < 0", {}

    def sitting_items(self, _rule, _rows):
        return []


def test_a_held_finding_of_a_day_costs_the_pass_one_rule(live, pair, monkeypatch):  # noqa: F811
    monkeypatch.setattr(se, "JUDGING_LOCK_MS", 300)
    monkeypatch.setitem(se._SITTINGS_RAN, "at", None)
    rule = types.SimpleNamespace(id="r478d001", scope="sitting", effect="flag",
                                 sitting=(types.SimpleNamespace(name="sitting.made_up"), {"window_days": 7}))
    lo, hi = pair.lo, pair.hi
    dedup = "%s|%s|%s" % (lo, hi, datetime.now(timezone.utc).date().isoformat())

    async def on(*_a, **_k):
        return "1"
    monkeypatch.setattr(se, "setting", on)

    async def row(sm):
        return (await _rows(sm, "SELECT id, unfound_at FROM seat_evidence_findings WHERE rule_id = :r", r=rule.id))[0]

    async def go():
        sm = live.sm
        await _by_hand(sm, "seat", lo, hi, rule.id, REVS[0], scope="sitting", dedup=dedup)
        state = types.SimpleNamespace(ruleset=_DayRS(REVS[1], rule))
        got = await _while_held(sm, (await row(sm))["id"], lambda: se.sitting_pass(sm, state))
        held = await row(sm)
        return got, held["unfound_at"], await se.sitting_pass(sm, state), (await row(sm))["unfound_at"]
    got, unmarked, after, marked = live.run(go())
    assert got != "waits" and (got["evaluated"], got["rule_errors"]) == (0, 1), got
    assert unmarked is None
    assert (after["evaluated"], after["rule_errors"]) == (1, 0) and marked is not None


# a compiled day rule's three parts: its operator, the arguments (no population filter), what they refer to
MADE_UP_DAYS = (types.SimpleNamespace(name="sitting.made_up"), {"window_days": 7, "filters": ()}, {})


class _SlowDayRS(_DayRS):
    """The day rule finds the game day `new`. With its level open the same statement takes `wait` seconds, and it could
    judge both players of the game day `old` too."""
    def __init__(self, rev, rule, old, new, mid):
        super().__init__(rev, rule)
        self.old, self.new, self.mid, self.wait = old, new, mid, 5.0

    def sitting_statement(self, _rule, _name):
        return ("SELECT CAST(:level AS int) AS n, pg_sleep(CAST(:level AS int) * CAST(:wait AS float)) AS s "
                "WHERE CAST(:days_back AS int) >= 0"), {"level": 0, "wait": self.wait}

    def sitting_items(self, _rule, rows):
        new = (self.new, self.mid, [{"n": 1, "subject_is_lo": True}])
        old = (self.old, self.mid, [{"n": 1, "subject_is_lo": True}, {"n": 1, "subject_is_lo": False}])
        return [new, old] if rows[0]["n"] else [new]


def test_a_second_reading_that_is_too_slow_costs_no_finding_of_a_day(live, pair, monkeypatch):  # noqa: F811
    """The rule's new finding is stored and posted, and the older one is marked without a rule set: nobody can say that
    the check finds nothing there. When the reading is done in time, the mark names the rule set, and a later reading
    that is too slow again leaves that mark as it is."""
    monkeypatch.setattr(se, "JUDGING_STATEMENT_MS", 1000)
    monkeypatch.setitem(se._SITTINGS_RAN, "at", None)
    monkeypatch.setitem(se.LEVELS_OPEN, "sitting.made_up", {"level": 1})
    rule = types.SimpleNamespace(id="r478d002", scope="sitting", effect="flag", post=True, post_since=None,
                                 sitting=MADE_UP_DAYS)
    lo, hi = pair.lo, pair.hi
    today = datetime.now(timezone.utc).date()
    old, new = ("%s|%s|%s" % (lo, hi, (today - timedelta(days=n)).isoformat()) for n in (2, 1))

    async def on(*_a, **_k):
        return "1"
    monkeypatch.setattr(se, "setting", on)

    async def go():
        sm = live.sm
        _fid, mid = await _by_hand(sm, "seat", lo, hi, rule.id, REVS[0], scope="sitting", dedup=old)
        rs, out = _SlowDayRS(REVS[1], rule, old, new, mid), []
        for wait in (5.0, 0.0, 5.0):
            rs.wait = wait
            stats = await se.sitting_pass(sm, types.SimpleNamespace(ruleset=rs))
            rows = await _rows(sm, "SELECT dedup_key, rules_rev, unfound_rev, unfound_at, flag_id "
                                   "FROM seat_evidence_findings WHERE rule_id = :r", r=rule.id)
            out.append((stats, {r["dedup_key"]: r for r in rows}))
        return out
    (slow, first), (fast, second), (again, third) = live.run(go())
    assert (slow["evaluated"], slow["fired"], slow["rule_errors"]) == (1, 1, 1), slow
    assert first[new]["rules_rev"] == REVS[1] and first[new]["unfound_at"] is None
    assert first[new]["flag_id"] is not None
    assert first[old]["unfound_at"] is not None and first[old]["unfound_rev"] is None
    assert (fast["evaluated"], fast["fired"], fast["rule_errors"]) == (1, 1, 0), fast
    assert (second[old]["rules_rev"], second[old]["unfound_rev"]) == (REVS[0], REVS[1])
    assert (again["evaluated"], again["fired"], again["rule_errors"]) == (1, 1, 1), again
    assert third[old] == second[old]


def test_a_first_reading_that_is_too_slow_costs_the_pass_one_rule(live, monkeypatch):  # noqa: F811
    """The rule whose reading runs into the limit is counted, and the one after it is judged."""
    monkeypatch.setattr(se, "FIRST_READING_MS", 1000)
    monkeypatch.setitem(se._SITTINGS_RAN, "at", None)
    monkeypatch.setattr(se, "setting", _switched_on)
    slow, quick = (types.SimpleNamespace(id="r478d00%d" % n, scope="sitting", effect="flag", post=False,
                                         sitting=(types.SimpleNamespace(name="sitting.made_up"), {"window_days": 7}))
                   for n in (4, 5))

    class Slow(_DayRS):
        def sitting_statement(self, rule, _name):
            return ("SELECT pg_sleep(CAST(:wait AS float)) AS s WHERE CAST(:days_back AS int) >= 0",
                    {"wait": 5.0 if rule is slow else 0.0})
    rs = Slow(REVS[1], slow)
    rs.sitting_rules = [slow, quick]
    got = live.run(se.sitting_pass(live.sm, types.SimpleNamespace(ruleset=rs)))
    assert (got["evaluated"], got["rule_errors"]) == (1, 1), got


def test_a_reading_that_is_too_slow_leaves_a_mark_with_both_answers_as_it_is(live, pair, monkeypatch):  # noqa: F811
    """The rule set that wrote a day's finding judges the day and does not find it, then another one does the same: the
    mark holds both answers. A later reading of that other one is too slow: the mark stands, and the page goes on
    saying what it said."""
    monkeypatch.setattr(se, "JUDGING_STATEMENT_MS", 1000)
    monkeypatch.setitem(se._SITTINGS_RAN, "at", None)
    monkeypatch.setitem(se.LEVELS_OPEN, "sitting.made_up", {"level": 1})
    rule = types.SimpleNamespace(id="r478d004", scope="sitting", effect="flag", post=True, post_since=None,
                                 sitting=MADE_UP_DAYS)
    lo, hi = pair.lo, pair.hi
    today = datetime.now(timezone.utc).date()
    old, new = ("%s|%s|%s" % (lo, hi, (today - timedelta(days=n)).isoformat()) for n in (2, 1))

    async def on(*_a, **_k):
        return "1"
    monkeypatch.setattr(se, "setting", on)

    async def go():
        sm, out = live.sm, []
        fid, mid = await _by_hand(sm, "seat", lo, hi, rule.id, REVS[0], scope="sitting", dedup=old)
        for rev, wait in ((REVS[0], 0.0), (REVS[1], 0.0), (REVS[1], 5.0)):
            rs = _SlowDayRS(rev, rule, old, new, mid)
            rs.wait = wait
            stats = await se.sitting_pass(sm, types.SimpleNamespace(ruleset=rs))
            (f,) = await _rows(sm, "SELECT unfound_rev, unfound_at FROM seat_evidence_findings "
                                   "WHERE flag_id = :f", f=fid)
            out.append((stats["evaluated"], stats["rule_errors"], f, await _said(sm, fid, rs)))
        return out
    (e1, r1, f1, s1), (e2, r2, f2, s2), (e3, r3, f3, s3) = live.run(go())
    assert (e1, r1, e2, r2, e3, r3) == (1, 0, 1, 0, 1, 1)              # control: the last reading failed
    assert (f1["unfound_rev"], f2["unfound_rev"]) == (REVS[0], REVS[1] + se.UNFOUND_OWN)
    assert f3 == f2 and (s1, s2, s3) == ("not_found",) * 3


def test_a_second_reading_that_failed_is_not_tried_again_in_the_same_run(live, pair, monkeypatch):  # noqa: F811
    """Two things ask for the reading: the day found again names one player and its stored finding names the other, and
    an older flagged day is not found. The first asking fails, and that answer stands for both: the other player's item
    is kept, and the older day is marked without a rule set."""
    monkeypatch.setattr(se, "JUDGING_STATEMENT_MS", 1000)
    monkeypatch.setitem(se._SITTINGS_RAN, "at", None)
    monkeypatch.setitem(se.LEVELS_OPEN, "sitting.made_up", {"level": 1})
    rule = types.SimpleNamespace(id="r478d003", scope="sitting", effect="flag", post=False, sitting=MADE_UP_DAYS)
    lo, hi = pair.lo, pair.hi
    today = datetime.now(timezone.utc).date()
    old, new = ("%s|%s|%s" % (lo, hi, (today - timedelta(days=n)).isoformat()) for n in (2, 1))
    asked = []

    class Counted(_SlowDayRS):
        def sitting_statement(self, *a):
            asked.append(a)
            return super().sitting_statement(*a)

    async def on(*_a, **_k):
        return "1"
    monkeypatch.setattr(se, "setting", on)

    async def go():
        sm = live.sm
        _fid, mid = await _by_hand(sm, "seat", lo, hi, rule.id, REVS[0], scope="sitting", dedup=old)
        await _by_hand(sm, "seat", lo, hi, rule.id, REVS[1], scope="sitting", dedup=new,
                       evidence='{"items": [{"n": 1, "subject_is_lo": false}]}')
        stats = await se.sitting_pass(sm, types.SimpleNamespace(ruleset=Counted(REVS[1], rule, old, new, mid)))
        rows = await _rows(sm, "SELECT dedup_key, details, unfound_rev, unfound_at FROM seat_evidence_findings "
                               "WHERE rule_id = :r", r=rule.id)
        return stats, {r["dedup_key"]: r for r in rows}
    stats, got = live.run(go())
    assert len(asked) == 2                                    # the rule's own reading, and one with the levels open
    assert (stats["evaluated"], stats["fired"], stats["rule_errors"]) == (1, 1, 1), stats
    assert [i["subject_is_lo"] for i in se._jsonv(got[new]["details"])["items"]] == [True, False]
    assert got[new]["unfound_at"] is None
    assert got[old]["unfound_at"] is not None and got[old]["unfound_rev"] is None


# -- the migration -------------------------------------------------------------------------------

COLUMNS = ("SELECT attname, format_type(atttypid, atttypmod), attnotnull, atthasdef FROM pg_attribute "
           "WHERE attrelid = to_regclass('seat_evidence_findings') AND attname IN ('unfound_at', 'unfound_rev') "
           "AND NOT attisdropped ORDER BY attname")
INDEX = ("SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
         "AND indexname = 'ix_seat_evidence_findings_flag'")


def test_478_runs_twice_rolls_back_and_the_api_works_without_its_columns(live, pair):  # noqa: F811
    """Last in the file: it takes the columns away and puts them back."""
    lo, hi, rid = pair.lo, pair.hi, RULES["seat"][0].id

    async def shape(conn):
        return ([tuple(r) for r in await conn.fetch(COLUMNS)], await conn.fetchval(INDEX))

    async def flagged_then_not(sm):
        key, _mid, _room = await _game(sm, "seat", lo, hi)
        rs = _RS(REVS[0])
        rs.fire = [(rid, 1)]
        await _judge(sm, "seat", key, lo, hi, rs)
        fid = (await _rows(sm, "SELECT flag_id FROM seat_evidence_findings WHERE dedup_key = :k",
                           k=_dedup("seat", key, lo, hi)))[0]["flag_id"]
        rs = _RS(REVS[1])
        await _judge(sm, "seat", key, lo, hi, rs)
        return key, fid, rs

    async def go():
        sm, conn = live.sm, live.case.conn
        key, _fid, _rs = await flagged_then_not(sm)
        mark = await _finding(sm, _dedup("seat", key, lo, hi), rid)
        one = await shape(conn)
        await conn.execute(fuf.read())
        two = await shape(conn)
        kept = await _finding(sm, _dedup("seat", key, lo, hi), rid)
        await conn.execute(fuf.read(fuf.ROLLBACK_NAME))
        await conn.execute(fuf.read(fuf.ROLLBACK_NAME))
        gone = await shape(conn)
        try:
            _key, fid, rs = await flagged_then_not(sm)      # judging and reading on the older table
            older = await _said(sm, fid, rs)
        finally:
            await conn.execute(fuf.read())
        return mark, kept, one, two, gone, older, await shape(conn), await _said(sm, fid, rs)
    mark, kept, one, two, gone, older, again, after = live.run(go())
    assert mark["unfound_rev"] == REVS[1] and kept == mark                  # the second run moves no mark
    assert one[0] == [("unfound_at", "timestamp with time zone", False, False),
                      ("unfound_rev", "character varying(16)", False, False)]
    assert one[1].endswith("USING btree (flag_id) WHERE (flag_id IS NOT NULL)")
    assert two == one and again == one and gone == ([], None)
    assert older is None                                                    # nothing is said without the columns
    assert after == "no_answer"                                             # and the lost mark is not made up
