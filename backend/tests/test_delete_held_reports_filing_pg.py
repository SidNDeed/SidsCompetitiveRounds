"""Item 43 (DELETE-HELD-REPORTS-1), the filing output on live PostgreSQL: the
janitor's filed note (main._qdig_janitor_pass, _qdig_filed_note) names a
deleted participant "deleted player", never by the name the report carried
or by its id, and names every other participant as before.

The harness is test_qdig_pg's QEnv (test_ffa_quarantine_triage's Env, its
schema and its DSN, RJ_TRIAGE_TEST_PG_DSN; a missing DSN FAILS there). The
rows are the six live rows of 16 Nov 2026 with invented names and ids
(qdig_fixtures). The deletion is written as delete_player_data leaves it:
the players row renamed and marked deleted, and the ledger row.
"""
import asyncio

import main
import qdig_fixtures as fx
import test_qdig_pg as tqp

SECRET = "dhr-filing-secret-for-tests"


def _filed(monkeypatch, delete_heron):
    async def body():
        async with tqp.QEnv(monkeypatch) as env:
            monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
            await env.seed_live()
            heron = fx.steam(2)
            if delete_heron:
                await env.ex("UPDATE players SET steam_id = 'deleted_dhr2', display_name = '[Deleted User]',"
                             " deleted_at = now() WHERE steam_id = :s", {"s": heron})
                await env.ex("INSERT INTO deleted_steam_ids (steam_id_hash) VALUES (:h)",
                             {"h": main._hash_steam_id(heron)})
            filed = await main._qdig_janitor_pass()
            return filed, await env.statuses(), heron
    return asyncio.run(body())


def test_pg_m3_the_filed_note_names_a_deleted_participant_deleted_player(monkeypatch):
    filed, st, heron = _filed(monkeypatch, True)
    assert filed == 4, (filed, st)
    notes = [st[q][3] for q in (tqp.A1, tqp.A2, tqp.B1, tqp.B2)]
    for note in notes:
        assert note and "heron" not in note.casefold() and heron not in note, note
        assert "deleted player" in note, note
    assert all("Iris" in n for n in notes[:2]), notes


def test_pg_m3_control_without_the_deletion_the_note_names_the_player(monkeypatch):
    filed, st, _heron = _filed(monkeypatch, False)
    assert filed == 4
    assert st[tqp.A1][3] == tqp.NOTE_A and st[tqp.B1][3] == tqp.NOTE_B
