"""Item 43 (DELETE-HELD-REPORTS-1) on live PostgreSQL: after an account is
deleted, no output of a held match report shows its Steam id or the name the
report carried, Accept and Credit refuse it with one sentence before and
after the rewrite, and the janitor's walk (main._quarantine_scrub_pass)
rewrites the stored row and stamps the deletion only after a whole walk.

The cases run in cf_pg's pooled case schemas through cf_asm.Env, with
MATCH_HMAC_SECRET set (the deletion route needs it), so every report here
is signed. A held row is made by the report route itself: a signed report
of a lobby that was closed is captured (lobby_completed). The filing case
is in test_delete_held_reports_filing_pg.py (test_qdig_pg's harness).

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
import time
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
BAD_LEDGER = "SELECT steam_id_hash FROM dhr_no_such_ledger WHERE steam_id_hash = ANY(CAST(:hashes AS text[]))"
KEY_X = "SELECT pg_advisory_xact_lock(hashtext(CAST($1 AS text)))"
KEY_S = "SELECT pg_advisory_xact_lock_shared(hashtext(CAST($1 AS text)))"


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
                monkeypatch.setattr(main, "_QSCRUB_WALK", {"cursor": None, "owed": None, "clean": True,
                                                           "rows": 0, "entries": 0})
                monkeypatch.setattr(main, "_QSCRUB_HEALTH", {"owed": -1, "oldest_s": -1, "unable": "not run"})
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
        p.cards = [schemas.CardPick(card_name=tok, pick_order=1, round_number=1)]
        p.card_offers = [schemas.CardOfferEntry(card_name=tok, round_number=1)]
        p.telemetry = schemas.TeamPlayerTelemetry(fps_timeline=both, ping_timeline=both, hit_timeline=both,
                                                  block_timeline=both, damage_dealt_timeline=both)
        rep.timeline = "%s left at 12s" % both
        rep.game_version = both[:32]
    rep.hmac_signature = hmac.new(MSECRET.encode(), main._ffa_hmac_canonical(rep, True).encode(),
                                  hashlib.sha256).hexdigest()
    return await env.submit(rep), rep


def results_with_winner(lob, w):
    """The QAPPLY suite's four results, rotated so entry w wins."""
    nums = [(5, 10), (3, 7), (2, 5), (1, 2)]
    n = len(lob.sids)
    return {lob.sids[(w + k) % n]: nums[k] for k in range(n)}


async def held(env, *, w=1, plant=1, unexpected=True, keep_rep=False):
    """A lobby of four with game 1 recorded, closed, and game 2 held. The
    winner (also the reporter) is entry w; entry `plant` carries its id and
    token everywhere, plus one unexpected nested and one unexpected top place."""
    lob = await env.lobby(4, gated=False, ranked=True)
    a, _r = await signed(env, lob, 1, results_with_winner(lob, w))
    assert a.status == 200, ("fixture: game 1 recorded", a)
    await env.conn.execute("UPDATE ffa_lobbies SET status = 'completed' WHERE id = $1", lob.lid)
    a, rep = await signed(env, lob, 2, results_with_winner(lob, w), plant=plant)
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
    if keep_rep:
        return lob, str(qid), rep
    return lob, str(qid)


async def snap(env, qid):
    """(the row's other columns, payload, review_note, scrub_record) as text."""
    r = await env.conn.fetchrow(
        "SELECT (to_jsonb(q) - 'payload' - 'review_note' - 'scrub_record' - 'scrub_seen')::text AS rest, q.payload::text AS body,"
        " q.review_note AS note, q.scrub_record::text AS rec"
        "  FROM match_report_quarantine q WHERE q.id = $1", uuid.UUID(qid))
    return r["rest"], r["body"], r["note"], r["rec"]


async def whole(env, qid):
    """The whole row but the walk's own mark (scrub_seen), which says that a walk left it as it was."""
    return await env.conn.fetchval("SELECT (to_jsonb(q) - 'scrub_seen')::text FROM match_report_quarantine q WHERE id = $1",
                                   uuid.UUID(qid))


async def delete(env, sid):
    sig = hmac.new(MSECRET.encode(), ("delete:%s" % sid).encode(), hashlib.sha256).hexdigest()

    async def go():
        async with env.sm() as db:
            return await main.delete_player_data(sid, cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
    a = await env._call(go)
    assert a.status == 200 and a.body["status"] == "anonymized", a
    assert await env.conn.fetchval("SELECT COUNT(*) FROM deleted_steam_ids") >= 1


async def stamped(env, sid):
    return await env.conn.fetchval("SELECT held_rewritten_at FROM deleted_steam_ids WHERE steam_id_hash = $1",
                                   main._hash_steam_id(sid))


async def _with_session(env, fn):
    import database
    saved = database.async_session
    database.async_session = env.sm
    try:
        return await fn()
    finally:
        database.async_session = saved


async def scrub(env):
    """One pass, on the lane database: the pass opens its own session
    through database.async_session, as the janitor's loop does."""
    return await _with_session(env, main._quarantine_scrub_pass)


async def arm(env):
    return await _with_session(env, main._quarantine_scrub_arm)


async def act(env, kind, qid):
    word = {"accept": "quarantine_action", "credit": "quarantine_credit", "discard": "quarantine_action"}[kind]
    req = main._AdminQuarantineReq(admin_steam_id=ADMIN, hmac_signature=asig(word, qid))
    fn = {"accept": main.admin_accept_quarantine, "credit": main.admin_credit_quarantine,
          "discard": main.admin_discard_quarantine}[kind]

    async def go():
        async with env.sm() as db:
            return await fn(qid, req, db)
    return await env._call(go)


async def outputs(env, lob, qid=None):
    """The digest feed, the triage view of the lobby, the Admin list and
    (with qid) Credit's and Accept's answers, each as one JSON text."""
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
    if qid is not None:
        for kind in ("credit", "accept"):
            a = await act(env, kind, qid)
            out[kind] = json.dumps([a.status, a.body], default=str)
    return out


def assert_hidden(out, secrets, where=""):
    """No output's whole text holds any of `secrets`, case-folded."""
    for name, txt in out.items():
        low = txt.casefold()
        for s in secrets:
            assert s.casefold() not in low, ("%s%s shows a deleted participant's text" % (where, name), s)


def _comparable(out):
    """The outputs as compared before and after a rewrite, each decoded. The
    fields that read the clock are dropped: the digest's high-water mark
    (hw), and triage's ages (oldest_age_s, each capture's pt5.age_s);
    everything else is compared whole."""
    o = {k: json.loads(v) for k, v in out.items()}
    if isinstance(o.get("digest"), dict):
        o["digest"].pop("hw", None)
    if isinstance(o.get("triage"), dict):
        o["triage"].pop("oldest_age_s", None)
        for cap in o["triage"].get("captures") or ():
            if isinstance(cap, dict) and isinstance(cap.get("pt5"), dict):
                cap["pt5"].pop("age_s", None)
    return o


def _diff_paths(a, b, path="$"):
    if type(a) is not type(b):
        return ["%s: %r != %r" % (path, a, b)]
    if isinstance(a, dict):
        out = ["%s: key %r on one side only" % (path, k) for k in sorted(set(a) ^ set(b), key=str)]
        for k in sorted(set(a) & set(b), key=str):
            out += _diff_paths(a[k], b[k], "%s.%s" % (path, k))
        return out
    if isinstance(a, list):
        out = [] if len(a) == len(b) else ["%s: length %d != %d" % (path, len(a), len(b))]
        for i, (x, y) in enumerate(zip(a, b)):
            out += _diff_paths(x, y, "%s[%d]" % (path, i))
        return out
    return [] if a == b else ["%s: %r != %r" % (path, a, b)]


def assert_same(before, after):
    d = _diff_paths(_comparable(before), _comparable(after))
    assert d == [], ("an output reads differently before and after the rewrite", d[:12])


def without_recorded_games(out):
    """The outputs less triage's "accounts" section: the recorded games' rows,
    whose ids are read from the players table, where a deletion anonymises
    the account; a participant whose ledger state is unknown but whose
    account stands is shown there as that live account."""
    o = dict(out)
    t = json.loads(o["triage"])
    t.pop("accounts", None)
    o["triage"] = json.dumps(t, default=str)
    return o


async def listed(env, qid):
    async def go():
        async with env.sm() as db:
            return await main.admin_list_quarantine(admin_steam_id=ADMIN, hmac_signature=asig("quarantine", "list"),
                                                    db=db)
    a = await env._call(go)
    assert a.status == 200, a
    return {r["id"]: r for r in a.body["reports"]}[qid]


async def verdict(env, qid):
    return (await listed(env, qid))["accept_blocked_reason"]


async def raw_conn():
    return await cf_pg._asyncpg.connect(cf_pg.DSN or _DSN)


async def capture(env, lob, pl):
    async with env.sm() as db:
        return await main._quarantine_report(
            db, mode="ffa", reason="lobby_completed", status_code=409, payload=pl,
            group_id=uuid.UUID(str(lob.lid)), photon_room_id=pl["photon_room_id"])


# -- M3: every output, before and after the rewrite ---------------------------------------------

def test_pg_m3_outputs_hide_the_deleted_participant_before_and_after_and_read_the_same(monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        gone_sid, gone_tok = lob.sids[1], token(lob, 1)
        await env.conn.execute("UPDATE match_report_quarantine SET review_note = $2 WHERE id = $1",
                               uuid.UUID(qid), "checked with %s" % gone_tok)
        rest0, body0, _n0, rec0 = await snap(env, qid)
        assert gone_sid in body0 and gone_tok in body0 and rec0 is None
        pre = await outputs(env, lob)
        # The id alone: the invented name stood in the free text of `timeline`, which a report keeps
        # in the FFA form only.
        assert gone_sid in pre["triage"], "premise: the triage view shows the id"
        await delete(env, gone_sid)
        rest1, body1, note1, _r = await snap(env, qid)
        assert body1 == body0 and gone_tok in note1, "the deletion writes no held row"
        before = await outputs(env, lob, qid)
        assert_hidden(before, [gone_sid, gone_tok], "before the pass: ")
        res = await scrub(env)
        assert res["walk_done"] and res["closed"] == 1 and res["walk_rows"] == 1 and res["walk_entries"] == 1, res
        rest2, body2, note2, rec2 = await snap(env, qid)
        assert gone_sid.casefold() not in body2.casefold() and gone_tok.casefold() not in body2.casefold()
        assert note2 == main.QSCRUB_TEXT_GONE
        rec = json.loads(rec2)
        assert rec["v"] == 1 and rec["slots"] == [2] and rec["refs"] == [] and rec["room_hidden"] is False, rec
        for k in (0, 2, 3):
            assert lob.sids[k] in body2 and token(lob, k) in body2, k
        assert rest2 == rest1 == rest0, "a column other than payload, review_note and scrub_record changed"
        b0, b2 = json.loads(body0), json.loads(body2)
        for k in range(4):
            for f in ("rounds_won", "points_total", "kills", "slot"):
                assert b0["players"][k][f] == b2["players"][k][f]
        assert b0["photon_room_id"] == b2["photon_room_id"] and b0["lobby_id"] == b2["lobby_id"]
        after = await outputs(env, lob, qid)
        assert_hidden(after, [gone_sid, gone_tok], "after the pass: ")
        assert_same(before, after)
        assert await stamped(env, gone_sid) is not None
        again = await scrub(env)
        assert again["owed"] == 0 and again["batches"] == 0, again
    run_env(monkeypatch, body)


@pytest.mark.parametrize("where", ["column", "body", "both"])
def test_pg_m3_the_room_in_the_column_the_body_or_both_is_hidden_in_every_output(where, monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        gone_sid, gone_tok = lob.sids[1], token(lob, 1)
        room = "rm_%s_x" % gone_tok
        if where in ("column", "both"):
            await env.conn.execute("UPDATE match_report_quarantine SET photon_room_id = $2 WHERE id = $1",
                                   uuid.UUID(qid), room)
        if where in ("body", "both"):
            await env.conn.execute("UPDATE match_report_quarantine SET payload = jsonb_set(payload,"
                                   " '{photon_room_id}', to_jsonb($2::text)) WHERE id = $1", uuid.UUID(qid), room)
        rest0, body0, _n, _r = await snap(env, qid)
        await delete(env, gone_sid)
        before = await outputs(env, lob, qid)
        assert_hidden(before, [gone_sid, gone_tok, room], "before the pass: ")
        assert main.QSCRUB_ROOM_HIDDEN in before["triage"], "the triage view shows the hidden-room text"
        await scrub(env)
        rest2, body2, _n2, rec2 = await snap(env, qid)
        assert json.loads(rec2)["room_hidden"] is True
        assert rest2 == rest0, "the room column is not rewritten (M4)"
        assert json.loads(body2)["photon_room_id"] == json.loads(body0)["photon_room_id"], "nor the body's room"
        after = await outputs(env, lob, qid)
        assert_hidden(after, [gone_sid, gone_tok, room], "after the pass: ")
        assert_same(before, after)
    run_env(monkeypatch, body)


def _unreadable(monkeypatch, cause):
    if cause == "failed read":
        monkeypatch.setattr(main, "_QSCRUB_SQL_LEDGER", BAD_LEDGER)
    else:
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")


@pytest.mark.parametrize("cause", ["failed read", "no secret"])
def test_pg_m3_an_unreadable_ledger_shows_every_participant_deleted_and_stamps_nothing(cause, monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        await delete(env, lob.sids[1])
        _unreadable(monkeypatch, cause)
        out = await outputs(env, lob)
        assert_hidden(without_recorded_games(out), [s for k in range(4) for s in (lob.sids[k], token(lob, k))],
                      "ledger unread: ")
        # the deleted account itself is absent from the recorded games' rows too (anonymised there)
        assert_hidden({"triage": out["triage"]}, [lob.sids[1], token(lob, 1)], "ledger unread, whole triage: ")
        assert '"deletion_ledger_read": false' in out["triage"], out["triage"][-400:]
        if cause == "failed read":
            with pytest.raises(RuntimeError):
                await scrub(env)
        else:
            assert (await scrub(env))["unable"] == "no signing secret"
        assert await stamped(env, lob.sids[1]) is None, "an unread ledger stamps nothing"
    run_env(monkeypatch, body)


def test_pg_m6_no_secret_and_an_empty_ledger_reads_as_empty(monkeypatch):
    """The control of the no-secret case: with no ledger row at all, nothing
    is hidden and Accept is not refused for the ledger."""
    async def body(env):
        lob, qid = await held(env)
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
        out = await outputs(env, lob)
        assert lob.sids[1] in out["triage"]     # the id alone, as in m3 above
        assert (await listed(env, qid))["accept_blocked_reason"] not in (T["ledger"], T["account"])
    run_env(monkeypatch, body)


def test_pg_m3_d3_a_live_account_and_an_absent_untombstoned_id_stay_byte_identical(monkeypatch):
    async def body(env):
        lob_live, q_live = await held(env)
        lob_gone, q_gone = await held(env)
        absent = str(cf_asm.STEAM_BASE + 943_943)         # no players row, no tombstone
        _r, b, _n, _c = await snap(env, q_gone)
        q_absent = str(await env.conn.fetchval(
            "INSERT INTO match_report_quarantine (mode, reason, http_status, payload, review_note)"
            " VALUES ('ffa', 'lobby_completed', 409, $1::jsonb, $2) RETURNING id",
            b.replace(lob_gone.sids[1], absent), "about %s" % absent))
        assert await env.conn.fetchval("SELECT COUNT(*) FROM players WHERE steam_id = $1", absent) == 0
        before = {q: await whole(env, q) for q in (q_live, q_absent)}
        await delete(env, lob_gone.sids[1])
        res = await scrub(env)
        assert res["walk_rows"] == 1, res
        for q in (q_live, q_absent):
            assert await whole(env, q) == before[q], ("rewritten without a tombstone", q)
        assert lob_gone.sids[1] not in (await snap(env, q_gone))[1]
    run_env(monkeypatch, body)


# -- M5: the deleted refusal first, and the order of the keys -------------------------------------

@pytest.mark.parametrize("banned", [False, True])
def test_pg_m5_verdict_accept_and_credit_read_the_same_words_before_and_after_and_discard_works(banned,
                                                                                               monkeypatch):
    # [True] pins the ORDER of the refusals: with an ACTIVE ban on the deleted
    # participant, verdict, Accept and Credit still answer with the deleted
    # account's word, before and after the scrub pass rewrites the row, so the
    # account refusal stands before any ban refusal. The account deletion
    # refuses an account under an active ban (delete_player_data's ban gate),
    # so the ban is set AFTER the deletion: the ban route admits a ban on a
    # deleted id. An ended ban would refuse nothing and pin no order.
    async def body(env):
        lob, qid = await held(env)
        gone = lob.sids[1]
        await delete(env, gone)
        if banned:
            await env.conn.execute(
                "INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, expires_at)"
                " VALUES ($1, 'fixture', $2, NOW() + INTERVAL '30 days')", gone, ADMIN)
            assert await env.conn.fetchval(
                "SELECT COUNT(*) FROM player_bans pb WHERE pb.steam_id = $1 AND "
                + main.player_ban_active_sql("pb"), gone) == 1, "M5 fixture: the ban is active"
        words = []
        for _ in range(2):
            v = await verdict(env, qid)
            acc, cre = await act(env, "accept", qid), await act(env, "credit", qid)
            words.append((v, acc.status, acc.body, cre.status, cre.body))
            if len(words) == 1:
                assert (await scrub(env))["walk_rows"] == 1
        assert words[0] == words[1], words
        assert words[0] == (T["account"], 409, T["account"], 409, T["account"]), words
        d = await act(env, "discard", qid)
        assert d.status == 200 and d.body == {"status": "discarded", "note": T["note_not_kept"]}, d
    run_env(monkeypatch, body)


@pytest.mark.parametrize("kind", ["accept", "credit", "verdict"])
def test_pg_p3_the_gate_under_an_unreadable_ledger_refuses_with_its_own_word(kind, monkeypatch):
    async def body(env):
        lob, qid = await held(env, plant=None)
        before = await whole(env, qid)
        good = main._QSCRUB_SQL_LEDGER
        monkeypatch.setattr(main, "_QSCRUB_SQL_LEDGER", BAD_LEDGER)
        await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ($1)",
                               main._hash_steam_id(str(cf_asm.STEAM_BASE + 943_944)))   # someone else's
        # (the ledger holds a row of an account outside this report)
        if kind == "verdict":
            assert await verdict(env, qid) == T["ledger"]
        else:
            a = await act(env, kind, qid)
            assert (a.status, a.body) == (503, T["ledger"]), a
        assert await whole(env, qid) == before, "nothing written"
        monkeypatch.setattr(main, "_QSCRUB_SQL_LEDGER", good)       # the control: readable, not refused for it
        if kind == "verdict":
            assert await verdict(env, qid) not in (T["ledger"], T["account"])
        else:
            a = await act(env, kind, qid)
            assert a.body not in (T["ledger"], T["account"]), a
    run_env(monkeypatch, body)


@pytest.mark.parametrize("kind", ["accept", "credit"])
def test_pg_m5_accept_and_credit_wait_at_the_gate_for_a_deletion_holding_the_key(kind, monkeypatch):
    """A deletion holds the identity key (its transaction on another
    connection) when Accept or Credit reaches the gate: the action waits,
    and once the deletion commits its ledger row it refuses "account"."""
    async def body(env):
        lob, qid = await held(env, plant=None)
        gone = lob.sids[2]
        tr = env.conn.transaction()
        await tr.start()
        await env.conn.execute(KEY_X, gone)
        task = asyncio.ensure_future(act(env, kind, qid))
        await asyncio.sleep(0.6)
        waited = not task.done()
        await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ($1)",
                               main._hash_steam_id(gone))
        await tr.commit()
        a = await asyncio.wait_for(task, 10)
        assert waited, "the action did not wait for the held key"
        assert (a.status, a.body) == (409, T["account"]), a
    run_env(monkeypatch, body)


def test_pg_r2_a_the_admin_list_answers_from_one_snapshot_whatever_statement_a_deletion_follows(monkeypatch):
    """Method A's holder. The Admin list route is called directly; an engine
    hook counts the statements of that call's own connection and checks it
    fires inside the call. Run k commits a deletion on a second connection
    right after the route's statement k. For every k from 2 to the route's
    count the answer equals, field for field, the answer taken just before:
    the deletion is not seen. For k = 1 (the statement that sets the level;
    PostgreSQL takes the snapshot at the next one) and for a deletion
    committed before the call, the answer hides the participant. The next
    answer after every run hides it everywhere. Each run lists one pending
    row of a new lobby (the earlier rows are set aside), so every run has the
    same count. The read deadline is widened here only, because the hook's
    deletion runs inside the route's read."""
    from sqlalchemy import event
    from sqlalchemy.util import await_only

    async def body(env):
        monkeypatch.setattr(main, "_TRIAGE_READ_BUDGET_S", 60.0)
        import time as _time
        st = {"conn": None, "n": 0, "at": None, "fired": None, "in_route": False, "gone": None, "took": None}

        def hook(conn, cursor, statement, params, context, executemany):
            if conn is not st["conn"]:
                return
            st["n"] += 1
            if st["at"] == st["n"]:
                assert st["in_route"], "the hook fired outside the Admin list call"
                st["fired"] = st["n"]
                t0 = _time.monotonic()
                await_only(delete(env, st["gone"]))
                st["took"] = _time.monotonic() - t0

        async def call(at, ok=True):
            st.update(n=0, at=at, fired=None, took=None)
            async with env.sm() as db:
                st["conn"] = (await db.connection()).sync_connection
                st["in_route"] = True
                try:
                    a = await env._call(lambda: main.admin_list_quarantine(
                        admin_steam_id=ADMIN, hmac_signature=asig("quarantine", "list"), db=db))
                finally:
                    st["in_route"], st["conn"] = False, None
            if not ok:
                return a, st["n"]
            assert a.status == 200, a
            return a.body, st["n"]

        def hidden(ans, qid, gone, tok, where):
            assert_hidden({"list": json.dumps(ans, default=str)}, [gone, tok], where)
            (row,) = [r for r in ans["reports"] if r["id"] == qid]
            assert row["accept_blocked_reason"] == T["account"], (where, row)

        event.listen(env.engine.sync_engine, "after_cursor_execute", hook)
        try:
            k, n0, slow = 0, None, []
            while n0 is None or k <= n0:
                # The route's session is idle in its transaction while the hook's deletion runs, and the
                # snapshot helper sets idle_in_transaction_session_timeout to 1 s. A run whose deletion took
                # 0.9 s or more and was answered 503 is made again with a new row, at most twice, and is
                # reported in a warning; any other 503 is a red.
                for _attempt in range(3):
                    lob, qid = await held(env)
                    gone, tok = lob.sids[1], token(lob, 1)
                    await env.conn.execute("UPDATE players SET display_name = $2 WHERE steam_id = $1", gone, tok)
                    st["gone"] = gone
                    before, n = await call(None)
                    assert tok in json.dumps(before) and [r["id"] for r in before["reports"]] == [qid], \
                        "control: before the deletion the list holds this run's row and shows the name"
                    n0 = n if n0 is None else n0
                    assert n == n0 and n0 >= 3, ("every run has the same statement count", n, n0)
                    if k == 0:
                        await delete(env, gone)
                        a, _n = await call(None, ok=False)
                    else:
                        a, _n = await call(k, ok=False)
                        assert st["fired"] == k, ("the deletion followed statement k", k, st["fired"])
                    if a.status == 503 and st["took"] is not None and st["took"] >= 0.9:
                        slow.append((k, round(st["took"], 3)))
                        await env.conn.execute("UPDATE match_report_quarantine SET status = 'discarded'"
                                               " WHERE id = $1", uuid.UUID(qid))
                        continue
                    break
                assert a.status == 200, (k, st["took"], slow, a)
                got = a.body
                if k >= 2:
                    d = _diff_paths(before, got)
                    assert d == [], ("a deletion after statement %d of %d was seen by the answer" % (k, n0), d[:8])
                else:
                    hidden(got, qid, gone, tok, "deletion before the snapshot (k=%d): " % k)
                after, _n = await call(None)
                hidden(after, qid, gone, tok, "the next answer (k=%d): " % k)
                await env.conn.execute("UPDATE match_report_quarantine SET status = 'discarded' WHERE id = $1",
                                       uuid.UUID(qid))
                k += 1
            if slow:
                import warnings
                warnings.warn("R2-A runs made again after a deletion of 0.9 s or more: %r" % (slow,))
        finally:
            event.remove(env.engine.sync_engine, "after_cursor_execute", hook)
    run_env(monkeypatch, body)


def test_pg_p2_a_window_owner_a_queued_deletion_and_accept_all_end_within_the_bound(monkeypatch):
    """Point 2's three connections: a window owner holds a shared identity
    key (its ban gate's), a deletion waits for that key in the exclusive
    form, and Accept reaches the gate on a held row naming the same id and
    queues behind the deletion. Accept holds only its held row, which the
    window owner never waits for, so all three end, without an error,
    within 6 s."""
    async def body(env):
        lob, qid = await held(env, plant=None)
        sid = lob.sids[3]
        owner = await raw_conn()
        try:
            otr = owner.transaction()
            await otr.start()
            await owner.execute(KEY_S, sid)
            t0 = time.monotonic()
            dtr = env.conn.transaction()
            await dtr.start()

            async def deletion():
                await env.conn.execute(KEY_X, sid)
                await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ($1)",
                                       main._hash_steam_id(sid))
                await dtr.commit()
                return time.monotonic() - t0
            dtask = asyncio.ensure_future(deletion())
            await asyncio.sleep(0.3)
            atask = asyncio.ensure_future(act(env, "accept", qid))
            await asyncio.sleep(0.4)
            both_wait = not dtask.done() and not atask.done()
            await otr.commit()
            d_at = await asyncio.wait_for(dtask, 6)
            a = await asyncio.wait_for(atask, 6)
            total = time.monotonic() - t0
        finally:
            await owner.close()
        assert both_wait, "the deletion and Accept both waited"
        assert (a.status, a.body) == (409, T["account"]), a
        assert d_at < 6 and total < 6, (d_at, total)
    run_env(monkeypatch, body)


def test_pg_m5_a_capture_with_a_busy_identity_key_keeps_nothing_and_does_not_wait(monkeypatch):
    async def body(env):
        lob, qid, rep = await held(env, plant=None, keep_rep=True)
        n0 = await env.conn.fetchval("SELECT COUNT(*) FROM match_report_quarantine")
        pl = json.loads(rep.model_dump_json())
        pl["photon_room_id"] = pl["photon_room_id"] + "_b"
        tr = env.conn.transaction()
        await tr.start()
        await env.conn.execute(KEY_X, lob.sids[0])
        try:
            t0 = time.monotonic()
            got = await asyncio.wait_for(capture(env, lob, pl), 5)
            waited = time.monotonic() - t0
        finally:
            await tr.rollback()
        assert got == "failed" and waited < 2, (got, waited)
        assert await env.conn.fetchval("SELECT COUNT(*) FROM match_report_quarantine") == n0
        assert await capture(env, lob, pl) == "recorded", "control: with the key free it captures"
    run_env(monkeypatch, body)


# -- M7: the walk ---------------------------------------------------------------------------------

async def _bodies(env):
    return [r["b"] for r in await env.conn.fetch(
        "SELECT to_jsonb(q)::text AS b FROM match_report_quarantine q ORDER BY created_at, id")]


@pytest.mark.parametrize("walked", [True, False], ids=["behind the walk", "in front of the walk"])
@pytest.mark.parametrize("planted", [False, True], ids=["as it is", "red without the mend"])
def test_pg_m7_a_held_report_sent_again_behind_a_deletion_is_not_kept_twice(monkeypatch, walked, planted):
    """The route puts the deleted seat's new name into the repeat (_ffa_name_deleted_seats), so it no longer equals the
    row on file: it is known by the text it was sent with. Another report of the game is another report: kept, once."""
    async def body(env):
        if planted:
            monkeypatch.setattr(main, "_quarantine_same_report",
                                lambda mode, stored, incoming, as_sent: main._quarantine_same_payload(stored, incoming))
        lob, qid, rep = await held(env, plant=None, keep_rep=True)
        gone, name = lob.sids[2], token(lob, 2)
        sent = json.loads(rep.model_dump_json())     # before the route: it renames the seat in the report it is given
        assert sent["players"][2]["steam_id"] == gone and sent["players"][2]["display_name"] == name, "premise"
        await delete(env, gone)
        if walked:
            assert (await scrub(env))["closed"] == 1 and await stamped(env, gone) is not None

        answers = []

        async def again(report):
            a = await env.submit(main.FfaMatchReport.model_validate(report))
            assert a.status == 409, a
            answers.append(a)
            return len(await _bodies(env))
        assert [await again(sent) for _ in range(2)] == ([2, 2] if planted else [1, 1]), "a repeat is a second row"
        if planted:
            return
        other = main.FfaMatchReport.model_validate(dict(sent, match_duration=(sent["match_duration"] or 0) + 1))
        other.hmac_signature = hmac.new(MSECRET.encode(), main._ffa_hmac_canonical(other, True).encode(),
                                        hashlib.sha256).hexdigest()
        other = json.loads(other.model_dump_json())
        assert [await again(other) for _ in range(2)] == [2, 2], "another report is kept, and once"
        await scrub(env)
        assert await again(sent) == 2 and await again(other) == 2, "either one again, behind the walk"
        assert not [b for b in await _bodies(env) if gone in b or name in b], "a held row names the deleted account"
        assert not [a for a in answers if gone in str(a) or name in str(a)], "an answer names the deleted account"
        games = await env.conn.fetchval("SELECT COUNT(*) FROM ffa_matches")
        for r in await env.conn.fetch("SELECT id FROM match_report_quarantine"):
            for kind in ("accept", "credit"):
                a = await act(env, kind, str(r["id"]))
                assert a.status != 200, ("a held game with a deleted seat was applied", kind, a)
        assert await env.conn.fetchval("SELECT COUNT(*) FROM ffa_matches") == games
    run_env(monkeypatch, body)


@pytest.mark.parametrize("walks", [(1, 1), (0, 1), (0, 0)], ids=["a walk behind each", "one walk", "no walk"])
def test_pg_m7_two_deletions_of_one_game_and_the_same_report_again(monkeypatch, walks):
    """The row on file was rewritten once for each deletion, the repeat is rewritten for both at once: one text. Two
    repeats at the same time meet under the group's lock and add no row either."""
    async def body(env):
        lob, qid, rep = await held(env, plant=None, keep_rep=True)
        sent = json.loads(rep.model_dump_json())
        for k, walk in zip((2, 3), walks):
            await delete(env, lob.sids[k])
            if walk:
                assert (await scrub(env))["closed"] >= 1
        both = await asyncio.gather(*[env.submit(main.FfaMatchReport.model_validate(sent)) for _ in range(2)])
        assert [a.status for a in both] == [409, 409], both
        assert len(await _bodies(env)) == 1, "a repeat is a second row"
        assert not [p for p in ("_as_sent", "as_sent") if p in " ".join(await _bodies(env))]
    run_env(monkeypatch, body)


async def closed_with_report(env, name, card, *, version=None):
    """A lobby of four with game 1 recorded, closed, and the signed report of game 2 as it is sent: the winner reports,
    entry 2 is called `name`, entry 0 picked `card`. Nothing is held yet."""
    lob = await env.lobby(4, gated=False, ranked=True)
    a, _r = await signed(env, lob, 1, results_with_winner(lob, 1))
    assert a.status == 200, ("fixture: game 1 recorded", a)
    await env.conn.execute("UPDATE ffa_lobbies SET status = 'completed' WHERE id = $1", lob.lid)
    rep = await env.report_req(lob, 2, results_with_winner(lob, 1))
    for k, p in enumerate(rep.players):
        p.display_name = name if k == 2 else token(lob, k)
    rep.players[0].cards = [schemas.CardPick(card_name=card, pick_order=1, round_number=1)]
    rep.game_version = version
    rep.hmac_signature = hmac.new(MSECRET.encode(), main._ffa_hmac_canonical(rep, True).encode(),
                                  hashlib.sha256).hexdigest()
    return lob, json.loads(rep.model_dump_json())


async def send_held(env, lob, report):
    """Submit a report that the closed lobby cannot take; the payloads held for the lobby after it."""
    a = await env.submit(main.FfaMatchReport.model_validate(report))
    assert a.status == 409, a
    return [json.loads(r["b"]) for r in await env.conn.fetch(
        "SELECT payload::text AS b FROM match_report_quarantine WHERE group_id = $1 ORDER BY created_at, id", lob.lid)]


@pytest.mark.parametrize("name,card,other", [("Poison", "Poison", "Poison+"), ("ann", "Cannon", "Cannoneer")],
                         ids=["the whole name", "a part of a word"])
def test_pg_m7_a_report_that_differs_in_a_card_quoting_the_deleted_player_is_kept_beside_the_walked_row(
        monkeypatch, name, card, other):
    """The held report has a card named like the player (or a word with the name in it), the player's account is deleted
    and the walk rewrote the row; then a report comes that differs in that card only. Both are kept."""
    async def body(env):
        lob, first = await closed_with_report(env, name, card)
        assert len(await send_held(env, lob, first)) == 1, "premise: held as it was sent"
        await delete(env, lob.sids[2])
        assert (await scrub(env))["closed"] == 1
        second = json.loads(json.dumps(first))
        second["players"][0]["cards"][0]["card_name"] = other
        held_now = await send_held(env, lob, second)
        assert len(held_now) == 2, "RED BEFORE: the second report was taken for the first and dropped"
        assert [b["players"][0]["cards"][0]["card_name"] for b in held_now] == [main.QSCRUB_TEXT_GONE] * 2
    run_env(monkeypatch, body)


def test_pg_m7_a_report_that_comes_after_the_walk_is_kept_without_the_texts_that_quote_the_deleted_player(monkeypatch):
    """The deletion's walk has ended and is stamped; then the first report of the game comes, its card and its version
    text quoting the player's old name and old id. The row holds neither. All else is as it was sent, under the seat's
    new name and with a signature that verifies, and every staff output and action answers as for the same report without
    a quote (Accept and Credit refuse a game with a deleted seat). Without a quote a repeat adds no row."""
    async def body(env):
        answers = []
        for quoted in (False, True):
            lob, sent = await closed_with_report(env, "Qzxvlate", "by Qzxvlate" if quoted else "Buckshot", version="1.41.0")
            gone = lob.sids[2]
            if quoted:
                sent["game_version"] = "v %s" % gone
            await delete(env, gone)
            assert (await scrub(env))["closed"] == 1 and await stamped(env, gone) is not None, "premise: the walk has ended"
            (kept,) = await send_held(env, lob, sent)
            text = json.dumps(kept).casefold()
            assert gone not in text and "qzxvlate" not in text, "RED BEFORE: the row quotes the deleted player"
            tomb = await env.conn.fetchval("SELECT steam_id FROM players WHERE id = $1", lob.pids[2])
            want = json.loads(json.dumps(sent))
            want["players"][2].update(steam_id=tomb, display_name=main.QSCRUB_DELETED_NAME)
            want["hmac_signature"] = kept["hmac_signature"]
            if quoted:
                want["game_version"] = want["players"][0]["cards"][0]["card_name"] = main.QSCRUB_TEXT_GONE
            assert main._quarantine_same_payload(json.dumps(want), json.dumps(kept)), (want, kept)
            assert main._verify_ffa_hmac(main.FfaMatchReport.model_validate(kept)) == "v2"
            qid = str(await env.conn.fetchval("SELECT id FROM match_report_quarantine WHERE group_id = $1", lob.lid))
            word = await verdict(env, qid)
            out = await outputs(env, lob, qid)
            assert_hidden(out, [gone, "Qzxvlate"])
            if not quoted:
                assert len(await send_held(env, lob, sent)) == 1, "a repeat is a second row"
            a = await act(env, "discard", qid)
            assert a.status == 200, a
            answers.append((word, out["accept"], out["credit"]))
        assert answers[0] == answers[1] and json.loads(answers[0][1])[0] != 200, answers
    run_env(monkeypatch, body)


def test_pg_m7_stamp_is_final_capture_after_deletion_refused(monkeypatch):
    """After the walk stamped a deletion, no held row can name it: a capture
    of a report naming the deleted id keeps nothing ("deleted"), whether it
    is a redelivery through the route or a new body; the control (a body
    naming only live accounts) is captured."""
    async def body(env):
        lob, qid, rep = await held(env, plant=None, keep_rep=True)
        gone = lob.sids[2]
        await delete(env, gone)
        res = await scrub(env)
        assert res["closed"] == 1 and await stamped(env, gone) is not None, res
        n0 = await env.conn.fetchval("SELECT COUNT(*) FROM match_report_quarantine")
        pl = json.loads(rep.model_dump_json())     # before the route: it renames the seat in the report it is given
        a = await env.submit(rep)
        assert a.status != 200, a
        assert gone in [p["steam_id"] for p in pl["players"]], "premise: the new body names the deleted id"
        pl["photon_room_id"] = pl["photon_room_id"] + "_c"
        assert await capture(env, lob, pl) == "deleted"
        assert await env.conn.fetchval("SELECT COUNT(*) FROM match_report_quarantine") == n0
        assert (await scrub(env))["owed"] == 0
        live_pl = dict(pl, players=[p for p in pl["players"] if p["steam_id"] != gone],
                       photon_room_id=pl["photon_room_id"] + "_d")
        assert await capture(env, lob, live_pl) == "recorded", "control: a body naming live accounts only"
    run_env(monkeypatch, body)


def test_pg_m7_no_owed_deletion_reads_no_body(monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        monkeypatch.setattr(main, "_QSCRUB_SQL_PAGE", "SELECT 1/0 AS id")
        monkeypatch.setattr(main, "_QSCRUB_SQL_ROWS", "SELECT 1/0 AS id")
        res = await scrub(env)
        assert res["owed"] == 0 and res["batches"] == 0, res
        assert main._qscrub_health() == (0, -1, "")
        await delete(env, lob.sids[1])
        with pytest.raises(Exception):
            await scrub(env)                     # the control: with a deletion owed the walk reads
        assert main._qscrub_health()[0] == 1 and main._qscrub_health()[1] >= 0
    run_env(monkeypatch, body)


def test_pg_m7_a_skipped_row_leaves_the_deletion_owed_and_the_next_walk_closes_it(monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        gone = lob.sids[1]
        await delete(env, gone)
        tr = env.conn.transaction()
        await tr.start()
        try:
            await env.conn.execute("SELECT 1 FROM match_report_quarantine WHERE id = $1 FOR UPDATE",
                                   uuid.UUID(qid))
            res = await asyncio.wait_for(scrub(env), 30)
        finally:
            await tr.rollback()
        assert res["skipped"] == 1 and res["walk_done"] and res["closed"] == 0 and res["clean"] is False, res
        assert await stamped(env, gone) is None
        assert gone in (await snap(env, qid))[1]
        res2 = await scrub(env)
        assert res2["closed"] == 1 and res2["walk_rows"] == 1, res2
        assert gone not in (await snap(env, qid))[1] and await stamped(env, gone) is not None
    run_env(monkeypatch, body)


def test_pg_m7_a_failed_batch_leaves_the_deletion_owed_and_the_arm_does_not_raise(monkeypatch, capsys):
    async def body(env):
        lob, qid = await held(env)
        gone = lob.sids[1]
        await delete(env, gone)
        good = main._QSCRUB_SQL_WRITE
        monkeypatch.setattr(main, "_QSCRUB_SQL_WRITE", "UPDATE dhr_no_such_table SET x = 1")
        await arm(env)                                    # never raises
        h = main._qscrub_health()
        # a failed pass keeps the last probe's owed and oldest (its own probe, before the batch failed)
        assert h[2] == "pass failed" and h[0] == 1 and h[1] >= 0, h
        assert await stamped(env, gone) is None and gone in (await snap(env, qid))[1]
        assert main._QSCRUB_WALK["clean"] is False
        monkeypatch.setattr(main, "_QSCRUB_SQL_WRITE", good)
        res = {}
        for _ in range(3):
            res = await scrub(env)
            if res.get("walk_done") and res.get("closed"):
                break
        assert await stamped(env, gone) is not None, res
        assert gone not in (await snap(env, qid))[1]
    run_env(monkeypatch, body)
    assert "[QUARANTINE-SCRUB] sweep error" in capsys.readouterr().out


def test_pg_m7_batches_and_a_spent_budget_keep_the_cursor_and_stamp_once_at_the_end(monkeypatch):
    async def body(env):
        made = [await held(env, plant=None) for _ in range(3)]
        for lob, _q in made:
            await delete(env, lob.sids[3])
        monkeypatch.setattr(main, "_QSCRUB_SQL_PAGE", main._QSCRUB_SQL_PAGE.replace("LIMIT 100", "LIMIT 1"))
        monkeypatch.setattr(main, "_QSCRUB_BUDGET_S", 0.0)
        n = await env.conn.fetchval("SELECT COUNT(*) FROM match_report_quarantine")
        results = [await scrub(env) for _ in range(n)]
        assert all(r["batches"] == 1 and not r["walk_done"] for r in results), results
        for lob, _q in made:
            assert await stamped(env, lob.sids[3]) is None, "stamped before the walk's end"
        last = await scrub(env)
        assert last["walk_done"] and last["closed"] == 3 and last["walk_rows"] == 3, last
        for lob, q in made:
            assert lob.sids[3] not in (await snap(env, q))[1]
    run_env(monkeypatch, body)


def test_pg_p5_a_second_walker_stands_back_while_another_holds_a_batch(monkeypatch):
    async def body(env):
        lob, qid = await held(env)
        gone = lob.sids[1]
        await delete(env, gone)
        other = await raw_conn()
        try:
            tr = other.transaction()
            await tr.start()
            assert await other.fetchval("SELECT pg_try_advisory_xact_lock(hashtext('held_report_walk'))")
            res = await scrub(env)
            await tr.rollback()
        finally:
            await other.close()
        assert res.get("stood_back") and res["batches"] == 0 and res["skipped"] == 0, res
        assert main._QSCRUB_WALK["clean"] is True, "standing back keeps the walk clean"
        assert gone in (await snap(env, qid))[1]
        res2 = await scrub(env)
        assert res2["walk_done"] and res2["closed"] == 1, res2
    run_env(monkeypatch, body)


def test_pg_m2_the_slot_statements_agree_with_the_python_numbering(monkeypatch):
    bodies = [
        ("ffa", {"players": [{"steam_id": "a1"}, 7, {"steam_id": 5}, {"name": "x"}, {"steam_id": "a2"}],
                 "winner_steam_id": "a2", "reported_by_steam_id": "r9"}, None),
        ("ffa", {"players": {"steam_id": "a1"}, "winner_steam_id": 4}, None),
        ("ffa", {"players": [{"steam_id": "b1"}, {"steam_id": "b2"}], "reported_by_steam_id": "b2"},
         {"v": 1, "slots": [2], "refs": [], "owned": {"reported_by_steam_id": 2}, "room_hidden": False}),
        ("ffa", {"players": [{"steam_id": "c1"}], "winner_steam_id": "w0"},
         {"v": 1, "slots": [], "refs": ["winner_steam_id"], "room_hidden": False}),
        ("team", {"t1a": {"steam_id": "t1"}, "t1b": {"steam_id": 3}, "t2a": "x", "t2b": {"steam_id": "t4"},
                  "reported_by_steam_id": "t4"}, None),
        ("team", {"t1a": {"steam_id": "u1"}, "t2b": {"steam_id": "u4"}, "reported_by_steam_id": "rr"},
         {"v": 1, "slots": [1], "refs": [], "room_hidden": False}),
        ("ffa", [1, 2], None),
    ]

    async def body(env):
        ids = []
        for mode, b, rec in bodies:
            ids.append(str(await env.conn.fetchval(
                "INSERT INTO match_report_quarantine (mode, reason, http_status, payload, scrub_record)"
                " VALUES ($1, 'lobby_completed', 409, $2::jsonb, $3::jsonb) RETURNING id",
                mode, json.dumps(b), None if rec is None else json.dumps(rec))))
        async with env.sm() as db:
            by_sql = await main._qscrub_open_ids_by_sql(db, ids)
        for q, (mode, b, rec) in zip(ids, bodies):
            want = main._qscrub_open_ids(mode, b, None if rec is None else json.dumps(rec))
            assert by_sql.get(q, set()) == want, (mode, b, rec, by_sql.get(q), want)
        assert by_sql[ids[0]] == {"a1", "a2", "r9"} and by_sql[ids[2]] == {"b1"} and by_sql[ids[3]] == {"c1"}
    run_env(monkeypatch, body)


# -- After round d43-r2, section 3 of ORDER-R2-FIX ------------------------------------------------

async def _words(env, kind, qid):
    if kind == "verdict":
        return await verdict(env, qid)
    a = await act(env, kind, qid)
    return (a.status, a.body)


@pytest.mark.parametrize("kind", ["accept", "credit", "verdict"])
def test_pg_r2_6_the_ledger_word_comes_before_the_account_word_before_and_after_the_rewrite(kind, monkeypatch):
    """[6]: one order of refusals in both states. With the ledger readable
    Accept, Credit and the verdict answer "account" before and after the
    walk rewrote the row; with it unreadable they answer "ledger" before
    and after. The pair in each state is equal."""
    async def body(env):
        lob, qid = await held(env)
        await delete(env, lob.sids[1])
        good = main._QSCRUB_SQL_LEDGER
        words = {}
        for when in ("before", "after"):
            if when == "after":
                monkeypatch.setattr(main, "_QSCRUB_SQL_LEDGER", good)
                assert (await scrub(env))["walk_rows"] == 1
                assert json.loads((await snap(env, qid))[3])["slots"] == [2], "the row is rewritten"
            monkeypatch.setattr(main, "_QSCRUB_SQL_LEDGER", good)
            words[(when, "readable")] = await _words(env, kind, qid)
            monkeypatch.setattr(main, "_QSCRUB_SQL_LEDGER", BAD_LEDGER)
            words[(when, "unreadable")] = await _words(env, kind, qid)
        account = T["account"] if kind == "verdict" else (409, T["account"])
        ledger = T["ledger"] if kind == "verdict" else (503, T["ledger"])
        assert words[("before", "readable")] == words[("after", "readable")] == account, words
        assert words[("before", "unreadable")] == words[("after", "unreadable")] == ledger, words
    run_env(monkeypatch, body)


def test_pg_r2_7_a_probe_of_nothing_owed_clears_another_walkers_saved_walk_and_reads_no_body(monkeypatch):
    """[7]: two walkers, each with its own saved walk. Walker A finishes and
    stamps; walker B kept a cursor and the owed list from its own earlier
    pass. B's next pass probes zero owed, clears its saved walk and reads no
    held row."""
    async def body(env):
        lob, qid = await held(env)
        gone = lob.sids[1]
        await delete(env, gone)
        walker_b = {"cursor": "00000000-0000-0000-0000-000000000000", "clean": True, "rows": 0, "entries": 0,
                    "owed": [main._hash_steam_id(gone)]}
        walker_a = {"cursor": None, "owed": None, "clean": True, "rows": 0, "entries": 0}
        monkeypatch.setattr(main, "_QSCRUB_WALK", walker_a)
        res_a = await scrub(env)
        assert res_a["walk_done"] and res_a["closed"] == 1, res_a
        assert await stamped(env, gone) is not None
        monkeypatch.setattr(main, "_QSCRUB_WALK", walker_b)
        monkeypatch.setattr(main, "_QSCRUB_SQL_PAGE", "SELECT 1/0 AS id")
        monkeypatch.setattr(main, "_QSCRUB_SQL_ROWS", "SELECT 1/0 AS id")
        res_b = await scrub(env)
        assert res_b["owed"] == 0 and res_b["batches"] == 0, res_b
        assert walker_b["cursor"] is None and walker_b["owed"] is None, walker_b
    run_env(monkeypatch, body)


def test_pg_r2_10_triage_shows_unverified_for_a_row_with_a_deleted_participant_with_and_without_the_secret(
        monkeypatch):
    """[10]: the kills form triage shows for a row whose view has a deleted
    participant is "unverified", before and after the walk, with the signing
    secret and without it. The control: the same row before the deletion,
    without the secret and with an empty ledger, is not shown "unverified"."""
    async def body(env):
        lob, qid = await held(env)

        async def form():
            target = "triage:ffa:%s" % lob.lid

            async def go():
                async with env.sm() as db:
                    return await main.admin_quarantine_triage_group(
                        "ffa", uuid.UUID(str(lob.lid)), admin_steam_id=ADMIN,
                        hmac_signature=asig("quarantine", target), db=db)
            a = await env._call(go)
            assert a.status == 200, a
            caps = [c for c in a.body["captures"] if str(c.get("id")) == qid]
            assert len(caps) == 1, a.body["captures"]
            return caps[0]["account"]["kills_form"]
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
        assert await form() != "unverified", "control: no deletion, no secret, empty ledger"
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", MSECRET)
        await delete(env, lob.sids[1])
        seen = []
        for when in ("before", "after"):
            if when == "after":
                assert (await scrub(env))["walk_rows"] == 1
            for secret in (MSECRET, ""):
                monkeypatch.setattr(main, "MATCH_HMAC_SECRET", secret)
                seen.append((when, bool(secret), await form()))
            monkeypatch.setattr(main, "MATCH_HMAC_SECRET", MSECRET)
        assert [w for _a, _b, w in seen] == ["unverified"] * 4, seen
    run_env(monkeypatch, body)


# -- After round d43-r2, method C: Discard's own statement decides whether the note is stored ------

async def discard_with(env, qid, note):
    req = main._AdminQuarantineReq(admin_steam_id=ADMIN, hmac_signature=asig("quarantine_action", qid), note=note)

    async def go():
        async with env.sm() as db:
            return await main.admin_discard_quarantine(qid, req, db)
    return await env._call(go)


def test_pg_r2_c_discard_of_a_rewritten_row_stores_the_fixed_sentence_and_answers_that_the_note_was_not_kept(
        monkeypatch):
    """Discard after the walk rewrote the row, with a note holding the
    deleted participant's id and carried name: the stored note is the fixed
    sentence, the answer says the note was not kept, and the row's whole
    text holds neither. The control: Discard of a row without a scrub record
    stores the request's note and answers the plain status."""
    async def body(env):
        lob_c, q_c = await held(env, plant=None)
        a = await discard_with(env, q_c, "control note")
        assert (a.status, a.body) == (200, {"status": "discarded"}), a
        assert (await snap(env, q_c))[2] == "control note"
        lob, qid = await held(env)
        gone, tok = lob.sids[1], token(lob, 1)
        await delete(env, gone)
        assert (await scrub(env))["walk_rows"] >= 1
        a = await discard_with(env, qid, "about %s %s" % (gone, tok))
        assert (a.status, a.body) == (200, {"status": "discarded", "note": T["note_not_kept"]}), a
        assert (await snap(env, qid))[2] == T["note_gone"]
        row = await whole(env, qid)
        assert gone not in row and tok.casefold() not in row.casefold(), row[-300:]
    run_env(monkeypatch, body)


def test_pg_r2_c_a_discard_waiting_on_the_walks_uncommitted_rewrite_reads_its_record_in_the_same_statement(
        monkeypatch):
    """The walk's UPDATE of the row (its record) is open on another
    connection when Discard arrives with an identifying note: Discard waits
    for the row, and once the rewrite commits its own UPDATE takes the
    rewritten case (the fixed sentence), because the decision stands inside
    the statement and not in a read made before it."""
    async def body(env):
        lob, qid = await held(env)
        gone, tok = lob.sids[1], token(lob, 1)
        await delete(env, gone)
        tr = env.conn.transaction()
        await tr.start()
        await env.conn.execute("UPDATE match_report_quarantine SET scrub_record = $2::jsonb WHERE id = $1",
                               uuid.UUID(qid), json.dumps({"v": 1, "slots": [2], "refs": [], "at": "t",
                                                           "room_hidden": False}))
        task = asyncio.ensure_future(discard_with(env, qid, "about %s %s" % (gone, tok)))
        await asyncio.sleep(0.6)
        waited = not task.done()
        await tr.commit()
        a = await asyncio.wait_for(task, 10)
        assert waited, "Discard did not wait for the row"
        assert a.body.get("note") == T["note_not_kept"], a
        assert (await snap(env, qid))[2] == T["note_gone"]
    run_env(monkeypatch, body)


def test_pg_r2_c_a_note_discarded_before_the_walk_is_hidden_by_the_outputs_and_replaced_by_the_walk(monkeypatch):
    """The declared limit: Discard between the deletion and the walk stores
    the request's note (the row has no record yet). The walk then replaces
    that note, so after it the row's whole text holds neither the id nor the
    carried name, and Discard's answer before the walk was the plain one."""
    async def body(env):
        lob, qid = await held(env)
        gone, tok = lob.sids[1], token(lob, 1)
        await delete(env, gone)
        a = await discard_with(env, qid, "about %s %s" % (gone, tok))
        assert (a.status, a.body) == (200, {"status": "discarded"}), a
        assert gone in (await snap(env, qid))[2], "before the walk the request's note is stored"
        assert_hidden(await outputs(env, lob), [gone, tok], "before the walk: ")
        assert (await scrub(env))["walk_rows"] >= 1
        assert_hidden(await outputs(env, lob), [gone, tok], "after the walk: ")
        note = (await snap(env, qid))[2]
        assert note == main.QSCRUB_TEXT_GONE, note
        row = await whole(env, qid)
        assert gone not in row and tok.casefold() not in row.casefold(), row[-300:]
    run_env(monkeypatch, body)


# -- Item 43, the second review round's fix (set B): the snapshot's read only statement, the rooms of a -----
# triage group, the whole outputs, the pending twin of a discarded row

def _sqlstate(exc):
    """The SQLSTATE of the first link of an exception's chain that carries one (as _triage_ended_early
    visits them: the link, its .orig, __cause__, __context__)."""
    todo, seen = [exc], set()
    while todo:
        cur = todo.pop(0)
        if not isinstance(cur, BaseException) or id(cur) in seen:
            continue
        seen.add(id(cur))
        state = getattr(cur, "sqlstate", None)
        if state:
            return str(state)
        todo.extend((getattr(cur, "orig", None), cur.__cause__, cur.__context__))
    return None


def test_pg_r2_a_a_write_through_the_snapshot_handle_is_refused_by_the_database(monkeypatch):
    """Inside _triage_read_txn, an UPDATE of review_note issued through the read handle is refused by the database with SQLSTATE 25006, and the stored note is unchanged afterwards."""
    async def body(env):
        _lob, qid = await held(env)
        before = (await snap(env, qid))[2]

        async def read(h):
            return await h.read("UPDATE match_report_quarantine SET review_note = 'q4' WHERE id = CAST(:id AS uuid)"
                                " RETURNING id", {"id": qid})

        async def build(r):
            return r

        raised = None
        async with env.sm() as db:
            try:
                await main._triage_read_txn(db, read, build)
            except Exception as ex:
                raised = ex
        assert raised is not None, "the write through the read handle was not refused"
        assert _sqlstate(raised) == "25006", repr(raised)
        assert (await snap(env, qid))[2] == before, "the stored note changed"
    run_env(monkeypatch, body)


async def group_answer(env, lob):
    target = "triage:ffa:%s" % lob.lid

    async def go():
        async with env.sm() as db:
            return await main.admin_quarantine_triage_group("ffa", uuid.UUID(str(lob.lid)), admin_steam_id=ADMIN,
                                                            hmac_signature=asig("quarantine", target), db=db)
    a = await env._call(go)
    assert a.status == 200, a
    return a.body


def rooms_of(node):
    """Every value the answer holds under a key named "room", at any depth."""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "room":
                out.append(v)
            else:
                out += rooms_of(v)
    elif isinstance(node, list):
        for v in node:
            out += rooms_of(v)
    return out


async def settled_rooms(env, lob):
    return {r["photon_room_id"] for r in await env.conn.fetch(
        "SELECT photon_room_id FROM ffa_matches WHERE lobby_id = $1", lob.lid)}


def test_pg_r2_d_one_decision_hides_every_room_field_of_the_group_the_settled_rows_included(monkeypatch):
    """[4]: the held row's room text names a participant who is then deleted: every room field of the triage
    group's answer, the settled rows' and the captures' alike, shows QSCRUB_ROOM_HIDDEN, before and after the
    walk. The control: before the deletion the same answer shows the stored rooms."""
    async def body(env):
        lob, qid = await held(env)
        gone, tok = lob.sids[1], token(lob, 1)
        room = "rm_%s_x" % tok
        await env.conn.execute("UPDATE match_report_quarantine SET photon_room_id = $2::text, payload = jsonb_set(payload,"
                               " '{photon_room_id}', to_jsonb($2::text)) WHERE id = $1", uuid.UUID(qid), room)
        settled = await settled_rooms(env, lob) - {None}
        assert settled and room not in settled, settled
        ctl = rooms_of(await group_answer(env, lob))
        assert set(ctl) - {None} == settled | {room}, ("control: the stored rooms are shown", ctl)
        await delete(env, gone)
        for when in ("before the walk", "after the walk"):
            if when == "after the walk":
                assert (await scrub(env))["walk_rows"] >= 1
            got = [r for r in rooms_of(await group_answer(env, lob)) if r is not None]
            assert len(got) >= 2 and set(got) == {main.QSCRUB_ROOM_HIDDEN}, (when, got)
    run_env(monkeypatch, body)


def test_pg_r2_d_a_settled_rows_participant_with_a_ledger_hit_hides_the_rooms_whatever_the_held_row_says(monkeypatch):
    """A settled game of the group, in the held row's room, whose participant the ledger records hides every room field of the triage group's answer, though the held row names no deleted account; with no ledger row for that participant the same answer shows the rooms."""
    async def body(env):
        lob, qid = await held(env, plant=None)
        held_body = (await snap(env, qid))[1]
        room = json.loads(held_body)["photon_room_id"]
        # a participant of the settled game only: a players row of its own in one seat of game 1
        x, x_pid = str(cf_asm.STEAM_BASE + 999_871), uuid.uuid4()
        await env.conn.execute("INSERT INTO players (id, steam_id, display_name, mod_version) VALUES ($1, $2, 'cf settled only',"
                               " '1.41.0')", x_pid, x)
        n = await env.conn.execute(
            "UPDATE ffa_match_players SET player_id = $3 WHERE match_id = (SELECT id FROM ffa_matches"
            " WHERE lobby_id = $1 AND game_number = 1) AND player_id = (SELECT id FROM players WHERE steam_id = $2)",
            lob.lid, lob.sids[3], x_pid)
        assert n == "UPDATE 1", ("fixture: the settled-only participant seated in game 1", n)
        assert x not in held_body, "the held row names the settled-only participant"
        n = await env.conn.execute("UPDATE ffa_matches SET photon_room_id = $2 WHERE lobby_id = $1 AND game_number = 1",
                                   lob.lid, room)
        assert n == "UPDATE 1", ("fixture: the settled game seated in the held row's room", n)
        assert await settled_rooms(env, lob) == {room}
        ctl = [r for r in rooms_of(await group_answer(env, lob)) if r is not None]
        assert len(ctl) >= 2 and set(ctl) == {room}, ("control: no ledger row, the rooms are shown", ctl)
        await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES ($1)", main._hash_steam_id(x))
        got = [r for r in rooms_of(await group_answer(env, lob)) if r is not None]
        assert len(got) >= 2 and set(got) == {main.QSCRUB_ROOM_HIDDEN}, got
    run_env(monkeypatch, body)


async def _o2_fixture(env):
    """One deleted participant (entry 1: the winner and reporter) whose id, carried name and room text occur
    nowhere else, planted in every place this fixture can put them: the held body (every string place), the
    room column and the body's room, the review note, a settled game of the lobby in the same room, and a
    pending twin variant (the same row with no room column)."""
    lob, qid = await held(env)
    sid, tok = lob.sids[1], token(lob, 1)
    room = "rm_%s_x" % tok
    await env.conn.execute(
        "UPDATE match_report_quarantine SET photon_room_id = $2::text, payload = jsonb_set(payload, '{photon_room_id}',"
        " to_jsonb($2::text)), review_note = $3 WHERE id = $1", uuid.UUID(qid), room, "checked with %s %s" % (tok, sid))
    n = await env.conn.execute("UPDATE ffa_matches SET photon_room_id = $2 WHERE lobby_id = $1 AND game_number = 1",
                               lob.lid, room)
    assert n == "UPDATE 1", n
    twin = uuid.uuid4()
    await env.conn.execute(
        "INSERT INTO match_report_quarantine SELECT (jsonb_populate_record(NULL::match_report_quarantine,"
        " to_jsonb(q) || jsonb_build_object('id', $2::text, 'photon_room_id', NULL, 'created_at', now()))).*"
        "  FROM match_report_quarantine q WHERE q.id = $1", uuid.UUID(qid), str(twin))
    return lob, qid, [sid, tok, room]


async def _o2_answer(env, lob, qid, output):
    async def digest():
        async with env.sm() as db:
            return await main.internal_quarantine_digest(hw=None, after_at=None, after_id=None,
                                                         x_internal_key=IKEY, db=db)

    async def admin_list():
        async with env.sm() as db:
            return await main.admin_list_quarantine(admin_steam_id=ADMIN, hmac_signature=asig("quarantine", "list"),
                                                    db=db)

    async def triage():
        async with env.sm() as db:
            return await main.admin_quarantine_triage(admin_steam_id=ADMIN, hmac_signature=asig("quarantine", "triage"),
                                                      after_oldest=None, after_mode=None, after_group=None, db=db)
    if output in ("accept", "credit"):
        a = await act(env, output, qid)
        return [a.status, a.body]
    if output == "verdict":
        return await verdict(env, qid)
    if output == "triage_group":
        return await group_answer(env, lob)
    if output == "filing_note":
        # the janitor's answer: its count and the note it files on each row it files
        q = "SELECT id::text AS id, status, review_note FROM match_report_quarantine ORDER BY created_at, id"
        before = {r["id"]: r["status"] for r in await env.conn.fetch(q)}
        filed = await _with_session(env, main._qdig_janitor_pass)
        notes = [dict(r) for r in await env.conn.fetch(q) if r["status"] == "filed" and before.get(r["id"]) != "filed"]
        return {"filed": filed, "notes": notes}
    a = await env._call({"digest": digest, "admin_list": admin_list, "triage": triage}[output])
    return [a.status, a.body]


O2_OUTPUTS = ["digest", "admin_list", "filing_note", "triage", "triage_group", "accept", "credit", "verdict"]
O2_STATES = ["before_walk", "after_walk", "ledger_unreadable"]


def _o2_guard_words(output, ans):
    """The places of an answer where the name function's guard decides the word (RULING-43-FIX-B-ROWS M1 (b) and its
    ruling -Q): in each digest row the deleted entry's name, the winner's and the reporter's, and in the held row the
    held half of the winner difference; in each Admin list row the first part of the score, the word as the score
    cuts it to 10. The recorded half of the winner difference is no such place: its value is the recorded game's own."""
    if output == "digest":
        rows = ans[1]["rows"]
        return ([w for r in rows for w in (r["players"][1]["name"], r["winner_name"], r["reporter_name"])]
                + [rows[0]["differences"][0]["held"]])
    return [r["score"].split(" | ")[0][:10] for r in ans[1]["reports"]]


O2_GUARD_WORDS = {"digest": ["deleted player"] * 7, "admin_list": ["deleted player"[:10]] * 2}


@pytest.mark.parametrize("output,state", [(o, s) for o in O2_OUTPUTS for s in O2_STATES],
                         ids=["%s-%s" % (o, s) for o in O2_OUTPUTS for s in O2_STATES])
def test_pg_r2_d_no_output_holds_the_deleted_participants_id_name_or_room_anywhere(output, state, monkeypatch):
    """One deleted participant with an id, a name and a room text that occur nowhere else is planted in every place the fixture can put them (the held body, the columns, a settled game in the same room, the notes, a twin variant); the whole answer, serialized, holds none of the three. Before and after the walk, the digest and the Admin list show the name function's word at each place its guard decides (_o2_guard_words)."""
    async def body(env):
        lob, qid, secrets = await _o2_fixture(env)
        pre = json.dumps(await group_answer(env, lob), sort_keys=True, default=str)
        assert all(s in pre for s in secrets), "premise: before the deletion the triage answer shows all three"
        await delete(env, secrets[0])
        if state == "after_walk":
            assert (await scrub(env))["walk_rows"] >= 2
        if state == "ledger_unreadable":
            _unreadable(monkeypatch, "failed read")
        ans = await _o2_answer(env, lob, qid, output)
        text = json.dumps(ans, sort_keys=True, default=str)
        low = text.casefold()
        for s in secrets:
            assert s.casefold() not in low, ("%s (%s) holds a deleted participant's text" % (output, state), s)
        if output in O2_GUARD_WORDS and state != "ledger_unreadable":
            got = _o2_guard_words(output, ans)
            assert got == O2_GUARD_WORDS[output], ("%s (%s): a place of the name guard shows another word" % (output, state), got)
    run_env(monkeypatch, body)


def test_pg_r2_c_the_pending_twin_of_a_discarded_rewritten_row_shows_the_fixed_sentence_through_recapture_of(monkeypatch):
    """Discard of a rewritten row stores note_gone; triage of its pending twin then shows that sentence where it shows the reviewed row's note."""
    async def body(env):
        lob, qid = await held(env)
        gone, tok = lob.sids[1], token(lob, 1)
        await env.conn.execute("UPDATE match_report_quarantine SET photon_room_id = NULL WHERE id = $1", uuid.UUID(qid))
        twin = uuid.uuid4()
        await env.conn.execute(
            "INSERT INTO match_report_quarantine SELECT (jsonb_populate_record(NULL::match_report_quarantine,"
            " to_jsonb(q) || jsonb_build_object('id', $2::text, 'created_at', now()))).*"
            "  FROM match_report_quarantine q WHERE q.id = $1", uuid.UUID(qid), str(twin))
        await delete(env, gone)
        assert (await scrub(env))["walk_rows"] >= 2
        a = await discard_with(env, qid, "about %s %s" % (gone, tok))
        assert a.status == 200 and a.body.get("note") == T["note_not_kept"], a
        caps = [c for c in (await group_answer(env, lob))["captures"] if c["id"] == str(twin)]
        assert len(caps) == 1, "the pending twin is not in the group's answer"
        rv = caps[0]["pt4"].get("recapture_of")
        assert isinstance(rv, dict) and rv["id"] == qid, rv
        assert rv["review_note"] == T["note_gone"], rv
    run_env(monkeypatch, body)


def test_pg_r2_m5_two_deleted_participants_of_one_held_row_each_take_their_own_slots_text(monkeypatch):
    """RULING-43-FIX-B-ROWS M5 (c): entries 1 and 2 of one held row are deleted (two ledger records). Every output hides both ids and both carried names before the walk and after it, and reads the same; one walk rewrites the row: each entry's id leaf holds its own slot's literal text, the winner and the reporter entry 1's, the record lists both slots; the stored body holds neither id nor name, and a second walk owes nothing and changes nothing."""
    async def body(env):
        lob, qid = await held(env)
        gone, toks = [lob.sids[1], lob.sids[2]], [token(lob, 1), token(lob, 2)]
        for sid in gone:
            await delete(env, sid)
        assert await env.conn.fetchval("SELECT COUNT(*) FROM deleted_steam_ids") == 2
        before = await outputs(env, lob, qid)
        assert_hidden(before, gone + toks, "before the pass: ")
        res = await scrub(env)
        assert res["walk_done"] and res["closed"] == 2 and res["walk_rows"] == 1 and res["walk_entries"] == 2, res
        _rest, body2, _note, rec2 = await snap(env, qid)
        b = json.loads(body2)
        assert [p["steam_id"] for p in b["players"]] == [lob.sids[0], "[deleted participant 2]",
                                                         "[deleted participant 3]", lob.sids[3]], b["players"]
        assert (b["winner_steam_id"], b["reported_by_steam_id"]) == ("[deleted participant 2]",) * 2
        assert [p["display_name"] for p in b["players"]][1:3] == [main.QSCRUB_DELETED_NAME] * 2
        rec = json.loads(rec2)
        assert rec["slots"] == [2, 3] and rec["owned"] == {"winner_steam_id": 2, "reported_by_steam_id": 2}, rec
        assert not any(s.casefold() in body2.casefold() for s in gone + toks)
        after = await outputs(env, lob, qid)
        assert_hidden(after, gone + toks, "after the pass: ")
        assert_same(before, after)
        again = await scrub(env)
        assert again["owed"] == 0 and again["batches"] == 0 and (await snap(env, qid))[1] == body2, again
    run_env(monkeypatch, body)
