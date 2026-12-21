"""Builder MR4, the integrator's rulings R1-R4 on the merged rx lanes, without a database.

R1  the 446 trigger fires only on an UPDATE OF the columns that decide eligibility (and on DELETE), with a WHEN
    clause comparing OLD and NEW; its body deletes the game's receipts and enqueues its keys, nothing else.
R2  the cheat page never counts or lists a retired finding (seat_evidence_findings.retired_reason, 447).
R4  the cheat page reads the active revision from the authority row, never from the process's loaded set;
    rule_cheat_fixture only replaces rows.
(R3 without a database is test_rx_sv7.test_p3_without_a_pointer_there_is_no_stamp.)
Every value is MADE UP.
"""
import asyncio
import inspect
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import models  # noqa: E402
import rule_cheat_fixture  # noqa: E402
import seat_evidence as se  # noqa: E402

SQL = os.path.normpath(os.path.join(HERE, "..", "sql"))
API = os.path.normpath(os.path.join(HERE, "..", "api"))


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


M446 = "\n".join(ln for ln in _read(SQL, "446_review_judged.sql").splitlines() if not ln.startswith("--"))
MATCH_COLS = {c.name for c in models.Match.__table__.columns}


def _update_of():
    m = re.search(r"AFTER UPDATE OF (.*?)\s+ON matches", M446, re.S)
    assert m, "the update trigger names no columns"
    return [c.strip() for c in m.group(1).split(",")]


def _when_sides():
    m = re.search(r"WHEN \(\((.*?)\)\s*IS DISTINCT FROM\s*\((.*?)\)\)", M446, re.S)
    assert m, "the update trigger compares no OLD and NEW row"
    return ([c.strip() for c in m.group(1).split(",")], [c.strip() for c in m.group(2).split(",")])


def _body():
    m = re.search(r"\$fn\$(.*?)\$fn\$", M446, re.S)
    return m.group(1)


def _read_by_judging():
    """Every matches column the fold or a sitting statement reads: the `m.` columns of review_measures (the
    sitting registry, the population, the operators) and of seat_evidence (the fold, the sitting targets)."""
    out = set()
    for f in ("review_measures.py", "seat_evidence.py"):
        out |= set(re.findall(r"\bm\.([a-z0-9_]+)", _read(API, f)))
    return (out & MATCH_COLS) - {"id"}


# -- R1 ------------------------------------------------------------------------------------------------------------

def test_r1_the_update_trigger_names_every_column_judging_reads():
    cols = _update_of()
    assert len(cols) == len(set(cols)) and set(cols) <= MATCH_COLS, cols
    missing = _read_by_judging() - set(cols)
    assert not missing, "an edit of these would not revoke a receipt: %r" % sorted(missing)


def test_r1_a_settle_a_rating_or_xp_write_names_no_trigger_column():
    cols = set(_update_of())
    for c in ("winner_id", "p1_rounds_won", "p2_rounds_won", "p1_points_total", "p2_points_total",
              "p1_xp_gained", "p2_xp_gained", "hmac_signature", "photon_room_id"):
        assert c in MATCH_COLS and c not in cols, c


def test_r1_the_when_clause_compares_old_and_new_over_the_same_columns():
    old, new = _when_sides()
    cols = _update_of()
    assert old == ["OLD." + c for c in cols] and new == ["NEW." + c for c in cols], (old, new)


def test_r1_the_body_reads_no_setting_waits_for_no_lock_and_scans_no_matches():
    body = _body()
    up = body.upper()
    assert "RUNTIME_SETTINGS" not in up and "FOR SHARE" not in up
    assert up.count("FOR UPDATE") == up.count("FOR UPDATE SKIP LOCKED") == 1      # a lock it never waits for
    assert "LOCK " not in up and "EXCEPTION" not in up and "MAKE_INTERVAL" not in up and "CAST(" not in up
    assert not re.search(r"\bFROM\s+matches\b", body, re.I), "the body scans matches"
    assert "FROM review_judged WHERE match_id = OLD.id FOR UPDATE SKIP LOCKED) x" in body         # waits for no batch
    assert body.count("INSERT INTO review_edits") == 2                    # one per branch (UPDATE, DELETE)
    assert "ON CONFLICT" not in up and "::" not in body and up.count("SELECT") == 1   # nothing computed, one lookup
    assert set(re.findall(r"(?:FROM|INTO)\s+(\w+)", body)) == {"review_judged", "review_edits"}
    assert "AFTER DELETE ON matches" in M446


def test_r1_446_changes_no_older_table():
    made = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", M446))
    assert made == {"review_judged", "review_edits"} and "ALTER TABLE" not in M446


def test_r1_the_worker_takes_the_queued_edits_under_its_guard():
    assert "await _take_edits(db, horizon)" in inspect.getsource(se._mark_dirty)


# -- R2 ------------------------------------------------------------------------------------------------------------

LIVE = "(SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL)"


def test_r2_every_findings_read_of_the_page_leaves_retired_findings_out():
    src = _read(API, "admin_cheat_page.py")
    uses = [m.start() for m in re.finditer(r"seat_evidence_findings(?!_once)", src)]
    assert uses, "the page reads no findings"
    for at in uses:
        assert src[at - len("(SELECT * FROM "):at + len("seat_evidence_findings WHERE retired_reason IS NULL)")] \
            == LIVE, src[at - 40:at + 60]


def test_r2_447_adds_the_reason_column_and_its_rollback_keeps_it():
    assert ("ALTER TABLE IF EXISTS seat_evidence_findings ADD COLUMN IF NOT EXISTS retired_reason"
            in _read(SQL, "447_rule_cheat.sql"))
    assert "retired_reason" not in "\n".join(
        ln for ln in _read(SQL, "rollback_447_rule_cheat.sql").splitlines() if not ln.startswith("--"))


# -- R4 ------------------------------------------------------------------------------------------------------------

class _Res:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _DB:
    def __init__(self, active):
        self.active = active
        self.sent = []

    async def execute(self, clause, params=None):
        self.sent.append(str(clause))
        if "runtime_settings" in str(clause) and (params or {}).get("k") == "review_active_rev":
            return _Res([] if self.active is None else [{"value": self.active}])
        return _Res([])


def _rs(rev):
    return types.SimpleNamespace(rev=rev, rules=[])


def _active(monkeypatch, row, loaded="r0mr4loaded1"):
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", _rs(loaded), None))
    return asyncio.new_event_loop().run_until_complete(cp.active_rules(_DB(row)))


def test_r4_the_key_is_the_authority_row():
    assert cp.ACTIVE_RULES_KEY == se.ACTIVE_KEY


def test_r4_a_row_naming_another_revision_shows_no_rule_set(monkeypatch):
    word, rs, reason = _active(monkeypatch, '{"rev": "r0mr4other01", "activated_ns": 5}')
    assert word == cp.INACTIVE and rs is None and "r0mr4other01" in reason


def test_r4_no_row_shows_no_rule_set(monkeypatch):
    word, rs, _reason = _active(monkeypatch, None)
    assert word == cp.INACTIVE and rs is None


def test_r4_an_unreadable_row_shows_no_rule_set(monkeypatch):
    word, rs, _reason = _active(monkeypatch, "not json")
    assert word == cp.INACTIVE and rs is None


def test_r4_the_row_naming_the_loaded_revision_shows_it_control(monkeypatch):
    word, rs, _reason = _active(monkeypatch, '{"rev": "r0mr4loaded1", "activated_ns": 5}')
    assert word == "loaded" and rs.rev == "r0mr4loaded1"


def test_r4_every_read_takes_its_rule_set_from_the_authority():
    src = _read(API, "admin_cheat_page.py")
    reads = [n for n in ("build_overview", "build_cheats", "build_findings", "build_game", "build_player",
                         "build_players")]
    for n in reads:
        body = inspect.getsource(getattr(cp, n))
        assert "await active_rules(db)" in body and "loaded_rules()" not in body, n
    assert src.count(" = loaded_rules()") == 1               # active_rules' own call, nowhere else


def test_r4_the_overview_names_no_revision_when_another_is_active(monkeypatch):
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", _rs("r0mr4loaded1"), None))
    body = asyncio.new_event_loop().run_until_complete(cp.build_overview(_DB('{"rev": "r0mr4other01"}')))
    assert body["rules_rev"] is None and body["judging"]["rules"]["state"] == "refused", body["judging"]


def test_r4_the_rule_cheat_fixture_only_replaces_rows():
    src = _read(HERE, "rule_cheat_fixture.py").upper()
    assert "CREATE" not in src and "DROP" not in src and "TO_REGCLASS" not in src
    assert "DELETE FROM RULE_CHEAT" in src and "INSERT INTO RULE_CHEAT" in src
    assert not hasattr(rule_cheat_fixture, "DDL")
