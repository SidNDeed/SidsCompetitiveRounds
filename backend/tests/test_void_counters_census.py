"""VOID-COUNTERS-1, the census test (bar 7, by class): every statement that
reads a table a void writes is classed by (file, function, tables) with a
count, and the ones ruled IN hold the void test where it filters.

The scanner, the rules C1-C3 and the freeze are void_census.py; the record is
void_census_frozen.json (written only by `void_census.py --freeze`, which
refuses an unclassed key, an IN statement without the void test, a bad
anchor, a bad NAMED text and a key whose filter it cannot see). Static: no
database, no network.

Mutants, each red: M1 the void test taken out of one profile statement; M2 a
new unclassed SELECT on matches; M3 the void test taken out of one arm of
each of the five gates (REVERSALS 5).

Further rules of the scanner:
  - B: the record's `tests` guards a filter that `filtered` cannot see, and
    NAMED guards the two filters that stand after the read. Mutants, each red
    by its own finding line: MB1 a test with no alias taken out (the feed's
    game codes of get_recent_series); MB2 a test with an alias taken out of a
    statement whose `filtered` is 0 (_team_lock_family_pick); MB3 an ORM test
    taken out (_check_anti_cheat); MB4 a NAMED text taken out (the ranked
    series' 404 in _report_series_set). Case B5 (a rule
    of B): the refusal counts the statements that hold a test, not tests.
  - C: a comment is never read as tokens. Cases C1 (key 137, the comment's
    apostrophe), C2 (a test inside a line comment, a block comment, a nested
    block comment) and C3 (two hyphens inside a string). MC3: a comment rule
    that does not know strings loses C3's test. Case C4 (a comment
    is no token): a commented-out JOIN names no alias.
  - r1 and r3: the reader knows a
    quoting form or refuses it, and `completed` reads the token half. Cases
    R1 (an E literal with a backslash before an apostrophe; a double-quoted
    name that holds an apostrophe), R1-DOLLAR (a dollar body that holds a
    test is refused) and R3 (a status test only in a comment reads
    completed 0). Case R1-LITERAL: a literal's text is
    never read as SQL, so a JOIN inside one names no table and no alias.
  - The scan refuses, at its file:line,
    every string expression that passes its raw filter and holds a dollar
    body (case SCAN-DOLLAR) or a double-quoted name whose text is a watched
    table's name (case SCAN-NAME), whether or not the rest is a statement.
    The scan also refuses a string that names a watched
    table after FROM or JOIN and holds no SELECT, unless the tool's list
    (NO_SELECT) names it (case SCAN-NO-SELECT: a fifth such string).
  - r4 (with amendments A and B):
    the test is asked of every read in its own scope. Each case's red on
    r3 (the tool before r4) is named in its docstring. A3: both
    tests in one of two scopes; three scopes and two tests; a test in a
    nested sub-select on the outer name; a FILTER scope with one more
    aggregate that has no FILTER and no pin; a pinned aggregate that gains a
    FILTER ("found 0 times"). MUST STAY RED, on both tools: a gate statement
    whose name is tested in each of two scopes. Amendment A: one name in two
    scopes, IS NOT NULL in the first and nothing in the second, beside a
    tested name. Amendment B: a gate statement with a test on one of its two
    names. F4: WINDOW IN A FILTER SCOPE, and FILTER OUTSIDE THE SET. CONTROLS,
    green on both tools: a test in each UNION arm, in plain parentheses in a
    WHERE, in a JOIN's ON; a PARTLY entry with its pair right (and, a case of
    its own, red with its pair changed). A4, on the real source after the
    fix: get_card_stats' main-body test taken out, and one arm of the board's
    series. No statement of the tree is a GATE, needs VIA or pins an
    UNFILTERED aggregate since REVERSALS 5: those readings stand on texts of
    their own here, their entries set for the test.
"""
import ast
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import void_census as vc  # noqa: E402

MAIN = "backend/api/main.py"
KEY_26 = (MAIN, "_check_anti_cheat", "matches")
KEY_58 = (MAIN, "_team_lock_family_pick", "team_matches,team_series")
KEY_93 = (MAIN, "const:_REPORT_RS_SQL", "ranked_series")
KEY_132 = (MAIN, "get_recent_series", "matches")
KEY_137 = (MAIN, "internal_tournament_notices", "ranked_series")
CASE3 = "SELECT 1 FROM matches m WHERE m.note <> 'a -- b' AND m.invalidated_at IS NULL"
CASE_C4 = ("SELECT m.id FROM matches m\n"
           "-- JOIN matches mm ON mm.id = m.id\n"
           "WHERE m.invalidated_at IS NULL")
CASE_B5 = ("SELECT 1 FROM matches m JOIN matches m2 ON m2.id = m.id AND m2.invalidated_at IS NULL"
           " WHERE m.invalidated_at IS NULL",
           "SELECT 1 FROM matches m WHERE m.id = :id")
R1_KNOWN = [
    # an E literal: the backslash takes the apostrophe with it, so the last
    # literal holds the test
    pytest.param(r"SELECT 1 FROM matches m WHERE m.a = E'x\'y' AND m.b = 'z AND m.invalidated_at IS NULL'",
                 id="e_literal"),
    # a double-quoted name that holds an apostrophe opens nothing
    pytest.param("SELECT 1 FROM matches m WHERE m.\"a'b\" = 'z AND m.invalidated_at IS NULL'",
                 id="double_quoted_name"),
]
R1_DOLLAR = ("SELECT 1 FROM matches m WHERE m.note = $$ AND m.invalidated_at IS NULL $$",
             "SELECT 1 FROM matches m WHERE m.note = $t$ AND m.invalidated_at IS NULL $t$")
R3_TEXT = "SELECT 1 FROM matches m WHERE m.invalidated_at IS NULL -- AND m.status = 'completed'"
R1_LITERAL = ("SELECT m.id FROM matches m WHERE m.invalidated_at IS NULL"
              " AND m.note <> 'see JOIN ranked_series rs ON rs.id = m.id'")
SCAN_DOLLAR = ("def _vc_case_scan_dollar(db):\n"
               "    db.execute(text('UPDATE matches SET note = $$ select $$'))\n"
               "    return db.execute(text('SELECT m.id FROM matches m WHERE m.note = $t$ x $t$'))\n")
SCAN_NAME = ("def _vc_case_scan_name(db):\n"
             "    db.execute(text('SELECT m.id FROM \"matches\" m'))\n"
             "    return db.execute(text('SELECT m.id FROM matches m JOIN \"ranked_series\" rs'))\n")
SCAN_NO_SELECT = ("def _vc_case_scan_no_select(db):\n"
                  "    return db.execute(text('UPDATE notes n SET seen = true FROM matches m'))\n")
_SCAN = {}


def _frozen():
    with open(vc.FROZEN, encoding="utf-8") as fh:
        return json.load(fh)


def _main_src():
    with open(os.path.join(vc.API_DIR, "main.py"), encoding="utf-8") as fh:
        return fh.read()


def _base():
    """The scan of the tree as it stands, made once per run."""
    if "base" not in _SCAN:
        _SCAN["base"] = vc.scan_tree()
    return _SCAN["base"]


def findings(overrides=None, statements=None):
    """Every way the measured tree differs from the frozen record or breaks a
    rule: [] when green. `overrides` maps a path to a source text (a mutant of
    the source: the tree is scanned again with it, and NAMED reads it);
    `statements` stands in for the scan (a mutant of one statement's text)."""
    frozen = _frozen()
    if statements is None:
        statements = vc.scan_tree(overrides) if overrides else _base()
    by_key = vc.measure(statements)
    out = []
    classes = {}
    for key, d in sorted(by_key.items()):
        ks = vc.key_str(key)
        f = frozen.get(ks)
        if f is None:
            out.append("UNCLASSED KEY %s" % ks)
            continue
        classes[key] = f["classes"]
        for field in ("n", "filtered", "completed", "tests"):
            if d[field] != f.get(field):
                out.append("%s %s: %d, frozen %s" % (ks, field, d[field], f.get(field)))
        if d["filtered"] < vc.sap_in_count(f["classes"]):
            out.append("IN WITHOUT THE VOID TEST %s" % ks)
    out += vc.filter_not_seen(by_key, classes)
    out += vc.quoting_refusals(by_key)
    out += _scope_findings(by_key)
    measured = {vc.key_str(k) for k in by_key}
    out += ["KEY GONE %s" % ks for ks in sorted(set(frozen) - measured)]
    out += ["ANCHOR %s %s: %s" % (vc.key_str(k), kind, why)
            for k, kind, _a, why in vc.anchor_findings(by_key)]
    out += ["NAMED %s: %s" % (vc.key_str(k), why) for k, why in vc.named_findings(overrides)]
    return out


def _scope_findings(by_key):
    """r4's refusal lines (F9: PARTLY TESTED, PARTLY LISTED, UNFILTERED, FILTER
    OUTSIDE THE SET, WINDOW IN A FILTER SCOPE). Read by getattr, as B5's rule
    is: on r3 there is no such rule and this reads no line."""
    rule = getattr(vc, "scope_findings", None)
    return rule(by_key) if rule else []


def _mutated(old, new, count=1):
    src = _main_src()
    assert src.count(old) == count, "the mutant's text is not where the test expects it"
    return {MAIN: src.replace(old, new)}


def _statements_with(key, old, new):
    """The tree's scan with `old` replaced by `new` in the one statement of
    `key` that holds it. `old` stands once in that statement, and the source
    holds it as written, so the mutant is an edit of the source."""
    base = _base()
    hits = [i for i, (k, t) in enumerate(base) if k == key and old in t]
    assert len(hits) == 1, "the mutant's statement is not where the test expects it"
    i = hits[0]
    k, t = base[i]
    assert t.count(old) == 1 and old in _main_src()
    return base[:i] + [(k, t.replace(old, new))] + base[i + 1:]


def test_the_frozen_record_is_the_classes_file():
    """Every frozen key carries its class from void_census_classes.tsv."""
    classes = {vc.key_str(k): c for k, c in vc.read_classes().items()}
    assert {k: d["classes"] for k, d in _frozen().items()} == classes


def test_every_reader_is_classed_counted_and_in_force_by_class():
    assert findings() == []


def test_the_24_ruled_lines_are_in_the_record():
    total = {"SAP-IN": 0, "SAP-OUT": 0}
    for d in _frozen().values():
        for cls, n in re.findall(r"(SAP-IN|SAP-OUT)[A-Z0-9-]* (\d+)", d["classes"]):
            total[cls] += int(n)
    # REVERSALS 5 moved the three gates (the board's count, the page's standing,
    # the cards' board) from OUT to IN; before it, 12 and 12.
    assert total == {"SAP-IN": 15, "SAP-OUT": 9}


def test_the_fragment_out_of_reach_stays_named_and_holds_the_test():
    path, text = vc.FRAGMENT
    with open(os.path.join(vc.REPO, path), encoding="utf-8") as fh:
        assert text in fh.read()


@pytest.mark.parametrize("txt,counted", [
    ("SELECT 1 FROM matches m WHERE m.invalidated_at IS NULL", True),
    ("SELECT 1 FROM matches m JOIN x ON x.id = m.id AND m.invalidated_at IS NULL", True),
    ("SELECT COUNT(*) FILTER (WHERE m.invalidated_at IS NULL) FROM matches m", True),
    ("SELECT 1 FROM matches m WHERE (a = 1 OR b = 2) AND m.invalidated_at IS NULL", True),
    ("SELECT 1 FROM matches m WHERE CASE WHEN a THEN 1 ELSE 0 END = 0 AND m.invalidated_at IS NULL", True),
    # C3's last branch: refused
    ("SELECT (m.invalidated_at IS NULL) AS v FROM matches m", False),
    ("SELECT CASE WHEN m.invalidated_at IS NULL THEN 1 END FROM matches m", False),
    ("SELECT 1 FROM matches m ORDER BY m.invalidated_at IS NULL", False),
    ("SELECT f(a, m.invalidated_at IS NULL) FROM matches m", False),
])
def test_c3_the_void_test_counts_only_where_it_filters(txt, counted):
    assert (vc.void_tested_aliases(txt) == {"m"}) is counted


def test_c2_every_alias_needs_its_own_predicate():
    key = (MAIN, "x", "matches")
    both = ("SELECT (SELECT COUNT(*) FROM matches m2 WHERE m2.invalidated_at IS NULL),"
            " (SELECT COUNT(*) FROM matches m WHERE m.invalidated_at IS NULL)")
    one = ("SELECT (SELECT COUNT(*) FROM matches m2 WHERE a = 1),"
           " (SELECT COUNT(*) FROM matches m WHERE m.invalidated_at IS NULL)")
    assert vc.holds_void_test(key, both)
    assert not vc.holds_void_test(key, one)


def test_m1_the_test_taken_out_of_one_profile_statement_is_red():
    got = findings(_mutated(
        "        WHERE (m.player1_id = :pid OR m.player2_id = :pid)\n"
        "          AND m.invalidated_at IS NULL\n"
        "    \"\"\")\n"
        "    stats = ",
        "        WHERE (m.player1_id = :pid OR m.player2_id = :pid)\n"
        "    \"\"\")\n"
        "    stats = "))
    print("M1:", got)
    assert any("get_player_stats | matches filtered" in g for g in got)


def test_m2_a_new_unclassed_select_on_matches_is_red():
    src = _main_src() + (
        "\n\nasync def _vc_mutant_reader(db):\n"
        "    return await db.execute(text(\"SELECT m.id FROM matches m WHERE m.id = :i\"), {\"i\": 1})\n")
    got = findings({MAIN: src})
    print("M2:", got)
    assert any(g.startswith("UNCLASSED KEY backend/api/main.py | _vc_mutant_reader") for g in got)


@pytest.mark.parametrize("key,old,new", [
    ((MAIN, "const:_PODIUM_QUERY", "matches,ranked_series"),
     "            SELECT rs.player2_id AS player_id FROM ranked_series rs WHERE rs.status = 'completed' AND rs.invalidated_at IS NULL\n        ) sub",
     "            SELECT rs.player2_id AS player_id FROM ranked_series rs WHERE rs.status = 'completed'\n        ) sub"),
    ((MAIN, "get_leaderboard", "matches,ranked_series"),
     "                FROM ranked_series rs WHERE rs.status = 'completed' AND rs.invalidated_at IS NULL\n            ) sub",
     "                FROM ranked_series rs WHERE rs.status = 'completed'\n            ) sub"),
    ((MAIN, "get_leaderboard", "matches,ranked_series"),
     "                SELECT rs.player2_id AS player_id FROM ranked_series rs WHERE rs.status = 'completed' AND rs.invalidated_at IS NULL\n            ) sub",
     "                SELECT rs.player2_id AS player_id FROM ranked_series rs WHERE rs.status = 'completed'\n            ) sub"),
    ((MAIN, "get_player_stats", "matches,ranked_series"),
     "                        AND m.is_ranked = true AND m.series_id IS NULL AND m.invalidated_at IS NULL\n",
     "                        AND m.is_ranked = true AND m.series_id IS NULL\n"),
    ((MAIN, "const:_PC_BOARD_CTE_SQL", "matches,ranked_series"),
     "                SELECT rs.player2_id FROM ranked_series rs WHERE rs.status = 'completed'"
     " AND rs.invalidated_at IS NULL) s\n",
     "                SELECT rs.player2_id FROM ranked_series rs WHERE rs.status = 'completed') s\n"),
], ids=["podium", "board", "board_count", "standing", "cards_board"])
def test_m3_the_void_test_taken_out_of_one_arm_of_a_gate_is_red(key, old, new):
    """REVERSALS 5: a void series has not happened, so nobody stands on the
    board, on the podium, in the standings or in the cards' board because of
    one. Each statement holds the test in every arm."""
    got = findings(_mutated(old, new))
    print("M3:", got)
    assert any(g.startswith(vc.key_str(key) + " filtered: ") for g in got)


# ---- C: a comment is never read as tokens (C) ----

def test_c1_key_137_reads_its_test_behind_a_comments_apostrophe():
    """Case 1, an early light run kept as a test: the apostrophe in a `--` comment
    of internal_tournament_notices' statement opens nothing, so the test of
    its NOT EXISTS (rs) is read."""
    texts = [t for k, t in _base() if k == KEY_137]
    assert len(texts) == 1
    assert vc.void_tested_aliases(texts[0]) == {"rs"}


@pytest.mark.parametrize("txt,want", [
    # case 2: a test that stands only in a comment is never read
    ("SELECT 1 FROM matches m WHERE a = 1 -- AND m.invalidated_at IS NULL", set()),
    ("SELECT 1 FROM matches m WHERE a = 1 /* AND m.invalidated_at IS NULL */", set()),
    ("SELECT 1 FROM matches m WHERE a = 1 /* x /* y */ AND m.invalidated_at IS NULL */", set()),
    # case 3: two hyphens inside a string literal stay in the string
    (CASE3, {"m"}),
])
def test_c2_c3_comments_are_never_tokens_and_strings_keep_their_hyphens(txt, want):
    assert vc.void_tested_aliases(txt) == want


def test_mc3_a_comment_rule_that_does_not_know_strings_is_red_on_case_3(monkeypatch):
    """MC3, case 3's mutant: a comment rule that does not know strings cuts
    `--` to the end of the line before any token is read (the form of an early light
    run used). Under it case 3 loses its test, so case 3 is red on it."""
    assert vc.void_tested_aliases(CASE3) == {"m"}
    real = vc._lex
    monkeypatch.setattr(vc, "_lex", lambda txt: real(re.sub(r"--[^\n]*", "", txt)))
    got = vc.void_tested_aliases(CASE3)
    print("MC3:", got)
    assert got != {"m"}


def test_c4_a_commented_out_join_names_no_alias():
    """Case C4: the key's
    tables and the watched aliases read the token half, so a comment names no
    table and no alias. A real test on m beside a commented-out JOIN of
    matches mm reads as filtered; read from the raw text, mm is an alias with
    no test, and the statement is not filtered."""
    assert vc.holds_void_test((MAIN, "_vc_case_c4", "matches"), CASE_C4)


@pytest.mark.parametrize("txt", R1_KNOWN)
def test_r1_a_known_quoting_form_keeps_a_test_inside_its_literal(txt):
    """Case R1: the reader knows a quoting
    form or refuses it. An E literal (a backslash takes the next character
    with it) and a double-quoted name (one token; an apostrophe inside it
    opens nothing) each keep the pairing, so the test inside the last literal
    is never read. A reader that knows only '...' pairs the apostrophes wrongly
    and reads that test as m's: the tool as it stands, the case's red."""
    assert vc.void_tested_aliases(txt) == set()


def test_r1_a_dollar_body_is_refused():
    """Case R1-DOLLAR: a dollar-quoted body ($$ or $tag$) is the one form the
    reader refuses. Its text is never read, and refusals() holds a DOLLAR
    QUOTE line for its statement, so the freeze, DIFF and findings() all see
    it. The tool as it stands reads the test inside the body as m's (the first
    assert: the case's red)."""
    assert [vc.void_tested_aliases(t) for t in R1_DOLLAR] == [set(), set()]
    key = (MAIN, "_vc_case_r1_dollar", "matches")
    by_key = vc.measure([(key, t) for t in R1_DOLLAR])
    got = vc.quoting_refusals(by_key)
    print("R1-DOLLAR:", got)
    assert len(got) == 2
    assert all(g.startswith("DOLLAR QUOTE " + vc.key_str(key) + ": ") for g in got)
    assert set(got) <= set(vc.refusals(by_key, {key: "MONEY-OR-RATING 2"}))


def test_r3_a_status_test_only_in_a_comment_reads_completed_0():
    """Case R3: `completed` reads the token
    half, so a status test that stands only in a comment is not read. The tool
    as it stands reads it from the raw text, completed 1: the case's red."""
    key = (MAIN, "_vc_case_r3", "matches")
    by_key = vc.measure([(key, R3_TEXT)])
    assert by_key[key]["completed"] == 0


def test_r1_a_literal_names_no_table_and_no_alias():
    """Case R1-LITERAL: a literal's text is
    never read as SQL. The statement holds a real test on m and a literal that
    holds a JOIN of ranked_series under the alias rs. Through the scanner, its
    key holds matches alone, and it reads filtered. The tool as it stands
    reads the literal's words: its key holds ranked_series too, and rs has no
    test (the case's red)."""
    path = "backend/api/_vc_case_r1_literal.py"
    src = 'def _vc_case_r1_literal(db):\n    return db.execute(text("%s"))\n' % R1_LITERAL
    got = [(key, vc.holds_void_test(key, txt)) for key, txt in vc.scan_source(path, src)]
    print("R1-LITERAL:", got)
    assert got == [((path, "_vc_case_r1_literal", "matches"), True)]


# ---- B: the record's `tests` and NAMED (B) ----

def test_b_the_count_reads_every_form_of_the_test_and_no_comment():
    assert vc.void_test_count("SELECT 1 FROM matches WHERE invalidated_at IS NULL") == 1
    assert vc.void_test_count("SELECT 1 FROM matches m WHERE m.invalidated_at IS NULL") == 1
    assert vc.void_test_count(CASE3) == 1
    assert vc.void_test_count("SELECT 1 FROM matches m WHERE a = 1 -- AND m.invalidated_at IS NULL") == 0
    assert vc.void_test_count("SELECT 1 FROM matches m WHERE a = 1 /* AND m.invalidated_at IS NULL */") == 0
    assert vc.void_test_count("SELECT CASE WHEN m.invalidated_at IS NULL THEN 1 END FROM matches m") == 0
    assert vc.void_test_count("SELECT 1 FROM matches m WHERE m.invalidated_at IS NOT NULL") == 0
    assert vc.void_test_count("ORM select(Match).where(\n"
                              "    Match.invalidated_at.is_(None),\n"
                              "    # Match.invalidated_at.is_(None)\n"
                              ")") == 1


def test_mb1_a_test_with_no_alias_taken_out_is_red():
    got = findings(statements=_statements_with(KEY_132, " AND invalidated_at IS NULL", ""))
    print("MB1:", got)
    assert vc.key_str(KEY_132) + " tests: 0, frozen 1" in got
    assert ("FILTER NOT SEEN " + vc.key_str(KEY_132)
            + ": statements with a test 0, ALREADY-FILTERED 1") in got


def test_mb2_a_test_with_an_alias_taken_out_of_a_filtered_0_statement_is_red():
    got = findings(statements=_statements_with(
        KEY_58, "AND tm.invalidated_at IS NULL) AS games,", ") AS games,"))
    print("MB2:", got)
    assert any(g.startswith(vc.key_str(KEY_58) + " tests: ") for g in got)
    assert not any(g.startswith(vc.key_str(KEY_58) + " filtered: ") for g in got)


def test_mb3_an_orm_test_taken_out_is_red():
    got = findings(statements=_statements_with(KEY_26, "Match.invalidated_at.is_(None),", ""))
    print("MB3:", got)
    assert vc.key_str(KEY_26) + " tests: 0, frozen 1" in got
    assert ("FILTER NOT SEEN " + vc.key_str(KEY_26)
            + ": statements with a test 0, ALREADY-FILTERED 1") in got


def test_mb4_a_named_text_taken_out_is_red():
    got = findings(
        _mutated(
            "    rs = await _report_rows(db, _REPORT_RS_SQL, {\"key\": key})\n"
            "    if rs:\n"
            "        set_row = rs[0]\n"
            "        if set_row[\"invalidated_at\"] is not None:\n"
            "            raise HTTPException(status_code=404, detail=_REPORT_NOT_FOUND)\n",
            "    rs = await _report_rows(db, _REPORT_RS_SQL, {\"key\": key})\n"
            "    if rs:\n"
            "        set_row = rs[0]\n"),
        statements=_base())
    print("MB4:", got)
    assert "NAMED " + vc.key_str(KEY_93) + ": found 0 times in _report_series_set" in got


def test_b5_a_statement_with_no_test_beside_one_with_two_is_refused():
    """Case B5: the refusal counts the
    key's statements that hold at least one counted test, not the tests. A
    key of two statements classed ALREADY-FILTERED 2, one with two tests and
    one with none: the sum (2) does not refuse it, the statements with a test
    (1) do. The rule is read by getattr: on a tool that has no such rule (the
    before-run, on the tool as it stands) the case reads no refusal, and the
    first assert is its red."""
    key = (MAIN, "_vc_case_b5", "matches")
    by_key = vc.measure([(key, CASE_B5[0]), (key, CASE_B5[1])])
    rule = getattr(vc, "filter_not_seen", None)
    got = rule(by_key, {key: "ALREADY-FILTERED 2"}) if rule else []
    print("B5:", got)
    assert got == ["FILTER NOT SEEN %s: statements with a test 1, ALREADY-FILTERED 2" % vc.key_str(key)]
    assert by_key[key]["tests"] == 2   # the sum alone (an older rule) would not refuse it


# ---- the scan's own refusals ----

def _scan_refusals(path, src):
    """The scan's own lines for one source. The rule is read by getattr, as
    B5's is: on a tool that has no such rule (r3) the case reads no
    line, and its first assert is its red."""
    rule = getattr(vc, "source_refusals", None)
    return rule(path, src) if rule else []


def test_scan_dollar_a_dollar_body_is_refused_at_its_line_statement_or_not():
    """Case SCAN-DOLLAR: a string expression that passes the raw filter and
    holds a dollar body is refused at its file:line, statement or not: an
    UPDATE whose `select` stands only inside the body (no statement, no key),
    and a SELECT (a statement; R1-DOLLAR reads its key's line)."""
    path = "backend/api/_vc_case_scan_dollar.py"
    fn = "_vc_case_scan_dollar"
    got = [g for g in _scan_refusals(path, SCAN_DOLLAR) if g.startswith("DOLLAR QUOTE AT ")]
    print("SCAN-DOLLAR:", got)
    assert [g.split(": ", 1)[0] for g in got] == ["DOLLAR QUOTE AT %s:2 | %s" % (path, fn),
                                                  "DOLLAR QUOTE AT %s:3 | %s" % (path, fn)]
    assert [k for k, _t in vc.scan_source(path, SCAN_DOLLAR)] == [(path, fn, "matches")]
    assert set(got) <= set(vc.refusals({}, {}, got))


def test_scan_name_a_quoted_watched_name_is_refused_at_its_line_statement_or_not():
    """Case SCAN-NAME: a double-quoted name whose text is a watched table's
    name hides that table from the FROM or JOIN read, so the scan refuses its
    expression at its file:line, statement or not: a SELECT whose one table
    is quoted (no statement, no key), and a statement whose JOIN quotes
    ranked_series (its key holds matches alone)."""
    path = "backend/api/_vc_case_scan_name.py"
    fn = "_vc_case_scan_name"
    got = [g for g in _scan_refusals(path, SCAN_NAME) if g.startswith("QUOTED NAME AT ")]
    print("SCAN-NAME:", got)
    assert [g.split(": ", 1)[0] for g in got] == ['QUOTED NAME AT %s:2 | %s | "matches"' % (path, fn),
                                                  'QUOTED NAME AT %s:3 | %s | "ranked_series"' % (path, fn)]
    assert [k for k, _t in vc.scan_source(path, SCAN_NAME)] == [(path, fn, "matches")]
    assert set(got) <= set(vc.refusals({}, {}, got))


def test_scan_no_select_a_sixth_string_with_no_select_is_refused():
    """Case SCAN-NO-SELECT: a string that
    names a watched table after FROM or JOIN and holds no SELECT stands outside
    the census by its definition of a statement. The four such strings of
    backend/api stand on the tool's list (NO_SELECT, by file, owner and text,
    each with its disposition; there were five, get_card_stats' two left
    when the card stats fix put that join inside its statement, and the
    opening text of review_calibrate.py came, by its md5); a fifth,
    an UPDATE with FROM matches, is refused at its file:line. On r3
    the case reads no line: its first assert is its red."""
    path = "backend/api/_vc_case_scan_no_select.py"
    fn = "_vc_case_scan_no_select"
    got = [g for g in _scan_refusals(path, SCAN_NO_SELECT) if g.startswith("NO SELECT ")]
    print("SCAN-NO-SELECT:", got)
    assert [g.split(": ", 1)[0] for g in got] == ["NO SELECT AT %s:2 | %s | matches" % (path, fn)]
    assert vc.scan_source(path, SCAN_NO_SELECT) == []
    assert set(got) <= set(vc.refusals({}, {}, got))


# ---- r4: every read in its own scope ----

KEY_R4 = (MAIN, "_vc_case_r4", "matches")
KEY_R4_TWO = (MAIN, "_vc_case_r4", "matches,ranked_series")
KEY_BOARD = (MAIN, "get_leaderboard", "matches,ranked_series")
KEY_CARDS = (MAIN, "_card_stats_rows", "matches")
A3_BOTH_IN_ONE = ("SELECT (SELECT COUNT(*) FROM matches m WHERE m.invalidated_at IS NULL"
                  " AND m.rounds > 0 AND m.invalidated_at IS NULL) AS a,"
                  " (SELECT COUNT(*) FROM matches m WHERE m.rounds > 1) AS b")
A3_THREE_TWO = ("SELECT (SELECT COUNT(*) FROM matches m WHERE m.invalidated_at IS NULL) AS a,"
                " (SELECT COUNT(*) FROM matches m WHERE m.invalidated_at IS NULL) AS b,"
                " (SELECT COUNT(*) FROM matches m WHERE m.rounds > 0) AS c")
A3_NESTED = ("SELECT m.id FROM matches m"
             " WHERE m.id IN (SELECT x.match_id FROM notes x WHERE m.invalidated_at IS NULL)")
A3_UNACCOUNTED = ("SELECT COUNT(*) FILTER (WHERE m.invalidated_at IS NULL) AS games,"
                  " SUM(m.rounds) AS rounds FROM matches m")
AMEND_A = ("SELECT (SELECT COUNT(*) FROM matches m WHERE m.invalidated_at IS NOT NULL) AS voided,"
           " (SELECT COUNT(*) FROM matches m WHERE m.rounds > 0) AS games,"
           " (SELECT COUNT(*) FROM ranked_series rs WHERE rs.invalidated_at IS NULL) AS series")
GATE_TWO_SCOPES = ("SELECT COUNT(*) FROM glicko_ratings gr"
                   " WHERE gr.player_id IN (SELECT m.player1_id FROM matches m WHERE m.invalidated_at IS NULL)"
                   " AND gr.player_id IN (SELECT m.player2_id FROM matches m WHERE m.invalidated_at IS NULL)")
GATE_ONE_OF_TWO = ("SELECT COUNT(*) FROM glicko_ratings gr"
                   " JOIN ranked_series rs ON rs.player1_id = gr.player_id"
                   " JOIN matches m ON m.series_id = rs.id AND m.invalidated_at IS NULL")
PINNED = ("SELECT COUNT(*) FILTER (WHERE m.invalidated_at IS NULL) AS games, COUNT(*) AS every_game"
          " FROM matches m")
VIA_TEXT = ("SELECT SUM(sub.won) FILTER (WHERE sub.invalidated_at IS NULL) AS wins,"
            " COUNT(*) FILTER (WHERE sub.invalidated_at IS NULL) AS total"
            " FROM (SELECT m.won, m.invalidated_at AS invalidated_at FROM matches m) sub")
F4_WINDOW = ("SELECT COUNT(*) FILTER (WHERE m.invalidated_at IS NULL) AS games,"
             " ROW_NUMBER() OVER (ORDER BY m.id) AS rn FROM matches m")
F4_OUTSIDE = "SELECT my_agg(m.rounds) FILTER (WHERE m.invalidated_at IS NULL) AS r FROM matches m"
PARTLY_TEXT = ("SELECT (SELECT COUNT(*) FROM matches m WHERE m.invalidated_at IS NULL) AS a,"
               " (SELECT COUNT(*) FROM matches m WHERE m.rounds > 7) AS b")
CONTROLS = [
    pytest.param("SELECT m.id FROM matches m WHERE m.invalidated_at IS NULL"
                 " UNION ALL SELECT m.id FROM matches m WHERE m.invalidated_at IS NULL", id="union_arms"),
    pytest.param("SELECT m.id FROM matches m WHERE (m.rounds > 0 AND m.invalidated_at IS NULL)",
                 id="plain_parentheses"),
    pytest.param("SELECT x.id FROM notes x JOIN matches m ON m.id = x.match_id AND m.invalidated_at IS NULL",
                 id="join_on"),
]


def _key_lines(lines, key):
    return [g for g in lines if " %s " % vc.key_str(key) in g + " "]


@pytest.mark.parametrize("txt,partly", [
    pytest.param(A3_BOTH_IN_ONE, "reads 2 | tested 1", id="both_tests_in_one_of_two_scopes"),
    pytest.param(A3_THREE_TWO, "reads 3 | tested 2", id="three_scopes_two_tests"),
])
def test_a3_a_name_tested_in_some_of_its_scopes_is_partly_tested(txt, partly):
    """A3, the first two: a name read in two (three) scopes with its tests in
    one (two) of them. RED ON r3: it reads the name, so the statement
    holds the void test (the first assert fails)."""
    assert not vc.holds_void_test(KEY_R4, txt)
    got = _key_lines(_scope_findings(vc.measure([(KEY_R4, txt)])), KEY_R4)
    print("A3-PARTLY:", got)
    assert got == ["PARTLY TESTED %s | (m, matches) | %s" % (vc.key_str(KEY_R4), partly)]


@pytest.mark.parametrize("txt", [
    pytest.param(A3_NESTED, id="test_in_a_nested_sub_select_on_the_outer_name"),
    pytest.param(A3_UNACCOUNTED, id="filter_scope_with_an_unaccounted_aggregate"),
])
def test_a3_a_test_outside_the_reads_own_terms_counts_for_nothing(txt):
    """A3, the third and fourth: a test in a nested sub-select on the outer name
    (R2), and a FILTER test in a scope with one more aggregate that carries no
    FILTER and no pin (R3). RED ON r3: the test is counted and the
    statement holds the void test."""
    assert not vc.holds_void_test(KEY_R4, txt)
    assert vc.measure([(KEY_R4, txt)])[KEY_R4]["seen"] == 0


def test_a3_a_pinned_aggregate_that_gains_a_filter_reads_found_0_times(monkeypatch):
    """A3, the fifth: an aggregate that must see voided rows is pinned by its
    text; the pin lifts the rule for it, and is itself red once the aggregate
    gains a FILTER."""
    assert not vc.holds_void_test(KEY_R4, PINNED)
    monkeypatch.setitem(vc.UNFILTERED, KEY_R4, [("COUNT(*) AS every_game", "it counts every game on purpose")])
    assert vc.holds_void_test(KEY_R4, PINNED)
    assert _key_lines(_scope_findings(vc.measure([(KEY_R4, PINNED)])), KEY_R4) == []
    changed = PINNED.replace("COUNT(*) AS every_game", "COUNT(*) FILTER (WHERE m.invalidated_at IS NULL) AS every_game")
    got = _scope_findings(vc.measure([(KEY_R4, changed)]))
    print("A3-PIN:", got)
    assert "UNFILTERED %s | COUNT(*) AS every_game: found 0 times" % vc.key_str(KEY_R4) in got


def test_a_test_on_the_outer_name_counts_only_through_via(monkeypatch):
    """VIA: an arm that hands its invalidated_at out under another name is
    tested there, when the key says so and every aggregate there is filtered."""
    assert not vc.holds_void_test(KEY_R4, VIA_TEXT)
    monkeypatch.setitem(vc.VIA, KEY_R4, {"m": "sub"})
    assert vc.holds_void_test(KEY_R4, VIA_TEXT)
    assert not vc.holds_void_test(KEY_R4, VIA_TEXT.replace(
        "SUM(sub.won) FILTER (WHERE sub.invalidated_at IS NULL)", "SUM(sub.won)"))


@pytest.mark.parametrize("txt", [
    pytest.param(GATE_TWO_SCOPES, id="must_stay_red_name_tested_in_each_of_two_scopes"),
    pytest.param(GATE_ONE_OF_TWO, id="amendment_b_test_on_one_of_two_names"),
])
def test_a_gate_statement_with_any_counted_test_is_red(txt, monkeypatch):
    """The GATE's own reading (amendment B): red on ANY counted test in the
    gate statement. MUST STAY RED (two scopes, each with its test): red on
    r3 and on r4. Amendment B (a test on one of two names): RED ON
    r3, whose gate check asks that every name hold a test, so this
    gate passes there and the assert fails."""
    monkeypatch.setitem(vc.ANCHORS, KEY_BOARD, [("GATE", "SELECT COUNT(*) FROM glicko_ratings gr")])
    by_key = vc.measure([(KEY_BOARD, txt)])
    got = [why for k, kind, _a, why in vc.anchor_findings(by_key) if k == KEY_BOARD and kind == "GATE"]
    print("GATE:", got)
    assert len(got) == 1 and got[0].startswith("the gate holds")


def test_amendment_a_counts_voided_is_read_per_read():
    """Amendment A: one name in two scopes, IS NOT NULL in the first and nothing
    in the second, beside a second name that is tested, in a statement that
    claims the filter. RED ON r3: the IS NOT NULL takes the whole name
    m out of the check, rs is tested, and the statement reads filtered."""
    assert not vc.holds_void_test(KEY_R4_TWO, AMEND_A)
    w = vc._walk(KEY_R4_TWO, AMEND_A)
    assert [(r["alias"], r["state"]) for r in w["reads"]] == [
        ("m", "COUNTS VOIDED"), ("m", "BARE"), ("rs", "TESTED")]


def test_f4_a_window_call_outside_the_set_in_a_filter_scope_is_refused():
    """F4: ROW_NUMBER() OVER in a scope that holds a filter test, not pinned.
    RED ON r3: no such rule, no line."""
    got = _key_lines(_scope_findings(vc.measure([(KEY_R4, F4_WINDOW)])), KEY_R4)
    print("F4-WINDOW:", got)
    assert got == ["WINDOW IN A FILTER SCOPE %s | ROW_NUMBER" % vc.key_str(KEY_R4)]


def test_f4_a_filter_after_a_name_outside_the_set_is_refused():
    """R3's refusal: a FILTER after a call whose name the set does not know.
    RED ON r3: no such rule, no line."""
    got = _key_lines(_scope_findings(vc.measure([(KEY_R4, F4_OUTSIDE)])), KEY_R4)
    print("F4-OUTSIDE:", got)
    assert got == ["FILTER OUTSIDE THE SET %s | MY_AGG" % vc.key_str(KEY_R4)]


@pytest.mark.parametrize("txt", CONTROLS)
def test_controls_a_test_in_its_reads_own_scope_holds(txt):
    """CONTROLS, green on r3 and on r4: a test in each UNION arm, a test
    in plain parentheses in a WHERE, a test in a JOIN's ON."""
    assert vc.holds_void_test(KEY_R4, txt)
    assert _key_lines(_scope_findings(vc.measure([(KEY_R4, txt)])), KEY_R4) == []


def test_control_a_partly_entry_with_its_pair_right_lifts_the_refusal(monkeypatch):
    """CONTROL, green on r3 and on r4: PARTLY lists the name with its
    anchor and its pair (2, 1), so no line stands."""
    monkeypatch.setattr(vc, "PARTLY", {KEY_R4: [(("m", "matches"), "m.rounds > 7", 2, 1, "a case")]},
                        raising=False)
    assert _key_lines(_scope_findings(vc.measure([(KEY_R4, PARTLY_TEXT)])), KEY_R4) == []


def test_a_partly_entry_with_its_pair_changed_is_red(monkeypatch):
    """The same entry with its pair changed to (2, 2): the refusal stands and
    the entry is named. RED ON r3: no such rule, no line."""
    monkeypatch.setattr(vc, "PARTLY", {KEY_R4: [(("m", "matches"), "m.rounds > 7", 2, 2, "a case")]},
                        raising=False)
    got = _key_lines(_scope_findings(vc.measure([(KEY_R4, PARTLY_TEXT)])), KEY_R4)
    print("PARTLY-PAIR:", got)
    ks = vc.key_str(KEY_R4)
    assert got == ["PARTLY LISTED %s | (m, matches): reads 2 | tested 1, listed reads 2 | tested 2" % ks,
                   "PARTLY TESTED %s | (m, matches) | reads 2 | tested 1" % ks]


def test_a4_the_card_stats_main_body_test_taken_out_is_red():
    """A4 on the real source (card stats): the test of the builds taken out leaves
    the one read of m bare, beside the offers' read of mo, which keeps its own."""
    got = findings(_mutated("\n             WHERE m.invalidated_at IS NULL {ranked_filter}\n",
                            "\n             WHERE 1=1 {ranked_filter}\n"))
    print("A4-CARDS:", got)
    assert "%s filtered: 0, frozen 1" % vc.key_str(KEY_CARDS) in got


def test_a4_the_test_taken_out_of_one_arm_of_the_boards_series_is_red():
    """A4 on the real source: the first seat's arm of the board's series loses
    its condition and the second seat's keeps it, so rs is tested in one of
    its two scopes."""
    got = findings(_mutated("                FROM ranked_series rs WHERE rs.status = 'completed' AND rs.invalidated_at IS NULL\n                UNION ALL\n",
                            "                FROM ranked_series rs WHERE rs.status = 'completed'\n                UNION ALL\n"))
    print("A4-BOARD:", got)
    assert "%s filtered: 1, frozen 2" % vc.key_str(KEY_BOARD) in got


# -- the Cheats tab's reads (admin_cheat_page.py): the void test stands in WINDOW_GAME, a constant that the statements
# join, so no statement's own text shows it and their class (ADMIN) does not guard it. This does, by name and count.

CHEAT_PAGE = "backend/api/admin_cheat_page.py"
CP_WINDOWED = {"RULE_DAILY_SQL": 1, "FINDINGS_SQL": 1, "PLUGIN_FINDINGS_SQL": 1, "CHEATS_NAMED_SQL": 1,
               "_PLAYER_WINDOW": 2, "PLAYERS_SQL": 2, "sitting_games_sql": 1, "window_cte": 1, "own_look": 1}
CP_BY_PLAYER = {"PLAYER_FINDINGS_SQL": 1, "PLAYER_FINDINGS_TOTAL_SQL": 1, "PLAYER_GAMES_SQL": 1}
CP_ONE_GAME = "GAME_FINDINGS_SQL"          # one game by id, beside GAME_SQL's game_valid in the same answer
CP_SAID = "(m.invalidated_at IS NULL) game_valid"


def _cheat_page_faults(src):
    uses, texts = {}, {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name, value = node.name, node
        else:
            continue
        for x in ast.walk(value):
            if isinstance(x, ast.Name) and x.id in ("WINDOW_GAME", "_PLAYER_WINDOW", "FINDINGS_SELECT"):
                per = uses.setdefault(x.id, {})
                per[name] = per.get(name, 0) + 1
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            texts[name] = value.value
    out = []
    if vc.void_tested_aliases("SELECT 1 FROM matches m WHERE " + texts.get("WINDOW_GAME", "")) != {"m"}:
        out.append("WINDOW_GAME holds no void test")
    if uses.get("WINDOW_GAME") != CP_WINDOWED:
        out.append("WINDOW_GAME used by %s" % uses.get("WINDOW_GAME"))
    if uses.get("_PLAYER_WINDOW") != CP_BY_PLAYER:
        out.append("_PLAYER_WINDOW used by %s" % uses.get("_PLAYER_WINDOW"))
    bare = set(uses.get("FINDINGS_SELECT", ())) - set(CP_WINDOWED) - set(CP_BY_PLAYER)
    if bare != {CP_ONE_GAME}:
        out.append("findings read outside the window by %s" % sorted(bare))
    out += ["%s does not say game_valid" % n for n in ("GAME_SQL", "PLAYER_FLAGS_SQL") if CP_SAID not in texts.get(n, "")]
    return out


def _cheat_page_src():
    with open(os.path.join(vc.REPO, CHEAT_PAGE), encoding="utf-8") as fh:
        return fh.read()


def test_the_cheat_tabs_reads_leave_voided_games_out_or_say_so():
    assert _cheat_page_faults(_cheat_page_src()) == []


@pytest.mark.parametrize("old,new", [
    ("m.is_ranked IS TRUE AND m.invalidated_at IS NULL \"", "m.is_ranked IS TRUE \""),
    ("            AND \"\"\" + WINDOW_GAME + \"\"\") x\n", ") x\n"),
    (CP_SAID + ",\n       m.p1_rounds_won", "true game_valid,\n       m.p1_rounds_won"),
], ids=["the-window-loses-its-test", "one-arm-loses-the-window", "the-game-does-not-say-it"])
def test_mutant_a_cheat_tab_read_that_loses_the_void_test_is_red(old, new):
    src = _cheat_page_src()
    assert src.count(old) == 1, "the mutant's text is not where the test expects it"
    assert _cheat_page_faults(src.replace(old, new)) != []
