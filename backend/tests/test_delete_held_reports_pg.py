"""Item 43 (DELETE-HELD-REPORTS-1) on live PostgreSQL: after an account is
deleted, no admin output of a held match report shows its Steam id or the
name the report carried, and the janitor's pass (main._quarantine_scrub_pass)
rewrites the stored body within one pass, keyed on the deletion ledger alone.

The cases run in cf_pg's pooled case schemas through cf_asm.Env, with
MATCH_HMAC_SECRET set (the deletion route and the ledger need it), so every
report here is signed. A held row is made by the report route itself: a
signed report of a lobby that was closed is captured (lobby_completed).

QAPPLY_TEST_PG_DSN or CF_TEST_PG_DSN names the database; with neither every
case FAILS by name; DHR_TEST_PG_OPTOUT=1 waives them deliberately.

Ids are fixture values (cf_asm.STEAM_BASE); names are invented tokens. Each
check's mutant and red line are in the lane's MUTANTS.md.
"""
import asyncio
import hashlib
import hmac
import json
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_asm  # noqa: E402
import cf_pg  # noqa: E402
import main  # noqa: E402
import schemas  # noqa: E402

_DSN = (os.environ.get("QAPPLY_TEST_PG_DSN") or "").replace("postgresql+asyncpg://", "postgresql://")
if _DSN and not cf_pg.DSN:
    cf_pg.DSN = _DSN
_DSN = _DSN or cf_pg.DSN
OPTOUT_VAR = "DHR_TEST_PG_OPTOUT"

ADMIN = str(cf_asm.STEAM_BASE + 999_943)
ADMIN_SECRET = "dhr-admin-key-for-tests"
MSECRET = "dhr-match-secret-for-tests"
IKEY = "dhr-internal-key-for-tests"
T = main._QAPPLY_TEXTS


def _require_live_pg():
    if _DSN and cf_pg._asyncpg is not None:
        return
    if os.environ.get(OPTOUT_VAR) == "1":
        pytest.skip("no database and %s=1: the live cases are waived." % OPTOUT_VAR)
    pytest.fail("QAPPLY_TEST_PG_DSN / CF_TEST_PG_DSN is unset (or asyncpg is missing), so no item 43 "
                "live case ran; set %s=1 to waive them deliberately." % OPTOUT_VAR)


def run_env(monkeypatch, body):
    _require_live_pg()

    async def go():
        async with cf_pg.case("dhr") as (c, sm):
            env = cf_asm.Env(c, sm, monkeypatch)
            try:
                monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", ADMIN_SECRET)
                monkeypatch.setattr(main, "MATCH_HMAC_SECRET", MSECRET)
                monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
                monkeypatch.setenv("API_SECRET_KEY", IKEY)
                await env.conn.execute("INSERT INTO admin_users (steam_id) VALUES ($1)"
                                       " ON CONFLICT DO NOTHING", ADMIN)
                await body(env)
            finally:
                env.close()
    asyncio.run(go())


def asig(action, target):
    return hmac.new(ADMIN_SECRET.encode(), main._admin_canonical(ADMIN, action, target).encode(),
                    hashlib.sha256).hexdigest()


def token(lob, k):
    return "Qzxv%dDhrTok%s" % (k, str(lob.lid).replace("-", "")[:6])


# -- fixtures -----------------------------------------------------------------------------------------

async def signed(env, lob, g, results, *, plant=None):
    """Report game g of `lob` signed with MSECRET (v2). Every entry carries
    its token as its name; `plant` (an entry index) also puts that entry's
    id and token in every other string place the schema gives."""
    rep = await env.report_req(lob, g, results)
    for k, p in enumerate(rep.players):
        p.display_name = token(lob, k)
    if plant is not None:
        sid, tok = rep.players[plant].steam_id, token(lob, plant)
        both = "%s %s" % (tok, sid)
        p = rep.players[plant]
        p.kill_timeline = p.damage_dealt_timeline = both
        p.end_stats = tok
        p.cards = [schemas.CardPick(card_name=tok, pick_order=1, round_number=1)]
        p.card_offers = [schemas.CardOfferEntry(card_name=tok, round_number=1)]
        p.telemetry = schemas.TeamPlayerTelemetry(fps_timeline=both, ping_timeline=both, hit_timeline=both,
                                                  block_timeline=both, damage_dealt_timeline=both)
        rep.timeline = "%s left at 12s" % both
        rep.game_version = both[:32]
    rep.hmac_signature = hmac.new(MSECRET.encode(), main._ffa_hmac_canonical(rep, True).encode(),
                                  hashlib.sha256).hexdigest()
    return await env.submit(rep)


def results_with_winner(lob, w):
    """The QAPPLY suite's four results, rotated so entry w wins."""
    nums = [(5, 10), (3, 7), (2, 5), (1, 2)]
    n = len(lob.sids)
    return {lob.sids[(w + k) % n]: nums[k] for k in range(n)}


async def held(env, *, w=1, plant=1, unexpected=True):
    """A lobby of four with game 1 recorded, closed, and game 2 held. The
    winner (also the reporter) is entry w; entry `plant` carries its id and
    token everywhere, plus one unexpected nested and one unexpected top place."""
    lob = await env.lobby(4, gated=False, ranked=True)
    a = await signed(env, lob, 1, results_with_winner(lob, w))
    assert a.status == 200, ("fixture: game 1 recorded", a)
    await env.conn.execute("UPDATE ffa_lobbies SET status = 'completed' WHERE id = $1", lob.lid)
    a = await signed(env, lob, 2, results_with_winner(lob, w), plant=plant)
    assert a.status != 200, ("fixture: game 2 held", a)
    qid = await env.conn.fetchval(
        "SELECT id FROM match_report_quarantine WHERE group_id = $1 AND status = 'pending'", lob.lid)
    assert qid is not None, ("fixture: held row", a)
    if unexpected and plant is not None:
        sid, tok = lob.sids[plant], token(lob, plant)
        await env.conn.execute(
            "UPDATE match_report_quarantine SET payload = jsonb_set(payload || jsonb_build_object("
            "'x_unexpected', jsonb_build_object('deep', jsonb_build_array($2::text, $3::text))),"
            " ARRAY['players', $4::text, 'x_note'], jsonb_build_object('nested', $2::text))"
            " WHERE id = $1", qid, tok, sid, str(plant))
    return lob, str(qid)


async def snap(env, qid):
    r = await env.conn.fetchrow(
        "SELECT (to_jsonb(q) - 'payload')::text AS rest, q.payload::text AS body"
        "  FROM match_report_quarantine q WHERE q.id = $1", uuid.UUID(qid))
    return r["rest"], r["body"]


async def delete(env, sid):
    sig = hmac.new(MSECRET.encode(), ("delete:%s" % sid).encode(), hashlib.sha256).hexdigest()

    async def go():
        async with env.sm() as db:
            return await main.delete_player_data(sid, cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
    a = await env._call(go)
    assert a.status == 200 and a.body["status"] == "anonymized", a
    assert await env.conn.fetchval("SELECT COUNT(*) FROM deleted_steam_ids") >= 1


async def scrub(env):
    """One pass, on the lane database: the pass opens its own session
    through database.async_session, as the janitor's loop does."""
    import database
    saved = database.async_session
    database.async_session = env.sm
    try:
        return await main._quarantine_scrub_pass()
    finally:
        database.async_session = saved


async def outputs(env, lob):
    """The digest feed, the triage view of the lobby and the Admin list, as
    one JSON text."""
    async def d1():
        async with env.sm() as db:
            return await main.internal_quarantine_digest(hw=None, after_at=None, after_id=None,
                                                         x_internal_key=IKEY, db=db)

    async def v2():
        target = "triage:ffa:%s" % lob.lid
        async with env.sm() as db:
            return await main.admin_quarantine_triage_group("ffa", uuid.UUID(str(lob.lid)), admin_steam_id=ADMIN,
                                                            hmac_signature=asig("quarantine", target), db=db)

    async def lst():
        async with env.sm() as db:
            return await main.admin_list_quarantine(admin_steam_id=ADMIN, hmac_signature=asig("quarantine", "list"),
                                                    db=db)
    out = {}
    for name, fn in (("digest", d1), ("triage", v2), ("list", lst)):
        a = await env._call(fn)
        assert a.status == 200, (name, a)
        out[name] = json.dumps(a.body, default=str)
    return out


async def act(env, kind, qid):
    word = {"accept": "quarantine_action", "credit": "quarantine_credit", "discard": "quarantine_action"}[kind]
    req = main._AdminQuarantineReq(admin_steam_id=ADMIN, hmac_signature=asig(word, qid))
    fn = {"accept": main.admin_accept_quarantine, "credit": main.admin_credit_quarantine,
          "discard": main.admin_discard_quarantine}[kind]

    async def go():
        async with env.sm() as db:
            return await fn(qid, req, db)
    return await env._call(go)


async def verdict(env, qid):
    async def go():
        async with env.sm() as db:
            return await main.admin_list_quarantine(admin_steam_id=ADMIN, hmac_signature=asig("quarantine", "list"),
                                                    db=db)
    a = await env._call(go)
    return {r["id"]: r for r in a.body["reports"]}[qid]["accept_blocked_reason"]


# -- R3.1 the property, and R3.2 the outputs before the pass -----------------------------------------

def test_r1_r2_outputs_hide_at_once_and_one_pass_removes_the_id_and_name(monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        gone_sid, gone_tok = lob.sids[1], token(lob, 1)
        rest0, body0 = await snap(env, qid)
        assert gone_sid in body0 and gone_tok in body0
        # before the deletion the triage view shows the id (the R1 mutants' premise)
        assert gone_sid in (await outputs(env, lob))["triage"]
        await delete(env, gone_sid)
        # tombstone committed, payload untouched: no output shows either
        rest1, body1 = await snap(env, qid)
        assert body1 == body0
        for name, txt in (await outputs(env, lob)).items():
            assert gone_sid not in txt, ("%s shows the deleted account's id" % name)
            assert gone_tok not in txt, ("%s shows the name the report carried" % name)
        res = await scrub(env)
        assert res["rows"] == 1 and res["entries"] == 1, res
        rest2, body2 = await snap(env, qid)
        assert gone_sid not in body2, "the stored body still holds the deleted account's id"
        assert gone_tok not in body2, "the stored body still holds the name the report carried"
        for k in (0, 2, 3):
            assert lob.sids[k] in body2 and token(lob, k) in body2, k
        assert rest2 == rest1 == rest0, "a column other than payload changed"
        b0, b2 = json.loads(body0), json.loads(body2)
        for k in range(4):
            for f in ("rounds_won", "points_total", "kills", "slot"):
                assert b0["players"][k][f] == b2["players"][k][f]
        for name, txt in (await outputs(env, lob)).items():
            assert gone_sid not in txt and gone_tok not in txt, name
        # a second pass finds nothing
        assert (await scrub(env))["rows"] == 0
    run_env(monkeypatch, body)


# -- R3.3 the control of the key ------------------------------------------------------------------

def test_r3_a_live_account_and_an_absent_untombstoned_id_stay_byte_identical(monkeypatch):
    async def body(env):
        lob_live, q_live = await held(env)
        lob_gone, q_gone = await held(env)
        absent = str(cf_asm.STEAM_BASE + 943_943)         # no players row, no tombstone
        _r, b = await snap(env, q_gone)
        q_absent = await env.conn.fetchval(
            "INSERT INTO match_report_quarantine (mode, reason, http_status, payload)"
            " VALUES ('ffa', 'lobby_completed', 409, $1::jsonb) RETURNING id",
            b.replace(lob_gone.sids[1], absent))
        q_absent = str(q_absent)
        assert await env.conn.fetchval("SELECT COUNT(*) FROM players WHERE steam_id = $1", absent) == 0
        before = {q: await snap(env, q) for q in (q_live, q_absent)}
        await delete(env, lob_gone.sids[1])
        res = await scrub(env)
        assert res["rows"] == 1, res
        for q in (q_live, q_absent):
            assert await snap(env, q) == before[q], ("rewritten without a tombstone", q)
        assert lob_gone.sids[1] not in (await snap(env, q_gone))[1]
    run_env(monkeypatch, body)


# -- R3.4 a locked row ----------------------------------------------------------------------------

def test_r4_a_row_another_transaction_holds_is_skipped_and_rewritten_by_the_next_pass(monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        await delete(env, lob.sids[1])
        tr = env.conn.transaction()
        await tr.start()
        try:
            await env.conn.execute("SELECT 1 FROM match_report_quarantine WHERE id = $1 FOR UPDATE",
                                   uuid.UUID(qid))
            res = await asyncio.wait_for(scrub(env), 30)
            assert res["rows"] == 0 and res["deleted"] == 1, res
        finally:
            await tr.rollback()
        assert lob.sids[1] in (await snap(env, qid))[1]
        assert (await scrub(env))["rows"] == 1
        assert lob.sids[1] not in (await snap(env, qid))[1]
    run_env(monkeypatch, body)


# -- R3.5 the words before and after a rewrite, and Discard after it ------------------------------

@pytest.mark.parametrize("banned", [False, True])
def test_r5_verdict_and_refusals_read_the_same_words_before_and_after_and_discard_works(banned, monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        gone = lob.sids[1]
        if banned:
            await env.conn.execute(
                "INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, expires_at)"
                " VALUES ($1, 'fixture', $2, NOW() + INTERVAL '30 days')", gone, ADMIN)
        await delete(env, gone)
        words = []
        for _ in range(2):
            v = await verdict(env, qid)
            acc, cre = await act(env, "accept", qid), await act(env, "credit", qid)
            words.append((v, acc.status, acc.body, cre.status, cre.body))
            if len(words) == 1:
                assert (await scrub(env))["rows"] == 1
        assert words[0] == words[1], words
        assert words[0][0] == T["account"] and words[0][2] == T["account"] and words[0][4] == T["account"], words
        d = await act(env, "discard", qid)
        assert d.status == 200 and d.body == {"status": "discarded"}, d
    run_env(monkeypatch, body)


# -- R3 marker distinct per entry --------------------------------------------------------------------

def test_r6_two_deleted_participants_of_one_report_get_distinct_markers(monkeypatch):
    async def body(env):
        lob, qid = await held(env, unexpected=False)
        await delete(env, lob.sids[1])
        await delete(env, lob.sids[2])
        assert (await scrub(env))["entries"] == 2
        ent = json.loads((await snap(env, qid))[1])["players"]
        m1, m2 = ent[1]["steam_id"], ent[2]["steam_id"]
        assert main._qscrub_is_marker(m1) and main._qscrub_is_marker(m2) and m1 != m2, (m1, m2)
        assert ent[1]["display_name"] == ent[2]["display_name"] == main.QSCRUB_DELETED_NAME
    run_env(monkeypatch, body)
