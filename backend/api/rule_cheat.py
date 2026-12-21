"""The rule-to-cheat store (rx P1(b); migration 447, table rule_cheat).

The cheat page files a finding under the cheat its rule's AUTHOR declared for
that exact rule set revision, and under "unlabelled" when the revision has no
row for the rule. The declarations live in a private mapping file kept beside
the rule set (never in this repository), one per revision; an admin tool
reads that file and hands its parsed content to import_rule_cheat, which is
the only writer of the table.

The mapping is a JSON object:

    {"rules_rev": "<the revision>", "cheats": {"<rule id>": "<cheat key>", ...}}

import_rule_cheat checks it against the revision it names, loaded (its rule
ids, every one exactly once and no other), and the cheat page's cheat keys
plus "other" (admin_cheat_page.CHEAT_KEYS, read at call time, so the two never
drift apart), then writes all of that revision's rows in ONE transaction. An
import identical to the stored rows is a no-op; one that differs in any row,
or adds or drops a rule, is refused: a published filing never moves.

Nothing here reads a finding, judges anything, or names a person.
"""

from __future__ import annotations

import json
import re

from sqlalchemy import text

OTHER = "other"
_REV = re.compile(r"[a-f0-9]{1,16}")
_RULE_ID = re.compile(r"[A-Za-z0-9_.\-]{1,16}")
CHEAT_MAX = 32


class RuleCheatRefused(Exception):
    """An import that is refused: `why` names the first check it failed."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


def default_cheat_keys() -> tuple:
    """The cheat page's cheat keys (its CHEATS list), read from the page module at call time."""
    import admin_cheat_page as cp
    return tuple(cp.CHEAT_KEYS)


def parse_mapping(raw) -> dict:
    """The mapping file's bytes or text, parsed to the object above (shape only; import_rule_cheat checks
    it against the revision). Raises RuleCheatRefused."""
    try:
        doc = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
    except (ValueError, UnicodeDecodeError):
        raise RuleCheatRefused("json") from None
    if not isinstance(doc, dict) or set(doc) != {"rules_rev", "cheats"}:
        raise RuleCheatRefused("keys")
    if not isinstance(doc["cheats"], dict):
        raise RuleCheatRefused("cheats")
    return doc


def check_mapping(doc: dict, rules_rev: str, rule_ids, cheat_keys) -> dict:
    """The mapping `doc` checked against the revision `rules_rev` whose rules are `rule_ids`, and the
    allowed cheat keys (`cheat_keys` plus "other"). Returns {rule id: cheat}. Raises RuleCheatRefused."""
    if not isinstance(rules_rev, str) or not _REV.fullmatch(rules_rev):
        raise RuleCheatRefused("revision")
    if doc.get("rules_rev") != rules_rev:
        raise RuleCheatRefused("revision_mismatch")
    ids = list(rule_ids)
    if len(set(ids)) != len(ids) or not all(isinstance(i, str) and _RULE_ID.fullmatch(i) for i in ids):
        raise RuleCheatRefused("revision_rules")
    allowed = set(cheat_keys) | {OTHER}
    cheats = doc.get("cheats")
    if not isinstance(cheats, dict):
        raise RuleCheatRefused("cheats")
    if set(cheats) - set(ids):
        raise RuleCheatRefused("unknown_rule")
    if set(ids) - set(cheats):
        raise RuleCheatRefused("missing_rule")
    for rid in ids:
        c = cheats[rid]
        if not isinstance(c, str) or c not in allowed or len(c) > CHEAT_MAX:
            raise RuleCheatRefused("cheat")
    return {rid: cheats[rid] for rid in ids}


async def import_rule_cheat(db, rs, doc: dict, cheat_keys=None) -> dict:
    """Import the mapping `doc` for the loaded revision `rs` (its `rev` and its rules' ids), in ONE
    transaction of `db`, committed here: all of the revision's rows, or none. Serialized per revision by a
    transaction advisory lock. Returns {"status": "imported" | "unchanged", "rules_rev", "rows"}; raises
    RuleCheatRefused for a mapping that fails a check (nothing written) or differs from the rows already
    stored for the revision ("differs": nothing written)."""
    keys = default_cheat_keys() if cheat_keys is None else tuple(cheat_keys)
    want = check_mapping(doc, rs.rev, [r.id for r in rs.rules], keys)
    try:
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": "rule_cheat:" + rs.rev})
        have = {r[0]: r[1] for r in (await db.execute(text(
            "SELECT rule_id, cheat FROM rule_cheat WHERE rules_rev = :rev"), {"rev": rs.rev})).all()}
        if have:
            await db.rollback()
            if have != want:
                raise RuleCheatRefused("differs")
            return {"status": "unchanged", "rules_rev": rs.rev, "rows": len(have)}
        await db.execute(text(
            "INSERT INTO rule_cheat (rules_rev, rule_id, cheat) "
            "SELECT CAST(:rev AS varchar), r, c FROM unnest(CAST(:ids AS varchar[]), CAST(:cs AS varchar[])) AS t(r, c)"),
            {"rev": rs.rev, "ids": list(want), "cs": [want[k] for k in want]})
        await db.commit()
    except RuleCheatRefused:
        raise
    except Exception:
        await db.rollback()
        raise
    return {"status": "imported", "rules_rev": rs.rev, "rows": len(want)}


async def rule_cheats(db, rules_rev: str) -> dict:
    """{rule id: cheat} of one revision as stored (empty: the revision has no import; its findings are
    unlabelled)."""
    return {r[0]: r[1] for r in (await db.execute(text(
        "SELECT rule_id, cheat FROM rule_cheat WHERE rules_rev = :rev ORDER BY rule_id"),
        {"rev": rules_rev})).all()}
