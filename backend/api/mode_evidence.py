"""Review of a player's day in ranked 2v2 and ranked FFA.

The counters are the ones the match tables already hold; nothing is recorded
for this. The rules are the loaded revision's rules of scope mode_sitting: the
SQL each one runs is the review vocabulary's (review_measures), its levels are
the revision's, and this module holds neither. A finding names one player, one
UTC day and the last game of that day, and goes into seat_evidence_findings
under the domain 'mode': the game's id in game_id, and match_id left null,
since that column names a 1v1 match to every reader of the table.

The pass follows the evidence worker's switch and judges the days whose games
changed, on tables of its own: a stored game marks its players' day, each rule
judges the marked days, and what the store holds of those days afterwards is
that answer. A 2v2 game is folded once its series is completed, not when it is
stored, since only then does it count. No finding is posted: MODE_POSTS
names the modes whose findings may reach flagged_matches, and it names none,
because the released in-game list shows no flag of these modes, so nobody
could review one. A rule that asks for posting is judged and stored like any
other; its post is refused here, whatever the revision says, and counted.
"""

from __future__ import annotations

import json

from sqlalchemy import text

import seat_evidence as se      # first: it imports review_boot ahead of the review closure
import review_rules as rr       # noqa: E402

MODE_CURSOR = "mode_sittings"
MODE_POSTS = ()
DAYS_PER_PASS = 500            # scheduling bounds: everything left is taken by a later pass
GAMES_FOLDED_PER_PASS = 5000

# Per mode: the games to fold (ranked, finished, stored inside the window and
# at least the ready lag ago, not folded yet), who sits in them, and one game's
# end with its players in seat order (as the mode's seat rows order them).
FOLD_GAMES = {
    "2v2": text(
        "SELECT m.id, m.created_at, (m.ended_at AT TIME ZONE 'UTC')::date d FROM team_matches m "
        "  JOIN team_series s ON s.id = m.series_id "
        " WHERE m.created_at > now() - make_interval(days => CAST(:h AS int)) "
        "   AND m.created_at <= now() - make_interval(secs => CAST(:lag AS int)) "
        "   AND m.is_ranked IS TRUE AND m.ended_at IS NOT NULL AND s.status = 'completed' "
        "   AND NOT EXISTS (SELECT 1 FROM review_mode_seen v WHERE v.mode = '2v2' AND v.game_id = m.id) "
        " ORDER BY m.created_at, m.id LIMIT CAST(:lim AS int)"),
    "ffa": text(
        "SELECT m.id, m.created_at, (m.ended_at AT TIME ZONE 'UTC')::date d FROM ffa_matches m "
        " WHERE m.created_at > now() - make_interval(days => CAST(:h AS int)) "
        "   AND m.created_at <= now() - make_interval(secs => CAST(:lag AS int)) "
        "   AND m.is_ranked IS TRUE AND m.ended_at IS NOT NULL "
        "   AND NOT EXISTS (SELECT 1 FROM review_mode_seen v WHERE v.mode = 'ffa' AND v.game_id = m.id) "
        " ORDER BY m.created_at, m.id LIMIT CAST(:lim AS int)"),
}
FOLD_SEATS = {
    "2v2": text(
        "SELECT m.id, unnest(ARRAY[m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id]) pid FROM team_matches m "
        " WHERE m.id = ANY(CAST(:ids AS uuid[]))"),
    "ffa": text(
        "SELECT t.match_id id, t.player_id pid FROM ffa_match_players t "
        " WHERE t.match_id = ANY(CAST(:ids AS uuid[]))"),
}
GAME_PLAYERS = {
    "2v2": text(
        "SELECT p.id, p.steam_id, m.ended_at FROM team_matches m "
        "  JOIN players p ON p.id IN (m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id) "
        " WHERE m.id = CAST(:g AS uuid) "
        " ORDER BY array_position(ARRAY[m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id], p.id)"),
    "ffa": text(
        "SELECT p.id, p.steam_id, m.ended_at FROM ffa_matches m "
        "  JOIN ffa_match_players t ON t.match_id = m.id JOIN players p ON p.id = t.player_id "
        " WHERE m.id = CAST(:g AS uuid) ORDER BY p.steam_id COLLATE \"C\""),
}
FLAG_COLUMN = {"2v2": "team_match_id", "ffa": "ffa_match_id"}


async def _fold(db, rs, limit: int) -> int:
    """Mark the days of the games not folded yet, at most `limit` of each mode,
    and record those games in review_mode_seen, in the caller's transaction. The
    ledger is by game, not by a last time read: created_at is a transaction's
    stamp, not its place in commit order, so a game committed after a later
    -stamped one was folded is still found by its absence. A revision review_mode_seen was not filled under empties it, so the window
    is read again under the new rules. Every player of a folded game is marked,
    whatever his seat did: the check itself decides who counts. Returns the
    games folded."""
    await db.execute(text(
        "INSERT INTO review_cursor (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
        {"n": MODE_CURSOR})
    cur = (await db.execute(text(
        "SELECT rules_rev FROM review_cursor WHERE name = :n FOR UPDATE"), {"n": MODE_CURSOR})).scalar()
    if cur != rs.rev:
        await db.execute(text("DELETE FROM review_mode_seen"))
        await db.execute(text(
            "UPDATE review_cursor SET rules_rev = :rev, updated_at = now() WHERE name = :n"),
            {"rev": rs.rev, "n": MODE_CURSOR})
    horizon = rs.mode_horizon_days()
    await db.execute(text(
        "DELETE FROM review_mode_seen WHERE created_at <= now() - make_interval(days => CAST(:h AS int))"),
        {"h": horizon})
    folded = 0
    for mode, games_sql in FOLD_GAMES.items():
        games = (await db.execute(games_sql, {"h": horizon, "lag": se.READY_LAG_S,
                                              "lim": limit})).mappings().all()
        if not games:
            continue
        ids = [str(g["id"]) for g in games]
        day = {str(g["id"]): g["d"] for g in games}
        seats = (await db.execute(FOLD_SEATS[mode], {"ids": ids})).mappings().all()
        keys = sorted({(str(s["pid"]), day[str(s["id"])]) for s in seats})
        await db.execute(text(
            "INSERT INTO review_mode_dirty (mode, player_id, day) "
            "SELECT CAST(:m AS varchar), k.p, k.d FROM unnest(CAST(:p AS uuid[]), CAST(:d AS date[])) k (p, d) "
            "ON CONFLICT (mode, player_id, day) DO UPDATE SET marked_at = now()"),
            {"m": mode, "p": [k[0] for k in keys], "d": [k[-1] for k in keys]})
        await db.execute(text(
            "INSERT INTO review_mode_seen (mode, game_id, created_at) "
            "SELECT CAST(:m AS varchar), k.g, k.t "
            "  FROM unnest(CAST(:g AS uuid[]), CAST(:t AS timestamptz[])) k (g, t) "
            "ON CONFLICT (mode, game_id) DO NOTHING"),
            {"m": mode, "g": ids, "t": [g["created_at"] for g in games]})
        folded += len(games)
    return folded


async def upsert_mode_finding(db, mode: str, dedup_key: str, rule_id: str, rules_rev: str,
                              game_id, details: dict) -> int:
    """One row per (player, mode, day) and rule. As seat_evidence.upsert_finding,
    a repeat with the same details leaves changed_at alone."""
    row = (await db.execute(text(
        "INSERT INTO seat_evidence_findings "
        "  (scope, domain, mode, game_id, dedup_key, rule_id, rules_rev, details) "
        "VALUES ('sitting', 'mode', CAST(:mode AS varchar), CAST(:g AS uuid), :k, :rid, :rev, CAST(:d AS jsonb)) "
        "ON CONFLICT (domain, scope, dedup_key, rule_id) DO UPDATE SET "
        "  details = EXCLUDED.details, rules_rev = EXCLUDED.rules_rev, game_id = EXCLUDED.game_id, "
        "  changed_at = CASE WHEN seat_evidence_findings.details = EXCLUDED.details "
        "                    THEN seat_evidence_findings.changed_at ELSE now() END, "
        "  computed_at = now() "
        "RETURNING id"), {"mode": mode, "g": str(game_id), "k": dedup_key, "rid": rule_id,
                          "rev": rules_rev, "d": json.dumps(details)})).first()
    return int(row[0])


async def post_mode_finding(db, finding_id: int, rs) -> str:
    """What becomes of a stored finding: "shadow" while its rule does not ask
    for posting, "refused" while its mode is not one of MODE_POSTS (the module
    text), whatever the rule asks. Past both, the finding's flag, under the
    finding's row lock as in seat_evidence.post_finding: player_steam_ids holds
    the marked player alone, because the moderator log names everyone in it as
    affected; the game's other players and those the rule cannot tell apart
    stand in the details."""
    f = (await db.execute(text(
        "SELECT id, rule_id, mode, game_id, details, flag_id FROM seat_evidence_findings "
        "WHERE id = :i AND domain = 'mode' FOR UPDATE"), {"i": finding_id})).mappings().first()
    rule = rs.rule(f["rule_id"]) if f is not None else None
    if rule is None or rule.effect != "flag" or not rule.post:
        return "shadow"
    if f["mode"] not in MODE_POSTS:
        return "refused"
    details = se._jsonv(f["details"])
    players = (await db.execute(GAME_PLAYERS[f["mode"]], {"g": str(f["game_id"])})).mappings().all()
    marked = [p for p in players if str(p["id"]) == details["player"]]
    if not marked:
        return "no_game"
    if rule.post_since is not None and marked[0]["ended_at"] < rule.post_since:
        return "shadow"
    flag = se.review_flag_payload(rs, rule, f["id"], details)
    flag.update({"mode": f["mode"], "not_separable": details["not_separable"],
                 "also_in_game": [p["steam_id"] for p in players if p["id"] != marked[0]["id"]]})
    det = json.dumps(flag)
    if f["flag_id"] is not None:
        await db.execute(text(
            "UPDATE flagged_matches SET flag_details = CAST(:d AS jsonb) "
            "WHERE id = :fid AND flag_details IS DISTINCT FROM CAST(:d AS jsonb)"),
            {"d": det, "fid": f["flag_id"]})
        return "updated"
    fid = (await db.execute(text(
        "INSERT INTO flagged_matches (id, " + FLAG_COLUMN[f["mode"]] + ", player_steam_ids, flag_reason, "
        "  flag_details, auto_invalidated, restoration_required, discord_evidence_revision, created_at) "
        "VALUES (gen_random_uuid(), CAST(:g AS uuid), CAST(:ids AS varchar[]), 'review', CAST(:d AS jsonb), "
        "  false, false, :one, now()) RETURNING id"),
        {"g": str(f["game_id"]), "ids": [marked[0]["steam_id"]], "one": 1, "d": det})).scalar_one()
    await db.execute(text("UPDATE seat_evidence_findings SET flag_id = :fid WHERE id = :i"),
                     {"fid": fid, "i": finding_id})
    return "posted"


# The unflagged findings of one rule on the judged days that its answer does not
# hold. A day the window opens in is judged on part of its games, so nothing is
# removed there.
NOT_PRODUCED = text(
    "DELETE FROM seat_evidence_findings f USING review_mode_dirty k "
    " WHERE f.domain = 'mode' AND f.rule_id = :rid AND f.flag_id IS NULL "
    "   AND k.mode = CAST(:mode AS varchar) AND k.marked_at <= CAST(:snap AS timestamptz) "
    "   AND k.day > (now() AT TIME ZONE 'UTC')::date - CAST(:window_days AS int) "
    "   AND f.dedup_key = 'mode ' || k.mode || '|' || CAST(k.player_id AS text) || '|' || to_char(k.day, 'YYYY-MM-DD') "
    "   AND NOT (f.dedup_key = ANY(CAST(:produced AS varchar[])))")


async def mode_pass(session_factory, state=None, *, limit: int = DAYS_PER_PASS,
                    mark_limit: int = GAMES_FOLDED_PER_PASS) -> dict:
    """The revision's mode rules over the oldest marked days (at most `limit`
    per pass; the rest wait for the next), each rule in its own transaction.
    The marks are cleared only when every rule succeeded, so a failed rule is
    retried. A finding of a judged day that its rule no longer names is removed
    with it, unless it has a flag. A note opens nothing and is stored nowhere:
    its hits are counted.
    posts_refused counts the findings whose rule asks for a post."""
    rs = state.ruleset if state is not None else None
    if rs is None or not rs.mode_rules:
        return {"evaluated": 0, "fired": 0, "rule_errors": 0}
    async with session_factory() as db:
        if await se.setting(db, "seat_evidence_worker") != "1":
            return {"off": 1}
        folded = await _fold(db, rs, mark_limit)
        await db.commit()
        snap = (await db.execute(text(
            "SELECT marked_at FROM review_mode_dirty ORDER BY marked_at "
            "OFFSET (CAST(:lim AS int) - 1) LIMIT 1"), {"lim": limit})).scalar()
        if snap is None:
            snap = (await db.execute(text("SELECT max(marked_at) FROM review_mode_dirty"))).scalar()
        n = 0 if snap is None else (await db.execute(text(
            "SELECT count(*) FROM review_mode_dirty WHERE marked_at <= :s"), {"s": snap})).scalar()
    stats = {"folded_games": folded, "evaluated": int(n or 0), "fired": 0, "notes": 0, "rule_errors": 0,
             "posts_refused": 0, "removed": 0}
    if snap is None:
        return stats
    for rule in rs.mode_rules:
        async with session_factory() as db:
            try:
                fired = refused = 0
                sql, binds = rs.mode_statement(rule)
                binds["snap"] = snap
                rows = (await db.execute(text(sql), binds)).mappings().all()
                items = rs.mode_items(rule, rows)
                if rule.effect != "flag":
                    stats["notes"] += len(items)
                    continue
                for mode, dedup, game_id, details in items:
                    fid = await upsert_mode_finding(db, mode, dedup, rule.id, rs.rev, game_id, details)
                    fired += 1
                    if await post_mode_finding(db, fid, rs) == "refused":
                        refused += 1
                removed = (await db.execute(NOT_PRODUCED, {
                    "rid": rule.id, "mode": rr.mode_word(rule), "snap": snap,
                    "window_days": rule.sitting[1]["window_days"], "produced": [i[1] for i in items]})).rowcount
                await db.commit()
                stats["fired"] += fired
                stats["removed"] += removed
                stats["posts_refused"] += refused
            except Exception:                 # noqa: BLE001 -- counted, next rule
                await db.rollback()
                stats["rule_errors"] += 1
    if not stats["rule_errors"]:
        async with session_factory() as db:
            await db.execute(text("DELETE FROM review_mode_dirty WHERE marked_at <= :s"), {"s": snap})
            await db.commit()
    return stats


async def worker_step(session_factory, state, purge: bool) -> None:
    """The worker's one call: the pass, the purge when asked, and the line of
    both. Whatever fails here is counted by its type and stays here, so the
    1v1, card, combat and identity passes of the same round never see it."""
    out = {}
    for name, step in (("sittings", lambda: mode_pass(session_factory, state)),
                       ("purge", lambda: mode_purge_pass(session_factory) if purge else None)):
        try:
            job = step()
            out[name] = await job if job is not None else None
        except Exception as e:                # noqa: BLE001 -- named, never raised
            out[name] = "error: " + type(e).__name__
    print(f"[MODES] sittings={out['sittings']} purge={out['purge']}", flush=True)


async def mode_purge_pass(session_factory) -> dict:
    """Retention: a finding of a mode with no flag, a year after it last changed
    (the 1v1 findings' term). The 1v1 purge leaves these rows alone."""
    async with session_factory() as db:
        if await se.setting(db, "seat_evidence_purge") != "1":
            return {"off": 1}
        n = (await db.execute(text(
            "DELETE FROM seat_evidence_findings WHERE domain = 'mode' AND flag_id IS NULL "
            "  AND changed_at < now() - make_interval(days => CAST(:d AS int))"),
            {"d": se.FINDING_RETENTION_DAYS})).rowcount
        await db.commit()
    return {"findings": n}
