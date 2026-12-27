"""What the loaded rule set says now of a flag that an earlier judging raised.

A flag stands until a moderator decides. Its stored finding may be from an
earlier rule set, or a later judging may no longer produce it. This module
answers one question about a flag, from stored facts only: what do the current
rules say of it?

The states, in the order they are tested (fn_state), and the fact behind each:

  gone        the finding's rule is not in the loaded set, or is only a note
              there;
  not_found   the finding was judged again under the loaded set and not found
              (seat_evidence.unfound_under, of the mark settle_unfound writes), and
              that answer covers the players the flag's evidence names;
  found       the finding was last produced under the loaded set
              (rules_rev), no later judging failed to produce it, and it names
              the players the flag's evidence names;
  too_old     the lists its game was judged from are purged, or its day is
              outside the days the rule reads;
  no_answer   none of these; or one of the first two holds of the finding, and
              the players do not agree or cannot be read.

WHOSE ANSWER IT IS. A finding is one row per check and game (or pair and day).
A reviewed flag keeps the evidence its verdict was given on, while the finding
under it moves on and can come to name the other player only. So what is said
of a flag is held against the players its own evidence names:
  - an open flag is written again with its finding, holds the same items and
    has the finding's answer;
  - a card window and a 2v2 or FFA finding name their player in the key, which
    never changes, so the items are not asked;
  - a finding that turned to the other player and was then not found was
    answered for that player alone: a flag about the first one has no answer.
    A finding that names nobody is marked as not found only when the check
    answered for both players, and that covers every flag of it;
  - a flag written before the items held names does not say whom it is about.
    Once reviewed it has no answer when the finding is produced again with
    other evidence, and "not found" only where both players were answered for.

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
import logging as _fn_logging

from sqlalchemy import text as _fn_text

import own_builds as _fn_ob
import seat_evidence as _fn_se
from flag_evidence import flag_payload as _fn_flag_payload, mode_flag_payloads as _fn_mode_payloads

FN_GONE, FN_NOT_FOUND, FN_FOUND, FN_TOO_OLD, FN_NO_ANSWER = (
    "gone", "not_found", "found", "too_old", "no_answer")
FN_WORDS = {
    FN_GONE: "The check that raised this flag is no longer used to raise flags.",
    FN_NOT_FOUND: "Judged again with the current rules: this check finds nothing here now.",
    FN_FOUND: "The current rules still find this.",
    FN_TOO_OLD: "Too old to judge again with the current rules.",
    FN_NO_ANSWER: "The last judging holds no answer of the current rules for this flag.",
}
# One statement of a look that only adds to flags already read runs this long, a
# wait for a held table in it. The bot's feed makes four of them, three for the marks
# and one for the 2v2 and FFA flags, six seconds together, and the bot
# waits ten for the whole answer; the admin list makes one, and the client waits
# twenty. The list's marks are the feed's look, two statements.
FN_FEED_MS = 1500
FN_LIST_MS = 5000
# More players than this who ran a beta version are said by their number alone:
# four names of 64 characters fit the bot's field of a 2v2 or FFA flag.
FN_BETA_NAMES = 4
_FN_LIMIT_SQL = "SELECT set_config('statement_timeout', CAST(:ms AS text), true)"
# Said after the last two, and only when the flag's evidence is of another rule set.
FN_EARLIER = "This flag is from earlier rules."

# The findings of the flags `:ids`. `has_marks` says whether the row's table
# holds the two columns (a column of the row, read through its JSON form, so the
# statement runs on a table without them). `later`: the last judging that did
# not produce the finding came after the last one that did. `purged`: a record
# of the finding's lane, in its game's room and of its pair, has lost its lists;
# the lane is told by the form of the finding key (seat keys hold no space).
# `details` is the finding's evidence as it stands, `flag_details` the flag's own.
FN_FINDINGS_SQL = """
SELECT s.flag_id, s.rule_id, s.rules_rev, s.scope, s.dedup_key, s.details, f.flag_details,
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
               x.details, to_jsonb(x) - 'details' j
          FROM seat_evidence_findings x
         WHERE x.flag_id = ANY(CAST(:ids AS uuid[]))) s
  LEFT JOIN flagged_matches f ON f.id = s.flag_id
  LEFT JOIN matches m ON m.id = s.match_id"""
# What a flag holds unchanged of its finding's evidence (seat_evidence.review_flag_payload).
FN_EVIDENCE = ("items", "subject_is_lo", "truncated")


def _fn_doc(details) -> dict:
    """Stored details as a dict, empty when they are none."""
    details = _fn_se._jsonv(details)
    return details if isinstance(details, dict) else {}


def _fn_names(doc):
    """The players the items of a document name (true: the pair's lower id), by
    the reading the judging itself goes by (seat_evidence.whom_named); None when
    an item names nobody, the list is cut, or it cannot be read."""
    try:
        return _fn_se.whom_named(doc)
    except (AttributeError, TypeError, ValueError):
        return None


def _fn_key_names(dedup_key) -> bool:
    """Whether the finding's key itself names its one player."""
    return dedup_key.startswith(("mode ", "pair ")) or _fn_se.window_player(dedup_key) is not None


def _fn_found_covers(row) -> bool:
    """Whether the finding is about the players the flag's evidence is about:
    its key names them, it holds the same evidence, or both name the same."""
    if _fn_key_names(row["dedup_key"]):
        return True
    flag, finding = _fn_doc(row["flag_details"]), _fn_doc(row["details"])
    if flag.get("items") and all(flag.get(k) == finding.get(k) for k in FN_EVIDENCE):
        return True
    named = _fn_names(flag)
    return named is not None and named == _fn_names(finding)


def _fn_unfound_covers(row) -> bool:
    """Whether the judging that did not find the finding answered for the
    players the flag's evidence is about. It answered for those the finding
    names, and for both where the finding names nobody (seat_evidence.judged_rules)."""
    answered = _fn_names(_fn_doc(row["details"]))
    if _fn_key_names(row["dedup_key"]) or answered is None or len(answered) == 2:
        return True
    named = _fn_names(_fn_doc(row["flag_details"]))
    return named is not None and named <= answered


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
    if row["later"] and _fn_se.unfound_under(row["unfound_rev"]) == rs.rev:
        return FN_NOT_FOUND if _fn_unfound_covers(row) else FN_NO_ANSWER
    if row["rules_rev"] == rs.rev and not row["later"]:
        return FN_FOUND if _fn_found_covers(row) else FN_NO_ANSWER
    if row["purged"] or _fn_day_is_out(row, rule, today):
        return FN_TOO_OLD
    return FN_NO_ANSWER


def fn_words(state, rules_rev, rev) -> str:
    """The sentence of one state. A flag is said to be from earlier rules only
    when its evidence is (`rules_rev`, against the loaded `rev`)."""
    words = FN_WORDS[state]
    if state in (FN_TOO_OLD, FN_NO_ANSWER) and rules_rev != rev:
        words += " " + FN_EARLIER
    return words


async def fn_read(run, flag_ids, rs, today, shown=None) -> dict:
    """{flag id: {"state", "words"}} for the flags of `flag_ids` that have
    one. No statement is sent with no flag or no rule set. A flag that more
    than one finding names gets no answer (none is written so).

    `shown`: {flag id: evidence}, what the caller has read and will show beside
    the words. It is then what the finding is held against: between the two
    reads an open flag may have been written again and name another player. A
    caller that reads all of its answer in one snapshot needs none."""
    ids = sorted({str(i) for i in flag_ids if i})
    if rs is None or not ids:
        return {}
    by_flag = {}
    for row in await run(FN_FINDINGS_SQL, {"ids": ids}):
        by_flag.setdefault(str(row["flag_id"]), []).append(row)
    out = {}
    for fid, rows in by_flag.items():
        if shown is not None:
            rows = [dict(r, flag_details=shown.get(fid)) for r in rows]
        state = fn_state(rows[0], rs, today) if len(rows) == 1 else None
        if state is not None:
            # the rule set of the flag's own evidence; the finding's where the flag does not say
            written = _fn_doc(rows[0]["flag_details"]).get("rules_rev") or rows[0]["rules_rev"]
            out[fid] = {"state": state, "words": fn_words(state, written, rs.rev)}
    return out


def _fn_run(db):
    """`run` over a plain session."""
    async def run(sql, binds):
        return [dict(r) for r in (await db.execute(_fn_text(sql), binds)).mappings().all()]
    return run


async def _fn_look(db, what, ms, read):
    """What `read` answers, None when it failed or a statement of it ran for `ms` milliseconds. For a look that only
    adds to flags the caller has: they go out without it. The limit is the database's own, for each statement; a
    connection that breaks ends by the connection's own limits. `read` is called with `run` over the session and
    writes nothing; `what` names the look in the log.

    The savepoint is rolled back when the look is done, answered or not: that puts back the limit that stood before.
    Released, it would leave this one to every later statement of the transaction."""
    try:
        async with db.begin_nested() as look:
            await db.execute(_fn_text(_FN_LIMIT_SQL), {"ms": str(ms)})
            out = await read(_fn_run(db))
            await look.rollback()
        return out
    except Exception as exc:                  # noqa: BLE001 -- the flags go out without what the look adds
        _fn_logging.getLogger(__name__).warning("%s not read: %s", what, type(exc).__name__)
        return None


def _fn_beta_flag(flag, ran):
    """The flag with the mark in a field of its own, `beta_words`, beside its evidence, which stays as it is; the
    flag as it came when nobody in `ran` played its game. A 2v2 or FFA flag brings its players
    (flag_evidence.mode_flag_payload); past FN_BETA_NAMES of them the mark says how many and no names."""
    mark = _fn_ob.ob_beta_block(flag["players"] if flag.get("mode") else [
        {"steam_id": flag[p + "_steam_id"], "name": flag[p + "_name"], "marked": None} for p in ("p1", "p2")], ran)
    if mark is None:
        return flag
    n = len(mark["steam_ids"])
    words = mark["words"] if n <= FN_BETA_NAMES else "beta version, run by %d of its players" % n
    return dict(flag, beta_words=words[:1].upper() + words[1:])


async def fn_beta_feed(db, flags) -> list:
    """The Discord feed's flags, those of 2v2 and FFA games (`mode`, `game_id`) too: a flag raised by the review rules
    with `beta_words` where a player of its game ran a beta version (own_builds.ob_beta). The bot prints that apart
    from the flag's evidence; a bot that does not know the field prints the evidence alone. The flags as they came
    when the look was not answered (_fn_look)."""
    asked = [f for f in flags if f["flag_reason"] == "review"]
    if not asked:
        return flags

    async def marked(run):
        ran = await _fn_ob.ob_beta(run, [f["match_id"] for f in asked if not f.get("mode")],
                                   [f["game_id"] for f in asked if f.get("mode")]) or {}
        return [_fn_beta_flag(f, ran.get(f["game_id"] if f.get("mode") else f["match_id"], ()))
                if f["flag_reason"] == "review" else f for f in flags]
    return await _fn_look(db, "beta marks of the flag feed", FN_FEED_MS, marked) or flags


async def fn_mode_flags(db, limit) -> list:
    """The feed's 2v2 and FFA flags that are not posted yet (flag_evidence.mode_flag_payloads), in the time of one look;
    none when they were not read in it, and the 1v1 flags go out by themselves. The bot acknowledges the flags it was
    given, so these stay unposted, and the first poll that reads them in its time gives them. While every poll runs
    out of its time none of them comes, and only the log says so."""
    return await _fn_look(db, "2v2 and FFA flags of the feed", FN_FEED_MS,
                          lambda _run: _fn_mode_payloads(db, limit)) or []


async def fn_admin_payloads(db, rows, rs) -> list:
    """The admin flag list's answer: every row's own payload with `now`, and
    the same words as the first line of its evidence text, which is what a
    released client prints beside the verdict buttons. The Discord feed does
    not come through here. Without an answer of that look (_fn_look) the list is
    the same with `now` null and the evidence text as it is stored.

    `beta` (own_builds.ob_beta_block) is the mark of a flag whose game a beta
    version was played in, whatever raised the flag. It says who ran it and
    changes nothing else of the flag. None: no record of the game states such
    a build. The key is absent when that could not be read. It stands last,
    because a released client takes a key at the first place it finds it."""
    out = [_fn_flag_payload(r) for r in rows]
    shown = {p["id"]: r["flag_details"] for p, r in zip(out, rows)}
    today = _fn_dt.datetime.now(_fn_dt.timezone.utc).date()
    said = await _fn_look(db, "what the rules say now of the listed flags", FN_LIST_MS,
                          lambda run: fn_read(run, [p["id"] for p in out], rs, today, shown=shown)) or {}
    for p in out:
        p["now"] = said.get(p["id"])
        if p["now"] is not None:
            p["evidence_summary"] = "%s\n%s" % (p["now"]["words"], p["evidence_summary"])
    ran = await _fn_look(db, "beta marks of the flag list", FN_FEED_MS,
                         lambda run: _fn_ob.ob_beta(run, [p["match_id"] for p in out])) if out else None
    if ran is not None:
        for p in out:
            p["beta"] = _fn_ob.ob_beta_block([
                {"steam_id": p[s + "_steam_id"], "name": p[s + "_name"],
                 "marked": p[s + "_steam_id"] in p["suspect_steam_ids"]} for s in ("p1", "p2")],
                ran.get(p["match_id"], ()))
    return out
