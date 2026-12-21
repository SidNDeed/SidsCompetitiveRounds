"""The rule-to-cheat import (rule_cheat.py, migration 447), without a server: the mapping's checks, and what one
import writes to a stand-in session. Every value is MADE UP."""
import asyncio
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import admin_cheat_page as cp  # noqa: E402
import rule_cheat as rc  # noqa: E402

A, B = "r0000x001", "r0000x002"
REVN = types.SimpleNamespace(rev="0a1b2c3d4e5f", rules=[types.SimpleNamespace(id=i) for i in (A, B)])


def _doc(a="aimbot", b="other", rev=REVN.rev, **more):
    return {"rules_rev": rev, "cheats": dict({A: a, B: b}, **more)}


@pytest.mark.parametrize("doc,why", [
    (_doc(rev="ffffffffffff"), "revision_mismatch"),
    ({"rules_rev": REVN.rev, "cheats": {A: "aimbot"}}, "missing_rule"),
    (_doc(r0000x009="other"), "unknown_rule"),
    (_doc(a="made_up"), "cheat"),
    (_doc(a="unlabelled"), "cheat"),
    (_doc(a=7), "cheat"),
], ids=["other-revision", "missing", "unknown", "not-a-key", "unlabelled", "not-text"])
def test_a_mapping_failing_a_check_is_refused(doc, why):
    with pytest.raises(rc.RuleCheatRefused) as e:
        rc.check_mapping(doc, REVN.rev, [A, B])
    assert e.value.why == why


def test_the_ids_are_taken_as_the_loaded_rule_set_holds_them():
    ids = ["r0000000\u0661", "r" + "0" * 15]                    # the loader takes any decimal digit
    cheats = {i: "other" for i in ids}
    assert rc.check_mapping({"rules_rev": REVN.rev, "cheats": cheats}, REVN.rev, ids) == cheats


def test_the_keys_are_the_cheat_pages_own_without_unlabelled():
    assert rc.declared_keys() == tuple(k for k in cp.CHEAT_KEYS if k != "unlabelled")
    ids = ["r%d" % i for i in range(len(rc.declared_keys()))]
    cheats = dict(zip(ids, rc.declared_keys()))
    assert rc.check_mapping({"rules_rev": REVN.rev, "cheats": cheats}, REVN.rev, ids) == cheats


@pytest.mark.parametrize("raw,why", [
    (b"{", "json"), ('{"cheats": {}}', "keys"), ('{"rules_rev": "0a1b", "cheats": []}', "cheats"),
    ('{"rules_rev": "0a1b", "cheats": {"r1": "aimbot", "r1": "other"}}', "duplicate_key"),
    ('{"rules_rev": "0a1b", "rules_rev": "0a1b", "cheats": {}}', "duplicate_key"),
], ids=["not-json", "keys", "cheats", "a-rule-twice", "a-name-twice"])
def test_the_file_shape_is_checked(raw, why):
    with pytest.raises(rc.RuleCheatRefused) as e:
        rc.parse_mapping(raw)
    assert e.value.why == why


class _Session:
    """The stored rows of one revision, and what an import did, in order."""

    def __init__(self, stored):
        self.stored, self.did = dict(stored), []

    async def execute(self, stmt, binds=None):
        sql = str(stmt)
        if sql.startswith("INSERT INTO rule_cheat"):
            self.did.append(("insert", dict(zip(binds["ids"], binds["cs"]))))
        elif sql.startswith("DELETE FROM rule_cheat WHERE rules_rev = :rev"):
            self.did.append(("delete", binds["rev"]))
        rows = list(self.stored.items()) if sql.startswith("SELECT rule_id, cheat") else []
        return types.SimpleNamespace(all=lambda: rows)

    async def commit(self):
        self.did.append("commit")

    async def rollback(self):
        self.did.append("rollback")


def _import(db, doc, **kw):
    return asyncio.run(rc.import_rule_cheat(db, REVN, doc, **kw))


def test_an_import_writes_every_row_once_and_the_same_import_again_writes_nothing():
    db = _Session({})
    want = {A: "aimbot", B: "other"}
    assert _import(db, _doc()) == {"status": "imported", "rules_rev": REVN.rev, "rows": 2, "changed": 2}
    assert db.did == [("insert", want), "commit"]
    again = _Session(want)
    assert _import(again, _doc(), replace=True) == {"status": "unchanged", "rules_rev": REVN.rev, "rows": 2,
                                                    "changed": 0}
    assert again.did == ["rollback"]


def test_a_differing_import_is_refused_without_replace():
    db = _Session({A: "aimbot", B: "other"})
    with pytest.raises(rc.RuleCheatRefused) as e:
        _import(db, _doc(a="auto_block"))
    assert e.value.why == "differs" and db.did == ["rollback"]


def test_replace_corrects_the_stored_rows_in_one_transaction():
    db = _Session({A: "aimbot", B: "other"})
    assert _import(db, _doc(a="auto_block"), replace=True) == {"status": "replaced", "rules_rev": REVN.rev,
                                                               "rows": 2, "changed": 1}
    assert db.did == [("delete", REVN.rev), ("insert", {A: "auto_block", B: "other"}), "commit"]
