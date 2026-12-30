"""What an account's deletion does to the fair-play records.

A deletion keeps the players row and changes its Steam id (delete_player_data),
so no foreign key ever cascades: what is to go is removed here, by name.

Removed: the records the account's own mod sent, every sum about the account,
and the findings and items of findings about it. A flag keeps its row, its rule
and its verdict without them (a match may be invalidated by it).
The words of a game's row about the account's record go too, and the notes of a
finding or a flag of its games: they may have been read from that record. The
nameless row's id stays in such rows, and so does an item that names nobody.
Another player's record is that player's and stays. OTHERS' TEXTS below is the
one place of that rule: where such a record holds the account's Steam id as
text, the deletion's name takes its place, and nothing else changes. The keys of
games (stable_game_key, attach_key, evidence_key) are not looked at. The name is
not looked for: no writer of the mod puts a player's name into a record.
The games of a deleted player are closed for judging (seat_evidence.open_pair).
One number per UTC day says how many games the deletions closed that had records
and that no lane had ever judged, so that it is seen when many games of one
remaining player leave the judging. It holds no name, id or game.

Every flag loses the Steam id in the deletion: the row's new random name
(`deleted_` and 8 characters) stands in its place. Nothing tells which nameless
row a Steam id once was.

The one hold: while an OPEN flag is about that name, the row's records stay,
HOLD_DAYS after the deletion at most. A ban holds nothing: a banned account's
deletion is refused (main._ban_gate_or_raise), and a later ban stands on the
Steam id in player_bans. sweep() takes the rows that have something left and no
such flag, so a clean-up that failed and an account deleted before this file go
the same way. It looks for the Steam id of every deletion once more, for what was
written while the deletion ran.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

import seat_evidence as se
import review_rules as rr
from models import player_ban_active_sql

DELETION_S = 3.0               # the steps here may take this much of a deletion, all together,
KEPT_S = 4.0                   # and they end when this much of its budget is left (main._DELETION_ATTEMPT_MIN_S)
SWEEP_S = 60                   # the sweep begins no further work after this long
LATER_S = 60                   # what ran beside a deletion has ended by then: its retries take 8 s
HOLD_DAYS = 30                 # an open flag holds a deleted account's records this long at most
STRAY_AFTER_S = 15 * 60        # a process looks for what the one before it forgot when it is this old (strays),
STRAY_MS = 5000                # each table for itself, and none of its statements runs longer than this;
STRAY_PAUSE_S = 600            # a table that failed is asked again after this, doubled with every failure
STRAY_PAUSE_MOST_S = 86400     # up to a day; its statements' time doubles too, up to a judging's
# A day not before this file came into force. Later deletions left no Steam id
# behind, so none of them waits for an older one's flag or ban. A day too late
# costs a wait that ends; a day too early could take records that are held.
IN_FORCE = datetime(2027, 1, 15, tzinfo=timezone.utc)
GONE_LINE = "The account this was about has been deleted."
# What a flag about a deleted account keeps: which check, and which matches.
FLAG_KEEPS = ("rule_id", "rules_rev", "seat_finding_id", "retroactive", "triggered_by_match",
              "prior_match_ids", "related_match_ids", "observed_match_ids", "baseline_match_id")

# The account's own records, and every sum about it: table, column, condition.
OWN = tuple((t, "seat_player_id", "") for t in (
    "seat_evidence", "card_evidence", "identity_clock_evidence", "combat_evidence", "movement_evidence",
    "team_evidence")) + (("client_compat_events", "player_id", ""),) + tuple((t, "subject_player_id", "") for t in (
        "card_contrib", "card_player_daily", "combat_contrib", "combat_player_daily")) + (
    ("card_hand_outside", "dealer_player_id", ""),
    ("card_hand_outside", "recorder_player_id", " AND dealer_player_id IS NULL"),
    ("card_phase_outside", "recorder_player_id", ""))
OWN_DROP = tuple(text("DELETE FROM %s WHERE %s = CAST(:p AS uuid)%s" % part) for part in OWN)
# The last part: a team game a deleted account was in, while SEEN_CUT has not been there (it leaves an empty object).
OWN_LEFT = text(" UNION ".join(
    "SELECT CAST(%s AS text) FROM %s WHERE %s IN (SELECT id FROM players WHERE deleted_at IS NOT NULL)%s"
    % (col, t, col, more) for t, col, more in OWN) +
    " UNION SELECT s.key FROM team_evidence_games g, jsonb_each(g.seen) s WHERE s.value <> '{}'::jsonb "
    "   AND s.key IN (SELECT CAST(id AS text) FROM players WHERE deleted_at IS NOT NULL)")
# What the row of a ranked game says of the account's record (combat_evidence.evaluate_game). Only a stored record has
# such words, so the account's records lead to all of them, by the row's key; it has to run before OWN_DROP, in the
# same transaction. OWN_LEFT needs no part for it: while the words stand, the record stands.
FAULTS_CUT = text(
    "UPDATE combat_games g SET record_faults = g.record_faults - CAST(:p AS text) "
    "  FROM (SELECT DISTINCT stable_game_key k, LEAST(seat_player_id, other_player_id) lo, "
    "               GREATEST(seat_player_id, other_player_id) hi "
    "          FROM combat_evidence WHERE seat_player_id = CAST(CAST(:p AS text) AS uuid)) e "
    " WHERE g.stable_game_key = e.k AND g.pair_lo = e.lo AND g.pair_hi = e.hi "
    "   AND jsonb_exists(g.record_faults, CAST(:p AS text))")
# A list without the entries that name the account.
_LESS = ("COALESCE((SELECT jsonb_agg(f.v ORDER BY f.n) FROM jsonb_array_elements(%s) WITH ORDINALITY AS f(v, n) "
         " WHERE strpos(CAST(f.v AS text), CAST(:p AS text)) = 0), '[]'::jsonb)")
# A 2v2 or FFA game's row keeps which players it had: not the account's version and times, not which records it sent,
# not what the judging said of them (team_attach.judged_line). A later visit writes the account's states again, from
# no record: they say why none is there.
SEEN_CUT = text(
    "UPDATE team_evidence_games SET seen = jsonb_set(seen, ARRAY[CAST(:p AS text)], '{}'::jsonb), "
    "       states = CASE WHEN jsonb_exists(states, CAST(:p AS text)) "
    "                     THEN jsonb_set(states, ARRAY[CAST(:p AS text)], '{}'::jsonb) ELSE states END, "
    "       faults = " + _LESS % "faults" + ", "
    "       judged = COALESCE((SELECT jsonb_object_agg(k.key, CASE jsonb_typeof(k.value) WHEN 'object' THEN "
    "           k.value || jsonb_build_object( "
    "             'records', COALESCE(k.value -> 'records', '{}'::jsonb) - CAST(:p AS text), "
    "             'answered', COALESCE(k.value -> 'answered', '[]'::jsonb) - CAST(:p AS text), "
    "             'raised', COALESCE(k.value -> 'raised', '[]'::jsonb) - CAST(:p AS text), "
    "             'faults', " + _LESS % "COALESCE(k.value -> 'faults', '[]'::jsonb)" + ") ELSE k.value END) "
    "         FROM jsonb_each(judged) k), judged) "
    " WHERE jsonb_exists(seen, CAST(:p AS text))")


# -- OTHERS' TEXTS: the one place that writes to another player's record -------------------

# The Steam id is looked for in every text of the payload: no other value of a
# record can look like one. The tables' own text columns (versions, a build)
# hold at most 16 characters, one less than a Steam id has.
TEXTS = ("seat_evidence", "card_evidence", "identity_clock_evidence", "combat_evidence", "movement_evidence",
         "team_evidence")


def _find(table):
    whose = "r.other_player_id = CAST(:p AS uuid)" if table != "team_evidence" else (
        "EXISTS (SELECT 1 FROM team_evidence_others o WHERE o.evidence_id = r.id "
        "         AND o.other_player_id = CAST(:p AS uuid))")
    return text("SELECT r.id, r.payload FROM %s r WHERE %s "
                "   AND strpos(CAST(r.payload AS text), CAST(:who AS text)) > 0 "
                " ORDER BY r.id FOR NO KEY UPDATE OF r" % (table, whose))


FIND = {t: _find(t) for t in TEXTS}
WRITE = {t: text("UPDATE %s SET payload = payload || CAST(:d AS jsonb) WHERE id = :id" % t) for t in TEXTS}


def id_rx(sid: str):
    """The Steam id where no digit stands beside it."""
    return re.compile(r"(?<![0-9])%s(?![0-9])" % re.escape(sid))


def _swap(value, rx, tomb):
    if isinstance(value, str):
        return rx.sub(tomb, value)
    if isinstance(value, dict):
        return {k: _swap(v, rx, tomb) for k, v in value.items()}
    return [_swap(v, rx, tomb) for v in value] if isinstance(value, list) else value


async def others_texts(db, pid: str, sid: str, tomb: str) -> int:
    """Put `tomb` wherever other players' records of games with the account hold
    its Steam id as text. How many records were changed."""
    rx, n = id_rx(sid), 0
    for table in TEXTS:
        for r in (await db.execute(FIND[table], {"p": pid, "who": sid})).mappings().all():
            was = se._jsonv(r["payload"])
            said = {k: v for k, v in _swap(was, rx, tomb).items() if v != was[k]}
            if said:
                await db.execute(WRITE[table], {"id": r["id"], "d": json.dumps(said)})
                n += 1
    return n


# -- findings and flags -------------------------------------------------------------------

_FINDINGS = ("SELECT id, rule_id, domain, scope, dedup_key, details FROM seat_evidence_findings "
             " WHERE string_to_array(replace(dedup_key, ' ', '|'), '|') && CAST(:ids AS text[]) ORDER BY id")
FINDINGS, FINDINGS_HELD = text(_FINDINGS), text(_FINDINGS + " FOR NO KEY UPDATE")
FINDING_DROP = text("DELETE FROM seat_evidence_findings WHERE id = :i")
FINDING_CUT = text("UPDATE seat_evidence_findings SET details = CAST(:d AS jsonb) WHERE id = :i")
# :one is left without a cast on purpose: the column is text[] where migration 027
# made the table and varchar[] where the ORM did, and @> does not go across the two
# (admin_cheat_page.PLAYER_FLAGS_SQL).
HELD = text("SELECT flag_details FROM flagged_matches WHERE reviewed_at IS NULL AND player_steam_ids @> :one")
FLAGS = text("SELECT id, player_steam_ids, flag_details, discord_posted_at, discord_evidence_revision "
             "  FROM flagged_matches "
             " WHERE player_steam_ids @> :one "
             "    OR strpos(CAST(flag_details AS text), CAST(:who AS text)) > 0 ORDER BY id FOR NO KEY UPDATE")
FLAG_CUT = text(
    "UPDATE flagged_matches SET flag_details = CAST(:d AS jsonb), "
    "       player_steam_ids = array_replace(player_steam_ids, CAST(:who AS text), CAST(:to AS text)) "
    " WHERE id = :i")
# trg_flag_discord_evidence_revision empties the time when the details change and
# raises the revision. Both go back to what they were, by a second statement,
# which does not fire it: what is taken out is no new evidence. The time, or the
# flag would be posted again (seat_evidence.post_finding does the same). The
# revision too, or a post that Discord took just before, whose acknowledgement
# names that revision (main.acknowledge_recent_flag), would be refused and come
# again; a verdict an admin gives on what they read then stands as well. The row
# is locked from the reading on (FLAGS), so an acknowledgement comes before it or
# behind both statements. A flag that nobody fetched stays due, with the new text.
FLAG_POSTED = text("UPDATE flagged_matches SET discord_posted_at = CAST(:at AS timestamptz), "
                   "       discord_evidence_revision = CAST(:rev AS integer) WHERE id = :i")
FLAG_REVIEWER = text("UPDATE flagged_matches SET reviewed_by_steam_id = CAST(:to AS text) "
                     " WHERE reviewed_by_steam_id = CAST(:who AS text)")


def _doc(v) -> dict:
    v = se._jsonv(v)
    return v if isinstance(v, dict) else {}


def _keep_items(doc: dict, keep: list) -> dict:
    """`doc` with the items at `keep` alone, and the lists beside them cut alike."""
    n = len(doc["items"])
    return dict(doc, **{k: [doc[k][j] for j in keep] for k in ("items", "about_steam_ids", *se.BESIDE)
                        if isinstance(doc.get(k), list) and len(doc[k]) == n})


def _no_notes(doc: dict) -> dict:
    """`doc` without its notes. A note speaks of the whole game and does not say from whose record it was read
    (review_rules.evaluate_game). The line over a kept item is about the finding and stays."""
    def cut(d):
        return dict(d, notes=[n for n in d["notes"] if n == se.KEPT_NOTE]) if isinstance(d.get("notes"), list) else d
    out = cut(doc)
    if isinstance(out.get("items"), list):                    # a card finding has them in its items
        out = dict(out, items=[cut(it) if isinstance(it, dict) else it for it in out["items"]])
    return out


def finding_without(rs, f, pid: str, gone, waiting=None):
    """The details a finding keeps without the account `pid`: None when nothing
    of it is about anyone else, False when it cannot be told now. An item that
    names nobody stays while the other player is there, the notes go (_no_notes).
    `gone`: gone_ids.

    A day's finding of two players is the one kind that is told by its rule: its
    items say whose games were counted, and the rule whom that is about. With the
    rule not loaded, for good where it was taken out, the finding waits while one
    of the two is there, and goes once both are deleted and neither is in
    `waiting`, the deleted accounts whose records a flag or a ban still holds
    (_sweep; None, not known: it waits). Every other kind says it itself."""
    doc, key = _doc(f["details"]), f["dedup_key"]
    if f["domain"] == "mode" or key.startswith("card win "):
        return None if pid in (doc.get("player"), se.window_player(key)) else doc
    game, parts = f["scope"] == "game", key.split("|")
    pair = parts[-2:] if game else parts[:2]
    alone = set(pair) <= set(gone)
    rule = None if game else rs.rule(f["rule_id"]) if rs is not None else None
    if not game and rule is None:
        return None if alone and waiting is not None and waiting.isdisjoint(pair) else False
    sides = se._item_sides(doc) if game else se.flag_sides(rule, doc)
    is_lo = pair[0] == pid
    keep = [j for j, side in enumerate(sides) if side is (not is_lo) or (side is None and not alone)]
    if not keep and (sides or alone):
        return None
    return _no_notes(doc if len(keep) == len(sides) else _keep_items(doc, keep))


def _about(details):
    """Whom a flag is about: per item (a list), or as a whole (one id or None)."""
    items, about = details.get("items"), details.get("about_steam_ids")
    if isinstance(items, list) and isinstance(about, list) and items and len(items) == len(about):
        return about
    return details.get("suspect_steam") or details.get("steam_id")


def _of_an_item(line: str) -> bool:
    """Whether a line of a flag that names its items' players is an item's, which begins with whom it is about, or
    one that says the list was cut or an item kept (seat_evidence.review_flag_payload). Any other is a note."""
    return line.startswith("(") or line in (se.CUT_WORDS, se.CUT_WINDOW, se.KEPT_NOTE)


def flag_without(details, named, who: str) -> dict:
    """The details a flag keeps without the player `who` (a Steam id, or a
    deletion's name). What is about that player goes; what names nobody stays
    while another player of the flag is there, but no note (_no_notes)."""
    doc, others = _doc(details), [s for s in named if s != who and not s.startswith("deleted")]
    about, out = _about(doc), doc
    if who in named and not doc.get("account_deleted"):
        if isinstance(about, list):
            # Never empty here (_about): a flag without items is none that says whom each item is about.
            keep = [j for j, a in enumerate(about) if a != who and (a is not None or others)]
            was = str(doc.get("line") or "")
            line = "\n".join(ln for ln in was.split("\n") if (
                any(s in ln for s in others) if who in ln else _of_an_item(ln)))
            if len(keep) < len(about) or line != was:
                out = dict(_no_notes(_keep_items(doc, keep)), line=line) if keep else None
        elif about == who or not others:
            out = None
    if out is None:
        out = dict({k: doc[k] for k in FLAG_KEEPS if k in doc}, line=GONE_LINE, account_deleted=True)
    return out


def holds(details, who: str) -> bool:
    """Whether an open flag is about `who`, or about nobody in particular."""
    doc = _doc(details)
    about = _about(doc)
    return not doc.get("account_deleted") and (
        who in about or None in about if isinstance(about, list) else about in (None, who))


async def flags_of(db, who: str, to: str, empty: bool) -> bool:
    """In every flag `to` takes the place of `who`; with `empty` what the flag
    says of that player goes too. Whether an open flag holds `to` afterwards."""
    for r in (await db.execute(FLAGS, {"one": [who], "who": who})).mappings().all():
        doc = _doc(r["flag_details"])
        det = _swap(flag_without(doc, r["player_steam_ids"], who) if empty else doc, id_rx(who), to)
        if det != doc or (who != to and who in r["player_steam_ids"]):
            await db.execute(FLAG_CUT, {"d": json.dumps(det), "who": who, "to": to, "i": r["id"]})
            await db.execute(FLAG_POSTED, {"at": r["discord_posted_at"], "rev": r["discord_evidence_revision"],
                                           "i": r["id"]})
    await db.execute(FLAG_REVIEWER, {"who": who, "to": to})
    return any(holds(d, to) for d in (await db.execute(HELD, {"one": [to]})).scalars().all())


# -- one account -------------------------------------------------------------------------------

async def take_out(db, pid: str, tomb: str, waiting=None) -> int:
    """The account's records, sums and findings, and what the flags say of its
    name `tomb`. How many findings cannot be told now. `waiting`: finding_without."""
    untold, rs = 0, rr.current_rules().ruleset
    await db.execute(FAULTS_CUT, {"p": pid})                  # the game's row first, as a judging locks them
    for sql in OWN_DROP + (SEEN_CUT,):
        await db.execute(sql, {"p": pid})
    gone = await se.gone_ids(db) | {pid}
    for row in (await db.execute(FINDINGS_HELD, {"ids": [pid]})).mappings().all():
        det = finding_without(rs, row, pid, gone, waiting)
        if det is False:
            untold += 1
        elif det is None:
            await db.execute(FINDING_DROP, {"i": row["id"]})
        elif det != _doc(row["details"]):
            await db.execute(FINDING_CUT, {"d": json.dumps(det), "i": row["id"]})
    await flags_of(db, tomb, tomb, True)
    return untold


# It stands beside the refusals of the same records (migration 414; 410: gone).
_LANES = (("seat_evidence", "seat_evidence_games"), ("card_evidence", "card_games"),
          ("identity_clock_evidence", "identity_clock_games"), ("combat_evidence", "combat_games"))
COUNT_CLOSED = text(
    "INSERT INTO evidence_refusal_daily (day, kind, status, field, mod_version, n, last_at) "
    "SELECT (now() AT TIME ZONE 'UTC')::date, 'closed', 410, 'deleted.unjudged', 'other', q.n, now() "
    "  FROM (SELECT count(*) n FROM (SELECT FROM (" + " UNION ALL ".join(
        "SELECT CAST(e.stable_game_key AS text) k, LEAST(e.seat_player_id, e.other_player_id) lo, "
        "       GREATEST(e.seat_player_id, e.other_player_id) hi, g.evaluated_rev IS NOT NULL judged "
        "  FROM " + records + " e LEFT JOIN " + games + " g ON g.stable_game_key = e.stable_game_key "
        "   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id) "
        "   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id) "
        " WHERE CAST(:p AS uuid) IN (e.seat_player_id, e.other_player_id) "
        "   AND " + se.open_pair("e.seat_player_id", "e.other_player_id") for records, games in _LANES) +
    " UNION ALL SELECT CAST(g.game_id AS text), NULL, NULL, false FROM team_evidence_games g "
    "  WHERE g.evaluated_rev IS NULL AND jsonb_exists(g.seen, CAST(:t AS text)) "
    "    AND NOT jsonb_exists_any(g.seen, ARRAY(SELECT CAST(id AS text) FROM players WHERE deleted_at IS NOT NULL))"
    ") lanes GROUP BY k, lo, hi HAVING NOT bool_or(judged)) closed) q WHERE q.n > 0 "
    "ON CONFLICT (day, kind, status, field, mod_version) DO UPDATE "
    "   SET n = evidence_refusal_daily.n + EXCLUDED.n, last_at = EXCLUDED.last_at")

# The accounts deleted in this process whose Steam id is looked for once more:
# id -> (Steam id, time). A writer that ran beside the deletion may have put it
# into a flag, a record or the moderators' log after the deletion had looked.
# In memory alone: what a restart forgets is found by the ledger (a flag: _older, in every sweep; the rest: strays,
# once in every process that gets old enough).
_LATER = {}


async def _aside(db, arm, until, step, *args):
    """One step of the deletion in a savepoint of its own: what it answers, or
    None when it failed, met a held row or ran into `until`. That costs the
    step, never the deletion. `arm`: main._deletion_arm_every_statement, which
    ends each statement at a deadline."""
    if time.monotonic() >= until:             # nothing is begun that could cost the deletion its time
        return None
    undo = arm(db, until)
    try:
        async with db.begin_nested():
            return await step(*args)
    except Exception as exc:                  # noqa: BLE001 -- named here, the deletion goes on
        print("[EVIDENCE-FORGET] a step of a deletion failed: " + type(exc).__name__, flush=True)
        return None
    finally:
        undo()


def _until(deadline) -> float:
    """When the steps of a deletion end that has to be done by `deadline`
    (main._deletion_deadline; None without one)."""
    return min(time.monotonic() + DELETION_S, (float("inf") if deadline is None else deadline) - KEPT_S)


async def in_deletion(db, player_id, sid: str, tomb: str, arm, deadline) -> None:
    """The deletion's part, before it changes the players row."""
    pid, until = str(player_id), _until(deadline)
    _LATER[pid] = (sid, datetime.now(timezone.utc))
    await _aside(db, arm, until, db.execute, COUNT_CLOSED, {"p": pid, "t": pid})
    held = await _aside(db, arm, until, flags_of, db, sid, tomb, False)      # None when it failed
    await _aside(db, arm, until, others_texts, db, pid, sid, tomb)
    if held is False:
        await _aside(db, arm, until, take_out, db, pid, tomb)


# The log's list of players is no text, so `scrub` leaves it: the deletion's own statement for it, once more.
LOG_PLAYERS = text("UPDATE admin_actions SET affected_steam_ids = array_replace(affected_steam_ids, "
                   "       CAST(:who AS text), CAST(:to AS text)) "
                   " WHERE affected_steam_ids @> ARRAY[CAST(:who AS text)]")


async def names_out(db, pid: str, sid: str, scrub) -> int:
    """The Steam id of an account in _LATER once more, in the flags, in others'
    records and in the moderators' log (`scrub`: main._modlog_scrub_records).
    The name is read here, so a deletion that did not commit changes nothing."""
    tomb = (await db.execute(TOMB, {"p": pid})).scalar()
    if tomb is None or tomb == sid:
        return 0
    await flags_of(db, sid, tomb, False)
    await scrub(db, [sid], tomb)
    await db.execute(LOG_PLAYERS, {"who": sid, "to": tomb})
    return await others_texts(db, pid, sid, tomb)


# -- after a restart ------------------------------------------------------------------------

_YOUNG = "> now() - make_interval(days => CAST(:days AS int))"
_TOKENS = " FROM (SELECT %s, regexp_split_to_table(%s, '[^0-9]+') s FROM %s WHERE %s) x WHERE x.s ~ '^[0-9]{15,20}$'"


def _strays(table):
    """The records of others whose game was with an account deleted lately, each with every number in its texts that
    can be a Steam id. The players alone choose the records: no other payload is read."""
    gone = "IN (SELECT id FROM players WHERE deleted_at " + _YOUNG + ")"
    return text("SELECT DISTINCT x.id, x.s" + _TOKENS % (
        "r.id", "CAST(r.payload AS text)", table + " r", "r.other_player_id " + gone if table != "team_evidence" else
        "r.id IN (SELECT evidence_id FROM team_evidence_others WHERE other_player_id " + gone + ")"))


STRAYS = {t: _strays(t) for t in TEXTS}
STRAY_LINES = text("SELECT x.s, min(x.created_at)" + _TOKENS % (
    "created_at", "concat_ws(' ', reason, CAST(details AS text), target_steam_id, admin_steam_id, "
    "CAST(affected_steam_ids AS text))", "admin_actions", "created_at " + _YOUNG) + " GROUP BY x.s")
PAYLOADS = {t: text("SELECT id, payload FROM %s WHERE id = ANY(CAST(:ids AS bigint[])) "
                    " ORDER BY id FOR NO KEY UPDATE" % t) for t in TEXTS}
LIVING = text("SELECT steam_id FROM players WHERE deleted_at IS NULL AND steam_id = ANY(CAST(:ids AS text[]))")


def _looks(began) -> dict:
    """table -> how often its look failed, and when it is looked at next, for a process that began at `began`.

    Not in the first minutes: behind a restart the requests of all players come at once. The time is taken when this
    file is imported, before the first request, and not at the first pass, which comes later and could fail. A
    process that ends sooner has not looked, and nothing is lost by it: the next one that gets old enough looks at
    all deletions of the last HOLD_DAYS."""
    return {t: {"failed": 0, "at": began + STRAY_AFTER_S} for t in (*TEXTS, "admin_actions")}


_LOOKS = _looks(time.monotonic())


def _stray_ms(failed: int) -> int:
    return min(se.JUDGING_STATEMENT_MS, STRAY_MS * 2 ** failed)


def _stray_pause(failed: int) -> int:
    return min(STRAY_PAUSE_MOST_S, STRAY_PAUSE_S * 2 ** (failed - 1))


async def strays(db, table: str, ms: int, hash_of, scrub) -> int:
    """What _LATER held when the process before this one ended, found in one table by the database alone: a number
    whose hash is in the ledger is the Steam id of a deleted account, wherever it stands. It looks at the deletions
    of the last HOLD_DAYS, and "deleted" takes the id's place, since the ledger does not say which row it was. In
    the log an id goes out only when its first line stands beside the deletion: one written later names the id
    for a reason of its own, and an id that is banned now keeps its lines, or nobody could read the ban.
    `ms`: the time of each statement. How many ids were found."""
    await se.judging_limits(db, ms)
    log, late = table == "admin_actions", timedelta(seconds=LATER_S)
    went = {h: at for h, at in (await db.execute(LEDGER)).all()}
    rows = (await db.execute(STRAY_LINES if log else STRAYS[table], {"days": HOLD_DAYS})).all()
    if log:
        ids = {s for s, at in rows if hash_of(s) in went and at <= went[hash_of(s)] + late}
        ids -= {s for s, _at in (await db.execute(BANNED)).all()}
    else:
        ids = {s for s in {s for _id, s in rows} if hash_of(s) in went}
    ids -= set((await db.execute(LIVING, {"ids": sorted(ids)})).scalars().all())
    ids -= {sid for sid, _at in _LATER.values()}      # this process looks for those itself, with the row's name
    if log and ids:
        await scrub(db, sorted(ids), "deleted")
        for sid in sorted(ids):
            await db.execute(LOG_PLAYERS, {"who": sid, "to": "deleted"})
    elif ids:
        rx = re.compile("(?<![0-9])(?:%s)(?![0-9])" % "|".join(sorted(ids)))
        found = sorted({i for i, s in rows if s in ids})
        for r in (await db.execute(PAYLOADS[table], {"ids": found})).mappings().all():
            was = se._jsonv(r["payload"])
            said = {k: v for k, v in _swap(was, rx, "deleted").items() if v != was[k]}
            if said:
                await db.execute(WRITE[table], {"id": r["id"], "d": json.dumps(said)})
    return len(ids)


# -- the sweep ----------------------------------------------------------------------------

# The one row that stands for every deleted account in games written later
# (main.NAMELESS_STEAM_ID, written out here so that neither file needs the
# other's change). It is no deletion, and its age says nothing: never swept.
NAMELESS = "deleted_nameless"
GONE = text("SELECT CAST(id AS text) id, steam_id, deleted_at FROM players WHERE deleted_at IS NOT NULL "
            "   AND steam_id <> '" + NAMELESS + "' ORDER BY deleted_at, id")
TOMB = text("SELECT steam_id FROM players WHERE id = CAST(:p AS uuid) AND deleted_at IS NOT NULL")
NAMED = text("SELECT player_steam_ids, flag_details, reviewed_at IS NULL FROM flagged_matches f WHERE EXISTS "
             "(SELECT 1 FROM players p WHERE p.deleted_at IS NOT NULL AND p.steam_id = ANY(f.player_steam_ids))")
# For accounts deleted before this file. The Steam ids in flags that are no
# living account's, each with the flag, its time and whether it is open and young;
# the bans that stand, each with its beginning.
LEDGER = text("SELECT CAST(steam_id_hash AS text), deleted_at FROM deleted_steam_ids")
BANNED = text("SELECT pb.steam_id, pb.banned_at FROM player_bans pb WHERE " + player_ban_active_sql("pb"))
RAW = text(
    "SELECT x.s, x.o, x.created_at, CASE WHEN x.o THEN x.flag_details END "
    "  FROM (SELECT unnest(CAST(player_steam_ids AS text[]) || ARRAY[CAST(reviewed_by_steam_id AS text)] "
    "          || regexp_split_to_array(CAST(flag_details AS text), '[^0-9]+')) s, created_at, flag_details, "
    "          reviewed_at IS NULL AND created_at > now() - make_interval(days => CAST(:days AS int)) o "
    "          FROM flagged_matches) x "
    " WHERE x.s ~ '^[0-9]{15,20}$' "
    "   AND NOT EXISTS (SELECT 1 FROM players p WHERE p.steam_id = x.s AND p.deleted_at IS NULL)")
CLOSED_TODAY = text("SELECT COALESCE(sum(n), 0) FROM evidence_refusal_daily "
                    " WHERE kind = 'closed' AND day = (now() AT TIME ZONE 'UTC')::date")
_HEALTH = {"word": "not_run"}


def health_word() -> str:
    """The last sweep in numbers, no name in it: what is still to be taken out
    (`owed`, of it `failed` with an error, and the oldest one's age in minutes),
    accounts held and unsure (what still holds the Steam id is not settled yet),
    the games closed today that were not judged, and the tables this process has
    not looked at yet for what the one before it forgot (strays)."""
    return _HEALTH["word"]


async def _left(db, gone: dict) -> tuple:
    """The deleted accounts about which something stands, and the names an open flag holds."""
    left, rs, ids = set((await db.execute(OWN_LEFT)).scalars().all()), rr.current_rules().ruleset, set(gone)
    everyone = await se.gone_ids(db)
    for f in (await db.execute(FINDINGS, {"ids": sorted(ids)})).mappings().all():
        for pid in ids.intersection(re.split(r"[| ]", f["dedup_key"])) - left:
            if finding_without(rs, f, pid, everyone) != _doc(f["details"]):
                left.add(pid)
    by_name, held = {g["steam_id"]: pid for pid, g in gone.items()}, set()
    for named, details, is_open in (await db.execute(NAMED)).all():
        for who in by_name.keys() & set(named):
            if flag_without(details, named, who) != _doc(details):
                left.add(by_name[who])
            if is_open and holds(details, who):
                held.add(who)
    return left, held


async def _apart(session_factory, step, *args):
    """One step of the sweep in a transaction of its own: what it answers, or None when it failed."""
    try:
        async with session_factory() as db:
            await se.judging_limits(db)
            got = await step(db, *args)
            await db.commit()
            return got
    except Exception as exc:                  # noqa: BLE001 -- counted, the next one; this one at the next pass
        print("[EVIDENCE-FORGET] a step of the sweep failed: " + type(exc).__name__, flush=True)
        return None


async def _older(db, hash_of) -> tuple:
    """What stands of the accounts whose id is in the ledger: when each of them
    was deleted that every nameless row of its time has to wait for, and the ids
    the flags can lose now, each with that time. Waited for is an open, young flag
    about the id that was made before the deletion, and a ban from before it."""
    ledger = dict((await db.execute(LEDGER)).tuples().all())               # hash -> time of the deletion
    went = lambda sid: ledger.get(hash_of(sid))                            # noqa: E731
    waits = {s: went(s) for s, at in (await db.execute(BANNED)).all() if went(s) and at <= went(s)}
    cut, stay = {}, set(waits)
    for sid, is_open, at, details in (await db.execute(RAW, {"days": HOLD_DAYS})).all():
        cut[sid] = went(sid)
        if cut[sid] and is_open and holds(details, sid):
            stay.add(sid)
            if at <= cut[sid]:
                waits[sid] = cut[sid]
    return ([d for d in waits.values() if d < IN_FORCE],
            {sid: d for sid, d in cut.items() if d and sid not in stay})


async def _sweep(session_factory, hash_of, scrub) -> dict:
    end, now = time.monotonic() + SWEEP_S, datetime.now(timezone.utc)
    out = dict.fromkeys(("done", "held", "unsure", "left", "failed", "oldest_m"), 0)

    async def step(at, *what):
        word = "left"                         # no time was left, or a finding cannot be told now
        if time.monotonic() < end:
            got = await _apart(session_factory, *what)
            word = "failed" if got is None else "left" if what[0] is take_out and got else "done"
        if word != "done" or what[0] not in (names_out, strays):   # a second look is no account taken out
            out[word] += 1
        if word != "done":
            out["oldest_m"] = max(out["oldest_m"], int((now - at).total_seconds() // 60))
        return word == "done"

    # First, so that a flag written beside the deletion counts below as one about the row's name.
    for pid, (sid, at) in list(_LATER.items()):
        if (now - at).total_seconds() >= LATER_S and await step(at, names_out, pid, sid, scrub):
            _LATER.pop(pid, None)
    async with session_factory() as db:
        await se.judging_limits(db)
        out["closed_today"] = int((await db.execute(CLOSED_TODAY)).scalar())
        gone = {g["id"]: g for g in (await db.execute(GONE)).mappings().all()}
        left, held = await _left(db, gone)
        waits, cut = await _older(db, hash_of)
    for sid, at in cut.items():
        await step(at, flags_of, sid, "deleted", True)
    waiting = {}                              # whose records still wait, and for what
    for pid, g in gone.items():
        if g["steam_id"] in held and g["deleted_at"] > now - timedelta(days=HOLD_DAYS):
            waiting[pid] = "held"
        elif pid in _LATER or (waits and g["deleted_at"] <= max(waits) + timedelta(minutes=1)):
            waiting[pid] = "unsure"
    for pid in [pid for pid in gone if pid in left]:
        if pid in waiting:
            out[waiting[pid]] += 1
        else:
            await step(gone[pid]["deleted_at"], take_out, pid, gone[pid]["steam_id"], frozenset(waiting))
    # Last, so that it takes no time from the rest. These reads go over whole tables: once in a process.
    for table, look in _LOOKS.items():
        if time.monotonic() < look["at"]:
            out["failed"] += int(look["failed"] > 0)      # it waits for its next try, and is owed until then
            continue
        tried = time.monotonic() < end
        if await step(now, strays, table, _stray_ms(look["failed"]), hash_of, scrub):
            look.update(failed=0, at=float("inf"))
        elif tried:
            look["failed"] += 1
            look["at"] = time.monotonic() + _stray_pause(look["failed"])
    return out


async def sweep(session_factory, hash_of, scrub) -> dict:
    """What the deletions left: a clean-up that failed, a sum made while the
    deletion ran, a hold that has ended, the accounts deleted before this file.
    `hash_of`: main._hash_steam_id, None without the server key: then nobody can
    say whom an older flag or a ban names, and nothing is taken. `scrub`:
    names_out. It never raises."""
    out = {"off": "key"} if hash_of is None else await se.lane_pass(_sweep(session_factory, hash_of, scrub))
    if "done" in out:
        out["unlooked"] = sum(look["at"] < float("inf") for look in _LOOKS.values())
    _HEALTH["word"] = "owed=%d failed=%d oldest_m=%d held=%d unsure=%d closed_today=%d unlooked=%d" % (
        out["left"] + out["failed"], out["failed"], out["oldest_m"], out["held"], out["unsure"],
        out["closed_today"], out["unlooked"]) if "done" in out else " ".join(str(k) + "=" + str(v) for k, v in out.items())
    return out
