"""The rule-to-cheat store (migration 447, table rule_cheat).

The cheat page files a finding under the cheat its rule's AUTHOR declared for
that exact rule set revision, and under "unlabelled" when the revision has no
row for the rule. The declarations live in a private mapping file kept beside
the rule set (never in this repository), one per revision; an admin tool
reads that file and hands its parsed content to import_rule_cheat, which is
the only writer of the table.

The mapping is a JSON object, no key of it written twice:

    {"rules_rev": "<the revision>", "cheats": {"<rule id>": "<cheat key>", ...}}

import_rule_cheat checks it against the loaded revision it names (its rule
ids, every one exactly once and no other) and the cheat page's declared keys
(admin_cheat_page.DECLARED_KEYS, read at call time; never "unlabelled"), then
writes all of that revision's rows in ONE transaction. An import identical to
the stored rows changes nothing; one that differs is refused unless the caller
says replace=True (a corrected file).

Nothing here reads a finding, judges anything, or names a person.
"""

from __future__ import annotations

import json
import re

from sqlalchemy import text

_REV = re.compile(r"[a-f0-9]{1,16}")
_RULE_ID = re.compile(r"[A-Za-z0-9_.\-]{1,16}")


class RuleCheatRefused(Exception):
    """An import that is refused: `why` names the first check it failed."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


def declared_keys() -> tuple:
    """The keys an author may declare: the cheat page's own list, read from the page module at call time."""
    import admin_cheat_page as cp
    return tuple(cp.DECLARED_KEYS)


def _once(pairs) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise RuleCheatRefused("duplicate_key")
    return out


def parse_mapping(raw) -> dict:
    """The mapping file's bytes or text, parsed to the object above (shape only; import_rule_cheat checks
    it against the revision). A key written twice in any object is refused. Raises RuleCheatRefused."""
    try:
        doc = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw,
                         object_pairs_hook=_once)
    except (ValueError, RecursionError):
        raise RuleCheatRefused("json") from None
    if not isinstance(doc, dict) or set(doc) != {"rules_rev", "cheats"}:
        raise RuleCheatRefused("keys")
    if not isinstance(doc["cheats"], dict):
        raise RuleCheatRefused("cheats")
    return doc


def check_mapping(doc: dict, rules_rev: str, rule_ids) -> dict:
    """The mapping `doc` checked against the revision `rules_rev` whose rules are `rule_ids`, and the cheat
    page's declared keys. Returns {rule id: cheat}. Raises RuleCheatRefused."""
    if not isinstance(rules_rev, str) or not _REV.fullmatch(rules_rev):
        raise RuleCheatRefused("revision")
    if doc.get("rules_rev") != rules_rev:
        raise RuleCheatRefused("revision_mismatch")
    ids = list(rule_ids)
    if len(set(ids)) != len(ids) or not all(isinstance(i, str) and _RULE_ID.fullmatch(i) for i in ids):
        raise RuleCheatRefused("revision_rules")
    cheats = doc.get("cheats")
    if not isinstance(cheats, dict):
        raise RuleCheatRefused("cheats")
    if set(cheats) - set(ids):
        raise RuleCheatRefused("unknown_rule")
    if set(ids) - set(cheats):
        raise RuleCheatRefused("missing_rule")
    allowed = declared_keys()
    if not all(isinstance(c, str) and c in allowed for c in cheats.values()):
        raise RuleCheatRefused("cheat")
    return {rid: cheats[rid] for rid in ids}


async def import_rule_cheat(db, rs, doc: dict, *, replace: bool = False) -> dict:
    """Import the mapping `doc` for the loaded revision `rs` (its `rev` and its rules' ids), in ONE
    transaction of `db`, committed here: all of the revision's rows, or none. Serialized per revision by a
    transaction advisory lock. Returns {"status", "rules_rev", "rows", "changed"}: `imported` (the revision
    had no row), `unchanged` (the stored rows are these) or `replaced` (replace=True and they differed);
    `changed` is the number of rows that differ from what was stored. Raises RuleCheatRefused for a mapping
    that fails a check, or that differs from the stored rows without replace=True ("differs"); then
    nothing is written."""
    want = check_mapping(doc, rs.rev, [r.id for r in rs.rules])
    out = {"rules_rev": rs.rev, "rows": len(want)}
    try:
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": "rule_cheat:" + rs.rev})
        have = {r[0]: r[1] for r in (await db.execute(text(
            "SELECT rule_id, cheat FROM rule_cheat WHERE rules_rev = :rev"), {"rev": rs.rev})).all()}
        if have == want:
            await db.rollback()
            return dict(out, status="unchanged", changed=0)
        if have and replace is not True:
            raise RuleCheatRefused("differs")
        if have:
            await db.execute(text("DELETE FROM rule_cheat WHERE rules_rev = :rev"), {"rev": rs.rev})
        await db.execute(text(
            "INSERT INTO rule_cheat (rules_rev, rule_id, cheat) "
            "SELECT CAST(:rev AS varchar), r, c FROM unnest(CAST(:ids AS varchar[]), CAST(:cs AS varchar[])) AS t(r, c)"),
            {"rev": rs.rev, "ids": list(want), "cs": list(want.values())})
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return dict(out, status="replaced" if have else "imported",
                changed=sum(1 for k in set(have) | set(want) if have.get(k) != want.get(k)))
