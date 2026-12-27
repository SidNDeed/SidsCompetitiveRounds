"""One scene for the two test files of an account's deletion and the fair-play
records (test_closed_games_pg.py, test_evidence_forget_pg.py).

Four accounts: G is the one that is deleted, L played G, and C played D as the
control. Each of the two games has a record of every kind from both players, in
the 1v1 and the 2v2 form, the sums of both, and a finding of every form of key.
The case schema, the deletion's call and the ids are test_alt_signals_delete_pg's.
"""
import json
import types
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

import identity_clock_fixtures as icx
import seat_evidence as se
import seat_evidence_fixtures as sfx
import team_evidence_fixtures as tfx
import test_alt_signals_delete_pg as ad
import test_title_ladder_hooks_live as lh

DAY = datetime.now(timezone.utc).date()
KINDS = ("seat", "card", "combat", "identity_clock", "movement")
TABLE = {k: k + "_evidence" for k in KINDS}
# table -> the column that names the account whose own row it is
OWN = {
    "seat_evidence": "seat_player_id", "card_evidence": "seat_player_id",
    "identity_clock_evidence": "seat_player_id", "combat_evidence": "seat_player_id",
    "movement_evidence": "seat_player_id", "team_evidence": "seat_player_id",
    "client_compat_events": "player_id", "card_hand_outside": "recorder_player_id",
    "card_phase_outside": "recorder_player_id", "card_contrib": "subject_player_id",
    "card_player_daily": "subject_player_id", "combat_contrib": "subject_player_id",
    "combat_player_daily": "subject_player_id",
}
TOLD = (*OWN, "seat_evidence_findings")                      # what is recorded and what is said, without the games' rows
ABOUT = (*TOLD, "seat_evidence_games", "card_games", "combat_games", "identity_clock_games")


def jv(v):
    return json.loads(v) if isinstance(v, (str, bytes)) else v


def single(kind):
    """The 1v1 record of one kind, its lists filled."""
    if kind == "seat":
        return sfx.worst_case_record(4)
    if kind == "identity_clock":
        return icx.base_record()
    if kind == "movement":
        return tfx.movement_record(1)
    with open(tfx.CARD_FIXTURE if kind == "card" else tfx.COMBAT_FIXTURE, encoding="utf-8") as f:
        return json.loads(f.read())


async def one(sm, sql, **p):
    async with sm() as db:
        return (await db.execute(text(sql), p)).scalar()


async def do(sm, sql, **p):
    async with sm() as db:
        await db.execute(text(sql), p)
        await db.commit()


async def gone(sm, pid):
    """The deletion's mark alone, set by another session."""
    await do(sm, "UPDATE players SET deleted_at = now() WHERE id = CAST(:p AS uuid)", p=str(pid))


async def own(sm, pid):
    return {t: await one(sm, "SELECT count(*) FROM %s WHERE %s = :p" % (t, col), p=pid) for t, col in OWN.items()}


async def said_of(sm, pid):
    """rule -> how many findings with an item of the account's side. An item that names nobody is not counted."""
    pid, out = str(pid), {}
    async with sm() as db:
        rows = (await db.execute(text(
            "SELECT rule_id, domain, scope, dedup_key, details FROM seat_evidence_findings "
            " WHERE strpos(dedup_key, CAST(:p AS text)) > 0"), {"p": pid})).all()
    for rule, domain, scope, key, details in rows:
        doc, parts = jv(details), key.split("|")
        if domain == "mode" or key.startswith("card win "):
            about_it = pid in (doc.get("player"), se.window_player(key))
        else:
            about_it = ((parts[-2:] if scope == "game" else parts[:2])[0] == pid) in se._item_sides(doc)
        if about_it:
            out[rule] = out.get(rule, 0) + 1
    return out


async def about(sm, pid, but=None, tables=ABOUT):
    """Every row that names the account, whole, as text; without those that
    name `but` too."""
    out = {}
    async with sm() as db:
        for t in tables:
            out[t] = (await db.execute(text(
                "SELECT CAST(x AS text) FROM %s x WHERE strpos(CAST(x AS text), CAST(:p AS text)) > 0 "
                "   AND (CAST(:b AS text) IS NULL OR strpos(CAST(x AS text), CAST(:b AS text)) = 0) ORDER BY 1" % t),
                {"p": str(pid), "b": None if but is None else str(but)})).scalars().all()
    return out


async def setting(sm, key, value):
    await do(sm, "INSERT INTO runtime_settings (key, value) VALUES (:k, :v) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", k=key, v=value)


async def record(db, kind, key, room, seat, other, payload=None, **more):
    row = {"stable_game_key": key, "attach_key": room, "seat_player_id": seat, "other_player_id": other,
           "payload": json.dumps(single(kind) if payload is None else payload), "payload_sha256": "a" * 64, **more}
    if kind == "card":
        row["deal_profile"] = "p"
    return (await lh._insert(db, TABLE[kind], row))["id"]


async def team(db, key, kind, seat, others, payload=None):
    rid = (await lh._insert(db, "team_evidence", {
        "kind": kind, "mode": "2v2", "evidence_key": key, "seat_player_id": seat, "n_others": len(others),
        "payload": json.dumps(tfx.record_for(kind, "2v2", len(others)) if payload is None else payload),
        "digest": "a" * 64, "canon_digest": "b" * 64, "n_bytes": 2}))["id"]
    for slot, o in enumerate(others, start=1):
        await db.execute(text("INSERT INTO team_evidence_others (evidence_id, slot, other_player_id, attached) "
                              "VALUES (:e, :s, :o, true)"), {"e": rid, "s": slot, "o": o})
    return rid


async def finding(db, scope, domain, key, details, match_id=None, flag=None, mode=None, game=None):
    vals = {"scope": scope, "domain": domain, "dedup_key": key, "rule_id": "r1", "rules_rev": "rev1",
            "details": json.dumps(details)}
    vals.update({k: v for k, v in (("match_id", match_id), ("flag_id", flag), ("mode", mode), ("game_id", game))
                 if v is not None})
    return (await lh._insert(db, "seat_evidence_findings", vals))["id"]


async def flag_of(db, mid, sa, sb, a_lo, review, about_="ab"):
    """A posted flag of a match of sa and sb with an item about each (`about_`).
    `review`: None (open), or the word an admin gave."""
    who = {"a": (sa, a_lo), "b": (sb, not a_lo)}
    flag = (await lh._insert(db, "flagged_matches", {
        "match_id": mid, "player_steam_ids": [sa, sb], "flag_reason": "review", "discord_posted_at": None,
        "flag_details": json.dumps({
            "rule_id": "r1", "rules_rev": "rev1", "items": [{"v": 1 + "ab".index(c)} for c in about_],
            "subject_is_lo": [who[c][1] for c in about_], "about_steam_ids": [who[c][0] for c in about_],
            "line": "\n".join("(about player %s) v=%d" % (who[c][0], 1 + "ab".index(c)) for c in about_)})}))["id"]
    await db.execute(text(
        "UPDATE flagged_matches SET discord_posted_at = now(), created_at = now(), review_action = CAST(:r AS text), "
        "  reviewed_at = CASE WHEN CAST(:r AS text) IS NULL THEN NULL ELSE now() END, "
        "  reviewed_by_steam_id = CASE WHEN CAST(:r AS text) IS NULL THEN NULL ELSE '1' END WHERE id = :i"),
        {"i": flag, "r": review})
    return flag


async def match(db, a, b, room):
    mid = (await lh._insert(db, "matches", {
        "player1_id": a, "player2_id": b, "photon_room_id": room, "is_ranked": True, "p1_rounds_won": 5,
        "p2_rounds_won": 3, "winner_id": a, "reported_by": a}))["id"]
    await db.execute(text("UPDATE matches SET ended_at = now() - interval '10 minutes' WHERE id = :i"), {"i": mid})
    return mid


async def plant(sm, a, b, sa, sb, tag, review, about_):
    """One game of a (Steam id sa) and b (sb) with everything of both, and,
    unless `review` is "none", a flag."""
    lo, hi = sorted((a, b), key=str)
    key, room, a_lo = "ranked_%s_000001" % tag, "ranked_%s_000001_r1" % tag, a == lo
    async with sm() as db:
        mid = await match(db, a, b, room)
        recs = {}
        for kind in KINDS:
            await record(db, kind, key, room, a, b)
            recs[kind] = await record(db, kind, key, room, b, a)
        for p in (a, b):
            await lh._insert(db, "client_compat_events", {"player_id": p, "hour_bucket": None})
            for t in ("card_hand_outside", "card_phase_outside"):
                await lh._insert(db, t, {"stable_game_key": key, "pair_lo": lo, "pair_hi": hi,
                                         "recorder_player_id": p, "rules_rev": "rev1",
                                         **({"dealer_player_id": p} if t == "card_hand_outside" else {})})
            await lh._insert(db, "card_contrib", {
                "stable_game_key": key, "pair_lo": lo, "pair_hi": hi, "recorder_player_id": p,
                "subject_player_id": p, "source": "self", "coverage": "one", "deal_profile": "p", "rules_rev": "rev1"})
            await lh._insert(db, "card_player_daily", {
                "subject_player_id": p, "source": "self", "coverage": "one", "deal_profile": "p", "rules_rev": "rev1"})
            await lh._insert(db, "combat_contrib", {"stable_game_key": key, "pair_lo": lo, "pair_hi": hi,
                                                    "subject_player_id": p})
            await lh._insert(db, "combat_player_daily", {"subject_player_id": p})
        await lh._insert(db, "card_hand_outside", {          # a hand b recorded that a dealt
            "stable_game_key": key, "pair_lo": lo, "pair_hi": hi, "recorder_player_id": b, "dealer_player_id": a,
            "phase": 9, "deal": 1, "rules_rev": "rev1"})
        teams = {}
        for kind in KINDS:
            await team(db, "team_%s_000001" % tag, kind, a, [b, None, None])
            teams[kind] = await team(db, "team_%s_000001" % tag, kind, b, [None, a, None])
        flag = None if review == "none" else await flag_of(db, mid, sa, sb, a_lo, review, about_)
        both = {"items": [{"v": 1}, {"v": 2}], "subject_is_lo": [a_lo, not a_lo]}
        only_a = {"items": [{"v": 1}], "subject_is_lo": [a_lo]}
        pair, game = "%s|%s" % (lo, hi), uuid.uuid4()
        found = {
            "both": await finding(db, "game", "seat", "%s|%s" % (key, pair), both, mid, flag),
            "only_a": await finding(db, "game", "card", "card %s|%s" % (key, pair), only_a, mid),
            "combat": await finding(db, "game", "combat", "combat %s|%s" % (key, pair), both, mid),
            "window_a": await finding(db, "sitting", "card", "card win %s|self|one|p|%s" % (a, DAY), only_a),
            "window_b": await finding(db, "sitting", "card", "card win %s|self|one|p|%s" % (b, DAY), only_a),
            "mode_a": await finding(db, "sitting", "mode", "mode 2v2|%s|%s" % (a, DAY),
                                    {"items": [{"v": 1}], "player": str(a)}, mode="2v2", game=game),
            "pair_b": await finding(db, "game", "mode", "pair 2v2|%s|combat|%s" % (game, b), {"items": [{"v": 1}]},
                                    mode="2v2", game=game),
        }
        await db.commit()
    return types.SimpleNamespace(match=mid, flag=flag, found=found, team=teams, recs=recs, key=key, room=room,
                                 a=a, b=b, sa=sa, sb=sb)


async def scene(sm, review="none", about_="ab"):
    """(Steam ids, player ids, the game of G and L, the game of C and D)."""
    s = {n: ad._sid() for n in "GLCD"}
    p = {n: await ad._player(sm, sid) for n, sid in s.items()}
    tag = uuid.uuid4().hex[:8]
    first = await plant(sm, p["G"], p["L"], s["G"], s["L"], tag + "a", review, about_)
    second = await plant(sm, p["C"], p["D"], s["C"], s["D"], tag + "b", review, about_)
    for lane in ("seat", "card", "combat", "identity_clock"):
        await setting(sm, lane + "_evidence_worker", "1")
    return s, p, first, second


async def seen_again(sm, sid):
    """A deleted row that has the raw Steam id again, as the api made one for a purged id seen again until
    delete-ends (migration 518). Such rows are there already, so the row is put in by hand: with and without that patch."""
    async with sm() as db:
        pid = (await lh._insert(db, "players", {"steam_id": sid, "display_name": "[Deleted User]"}))["id"]
        await db.execute(text("UPDATE players SET deleted_at = now() WHERE id = :p"), {"p": pid})
        await db.commit()
        return pid


async def ban(sm, sid, hours, given=2):
    """A ban given `given` days ago that ends in `hours`."""
    now = datetime.now(timezone.utc)
    async with sm() as db:
        await db.execute(text("DELETE FROM player_bans WHERE steam_id = :s"), {"s": sid})
        await db.execute(text(
            "INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at) "
            "VALUES (gen_random_uuid(), :s, 'fixture', '0', :a, :e)"),
            {"s": sid, "a": now - timedelta(days=given), "e": now + timedelta(hours=hours)})
        await db.commit()
