"""VOID-COUNTERS-1, the migration's files, statically (their dry run on a
database with the real schema is a run of its own, with the
expected figures beside each count).

  - D0's VALUES (line, kind) list is title_ladders.LINES, line for line; a
    mutant that changes one kind in the list is red;
  - D3's claim order and the runtime recount's are the same, (credited_at
    DESC, reference_id DESC);
  - no step stops the file: D0 prints what it leaves, before the first step;
  - the repair's scope is by fact: every game whose invalidated_at is set,
    never a list of reasons;
  - the repair prints its total last, one count a step;
  - each half carries its own BEGIN and COMMIT (lesson 340), and half 1 adds
    a nullable column with no default (no table rewrite).
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
SQL = os.path.normpath(os.path.join(HERE, "..", "sql"))
sys.path.insert(0, API)

import title_ladders  # noqa: E402

HALF1 = os.path.join(SQL, "442_void_counters_credit_delta.sql")
HALF2 = os.path.join(SQL, "443_void_counters_repair.sql")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def d0_kinds(sql):
    """{line: kind} from the INSERT INTO vc_kind VALUES list."""
    m = re.search(r"INSERT INTO vc_kind \(line, kind\) VALUES(.*?);", sql, re.S)
    assert m, "no vc_kind list in the repair"
    pairs = re.findall(r"\('([a-z_]+)', '([a-z_]+)'\)", m.group(1))
    out = dict(pairs)
    assert len(out) == len(pairs), "a line twice in the vc_kind list"
    return out


def _lines():
    return {line: ld["kind"] for line, ld in title_ladders.LINES.items()}


def test_d0_values_list_is_title_ladders_lines():
    assert d0_kinds(_read(HALF2)) == _lines()


def test_d0_mutant_one_kind_changed_is_red():
    sql = _read(HALF2).replace("('decent', 'wins')", "('decent', 'games')")
    assert sql != _read(HALF2)
    assert d0_kinds(sql) != _lines()


def test_d0_names_every_one_v_one_only_kind_but_streak():
    sql = _read(HALF2)
    want = sorted(title_ladders.ONE_V_ONE_KINDS - {"streak"})
    clauses = re.findall(r"k\.kind IN \(([^)]*)\)", sql)
    assert len(clauses) == 2, clauses
    for clause in clauses:
        assert sorted(re.findall(r"'([a-z_]+)'", clause)) == want


def test_d0_prints_and_never_stops_the_file():
    sql = "\n".join(ln for ln in _read(HALF2).splitlines() if not ln.lstrip().startswith("--"))
    assert "RAISE" not in sql.upper()
    assert sql.count("SELECT 'VC 443 credits left: '") == 1
    assert sql.index("SELECT 'VC 443 credits left: '") < re.search(r"^\s*UPDATE ", sql, re.M).start()


def test_d3_claim_order_is_the_runtime_order():
    assert "ORDER BY cr.credited_at DESC, cr.reference_id DESC" in _read(HALF2)
    assert "ORDER BY c.credited_at DESC, c.reference_id DESC" in _read(title_ladders.__file__)


def test_the_repair_scope_is_by_fact():
    sql = _read(HALF2)
    assert "invalidation_reason" not in sql
    assert sql.count("WHERE m.invalidated_at IS NOT NULL") == 1
    assert sql.count("WHERE tm.invalidated_at IS NOT NULL") == 1


def test_the_repair_passes_over_the_row_the_api_keeps_for_deleted_accounts():
    """One Steam id in 443, main.NAMELESS_STEAM_ID's own, read behind the players' locks
    (before them, a report under way could still make the row), asked in three walks."""
    sql = "\n".join(ln for ln in _read(HALF2).splitlines() if not ln.lstrip().startswith("--"))
    api = _read(os.path.join(os.path.dirname(title_ladders.__file__), "main.py"))
    assert re.findall(r"steam_id = '([^']*)'", sql) == re.findall(r'^NAMELESS_STEAM_ID = "([^"]*)"$', api, re.M)
    assert sql.index("$vc_lock$;") < sql.index("CREATE TEMP TABLE vc_nobody")
    assert sql.count("NOT EXISTS (SELECT 1 FROM vc_nobody o WHERE o.id IN (m.player1_id, m.player2_id))") == 3


def test_the_repair_counts_every_update_and_prints_the_total_last():
    sql = "\n".join(ln for ln in _read(HALF2).splitlines() if not ln.lstrip().startswith("--"))
    steps = re.findall(r"RETURNING 1\n\)\nINSERT INTO vc_n SELECT '(d\d)', COUNT\(\*\) FROM u;", sql)
    assert steps == ["d1", "d2", "d3", "d4", "d5", "d6"]
    assert len(re.findall(r"^\s*UPDATE ", sql, re.M)) == len(steps)
    last = [st for st in sql.split(";") if st.strip()][-2]
    assert last.strip().startswith("SELECT 'VC 443 rows changed: '"), last


def test_each_half_is_its_own_transaction():
    for path in (HALF1, HALF2):
        body = [ln for ln in _read(path).splitlines() if ln.strip() and not ln.lstrip().startswith("--")]
        assert body[0] == "BEGIN;" and body[-1] == "COMMIT;", os.path.basename(path)
        assert "SET LOCAL lock_timeout" in _read(path)


def test_half_1_adds_a_nullable_column_with_no_default():
    sql = _read(HALF1)
    assert "ALTER TABLE title_ladder_credits ADD COLUMN IF NOT EXISTS delta INTEGER;" in sql
    assert not re.search(r"\bDEFAULT\b|\bNOT NULL\b", sql.split("COMMENT ON")[0])
