"""Review of a player's day in ranked 2v2 and ranked FFA.

The counters are the ones the match tables already hold; nothing is recorded
for this. The rules are the loaded revision's rules of scope mode_sitting: the
SQL each one runs is the review vocabulary's (review_measures), its levels are
the revision's, and this module holds neither. A finding names one player, one
UTC day and the last game of that day, and goes into seat_evidence_findings
under the domain 'mode': the game's id in game_id, and match_id left null,
since that column names a 1v1 match to every reader of the table.

The pass follows the evidence worker's switch. Every run judges each rule's
whole window again and leaves the store holding that answer: any game stored,
made invalid or completed since can change a player's own record, and with it
the answer for any day. No finding is posted: MODE_POSTS names the modes whose
findings may reach flagged_matches, and it names none, because the released
in-game list shows no flag of these modes, so nobody could review one. A rule
that asks for posting is judged and stored like any other; its post is refused
here, whatever the revision says, and counted.
"""

from __future__ import annotations

import json
import time

from sqlalchemy import text

import seat_evidence as se

MODE_POSTS = ()
STEP_S = 120                   # the step's statements together, the purge's among them
PURGE_S = 30                   # the purge's
STATEMENT_S = 60               # one statement
CUT_STATE = "57014"            # the server's code for a statement it ended at its time limit (query_canceled)
KEEP_S = 5                     # what a rule's second reading leaves of the step: time to store, mark and commit
LIMIT_SQL = text("SELECT set_config('statement_timeout', CAST(:ms AS text), true)")
_clock = time.monotonic

# Per mode: one game's end with its players in seat order (as the mode's seat
# rows order them).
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
    if await se.any_gone(db, [p["id"] for p in players]):
        return "closed"
    if rule.post_since is not None and marked[0]["ended_at"] < rule.post_since:
        return "shadow"
    flag = se.review_flag_payload(rs, rule, f["id"], details)
    flag.update({"mode": f["mode"], "not_separable": details["not_separable"],
                 "also_in_game": [p["steam_id"] for p in players if p["id"] != marked[0]["id"]]})
    det = json.dumps(flag)
    if f["flag_id"] is not None:
        # A reviewed flag keeps the details its verdict was given on, as in
        # seat_evidence.post_finding, and its game. An open one follows the
        # finding to a newer last game of the day and is posted again for it.
        column = FLAG_COLUMN[f["mode"]]
        await db.execute(text(
            "UPDATE flagged_matches SET flag_details = CAST(:d AS jsonb), " + column + " = CAST(:g AS uuid), "
            "  discord_posted_at = CASE WHEN " + column + " = CAST(:g AS uuid) THEN discord_posted_at END, "
            "  discord_evidence_revision = discord_evidence_revision "
            "    + CASE WHEN flag_details IS NOT DISTINCT FROM CAST(:d AS jsonb) THEN 1 ELSE 0 END "
            "WHERE id = :fid AND reviewed_at IS NULL "
            "  AND (flag_details IS DISTINCT FROM CAST(:d AS jsonb) "
            "       OR " + column + " IS DISTINCT FROM CAST(:g AS uuid))"),
            {"d": det, "fid": f["flag_id"], "g": str(f["game_id"])})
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


# The unflagged findings of one rule on the days its statement judged that its
# answer does not hold. The day is the last part of the key (mode_items).
NOT_PRODUCED = text(
    "DELETE FROM seat_evidence_findings "
    " WHERE domain = 'mode' AND scope = 'sitting' AND rule_id = :rid AND flag_id IS NULL "
    "   AND substring(dedup_key from '[^|]*$') COLLATE \"C\" "
    "       >= to_char((now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int), 'YYYY-MM-DD') "
    "   AND NOT (dedup_key = ANY(CAST(:produced AS varchar[])))")
# The flagged ones of the same rule and days stand. They are marked as
# seat_evidence's are (its columns unfound_rev and unfound_at), with the
# revision only for the keys in :answered (_answered_days). After a second
# reading that failed (:failed) nothing new is known of these days, so a mark
# that names this revision stands as an earlier run made it.
FLAGGED_LEFT = text(
    "SELECT dedup_key FROM seat_evidence_findings "
    " WHERE domain = 'mode' AND scope = 'sitting' AND rule_id = :rid AND flag_id IS NOT NULL "
    "   AND substring(dedup_key from '[^|]*$') COLLATE \"C\" "
    "       >= to_char((now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int), 'YYYY-MM-DD') "
    "   AND NOT (dedup_key = ANY(CAST(:produced AS varchar[])))")
UNFOUND = text(
    "UPDATE seat_evidence_findings SET "
    "  unfound_rev = CASE WHEN dedup_key = ANY(CAST(:answered AS varchar[])) THEN CAST(:rev AS varchar) END, "
    "  unfound_at = clock_timestamp() "
    " WHERE domain = 'mode' AND scope = 'sitting' AND rule_id = :rid AND flag_id IS NOT NULL "
    "   AND substring(dedup_key from '[^|]*$') COLLATE \"C\" "
    "       >= to_char((now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int), 'YYYY-MM-DD') "
    "   AND NOT (dedup_key = ANY(CAST(:produced AS varchar[]))) "
    "   AND (unfound_at IS NULL OR unfound_at < computed_at OR unfound_rev IS DISTINCT FROM "
    "        CASE WHEN dedup_key = ANY(CAST(:answered AS varchar[])) THEN CAST(:rev AS varchar) END) "
    "   AND NOT (CAST(:failed AS boolean) AND unfound_rev IS NOT DISTINCT FROM CAST(:rev AS varchar) "
    "            AND unfound_at >= computed_at)")


# A player's day that holds a game with a deleted player is closed
# (seat_evidence.open_pair): the findings' keys of every such day.
_DAY = "'|' || to_char((m.ended_at AT TIME ZONE 'UTC')::date, 'YYYY-MM-DD') "
_SINCE = "m.ended_at >= CAST((now() AT TIME ZONE 'UTC')::date - CAST(:days_back AS int) - 1 AS timestamp) AT TIME ZONE 'UTC' "
CLOSED_DAYS = text(
    "SELECT 'mode 2v2|' || CAST(q.id AS text) || " + _DAY +
    "  FROM team_matches m JOIN players q ON q.id IN (m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id) "
    " WHERE " + _SINCE + " AND EXISTS (SELECT 1 FROM players gone WHERE gone.deleted_at IS NOT NULL "
    "        AND gone.id IN (m.t1a_id, m.t1b_id, m.t2a_id, m.t2b_id)) "
    "UNION SELECT 'mode ffa|' || CAST(q.player_id AS text) || " + _DAY +
    "  FROM ffa_matches m JOIN ffa_match_players q ON q.match_id = m.id "
    " WHERE " + _SINCE + " AND EXISTS (SELECT 1 FROM ffa_match_players t JOIN players gone ON gone.id = t.player_id "
    "        WHERE t.match_id = m.id AND NOT t.absent AND gone.deleted_at IS NOT NULL)")


async def _closed_days(timed, days_back) -> set:
    return set((await timed.execute(CLOSED_DAYS, {"days_back": days_back})).scalars().all())


async def _day_rows(timed, rs, rule, days_back, opened):
    """The rows of a mode rule's statement over the days from `days_back` on,
    with the binds of `opened` in place of the rule's own."""
    sql, binds = rs.mode_statement(rule)
    binds.update(opened, days_back=days_back)
    return (await timed.execute(text(sql), binds)).mappings().all()


async def _answered_days(timed, rs, rule, days) -> tuple:
    """The keys of the rule's flagged findings on the days of `days` (the binds
    of the removal) that the run did not produce and that its statement could
    judge, and how many second readings failed (one at most). The statement, run once
    more with its levels open (seat_evidence.LEVELS_OPEN), returns such a key:
    its player's day was judged and did not fire. A key it does not return is a
    day that could not be judged. With no such finding nothing further is read.

    That second reading runs in a savepoint and ends KEEP_S before the step
    does. One that fails or is cut costs its own answer alone: no key is
    answered for, and the rule's findings are stored all the same. It is not
    tried again in this run."""
    left = {r[0] for r in (await timed.execute(FLAGGED_LEFT, days)).all()}
    opened = se.LEVELS_OPEN.get(rule.sitting[0].name)
    rows, failed = [], 0
    if left and opened is not None:
        try:
            async with timed.db.begin_nested():
                rows = await _day_rows(_Timed(timed.db, timed.end - KEEP_S), rs, rule, days["days_back"], opened)
        except Exception:                     # noqa: BLE001 -- counted by the pass, the rule's findings stand
            failed = 1
    judged = {item[1] for item in rs.mode_items(rule, rows)}
    return sorted(left & judged), failed


class OutOfTime(Exception):
    """The step's time is used up, so the statement was not sent."""


class _Timed:
    """A session whose every statement may take STATEMENT_S, and never past `end`."""

    def __init__(self, db, end):
        self.db, self.end = db, end

    async def execute(self, sql, params=None):
        left = int(min(STATEMENT_S, self.end - _clock()) * 1000)
        if left <= 0:
            raise OutOfTime()
        await self.db.execute(LIMIT_SQL, {"ms": str(left)})
        return await self.db.execute(sql, params or {})


def _was_cut(exc) -> bool:
    """True for OutOfTime, and for a statement the server ended at its time limit (query_canceled)."""
    todo = [exc]
    while todo:
        e = todo.pop()
        if isinstance(e, OutOfTime) or getattr(e, "sqlstate", None) == CUT_STATE:
            return True
        todo += [x for x in (getattr(e, "orig", None), getattr(e, "__cause__", None)) if x is not None]
    return False


# The check the next pass begins with. It lives in this process: after a restart the first check begins again.
_TURN = {"next": None}


async def mode_pass(session_factory, state=None, end=None) -> dict:
    """Every mode rule of the revision over every day of its own window. A rule
    judges one mode and runs in one transaction: its statement and all that
    reads the days again, the findings it names stored, then the removal of its
    unflagged findings on the same days that it did not name. An error rolls that rule back, removal
    included, and the next rule runs. now() is one instant for the whole
    transaction, so the statement and the removal mean the same days: the
    window's less the one it opens in, which holds a part of its games. A
    finding of an older day stands as last judged until the purge; one with a
    flag, or of a rule this revision does not have, is never removed here. A
    flagged one the run named is cleared of its mark, and one it did not name
    is marked, with the revision where the statement could judge its day
    (_answered_days). That takes the rule's statement a second time out of the
    same step; with no flagged finding left over it does not run.

    evaluated counts the rules judged. A rule that was not keeps the findings
    it had, and is counted as one of three: rule_errors, cut (out of time
    while it ran), not_run (no time was left to begin it; `end` is the clock's
    second the step ends). A rule whose second reading failed or was cut was
    judged: it is in evaluated, and in rule_errors too.

    The turn: a rule that was cut when it began a pass does not begin the next
    one. The next pass begins with the first other rule that was cut or not
    run, else with the next in turn. If it did begin again, two rules that are
    cut every time would use up every pass and no other would ever be judged.

    A note opens nothing and is stored nowhere: its hits are counted.
    posts_refused counts the findings whose rule asks for a post."""
    stats = {"evaluated": 0, "fired": 0, "notes": 0, "removed": 0, "rule_errors": 0, "cut": 0, "not_run": 0,
             "posts_refused": 0}
    rs = state.ruleset if state is not None else None
    if rs is None or not rs.mode_rules:
        return stats
    end = _clock() + STEP_S if end is None else end
    async with session_factory() as db:
        if await se.setting(_Timed(db, end), "seat_evidence_worker") != "1":
            return {"off": 1}
    rules = list(rs.mode_rules)
    first = next((i for i, r in enumerate(rules) if r.id == _TURN["next"]), 0)
    order, waiting = rules[first:] + rules[:first], []
    for rule in order:
        if int((end - _clock()) * 1000) <= 0:
            stats["not_run"] += 1
            waiting.append(rule)
            continue
        async with session_factory() as db:
            timed = _Timed(db, end)
            try:
                days_back = rule.sitting[1]["window_days"] - 1
                closed = await _closed_days(timed, days_back)
                items = [i for i in rs.mode_items(rule, await _day_rows(timed, rs, rule, days_back, {}))
                         if i[1] not in closed]
                if rule.effect != "flag":
                    stats["evaluated"] += 1
                    stats["notes"] += len(items)
                    continue
                named = [i[1] for i in items]
                days = {"rid": rule.id, "days_back": days_back, "produced": named + sorted(closed)}
                # All that may read the days again stands before the first write:
                # post_mode_finding locks a posted finding's flag until the
                # commit, and a verdict on that flag waits for it.
                marks = await se.unfound_ready(timed)
                answered, failed = await _answered_days(timed, rs, rule, days) if marks else ([], 0)
                refused = 0
                for mode, dedup, game_id, details in items:
                    fid = await upsert_mode_finding(timed, mode, dedup, rule.id, rs.rev, game_id, details)
                    if await post_mode_finding(timed, fid, rs) == "refused":
                        refused += 1
                removed = (await timed.execute(NOT_PRODUCED, days)).rowcount
                if marks:
                    await timed.execute(se._FOUND_AGAIN, {"s": "sitting", "pk": named,
                                                          "pr": [rule.id for _k in named]})
                    await timed.execute(UNFOUND, dict(days, rev=rs.rev, answered=answered, failed=bool(failed)))
                if not await se.no_deletion_runs(timed) or await _closed_days(timed, days_back) != closed:
                    raise se.GameClosed()     # judged again by the next run
                await db.commit()
            except Exception as exc:          # noqa: BLE001 -- counted, next rule
                await db.rollback()
                if _was_cut(exc):
                    stats["cut"] += 1
                    waiting.append(rule)
                else:
                    stats["rule_errors"] += 1
                continue
        stats["evaluated"] += 1
        stats["rule_errors"] += failed
        stats["fired"] += len(items)
        stats["removed"] += removed
        stats["posts_refused"] += refused
    _TURN["next"] = ([r for r in waiting if r is not order[0]] or order[1:] or order)[0].id
    return stats


async def worker_step(session_factory, state, purge: bool) -> None:
    """The worker's one call: the purge when asked, the pass, and the line of
    both. Whatever fails here is counted by its type and stays here, so the
    1v1, card, combat and identity passes of the same round never see it.

    The worker sleeps after a round ends, so this step's time puts off the
    next round's passes. Its statements take STEP_S at most, all together, the
    purge's PURGE_S of them; the wait for a database connection and for a
    commit is outside that bound. The purge, asked for about once a day, comes
    first: at the end it could be left without time for another day."""
    end = _clock() + STEP_S
    out = {}
    for name, step in (("purge", lambda: mode_purge_pass(session_factory, end) if purge else None),
                       ("sittings", lambda: mode_pass(session_factory, state, end))):
        try:
            job = step()
            out[name] = await job if job is not None else None
        except Exception as e:                # noqa: BLE001 -- named, never raised
            out[name] = "error: " + type(e).__name__
    print(f"[MODES] sittings={out['sittings']} purge={out['purge']}", flush=True)


async def mode_purge_pass(session_factory, end=None) -> dict:
    """Retention: a finding of a mode with no flag, a year after it last changed
    (the 1v1 findings' term), of either kind: a player's day (scope sitting) or
    two players of one game (scope game). The 1v1 purge leaves both alone.
    {"cut": 1} when its time ended first; nothing is removed then."""
    end = min(_clock() + PURGE_S, _clock() + STEP_S if end is None else end)
    async with session_factory() as db:
        timed = _Timed(db, end)
        try:
            if await se.setting(timed, "seat_evidence_purge") != "1":
                return {"off": 1}
            n = (await timed.execute(text(
                "DELETE FROM seat_evidence_findings WHERE domain = 'mode' AND flag_id IS NULL "
                "  AND changed_at < now() - make_interval(days => CAST(:d AS int))"),
                {"d": se.FINDING_RETENTION_DAYS})).rowcount
            await db.commit()
        except Exception as exc:              # noqa: BLE001 -- only the time limit is an answer here
            if not _was_cut(exc):
                raise
            await db.rollback()
            return {"cut": 1}
    return {"findings": n}
