"""Item 43 (DELETE-HELD-REPORTS-1), the filing output on live PostgreSQL:
the janitor's filed note (main._qdig_janitor_pass, _qdig_filed_note) after
a deletion.

The harness is test_qdig_pg's QEnv (test_ffa_quarantine_triage's Env, its
schema and its DSN, RJ_TRIAGE_TEST_PG_DSN; a missing DSN FAILS there). The
rows are the six live rows of 16 Nov 2026 with invented names and ids
(qdig_fixtures). The deletion is written as delete_player_data leaves it:
the players row renamed and marked deleted, and the ledger row.

Two orders. A note filed BEFORE the deletion names the participant; the
walk (main._quarantine_scrub_pass) replaces every note that names them.
A deletion BEFORE the janitor: the recorded game's roster then reads the
anonymised account, so no row naming the participant is filed and no note
is written (the row needs a decision); this is the classification's own
roster comparison, unchanged by item 43.
"""
import asyncio

import main
import qdig_fixtures as fx
import test_qdig_pg as tqp

SECRET = "dhr-filing-secret-for-tests"
FILED = (tqp.A1, tqp.A2, tqp.B1, tqp.B2)


async def _delete(env, sid):
    await env.ex("UPDATE players SET steam_id = 'deleted_dhr2', display_name = '[Deleted User]',"
                 " deleted_at = now() WHERE steam_id = :s", {"s": sid})
    await env.ex("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES (:h)", {"h": main._hash_steam_id(sid)})


def _run(monkeypatch, steps):
    async def body():
        async with tqp.QEnv(monkeypatch) as env:
            monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
            monkeypatch.setattr(main, "_QSCRUB_WALK", {"cursor": None, "owed": None, "clean": True,
                                                       "rows": 0, "entries": 0})
            monkeypatch.setattr(main, "_QSCRUB_HEALTH", {"owed": -1, "oldest_s": -1, "unable": "not run"})
            await env.seed_live()
            return await steps(env, fx.steam(2))
    return asyncio.run(body())


def test_pg_m3_a_note_filed_before_the_deletion_is_replaced_by_the_walk(monkeypatch):
    async def steps(env, heron):
        filed = await main._qdig_janitor_pass()
        before = await env.statuses()
        await _delete(env, heron)
        walk = await main._quarantine_scrub_pass()
        return filed, before, walk, await env.statuses(), heron
    filed, before, walk, after, heron = _run(monkeypatch, steps)
    assert filed == 4, (filed, before)
    assert before[tqp.A1][3] == tqp.NOTE_A and before[tqp.B1][3] == tqp.NOTE_B, "premise: the notes name Heron"
    assert walk["walk_done"] and walk["closed"] == 1, walk
    for q in FILED:
        status, _by, _rv, note = after[q]
        assert status == "filed" and note == main.QSCRUB_TEXT_GONE, (q, after[q])
        assert "heron" not in note.casefold() and heron not in note
    for q in set(after) - set(FILED):
        assert "heron" not in str(after[q][3] or "").casefold(), (q, after[q])


def test_pg_m3_a_deletion_before_the_janitor_files_no_row_naming_the_participant(monkeypatch):
    async def steps(env, heron):
        await _delete(env, heron)
        filed = await main._qdig_janitor_pass()
        return filed, await env.statuses(), heron
    filed, st, heron = _run(monkeypatch, steps)
    assert filed == 0, (filed, st)
    for q in FILED:
        assert st[q] == ("pending", None, False, None), (q, st[q])


def test_pg_m3_control_without_the_deletion_the_note_names_the_player(monkeypatch):
    async def steps(env, _heron):
        filed = await main._qdig_janitor_pass()
        return filed, await env.statuses()
    filed, st = _run(monkeypatch, steps)
    assert filed == 4
    assert st[tqp.A1][3] == tqp.NOTE_A and st[tqp.B1][3] == tqp.NOTE_B
