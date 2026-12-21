"""Round rx, lane SV7, without a database: rx line 20 (the details bound measured as stored), line 43 (the
446 rollback keeps the receipts table), the rule-to-cheat import's checks (P1(b), migration 447) and the
pieces of P3 that need no server (review_rev_order gone; the activation stamp). Each test named
test_rx_<n>_... is the proof of rx.out physical line n. Every value is MADE UP; no Steam id is used.
"""
import asyncio
import json
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_evidence as ce  # noqa: E402
import card_revision_kit as ck  # noqa: E402
import review_rules as rr  # noqa: E402
import seat_evidence as se  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

SQL = os.path.normpath(os.path.join(HERE, "..", "sql"))
API = os.path.normpath(os.path.join(HERE, "..", "api"))


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


# -- line 20: sixteen labels of an ASCII initial and 32 CJK letters keep their values --------------------------------

def _cjk_item():
    return {chr(ord("A") + i) + "\u4e00" * 32: 7 * i + 3 for i in range(16)}


def test_rx_20_cjk_labels_keep_their_values_under_the_stored_bound():
    details = {"items": [_cjk_item()]}
    out = se.bounded_details(details)
    assert out == details, "the values were cut although the stored details fit"
    assert all(v is not None for v in out["items"][0].values())
    assert se.stored_bytes(out) <= se.DETAILS_MAX_BYTES


def test_rx_20_the_bound_still_cuts_what_is_over_it_control():
    item = {chr(ord("A") + i) + "\u4e00" * 32: "\u4e00" * 40 for i in range(16)}
    out = se.bounded_details({"items": [item, dict(item)]})
    assert out["truncated"] is True and len(out["items"]) == 1
    assert se.stored_bytes(out) <= se.DETAILS_MAX_BYTES


def test_rx_20_stored_bytes_counts_utf8_not_escapes():
    assert se.stored_bytes({"a": "\u4e00"}) == len('{"a":"\u4e00"}'.encode("utf-8"))


# -- line 45 (card half without a server): a stored JSON string is decoded once, so it is a "record" fault --------

def test_rx_45_a_stored_string_of_a_card_record_is_decoded_once():
    whole = json.dumps(ck.fixture_record("full_game"))
    stored = json.dumps(whole)                      # the jsonb value is a JSON string holding a record
    row = {"seat_player_id": 1, "other_player_id": 2, "conflict_at": None,
           "payload": json.loads(stored),            # what the driver returns for the jsonb column: the string
           "payload_text": stored}                   # what CAST(payload AS text) returns
    (rec,) = ce._records([row])
    assert rec["rec"] == whole and not isinstance(rec["rec"], dict), rec["rec"]
    assert ce.card_record_fault(rec["rec"]) == "record"


def test_rx_45_a_stored_card_object_is_read_as_before_control():
    whole = ck.fixture_record("full_game")
    row = {"seat_player_id": 1, "other_player_id": 2, "conflict_at": None, "payload": whole,
           "payload_text": json.dumps(whole)}
    (rec,) = ce._records([row])
    assert rec["rec"] == whole and ce.card_record_fault(rec["rec"]) is None


# -- line 42 / P3: the revision-order table is gone from the code -----------------------------------------------------

@pytest.mark.parametrize("mod", ["seat_evidence", "identity_clock_evidence", "card_evidence", "combat_evidence"])
def test_rx_42_no_module_names_review_rev_order(mod):
    assert "review_rev_order" not in _read(API, mod + ".py")


def test_rx_42_446_creates_no_review_rev_order():
    stmts = [s for s in lh._split_sql(_read(SQL, "446_review_judged.sql")) if s.strip()]
    assert not any("review_rev_order" in s for s in stmts), stmts
    assert any(s.lstrip().upper().startswith("CREATE TABLE IF NOT EXISTS REVIEW_JUDGED") for s in stmts)


# -- line 43: the rollback leaves review_judged ----------------------------------------------------------------------

def test_rx_43_the_446_rollback_drops_no_table():
    stmts = [s.strip() for s in lh._split_sql(_read(SQL, "rollback_446_review_judged.sql")) if s.strip()]
    assert not any(s.upper().startswith("DROP TABLE") for s in stmts), stmts
    assert "DROP TRIGGER IF EXISTS trg_review_eligibility_update ON matches" in stmts


# -- P3: the activation stamp ------------------------------------------------------------------------------------------

def test_p3_the_activation_is_the_pointer_stamp_while_it_names_the_revision(tmp_path, monkeypatch):
    rs = types.SimpleNamespace(rev="0a1b2c3d4e5f")
    os.makedirs(os.path.join(str(tmp_path), "rules-" + rs.rev))
    with open(os.path.join(str(tmp_path), rr.POINTER), "w", encoding="ascii") as f:
        f.write("rules-" + rs.rev + "\n")
    monkeypatch.setenv(rr.ROOT_ENV, str(tmp_path))
    st = os.lstat(os.path.join(str(tmp_path), rr.POINTER))
    assert se.activation_of(rs) == st.st_mtime_ns
    with open(os.path.join(str(tmp_path), rr.POINTER), "w", encoding="ascii") as f:
        f.write("rules-ffffffffffff\n")              # re-pointed: this process holds a revision no longer named
    assert se.activation_of(rs) is None


def test_p3_without_a_pointer_there_is_no_stamp(tmp_path, monkeypatch):
    # ruling R3 (MR4): no pointer, no claim -- neither a stamp set on the revision nor the time of the call
    real = getattr(se.activation_of, "real", se.activation_of)
    monkeypatch.setenv(rr.ROOT_ENV, str(tmp_path))  # no `current` here
    rs = types.SimpleNamespace(rev="0a1b2c3d4e5f", activation_ns=5)
    assert real(rs) is None
    assert real(types.SimpleNamespace(rev="0a1b2c3d4e5f")) is None


# -- P1(b): the rule-to-cheat import's checks (no server: a stand-in session) -----------------------------------------

import rule_cheat as rc  # noqa: E402

KEYS = ("aimbot", "auto_block", "other")
REVN = types.SimpleNamespace(rev="0a1b2c3d4e5f",
                             rules=[types.SimpleNamespace(id=i) for i in ("r0000x001", "r0000x002")])


def _doc(**cheats):
    return {"rules_rev": REVN.rev, "cheats": cheats or {"r0000x001": "aimbot", "r0000x002": "other"}}


@pytest.mark.parametrize("doc,why", [
    ({"rules_rev": "ffffffffffff", "cheats": {"r0000x001": "aimbot", "r0000x002": "other"}}, "revision_mismatch"),
    ({"rules_rev": REVN.rev, "cheats": {"r0000x001": "aimbot"}}, "missing_rule"),
    ({"rules_rev": REVN.rev, "cheats": {"r0000x001": "aimbot", "r0000x002": "other", "r0000x009": "other"}},
     "unknown_rule"),
    ({"rules_rev": REVN.rev, "cheats": {"r0000x001": "made_up", "r0000x002": "other"}}, "cheat"),
    ({"rules_rev": REVN.rev, "cheats": {"r0000x001": 7, "r0000x002": "other"}}, "cheat"),
], ids=["other-revision", "missing", "unknown", "not-a-key", "not-text"])
def test_p1b_a_mapping_failing_a_check_is_refused(doc, why):
    with pytest.raises(rc.RuleCheatRefused) as e:
        rc.check_mapping(doc, REVN.rev, [r.id for r in REVN.rules], KEYS)
    assert e.value.why == why


def test_p1b_other_is_always_a_key_and_the_mapping_is_returned_whole():
    got = rc.check_mapping(_doc(), REVN.rev, [r.id for r in REVN.rules], ("aimbot",))
    assert got == {"r0000x001": "aimbot", "r0000x002": "other"}


def test_p1b_the_default_keys_are_the_cheat_page_list():
    import admin_cheat_page as cp
    assert rc.default_cheat_keys() == tuple(cp.CHEAT_KEYS)


@pytest.mark.parametrize("raw,why", [(b"{", "json"), ('{"cheats": {}}', "keys"),
                                     ('{"rules_rev": "0a1b", "cheats": []}', "cheats")])
def test_p1b_the_file_shape_is_checked(raw, why):
    with pytest.raises(rc.RuleCheatRefused) as e:
        rc.parse_mapping(raw)
    assert e.value.why == why


class _Session:
    """A stand-in session for import_rule_cheat: the stored rows of one revision, and every write."""

    def __init__(self, stored):
        self.stored, self.writes, self.commits, self.rollbacks = dict(stored), [], 0, 0

    async def execute(self, stmt, binds=None):
        sql = str(stmt)
        if sql.startswith("INSERT INTO rule_cheat"):
            self.writes.append(dict(zip(binds["ids"], binds["cs"])))
        rows = list(self.stored.items()) if sql.startswith("SELECT rule_id, cheat") else []
        return types.SimpleNamespace(all=lambda: rows)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


def test_p1b_import_writes_every_row_once_then_an_identical_import_is_a_no_op():
    db = _Session({})
    got = asyncio.run(rc.import_rule_cheat(db, REVN, _doc(), KEYS))
    assert got["status"] == "imported" and db.writes == [{"r0000x001": "aimbot", "r0000x002": "other"}]
    assert db.commits == 1
    again = _Session(db.writes[0])
    assert asyncio.run(rc.import_rule_cheat(again, REVN, _doc(), KEYS))["status"] == "unchanged"
    assert again.writes == [] and again.commits == 0


def test_p1b_a_differing_reimport_is_refused_and_writes_nothing():
    db = _Session({"r0000x001": "aimbot", "r0000x002": "other"})
    with pytest.raises(rc.RuleCheatRefused) as e:
        asyncio.run(rc.import_rule_cheat(db, REVN, _doc(r0000x001="auto_block", r0000x002="other"), KEYS))
    assert e.value.why == "differs" and db.writes == [] and db.commits == 0
