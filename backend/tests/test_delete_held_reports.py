"""Item 43 (DELETE-HELD-REPORTS-1), the checks that need no database: the
held-report rewrite (main._qscrub_rewrite) and the digest's name rule
(main._qdig_name) on bodies built from the report schema itself.

Ids and names are invented fixture values: ids from cf_asm.STEAM_BASE, names
made of letters no player chose. The live checks (the deletion route, the
janitor's pass, the outputs and the actions on PostgreSQL) are in
test_delete_held_reports_pg.py. Each check's mutant and its red line are in
the lane's MUTANTS.md.
"""
import json
import os
import sys
import typing

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_asm  # noqa: E402
import main  # noqa: E402
import schemas  # noqa: E402

IDS = [str(cf_asm.STEAM_BASE + 43_000 + k) for k in range(4)]
TOKENS = ["Qzxv%sHeldToken" % c for c in "ABCD"]
GONE = 1            # the entry of IDS[1] / TOKENS[1] is the deleted account's


def _str_fields(model):
    """The str fields of a pydantic model with their max_length (None: no bound)."""
    out = {}
    for name, f in model.model_fields.items():
        ann = f.annotation
        args = typing.get_args(ann)
        if ann is str or str in args:
            mx = None
            for m in f.metadata:
                if getattr(m, "max_length", None) is not None:
                    mx = m.max_length
            out[name] = mx
    return out


def _fill(model, values: dict, token: str, sid: str) -> dict:
    """values plus every other str field of `model` that can hold the token
    and the id (both if they fit, else the token, else nothing)."""
    both = "%s %s" % (token, sid)
    for name, mx in _str_fields(model).items():
        if name in values:
            continue
        if mx is None or mx >= len(both):
            values[name] = both
        elif mx >= len(token):
            values[name] = token
    return values


def planted_body(*, gone=(GONE,)) -> str:
    """An FFA body in which every entry carries its id and token in every
    place the schema gives a string, the gone entries' id also in winner and
    reporter, plus one unexpected nested place and one unexpected number per
    gone id; returned as JSON text with a float written as 12.50."""
    players = []
    for k, (sid, tok) in enumerate(zip(IDS, TOKENS)):
        tele = _fill(schemas.TeamPlayerTelemetry, {"active_seconds": 12.5}, tok, sid)
        card = _fill(schemas.CardPick, {"pick_order": 1, "round_number": 1}, tok, sid)
        offer = _fill(schemas.CardOfferEntry, {"round_number": 1}, tok, sid)
        entry = _fill(schemas.FfaPlayerEntry, {
            "steam_id": sid, "display_name": tok, "slot": k, "rounds_won": 5 - k,
            "points_total": 10 - k, "kills": 7 + k, "cards": [card], "card_offers": [offer],
            "telemetry": tele}, tok, sid)
        players.append(schemas.FfaPlayerEntry.model_validate(entry).model_dump(mode="json"))
    g = gone[0]
    top = _fill(schemas.FfaMatchReport, {
        "lobby_id": "00000000-0000-0000-0000-000000000043", "players": players,
        "winner_steam_id": IDS[g], "reported_by_steam_id": IDS[g],
        "photon_room_id": "ffa_0123456789ab_r2"}, TOKENS[g], IDS[g])
    body = schemas.FfaMatchReport.model_validate(top).model_dump(mode="json")
    for g in gone:
        body.setdefault("x_unexpected", {"deep": []})["deep"].append({"who": TOKENS[g], "id": IDS[g]})
        body["x_number_%d" % g] = int(IDS[g])
        body["players"][g]["x_note"] = {"nested": [TOKENS[g]]}
    text = json.dumps(body)
    return text.replace('"active_seconds": 12.5', '"active_seconds": 12.50')


def _entries(text):
    return json.loads(text)["players"]


# -- P1: the property ----------------------------------------------------------------------------

def test_p1_a_rewrite_removes_the_gone_id_and_name_everywhere_and_keeps_every_other():
    src = planted_body()
    assert IDS[GONE] in src and TOKENS[GONE] in src
    out, n = main._qscrub_rewrite(src, {IDS[GONE]})
    assert out is not None and n == 1
    assert IDS[GONE] not in out, "the deleted account's id is still in the body"
    assert TOKENS[GONE] not in out, "the name the deleted account's entry carried is still in the body"
    for k in range(4):
        if k == GONE:
            continue
        assert IDS[k] in out and TOKENS[k] in out, k
    before, after = _entries(src), _entries(out)
    for k in range(4):
        for f in ("rounds_won", "points_total", "kills", "slot", "left_early", "absent"):
            assert before[k][f] == after[k][f], (k, f)
        if k != GONE:
            assert after[k]["steam_id"] == IDS[k] and after[k]["display_name"] == TOKENS[k]
    assert after[GONE]["steam_id"] == "%017d" % (GONE + 1)
    assert after[GONE]["display_name"] == main.QSCRUB_DELETED_NAME
    assert json.loads(out)["winner_steam_id"] == after[GONE]["steam_id"]
    assert json.loads(out)["reported_by_steam_id"] == after[GONE]["steam_id"]
    # every number is written back as the body held it
    assert '"active_seconds":12.50' in out.replace(" ", "")
    # a second pass changes nothing
    assert main._qscrub_rewrite(out, {IDS[GONE]}) == (None, 0)


def test_p1_the_rewritten_body_still_reads_as_a_report():
    """The reader every output and action uses reads the rewritten body (the
    marker is seventeen digits and distinct); an unplanted valid body."""
    rep = cf_body()
    out, _n = main._qscrub_rewrite(rep, {IDS[GONE]})
    v = main._qdig_read_body({"mode": "ffa", "payload": out, "photon_room_id": None})
    assert v["ok"] is True, v
    assert main._qscrub_report_scrubbed(v["report"]) is True
    assert main._qscrub_signature(v["report"]) == main.QSCRUB_FORM


def cf_body() -> str:
    players = [{"steam_id": sid, "display_name": tok, "slot": k, "rounds_won": 5 - k,
                "points_total": 10 - k, "kills": 1, "left_early": False, "absent": False}
               for k, (sid, tok) in enumerate(zip(IDS, TOKENS))]
    return json.dumps({"lobby_id": "00000000-0000-0000-0000-000000000043", "players": players,
                       "winner_steam_id": IDS[0], "reported_by_steam_id": IDS[0],
                       "photon_room_id": "ffa_0123456789ab_r2", "is_ranked": True,
                       "hmac_signature": "0" * 64})


# -- P2: the key ------------------------------------------------------------------------------------

def test_p2_only_the_given_ids_are_rewritten():
    src = planted_body()
    assert main._qscrub_rewrite(src, set()) == (None, 0)
    assert main._qscrub_rewrite(src, {str(cf_asm.STEAM_BASE + 1)}) == (None, 0)
    # a marker is never an id to rewrite
    assert main._qscrub_rewrite(src, {"%017d" % 2}) == (None, 0)


# -- P3: the marker ---------------------------------------------------------------------------------

def test_p3_markers_are_distinct_per_entry_and_never_an_account_id():
    src = planted_body(gone=(1, 2))
    out, n = main._qscrub_rewrite(src, {IDS[1], IDS[2]})
    assert n == 2
    ent = _entries(out)
    assert ent[1]["steam_id"] != ent[2]["steam_id"]
    assert all(main._qscrub_is_marker(ent[k]["steam_id"]) for k in (1, 2))
    assert not any(main._qscrub_is_marker(s) for s in IDS)
    # a later rewrite of another entry keeps both and adds a third marker
    out2, n2 = main._qscrub_rewrite(out, {IDS[3]})
    ent2 = _entries(out2)
    assert n2 == 1 and len({ent2[k]["steam_id"] for k in (1, 2, 3)}) == 3


def test_p3_two_entries_of_one_id_get_two_markers():
    body = json.loads(cf_body())
    body["players"][2]["steam_id"] = IDS[1]
    out, n = main._qscrub_rewrite(json.dumps(body), {IDS[1]})
    ent = _entries(out)
    assert n == 2 and ent[1]["steam_id"] != ent[2]["steam_id"]


# -- P4: a name a kept player also carries ----------------------------------------------------------

def test_p4_a_shared_name_stays_on_the_kept_player():
    body = json.loads(cf_body())
    body["players"][1]["display_name"] = body["players"][2]["display_name"] = "SharedNm"
    body["timeline"] = "SharedNm left"
    out, _n = main._qscrub_rewrite(json.dumps(body), {IDS[1]})
    b = json.loads(out)
    assert b["players"][1]["display_name"] == main.QSCRUB_DELETED_NAME
    assert b["players"][2]["display_name"] == "SharedNm" and b["timeline"] == "SharedNm left"


# -- P5: the digest's name rule ---------------------------------------------------------------------

def test_p5_the_digest_names_a_ledger_id_and_a_marker_deleted_and_falls_back_only_after_the_read():
    facts = main._qdig_empty_facts()
    assert facts["purged"] is None
    # the ledger not read: no name the body carried
    assert main._qdig_name(facts, IDS[1], TOKENS[1]) == "unknown player"
    facts["purged"] = {IDS[1]}
    assert main._qdig_name(facts, IDS[1], TOKENS[1]) == "deleted player"
    assert main._qdig_name(facts, "%017d" % 2, main.QSCRUB_DELETED_NAME) == "deleted player"
    # control: an id the ledger does not record falls back to the carried name
    assert main._qdig_name(facts, IDS[2], TOKENS[2]) == TOKENS[2]


def test_p5_the_feed_keys_of_a_body_with_a_ledger_id_carry_no_carried_name():
    row = {"id": "q1", "mode": "ffa", "reason": "lobby_completed", "group_id": None,
           "photon_room_id": None, "player_ids": [], "payload": cf_body(),
           "created_at": None, "digest_posted_at": None}
    body = main._qdig_read_body(row)
    facts = main._qdig_empty_facts()
    facts["purged"] = {IDS[0]}           # the winner and reporter
    v = main._qdig_classify(row, body, facts)
    out = json.dumps(main._qdig_feed_keys(row, v, facts, None), default=str)
    assert TOKENS[0] not in out and IDS[0] not in out
    assert TOKENS[1] in out                 # control: the kept players' carried names


# -- P6: the triage note ----------------------------------------------------------------------------

def test_p6_a_review_note_loses_the_gone_name_and_id():
    note = "auto-filed: kills differ for 1 player (%s 7 against 8) %s" % (TOKENS[1], IDS[1])
    out = main._qscrub_note(note, cf_body(), {IDS[1]})
    assert TOKENS[1] not in out and IDS[1] not in out
    assert main._qscrub_note(note, cf_body(), set()) == note
