"""The list of rules that may judge a ranked 2v2 or FFA game pair by pair
(migration 475, table rule_pair).

A 1v1 rule is not fair in these modes by itself, so none runs unless its author
listed it for that mode. The list lives in a private file kept beside the rule
set (never in this repository), one per revision; an admin tool reads the file
and hands its content to import_rule_pair, the only writer of the table. With no
row for the loaded revision nothing is judged.

The file is a JSON object, no key of it written twice:

    {"rules_rev": "<the revision>", "pairs": [{"rule_id": ..., "kind": "card" or
      "combat", "mode": "2v2" or "ffa", "about": "owner" or "partner",
      "need": <int>, "most": <number>}, ...]}

`about` is whom a row is about: the player it names, or the other player of the
pair. `need` is how many other players' records a finding needs, `most` the
share at which a record that speaks alone counts as the odd one (team_pairs);
`most` is one value per mode and kind. Both are levels.

Nothing here reads a finding, judges anything, or names a person.
"""

from __future__ import annotations

import json

from sqlalchemy import text

import team_pairs as tp

ENTRY_KEYS = ("rule_id", "kind", "mode", "about", "need", "most")
NEED_MAX = tp.PLAYERS_MAX - 1

LOCK_SQL = text("SELECT pg_advisory_xact_lock(hashtext(:k))")
READ_SQL = text(
    "SELECT rule_id, kind, mode, about, need, most FROM rule_pair "
    "WHERE rules_rev = CAST(:rev AS varchar) ORDER BY mode, rule_id COLLATE \"C\"")
CLEAR_SQL = text("DELETE FROM rule_pair WHERE rules_rev = CAST(:rev AS varchar)")
WRITE_SQL = text(
    "INSERT INTO rule_pair (rules_rev, rule_id, kind, mode, about, need, most) "
    "VALUES (CAST(:rev AS varchar), CAST(:rule_id AS varchar), CAST(:kind AS varchar), CAST(:mode AS varchar), "
    "        CAST(:about AS varchar), CAST(:need AS smallint), CAST(:most AS double precision))")


class RulePairRefused(Exception):
    """An import that is refused: `why` names the first check it failed."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


def _once(pairs) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise RulePairRefused("duplicate_key")
    return out


def parse_list(raw) -> dict:
    """The file's bytes or text as the object above (its shape only)."""
    try:
        doc = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw,
                         object_pairs_hook=_once)
    except (ValueError, RecursionError):
        raise RulePairRefused("json") from None
    if not isinstance(doc, dict) or set(doc) != {"rules_rev", "pairs"} or not isinstance(doc["pairs"], list):
        raise RulePairRefused("keys")
    return doc


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_list(doc: dict, rs) -> list:
    """The entries of `doc` checked against the loaded revision `rs`, in the
    order read_list returns them. Raises RulePairRefused."""
    if doc.get("rules_rev") != rs.rev or not isinstance(rs.rev, str):
        raise RulePairRefused("revision_mismatch")
    out, seen, most = [], set(), {}
    for e in doc["pairs"]:
        if not isinstance(e, dict) or set(e) != set(ENTRY_KEYS):
            raise RulePairRefused("entry_keys")
        rule = rs.rule(e["rule_id"]) if isinstance(e["rule_id"], str) else None
        if rule is None:
            raise RulePairRefused("unknown_rule")
        if e["kind"] not in tp.KINDS or rule.scope != e["kind"] or rule.effect != "flag":
            raise RulePairRefused("rule_kind")
        if e["mode"] not in tp.MODES or e["about"] not in tp.ABOUT:
            raise RulePairRefused("mode_or_about")
        if not isinstance(e["need"], int) or isinstance(e["need"], bool) or not 0 <= e["need"] <= NEED_MAX:
            raise RulePairRefused("need")
        if not _number(e["most"]) or not 0 < e["most"] or 1 - e["most"] < 0:
            raise RulePairRefused("most")
        if most.setdefault((e["mode"], e["kind"]), float(e["most"])) != float(e["most"]):
            raise RulePairRefused("most_differs")
        if (e["rule_id"], e["mode"]) in seen:
            raise RulePairRefused("listed_twice")
        seen.add((e["rule_id"], e["mode"]))
        out.append(dict(e, most=float(e["most"])))
    return sorted(out, key=lambda e: (e["mode"], e["rule_id"]))


async def read_list(db, rev: str) -> list:
    """The stored entries of one revision; none when nothing was imported."""
    rows = (await db.execute(READ_SQL, {"rev": rev})).mappings().all()
    return [{key: r[key] for key in ENTRY_KEYS} for r in rows]


async def import_rule_pair(db, rs, doc: dict, *, replace: bool = False) -> dict:
    """Import `doc` for the loaded revision `rs` in ONE transaction of `db`,
    committed here: the whole list, or nothing. The same list again changes
    nothing; one that differs from the stored list is refused unless the caller
    says replace=True. Returns {"status", "rules_rev", "rows"}."""
    want = check_list(doc, rs)
    out = {"rules_rev": rs.rev, "rows": len(want)}
    try:
        await db.execute(LOCK_SQL, {"k": "rule_pair:" + rs.rev})
        have = await read_list(db, rs.rev)
        if have == want:
            await db.rollback()
            return dict(out, status="unchanged")
        if have and replace is not True:
            raise RulePairRefused("differs")
        await db.execute(CLEAR_SQL, {"rev": rs.rev})
        for e in want:
            await db.execute(WRITE_SQL, dict(e, rev=rs.rev))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return dict(out, status="replaced" if have else "imported")
