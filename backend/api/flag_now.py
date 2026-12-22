"""What the loaded rule set says now of a flag that an earlier judging raised.

A flag stands until a moderator decides. Its stored finding may be from an
earlier rule set, or a later judging may no longer produce it. This module
answers one question about a flag, from stored facts only: what do the current
rules say of it?

The states, in the order they are tested (fn_state), and the fact behind each:

  gone        the finding's rule is not in the loaded set, or is only a note
              there;
  not_found   the finding was judged again under the loaded set and not found
              (unfound_rev, written by seat_evidence.settle_unfound);
  found       the finding was last produced under the loaded set
              (rules_rev), and no later judging failed to produce it;
  too_old     the lists its game was judged from are purged, or its day is
              outside the days the rule reads;
  no_answer   none of these.

No state at all (None) where nothing can be said: no rule set is loaded, the
flag has no stored finding (the older detectors), or the table does not hold
the two columns of migration 478.

Nothing here judges anything, and nothing is written.

`run` is the caller's way to send one statement: await run(sql, binds) -> a
list of dicts (the cheat page's own holds each statement to the read's
deadline).
"""

from __future__ import annotations

import datetime as _fn_dt

from sqlalchemy import text as _fn_text

from flag_evidence import flag_payload as _fn_flag_payload

FN_GONE, FN_NOT_FOUND, FN_FOUND, FN_TOO_OLD, FN_NO_ANSWER = (
    "gone", "not_found", "found", "too_old", "no_answer")
FN_WORDS = {
    FN_GONE: "The check that raised this flag is no longer used to raise flags.",
    FN_NOT_FOUND: "Judged again with the current rules: this check finds nothing here now.",
    FN_FOUND: "The current rules still find this.",
    FN_TOO_OLD: "Too old to judge again with the current rules.",
    FN_NO_ANSWER: "No answer of the current rules is recorded here.",
}
# Said after the last two, and only when the finding is of another rule set.
FN_EARLIER = "This flag is from earlier rules."

# The findings of the flags `:ids`. `has_marks` says whether the row's table
# holds the two columns (a column of the row, read through its JSON form, so the
# statement runs on a table without them). `later`: the last judging that did
# not produce the finding came after the last one that did. `purged`: a record
# of the finding's lane, in its game's room and of its pair, has lost its lists;
# the lane is told by the form of the finding key (seat keys hold no space).
FN_FINDINGS_SQL = """
SELECT s.flag_id, s.rule_id, s.rules_rev, s.scope, s.dedup_key,
       (s.j ? 'unfound_rev' AND s.j ? 'unfound_at') has_marks,
       s.j ->> 'unfound_rev' unfound_rev,
       COALESCE(CAST(s.j ->> 'unfound_at' AS timestamptz) >= s.computed_at, false) later,
       CASE WHEN s.scope <> 'game' OR m.id IS NULL THEN false
            WHEN s.dedup_key LIKE 'card %' THEN EXISTS (
              SELECT 1 FROM card_evidence e WHERE e.attach_key = m.photon_room_id
                 AND LEAST(e.seat_player_id, e.other_player_id) = LEAST(m.player1_id, m.player2_id)
                 AND GREATEST(e.seat_player_id, e.other_player_id) = GREATEST(m.player1_id, m.player2_id)
                 AND e.lists_purged_at IS NOT NULL)
            WHEN s.dedup_key LIKE 'combat %' THEN EXISTS (
              SELECT 1 FROM combat_evidence e WHERE e.attach_key = m.photon_room_id
                 AND LEAST(e.seat_player_id, e.other_player_id) = LEAST(m.player1_id, m.player2_id)
                 AND GREATEST(e.seat_player_id, e.other_player_id) = GREATEST(m.player1_id, m.player2_id)
                 AND e.lists_purged_at IS NOT NULL)
            WHEN s.dedup_key LIKE 'identity %' THEN EXISTS (
              SELECT 1 FROM identity_clock_evidence e WHERE e.attach_key = m.photon_room_id
                 AND LEAST(e.seat_player_id, e.other_player_id) = LEAST(m.player1_id, m.player2_id)
                 AND GREATEST(e.seat_player_id, e.other_player_id) = GREATEST(m.player1_id, m.player2_id)
                 AND e.lists_purged_at IS NOT NULL)
            WHEN s.dedup_key LIKE '% %' THEN false
            ELSE EXISTS (
              SELECT 1 FROM seat_evidence e WHERE e.attach_key = m.photon_room_id
                 AND LEAST(e.seat_player_id, e.other_player_id) = LEAST(m.player1_id, m.player2_id)
                 AND GREATEST(e.seat_player_id, e.other_player_id) = GREATEST(m.player1_id, m.player2_id)
                 AND e.lists_purged_at IS NOT NULL) END purged
  FROM (SELECT x.flag_id, x.rule_id, x.rules_rev, x.scope, x.dedup_key, x.match_id, x.computed_at,
               to_jsonb(x) - 'details' j
          FROM seat_evidence_findings x
         WHERE x.flag_id = ANY(CAST(:ids AS uuid[]))) s
  LEFT JOIN matches m ON m.id = s.match_id"""


def _fn_day_is_out(row, rule, today) -> bool:
    """A seat sitting finding whose day (the last part of its key) lies before
    the days its rule reads. Card windows have no such answer here (their keys
    hold a space), and neither has a key or a rule this cannot read."""
    if row["scope"] != "sitting" or " " in row["dedup_key"]:
        return False
    try:
        day = _fn_dt.date.fromisoformat(row["dedup_key"].rsplit("|", 1)[-1])
        window = int(rule.sitting[1]["window_days"])
    except (TypeError, KeyError, IndexError, ValueError):
        return False
    return day < today - _fn_dt.timedelta(days=window - 1)


def fn_state(row, rs, today):
    """The state of one stored finding of a flag under the loaded rule set
    `rs` (None: none is loaded), on the UTC date `today`; None when nothing
    can be said."""
    if rs is None or not row["has_marks"]:
        return None
    rule = next((r for r in rs.rules if r.id == row["rule_id"]), None)
    if rule is None or rule.effect != "flag":
        return FN_GONE
    if row["later"] and row["unfound_rev"] == rs.rev:
        return FN_NOT_FOUND
    if row["rules_rev"] == rs.rev and not row["later"]:
        return FN_FOUND
    if row["purged"] or _fn_day_is_out(row, rule, today):
        return FN_TOO_OLD
    return FN_NO_ANSWER


def fn_words(state, rules_rev, rev) -> str:
    """The sentence of one state. A flag is said to be from earlier rules only
    when its finding is (`rules_rev`, against the loaded `rev`)."""
    words = FN_WORDS[state]
    if state in (FN_TOO_OLD, FN_NO_ANSWER) and rules_rev != rev:
        words += " " + FN_EARLIER
    return words


async def fn_read(run, flag_ids, rs, today) -> dict:
    """{flag id: {"state", "words"}} for the flags of `flag_ids` that have
    one. No statement is sent with no flag or no rule set. A flag that more
    than one finding names gets no answer (none is written so)."""
    ids = sorted({str(i) for i in flag_ids if i})
    if rs is None or not ids:
        return {}
    by_flag = {}
    for row in await run(FN_FINDINGS_SQL, {"ids": ids}):
        by_flag.setdefault(str(row["flag_id"]), []).append(row)
    out = {}
    for fid, rows in by_flag.items():
        state = fn_state(rows[0], rs, today) if len(rows) == 1 else None
        if state is not None:
            out[fid] = {"state": state, "words": fn_words(state, rows[0]["rules_rev"], rs.rev)}
    return out


async def fn_admin_payloads(db, rows, rs) -> list:
    """The admin flag list's answer: every row's own payload with `now`, and
    the same words as the first line of its evidence text, which is what a
    released client prints beside the verdict buttons. The Discord feed does
    not come through here."""
    async def run(sql, binds):
        return [dict(r) for r in (await db.execute(_fn_text(sql), binds)).mappings().all()]
    out = [_fn_flag_payload(r) for r in rows]
    said = await fn_read(run, [p["id"] for p in out], rs, _fn_dt.datetime.now(_fn_dt.timezone.utc).date())
    for p in out:
        p["now"] = said.get(p["id"])
        if p["now"] is not None:
            p["evidence_summary"] = "%s\n%s" % (p["now"]["words"], p["evidence_summary"])
    return out
