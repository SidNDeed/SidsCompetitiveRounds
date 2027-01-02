"""POINTS-TOTAL-1 (migration 441): the game's own points total per side, the
*_game_points columns and keys.

The bar is asks/points-total/H1.md as H1-ADD1.md changes it. This file holds
the static tests T1, T2, T4, T5 and T7, each with its mutant. T3 (database)
is test_game_points_pg.py. T6 is the pin moves in test_delete_held_reports.py,
which a scan finds (SITES.md, X1).

  T1  the bound: _game_points_or_none stores a value only inside
      [2*own, 2*own + opp] and writes one log line for each refusal
  T2  the three ingest sites feed report.<side>_game_points through the helper,
      their own side's rounds first
  T4  the readers by class: every hit of a *_game_points column name in
      backend/api and backend/discord_bot.py sits in an allowed site, every
      allowed site holds one, and no star select expands the three tables
  T5  the session report body: a sparse "game_points" map right after "points",
      fed by the loaders from *_game_points
  T7  the three report models ignore an unknown key, and the six fields keep
      an integer inside 32 bits as sent (no bound of their own) and turn every
      other value into None THROUGH THE MODELS; none refuses the report
  T8  JSON true for a side that lost 0-1 reaches the column as NULL, not 1
  T9  held reports: an unchanged retry of a report held before 441 compares
      equal to the held body and is no longer than it (team and FFA, the
      only modes with a held-report path); two held accounts whose valued
      game points differ are two accounts (lx3 M15)
  T10 no refusal (lx3) and the fit at the write (lx4): every number this
      lane once bounded is taken by its model; each SMALLINT, INTEGER and
      BIGINT column an ingest site fills from a report field has a model
      bound at most its top or binds its write helper's value (0 for a
      total, NULL for a duration or counter, a pair NULL together, a card
      position clamped to 32767); no award, result, rating or gold reads a
      fitted value; the DC route refuses no total
  T11 the old team totals' comments say what the rows 077 recovered hold
  T12 a stored body over a column's top validates at replay as before the
      lane (the FFA order case settles for real in test_game_points_ffa_pg.py)
  T13 the quarantine digest takes every total settlement takes (lx4 L24)
Each rule has its mutant here, red, beside it (lx and lx2 fixes, HANDBACK-PT-1220).
"""
import ast
import inspect
import json
import re
import sys
import textwrap
import types
from pathlib import Path

import pytest
from pydantic import ConfigDict, ValidationError

import main
import schemas

BACKEND = Path(__file__).resolve().parents[1]
API_DIR = BACKEND / "api"
BOT = BACKEND / "discord_bot.py"
MAIN_SRC = Path(main.__file__).read_text(encoding="utf-8")

COL = re.compile(r"\b(?:p1|p2|t1|t2|solo|duo)_game_points\b")
SIDE_FIELDS = {
    schemas.MatchReport: ("p1_game_points", "p2_game_points"),
    schemas.TeamMatchReport: ("t1_game_points", "t2_game_points"),
    schemas.OvtMatchReport: ("solo_game_points", "duo_game_points"),
}


def _top_defs(tree):
    return {n.name: n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


# ── T1: the bound ────────────────────────────────────────────────────────────

# (value, own_rounds, opp_rounds, stored). The 2 is _GAME_POINTS_PER_ROUND.
BOUND_CASES = [
    (None, 3, 2, None),
    (6, 3, 2, 6), (7, 3, 2, 7), (8, 3, 2, 8),          # the range at 3-2: 6..8
    (5, 3, 2, None), (9, 3, 2, None),                  # one below, one above
    (-1, 3, 2, None), (40000, 3, 2, None),             # negative; past SMALLINT
    (10 ** 30, 3, 2, None), (-(10 ** 30), 3, 2, None),
    (0, 0, 5, 0), (5, 0, 5, 5), (6, 0, 5, None),       # a 0-5 loss: 0..5
    (10, 5, 0, 10), (11, 5, 0, None),                  # a 5-0 sweep: exactly 10
    (True, 0, 1, None), ("7", 3, 2, None), (7.0, 3, 2, None),   # not an int
]


def _bound_holds(fn):
    for value, own, opp, want in BOUND_CASES:
        got = fn(value, own, opp, "case")
        if got != want or type(got) is not type(want):
            return False
    return True


def _mutant(fn, old, new):
    src = inspect.getsource(fn)
    assert src.count(old) == 1, (old, "the mutant's anchor must stand once")
    ns = {"_GAME_POINTS_PER_ROUND": main._GAME_POINTS_PER_ROUND}
    exec(compile(src.replace(old, new), "<mutant>", "exec"), ns)
    return ns[fn.__name__]


def test_t1_bound_and_its_log_line(capsys):
    assert main._GAME_POINTS_PER_ROUND == 2
    for value, own, opp, want in BOUND_CASES:
        got = main._game_points_or_none(value, own, opp, "1v1 p1")
        assert got == want and type(got) is type(want), (value, own, opp, got)
        out = capsys.readouterr().out
        refused = value is not None and want is None
        assert out.count("[GAME-POINTS] refused") == (1 if refused else 0), (value, out)
        assert "7656" not in out          # no id ever reaches the line


def test_t1_mutants_go_red():
    fn = main._game_points_or_none
    assert _bound_holds(fn)
    assert not _bound_holds(_mutant(fn, "_GAME_POINTS_PER_ROUND * own_rounds", "3 * own_rounds"))
    assert not _bound_holds(_mutant(fn, "lo <= value <= hi", "True"))
    assert not _bound_holds(_mutant(fn, "type(value) is not int or ", ""))


# ── T2: the ingest sites ─────────────────────────────────────────────────────

ORM_SITES = (
    ("submit_match", "Match", (("p1_game_points", "p1_rounds_won", "p2_rounds_won"),
                               ("p2_game_points", "p2_rounds_won", "p1_rounds_won"))),
    ("_settle_team_report", "TeamMatch", (("t1_game_points", "t1_rounds_won", "t2_rounds_won"),
                                          ("t2_game_points", "t2_rounds_won", "t1_rounds_won"))),
)
OVT_SITE = ("_settle_ovt_report", (("sg", "solo_game_points", "solo_rounds_won", "duo_rounds_won"),
                                   ("dg", "duo_game_points", "duo_rounds_won", "solo_rounds_won")))


def _is_helper_call(node, value_attr, own_attr, opp_attr):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "_game_points_or_none" and len(node.args) == 4
            and [ast.unparse(a) for a in node.args[:3]]
            == [f"report.{value_attr}", f"report.{own_attr}", f"report.{opp_attr}"])


def _ingest_findings(src):
    """What is wrong with the three ingest sites in `src`; [] when all hold."""
    defs = _top_defs(ast.parse(src))
    bad = []
    for fname, cls, cols in ORM_SITES:
        fn = defs.get(fname)
        calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call)
                 and isinstance(c.func, ast.Name) and c.func.id == cls] if fn else []
        if len(calls) != 1:
            bad.append((fname, cls, "constructor calls", len(calls)))
            continue
        kw = {k.arg: k.value for k in calls[0].keywords}
        for col, own, opp in cols:
            if not _is_helper_call(kw.get(col), col, own, opp):
                bad.append((fname, col))
    fname, params = OVT_SITE
    fn = defs.get(fname)
    if fn is None:
        return bad + [(fname, "missing")]
    dicts = [d for d in ast.walk(fn) if isinstance(d, ast.Dict)
             and any(isinstance(k, ast.Constant) and k.value == "sp" for k in d.keys)]
    if len(dicts) != 1:
        return bad + [(fname, "params dicts", len(dicts))]
    vals = {k.value: v for k, v in zip(dicts[0].keys, dicts[0].values) if isinstance(k, ast.Constant)}
    for key, col, own, opp in params:
        if not _is_helper_call(vals.get(key), col, own, opp):
            bad.append((fname, key))
    sql = [c.value for c in ast.walk(fn) if isinstance(c, ast.Constant) and isinstance(c.value, str)
           and "INSERT INTO ovt_matches" in c.value]
    if len(sql) != 1 or not (
            re.search(r"solo_points_total,\s*duo_points_total,\s*solo_game_points,\s*duo_game_points,", sql[0])
            and re.search(r":sp,\s*:dp,\s*:sg,\s*:dg,", sql[0])):
        bad.append((fname, "INSERT column/value order"))
    return bad


def _mutate_helper_args(src, fname, edit):
    """`src` with `edit(call)` applied to every _game_points_or_none call in `fname`."""
    tree = ast.parse(src)
    fn = _top_defs(tree)[fname]
    for c in ast.walk(fn):
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_game_points_or_none":
            edit(c)
    return ast.unparse(tree)


def _old_key(attr_from, attr_to):
    def edit(call):
        if ast.unparse(call.args[0]) == f"report.{attr_from}":
            call.args[0] = ast.parse(f"report.{attr_to}", mode="eval").body
    return edit


def _swap_rounds(call):
    call.args[1], call.args[2] = call.args[2], call.args[1]


def test_t2_ingest_sites_feed_the_new_key():
    assert _ingest_findings(MAIN_SRC) == []


@pytest.mark.parametrize("fname,new,old", [
    ("submit_match", "p1_game_points", "p1_points_total"),
    ("_settle_team_report", "t2_game_points", "t2_points_total"),
    ("_settle_ovt_report", "solo_game_points", "solo_points_total"),
])
def test_t2_old_key_mutant_goes_red(fname, new, old):
    assert _ingest_findings(_mutate_helper_args(MAIN_SRC, fname, _old_key(new, old))) != []


@pytest.mark.parametrize("fname", ["submit_match", "_settle_team_report", "_settle_ovt_report"])
def test_t2_swapped_sides_mutant_goes_red(fname):
    assert _ingest_findings(_mutate_helper_args(MAIN_SRC, fname, _swap_rounds)) != []


# ── T4: the readers by class ─────────────────────────────────────────────────

ALLOWED = {
    ("api/schemas.py", "MatchReport"), ("api/schemas.py", "TeamMatchReport"),
    ("api/schemas.py", "OvtMatchReport"),
    ("api/models.py", "Match"), ("api/models.py", "TeamMatch"),
    ("api/main.py", "submit_match"), ("api/main.py", "_settle_team_report"),
    ("api/main.py", "_settle_ovt_report"),
    ("api/main.py", "_REPORT_1V1_SQL"), ("api/main.py", "_REPORT_TEAM_SQL"),
    ("api/main.py", "_REPORT_OVT_SQL"),
    ("api/main.py", "_report_load_1v1"), ("api/main.py", "_report_load_team"),
    ("api/main.py", "_report_load_ovt"),
    ("api/main.py", "_QSCRUB_LEAF_CLASS"), ("api/main.py", "_QSCRUB_NUMBER_FLOOR"),
    ("api/main.py", "_GAME_POINTS_KEYS"),
}


def _sources():
    """Every .py under backend/api by folder listing (never a name list), and the bot."""
    files = sorted(p for p in API_DIR.rglob("*.py") if "__pycache__" not in p.parts)
    assert len(files) > 10 and (API_DIR / "main.py") in files, files   # #342: never an empty walk
    files.append(BOT)
    return [(p.relative_to(BACKEND).as_posix(), p.read_text(encoding="utf-8")) for p in files]


def _top_name(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    targets = node.targets if isinstance(node, ast.Assign) else (
        [node.target] if isinstance(node, ast.AnnAssign) else [])
    names = [t.id for t in targets if isinstance(t, ast.Name)]
    return names[0] if names else "<module>"


def _column_sites(pairs):
    """{(file, top-level def/class/assignment): hits} for every *_game_points
    column name; a hit outside every top-level statement is its own site."""
    found = {}
    for rel, text in pairs:
        if not COL.search(text):
            continue
        lines = text.splitlines()
        covered = 0
        for node in ast.parse(text).body:
            first = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
            n = len(COL.findall("\n".join(lines[first - 1:node.end_lineno])))
            if n:
                key = (rel, _top_name(node))
                found[key] = found.get(key, 0) + n
                covered += n
        rest = len(COL.findall(text)) - covered
        if rest:
            found[(rel, "<outside any statement>")] = rest
    return found


# The star-reader check below is a LINT over SQL string literals, not a proof that no star reader exists. It knows
# the forms listed here and tested in test_t4_star_mutants_go_red, and nothing else: a table after FROM or JOIN, with
# ONLY (bare or with parentheses), a schema, quotes and an alias; a bare or aliased star in the select list. A table
# after a comma in FROM, a name built at run time or a view over the table is not seen. A docstring is prose, not a
# query, and is left out (_sql_strings); every other string literal is read, wherever it stands.
_TABLE = re.compile(r'\b(?:from|join)\s+(?:only\b\s*\(?\s*)?(?:"?[a-z_][a-z0-9_]*"?\s*\.\s*)?'
                    r'"?(matches|team_matches|ovt_matches)\b"?\s*\)?'
                    r'(?=(?:\s*(?:\bas\s+)?"?([a-z_][a-z0-9_]*)"?)?)', re.I)   # not consumed: it can be JOIN
_SQL_WORDS = {"where", "on", "join", "left", "right", "inner", "outer", "full", "cross", "order",
              "group", "limit", "union", "using", "natural", "for", "having", "window", "offset",
              "returning", "set", "and", "or", "as", "lateral", "tablesample", "except",
              "intersect", "fetch"}
# A bare * in a select list: right after SELECT (with ALL, DISTINCT or DISTINCT ON (...) between), or after a
# comma, and followed by a comma or FROM. A string holding one and naming one of the three tables expands it
# (lx line 19: SELECT DISTINCT * FROM matches passed the old pattern, which wanted SELECT * FROM <table>).
_BARE_STAR = re.compile(r"(?:\bselect\s+(?:all\s+|distinct\s+(?:on\s*\([^)]*\)\s*)?)?|,\s*)\*(?=\s*(?:,|\bfrom\b))",
                        re.I)


def _sql_strings(text):
    """Every string literal of `text` but the docstrings: the string that stands first, as a statement of its own, in
    the module, a class or a function."""
    out, tree = [], ast.parse(text)
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            out.append(node.value)
        elif isinstance(node, ast.JoinedStr):
            out.append(" ? ".join(v.value for v in node.values
                                  if isinstance(v, ast.Constant) and isinstance(v.value, str)))
    return out


def _star_hits(text):
    """Star selects that expand matches, team_matches or ovt_matches."""
    hits = []
    for s in _sql_strings(text):
        aliases = set()
        for m in _TABLE.finditer(s):
            alias = m.group(2)
            aliases.add(alias if alias and alias.lower() not in _SQL_WORDS else m.group(1))
        for a in aliases:
            # lx4 L25: M.* is m.*; lx5 Q12: so is m . * (SQL allows whitespace around the dot and the star)
            if re.search(r'(?<![\w])"?' + re.escape(a) + r'"?\s*\.\s*\*', s, re.I):
                hits.append((a, s[:80]))
        if aliases and _BARE_STAR.search(s):
            hits.append(("*", s[:80]))
    return hits


def test_t4_the_pattern_is_the_columns_and_not_ffa():
    assert COL.findall("t1_game_points p1_game_points duo_game_points") == [
        "t1_game_points", "p1_game_points", "duo_game_points"]
    assert not COL.search("game_points_at_leave")          # FfaPlayerEntry's own field
    assert not COL.search('"game_points"')                 # the body key, written by _report_game_json


def test_t4_readers_by_class():
    found = _column_sites(_sources())
    assert set(found) - ALLOWED == set(), sorted(set(found) - ALLOWED)
    assert ALLOWED - set(found) == set(), sorted(ALLOWED - set(found))   # every site holds a hit


def test_t4_another_reader_goes_red():
    extra = MAIN_SRC + "\n\ndef _board_extra(r):\n    return r['t1_game_points']\n"
    pairs = [(rel, extra if rel == "api/main.py" else text) for rel, text in _sources()]
    assert ("api/main.py", "_board_extra") in set(_column_sites(pairs)) - ALLOWED


def test_t4_no_star_select_expands_the_three_tables():
    hits = [(rel, h) for rel, text in _sources() for h in _star_hits(text)]
    assert hits == [], hits


def test_t4_star_mutants_go_red():
    assert len(_star_hits("Q = 'SELECT tm.* FROM team_matches tm WHERE tm.id = :i'")) == 1
    assert len(_star_hits("Q = 'SELECT * FROM ovt_matches WHERE id = :i'")) == 1
    assert _star_hits("Q = 'SELECT s.* FROM s JOIN matches m ON m.id = s.mid'") == []
    # lx line 19: the select-list forms the first pattern missed
    for q in ("SELECT DISTINCT * FROM matches", "select distinct on (player1_id) * from team_matches",
              "SELECT ALL * FROM ovt_matches", "SELECT *, 1 AS k FROM matches",
              "SELECT 1 AS k, * FROM team_matches t", "SELECT * FROM players p JOIN matches m ON m.player1_id = p.id"):
        assert len(_star_hits("Q = %r" % q)) == 1, q
    # lx2 line 17: schema-qualified and quoted names
    for q in ("SELECT * FROM public.matches", 'SELECT * FROM "public"."team_matches" WHERE id = :i',
              "SELECT om.* FROM public.ovt_matches om", "SELECT public.matches.* FROM public.matches",
              "SELECT * FROM players p JOIN public.team_matches tm ON tm.t1a_id = p.id",
              'SELECT * FROM "matches"'):
        assert len(_star_hits("Q = %r" % q)) >= 1, q
    # lx3 line 21: a quoted alias, with and without AS
    for q in ('SELECT "m".* FROM public.matches AS "m"', 'SELECT "tm".* FROM team_matches "tm"',
              'SELECT "o".id, "o".* FROM "public"."ovt_matches" AS "o"'):
        assert len(_star_hits("Q = %r" % q)) >= 1, q
    assert _star_hits("Q = %r" % 'SELECT "m".id FROM public.matches AS "m"') == []
    # controls: a count, a named list, a star over another table only (qualified too)
    for q in ("SELECT count(*) FROM matches", "SELECT id, winner_id FROM matches",
              "SELECT DISTINCT * FROM players", "SELECT * FROM public.players",
              "SELECT * FROM public.ffa_matches", "SELECT id FROM public.matches"):
        assert _star_hits("Q = %r" % q) == [], q


def test_t4_a_star_of_the_joined_table_goes_red(monkeypatch):
    """lx7: a table right after an unaliased one is seen with its own alias."""
    forms = ("SELECT t.* FROM matches JOIN team_matches AS t ON TRUE", "SELECT t.* FROM matches JOIN team_matches t ON TRUE",
             "SELECT o.id, t.* FROM ovt_matches o JOIN team_matches AS t ON TRUE")
    for sql in forms:
        assert [a for a, _s in _star_hits("X = %r\n" % sql)] == ["t"], sql
    # the mutant: the alias consumed, so that JOIN is taken as one
    monkeypatch.setitem(globals(), "_TABLE", re.compile(_TABLE.pattern.replace("(?=(?:\\s*", "(?:(?:\\s*"), re.I))
    assert _star_hits("X = %r\n" % forms[0]) == []


def test_t4_a_distinct_star_reader_in_main_goes_red():
    """lx line 19, the mutant on the real tree: a reader 'SELECT DISTINCT * FROM matches' added to main.py turns the
    no-star test's own computation red."""
    extra = MAIN_SRC + "\n\n_BOARD_EXTRA_SQL = 'SELECT DISTINCT * FROM matches WHERE id = :i'\n"
    pairs = [(rel, extra if rel == "api/main.py" else text) for rel, text in _sources()]
    hits = [(rel, h) for rel, text in pairs for h in _star_hits(text)]
    assert hits == [("api/main.py", ("*", "SELECT DISTINCT * FROM matches WHERE id = :i"))], hits


def test_t4_a_qualified_star_reader_in_main_goes_red():
    """lx2 line 17, the mutant on the real tree: 'SELECT * FROM public.matches' added to main.py is a hit."""
    extra = MAIN_SRC + "\n\n_BOARD_EXTRA_SQL = 'SELECT * FROM public.matches WHERE id = :i'\n"
    pairs = [(rel, extra if rel == "api/main.py" else text) for rel, text in _sources()]
    hits = [(rel, h) for rel, text in pairs for h in _star_hits(text)]
    assert hits == [("api/main.py", ("*", "SELECT * FROM public.matches WHERE id = :i"))], hits


def test_t4_a_quoted_alias_star_reader_in_main_goes_red():
    """lx3 line 21, the mutant on the real tree: 'SELECT "m".* FROM public.matches AS "m"' added to main.py is a hit
    of the no-star test's own computation."""
    q = 'SELECT "m".* FROM public.matches AS "m"'
    extra = MAIN_SRC + "\n\n_BOARD_EXTRA_SQL = %r\n" % q
    pairs = [(rel, extra if rel == "api/main.py" else text) for rel, text in _sources()]
    hits = [(rel, h) for rel, text in pairs for h in _star_hits(text)]
    assert hits == [("api/main.py", ("m", q))], hits


def test_t4_an_alias_in_another_case_goes_red():
    """lx4 L25, the mutant on the real tree: 'SELECT M.* FROM public.matches AS m' added to main.py is a hit."""
    q = "SELECT M.* FROM public.matches AS m"
    extra = MAIN_SRC + "\n\n_BOARD_EXTRA_SQL = %r\n" % q
    pairs = [(rel, extra if rel == "api/main.py" else text) for rel, text in _sources()]
    hits = [(rel, h) for rel, text in pairs for h in _star_hits(text)]
    assert hits == [("api/main.py", ("m", q))], hits
    assert len(_star_hits("Q = %r" % 'SELECT TM.* FROM team_matches tm')) == 1
    # the mutant: the earlier comparison (case-sensitive) misses both
    src = textwrap.dedent(inspect.getsource(_star_hits))
    assert src.count(", s, re.I):") == 1, "the alias comparison moved"
    ns = dict(globals())
    exec(compile(src.replace(", s, re.I):", ", s):"), "<mutant>", "exec"), ns)
    assert [h for rel, text in pairs for h in ns["_star_hits"](text)] == []
    assert ns["_star_hits"]("Q = %r" % 'SELECT TM.* FROM team_matches tm') == []


def test_t4_an_alias_star_with_whitespace_goes_red():
    """lx5 Q12, on the real tree: 'SELECT m . * FROM public.matches AS m' added to main.py is a hit, as are the
    other spacings. Negative control: a dot followed by a column (m . id) is no hit. Mutant: the lx4 comparison
    (alias, dot and star adjacent) misses every spaced form."""
    q = "SELECT m . * FROM public.matches AS m"
    extra = MAIN_SRC + "\n\n_BOARD_EXTRA_SQL = %r\n" % q
    pairs = [(rel, extra if rel == "api/main.py" else text) for rel, text in _sources()]
    hits = [(rel, h) for rel, text in pairs for h in _star_hits(text)]
    assert hits == [("api/main.py", ("m", q))], hits
    spaced = ['SELECT tm .* FROM team_matches tm', 'SELECT tm. * FROM team_matches tm',
              'SELECT "om"\t.\n* FROM ovt_matches om']
    assert [len(_star_hits("Q = %r" % x)) for x in spaced] == [1, 1, 1]
    assert _star_hits("Q = %r" % 'SELECT m . id, m .created_at FROM matches m') == []      # negative control
    src = textwrap.dedent(inspect.getsource(_star_hits))
    new = r"""r'"?\s*\.\s*\*', s, re.I):"""
    assert src.count(new) == 1, "the alias comparison moved"
    ns = dict(globals())
    exec(compile(src.replace(new, r"""r'"?\.\*', s, re.I):"""), "<mutant>", "exec"), ns)
    assert [h for rel, text in pairs for h in ns["_star_hits"](text)] == []
    assert [len(ns["_star_hits"]("Q = %r" % x)) for x in spaced] == [0, 0, 0]


def test_t4_an_only_star_reader_goes_red():
    """lx6 line 16, on the real tree: 'SELECT * FROM ONLY matches' added to main.py is a hit, as are the other ONLY
    forms. Controls: a named list from ONLY, a star over ONLY another table. Mutant: the pattern without its ONLY
    part misses every form."""
    q = "SELECT * FROM ONLY matches WHERE id = :i"
    extra = MAIN_SRC + "\n\n_BOARD_EXTRA_SQL = %r\n" % q
    pairs = [(rel, extra if rel == "api/main.py" else text) for rel, text in _sources()]
    hits = [(rel, h) for rel, text in pairs for h in _star_hits(text)]
    assert hits == [("api/main.py", ("*", q))], hits
    forms = ['SELECT m.* FROM ONLY public.matches AS m', 'select * from only (team_matches)',
             'SELECT o.* FROM players p JOIN ONLY(public."ovt_matches") o ON o.solo_id = p.id']
    assert [len(_star_hits("Q = %r" % x)) for x in forms] == [1, 1, 1]
    for x in ("SELECT id FROM ONLY matches", "SELECT * FROM ONLY players", "SELECT * FROM only_matches"):
        assert _star_hits("Q = %r" % x) == [], x
    part = r"(?:only\b\s*\(?\s*)?"
    assert _TABLE.pattern.count(part) == 1, "the ONLY part moved"
    ns = dict(globals(), _TABLE=re.compile(_TABLE.pattern.replace(part, ""), re.I))
    exec(compile(textwrap.dedent(inspect.getsource(_star_hits)), "<mutant>", "exec"), ns)
    assert [len(ns["_star_hits"]("Q = %r" % x)) for x in [q] + forms] == [0, 0, 0, 0]


def test_t4_a_docstring_is_no_query_and_a_star_reader_beside_it_goes_red():
    """api/review_calibrate.py's own docstring says which statements the tool reads (`FROM matches m`) and which it
    refuses (`m.*`): a sentence, not a query. The file holds no star reader; one added to that very file is a hit, at
    module level and in a function under a docstring. Mutant: the reader that takes docstrings too finds the
    sentence."""
    text_ = dict(_sources())["api/review_calibrate.py"]
    doc = ast.get_docstring(ast.parse(text_), clean=False)
    assert "FROM matches m" in doc and "m.*" in doc, "the sentence is gone: this control needs another file"
    assert _star_hits(text_) == []
    q = "SELECT m.* FROM matches m WHERE m.id = :i"
    for extra in ("\n\n_BOARD_EXTRA_SQL = %r\n" % q,
                  '\n\nasync def _board_extra(db):\n    """Reads one game."""\n    return await db.execute(%r)\n' % q):
        assert _star_hits(text_ + extra) == [("m", q)], extra
    src = textwrap.dedent(inspect.getsource(_sql_strings))
    part = " and id(node) not in docs"
    assert src.count(part) == 1, "the docstring part moved"
    ns = dict(globals())
    exec(compile(src.replace(part, ""), "<mutant>", "exec"), ns)
    exec(compile(textwrap.dedent(inspect.getsource(_star_hits)), "<mutant>", "exec"), ns)
    assert [a for a, _s in ns["_star_hits"](text_)] == ["m"]


def test_t4_the_window_match_table_is_read_for_its_id_only():
    """The window's match table is read for the stored game's named columns only (lx5: _STORED_GAME_COLS, its id,
    series, result and seats), never a star and never a game-points column."""
    lefts = [ast.unparse(n.left) for n in ast.walk(ast.parse(MAIN_SRC))
             if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add)
             and isinstance(n.right, ast.Name) and n.right.id == "mtable"]
    assert lefts == ["'SELECT ' + cols + ' FROM '"] * 3, lefts
    fn = _top_defs(ast.parse(MAIN_SRC))["_report_window_duplicate"]
    cols = [ast.unparse(n.value) for n in ast.walk(fn) if isinstance(n, ast.Assign)
            and [ast.unparse(t) for t in n.targets] == ["cols"]]
    assert cols == ["_STORED_GAME_COLS[mode]"], cols
    for mode, c in main._STORED_GAME_COLS.items():
        assert "*" not in c and not COL.search(c), (mode, c)


# ── T5: the session report body ──────────────────────────────────────────────

PA, PB, PC, PD = ("11111111-1111-1111-1111-11111111111%d" % i for i in range(1, 5))
SA, SB, SC, SD = ("7656119800000010%d" % i for i in range(1, 5))
SID_OF = {PA: SA, PB: SB, PC: SC, PD: SD}


def _game(slots):
    return {"id": "22222222-2222-2222-2222-222222222222", "started_at": None,
            "duration_s": 120, "slots": slots}


def test_t5_body_carries_a_sparse_map_after_points():
    out = main._report_game_json(_game([main._report_slot(PA, 3, 2, game_points=7),
                                        main._report_slot(PB, 2, 1)]), SID_OF, {})
    assert out["points"] == {SA: 2, SB: 1}
    assert out["game_points"] == {SA: 7}                  # NULL puts no entry (#257)
    keys = list(out)
    assert keys.index("game_points") == keys.index("points") + 1


def test_t5_a_side_value_reaches_both_members():
    slots = []
    for pid, team, gp in ((PA, 1, 8), (PB, 1, 8), (PC, 2, None), (PD, 2, None)):
        s = main._report_slot(pid, 3 if team == 1 else 2, 2, game_points=gp)
        s["team"] = team
        slots.append(s)
    assert main._report_game_json(_game(slots), SID_OF, {})["game_points"] == {SA: 8, SB: 8}


SIDE_OF_SLOT = {"t1a": "t1", "t1b": "t1", "t2a": "t2", "t2b": "t2",
                "solo": "solo", "duo_a": "duo", "duo_b": "duo"}
LOADER_SLOTS = {"_report_load_team": ["t1a", "t1b", "t2a", "t2b"],
                "_report_load_ovt": ["solo", "duo_a", "duo_b"]}


def _loader_findings(src):
    tree = ast.parse(src)
    defs = _top_defs(tree)
    consts = {n.targets[0].id: n.value.value for n in tree.body
              if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
              and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
    bad = []
    one = defs.get("_report_load_1v1")
    got = {ast.unparse(c.args[0]): ast.unparse(k.value)
           for c in ast.walk(one) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
           and c.func.id == "_report_slot" for k in c.keywords if k.arg == "game_points"} if one else {}
    if got != {"r['player1_id']": "r['p1_game_points']", "r['player2_id']": "r['p2_game_points']"}:
        bad.append(("_report_load_1v1", got))
    for fname in ("_report_load_team", "_report_load_ovt"):
        fn = defs.get(fname)
        loops = [f for f in ast.walk(fn) if isinstance(f, ast.For) and isinstance(f.iter, ast.Tuple)
                 and isinstance(f.target, ast.Tuple) and len(f.target.elts) == 5] if fn else []
        if len(loops) != 1:
            bad.append((fname, "loops", len(loops)))
            continue
        # lx line 18: every seat of the mode, in order, not only the rows that are there
        slots = [row.elts[0].value for row in loops[0].iter.elts]
        if slots != LOADER_SLOTS[fname]:
            bad.append((fname, "slots", slots))
        for row in loops[0].iter.elts:
            slot = row.elts[0].value
            if ast.unparse(row.elts[4]) != f"r['{SIDE_OF_SLOT[slot]}_game_points']":
                bad.append((fname, slot, ast.unparse(row.elts[4])))
        gp = loops[0].target.elts[4].id
        calls = [c for c in ast.walk(loops[0]) if isinstance(c, ast.Call)
                 and isinstance(c.func, ast.Name) and c.func.id == "_report_slot"]
        if not (len(calls) == 1 and any(k.arg == "game_points" and ast.unparse(k.value) == gp
                                        for k in calls[0].keywords)):
            bad.append((fname, "the slot call does not pass game_points"))
    for name, cols in (("_REPORT_1V1_SQL", ("m.p1_game_points", "m.p2_game_points")),
                       ("_REPORT_TEAM_SQL", ("tm.t1_game_points", "tm.t2_game_points")),
                       ("_REPORT_OVT_SQL", ("om.solo_game_points", "om.duo_game_points"))):
        if not all(c in consts.get(name, "") for c in cols):
            bad.append((name, cols))
    return bad


def test_t5_loaders_feed_the_new_columns():
    assert _loader_findings(MAIN_SRC) == []


@pytest.mark.parametrize("new,old", [("r['p1_game_points']", "r['p1_points_total']"),
                                     ("r['t2_game_points']", "r['t2_points_total']"),
                                     ("r['duo_game_points']", "r['duo_points_total']")])
def test_t5_old_column_mutant_goes_red(new, old):
    src = ast.unparse(ast.parse(MAIN_SRC))
    assert src.count(new) >= 1
    assert _loader_findings(src.replace(new, old)) != []


def _drop_slot(src, fname, slot):
    """`src` with the row of `slot` taken out of `fname`'s seat loop (the second teammate dropped)."""
    tree = ast.parse(src)
    fn = _top_defs(tree)[fname]
    loops = [f for f in ast.walk(fn) if isinstance(f, ast.For) and isinstance(f.iter, ast.Tuple)
             and isinstance(f.target, ast.Tuple) and len(f.target.elts) == 5]
    assert len(loops) == 1
    before = len(loops[0].iter.elts)
    loops[0].iter.elts = [r for r in loops[0].iter.elts if r.elts[0].value != slot]
    assert len(loops[0].iter.elts) == before - 1, (fname, slot)
    return ast.unparse(tree)


@pytest.mark.parametrize("fname,slot", [("_report_load_team", "t1b"), ("_report_load_team", "t2b"),
                                        ("_report_load_ovt", "duo_b")])
def test_t5_a_dropped_teammate_mutant_goes_red(fname, slot):
    """lx line 18: the loader without a seat's row (the second teammate) is a finding of the loader test."""
    got = _loader_findings(_drop_slot(MAIN_SRC, fname, slot))
    assert any(b[:2] == (fname, "slots") for b in got), got


# lx2 line 18: the loaders RUN on one stored row each (the statement's rows stubbed), and every seat's slot must
# carry its side's value; a loader that clears one teammate's value inside its loop is red here.
class _Row(dict):
    def __missing__(self, key):
        return None


LOADER_ROWS = {
    "_report_load_1v1": (_Row(id="m1", player1_id=PA, player2_id=PB, p1_rounds_won=3, p2_rounds_won=2,
                              p1_points_total=9, p2_points_total=7, p1_game_points=8, p2_game_points=5,
                              is_ranked=True), [(PA, 8), (PB, 5)]),
    "_report_load_team": (_Row(id="m1", t1a_id=PA, t1b_id=PB, t2a_id=PC, t2b_id=PD, t1_rounds_won=3,
                               t2_rounds_won=2, t1_points_total=9, t2_points_total=7, t1_game_points=8,
                               t2_game_points=5), [(PA, 8), (PB, 8), (PC, 5), (PD, 5)]),
    "_report_load_ovt": (_Row(id="m1", solo_id=PA, duo_a_id=PB, duo_b_id=PC, solo_rounds_won=3,
                              duo_rounds_won=2, solo_points_total=9, duo_points_total=7, solo_game_points=8,
                              duo_game_points=5), [(PA, 8), (PB, 5), (PC, 5)]),
}
LOADER_WHERE = {"_report_load_1v1": "_REPORT_1V1_WHERE", "_report_load_team": "_REPORT_TEAM_WHERE",
                "_report_load_ovt": "_REPORT_OVT_WHERE"}


def _run_loader(fn, fname):
    import asyncio
    selector = next(iter(getattr(main, LOADER_WHERE[fname])))
    return asyncio.run(fn(None, selector, "k", None))


def _loader_run_findings(get_fn):
    """For each loader: what its games' slots carry as (pid, game_points), against the stored row's sides."""
    bad = []
    for fname, (row, want) in LOADER_ROWS.items():
        def rows(db, sql, params, _row=row):
            async def _r():
                return [] if "mids" in params else [_row]
            return _r()
        games = _run_loader(get_fn(fname, rows), fname)[0]
        got = [(s["pid"], s["game_points"]) for g in games for s in g["slots"]]
        if got != want:
            bad.append((fname, got))
    return bad


def test_t5_the_loaders_run_and_carry_every_seat(monkeypatch):
    def real(fname, rows):
        monkeypatch.setattr(main, "_report_rows", rows)
        return getattr(main, fname)
    assert _loader_run_findings(real) == []


def _loader_mutant(fname, slot, rows):
    """The REAL loader's source with one line after the seat's pid read: the slot's value cleared."""
    src = textwrap.dedent(inspect.getsource(getattr(main, fname)))
    anchor = '            pid = r[f"{slot}_id"]\n'
    assert src.count(anchor) == 1, fname
    ns = dict(main.__dict__)
    ns["_report_rows"] = rows
    exec(compile(src.replace(anchor, anchor + f'            gp = None if slot == "{slot}" else gp\n'),
                 "<loader mutant>", "exec"), ns)
    return ns[fname]


@pytest.mark.parametrize("fname,slot", [("_report_load_team", "t1b"), ("_report_load_team", "t2b"),
                                        ("_report_load_ovt", "duo_b")])
def test_t5_a_loader_that_clears_a_teammate_goes_red(fname, slot):
    def get(name, rows):
        return _loader_mutant(name, slot, rows) if name == fname else _loader_mutant_free(name, rows)
    got = _loader_run_findings(get)
    assert [b[0] for b in got] == [fname], got


def _loader_mutant_free(fname, rows):
    """The real loader's source unchanged, in the same namespace form as the mutant (the control)."""
    src = textwrap.dedent(inspect.getsource(getattr(main, fname)))
    ns = dict(main.__dict__)
    ns["_report_rows"] = rows
    exec(compile(src, "<loader control>", "exec"), ns)
    return ns[fname]


def test_t5_the_loader_control_copy_is_green():
    assert _loader_run_findings(_loader_mutant_free) == []


# ── T7: unknown keys and the six fields ──────────────────────────────────────

def _refuses_unknown(model):
    try:
        model.model_validate({"zz_unknown_key": 1})
    except ValidationError as e:
        return any(err["type"] == "extra_forbidden" for err in e.errors())
    return False


@pytest.mark.parametrize("model", list(SIDE_FIELDS))
def test_t7_report_models_ignore_unknown_keys(model):
    assert model.model_config.get("extra") in (None, "ignore"), model.model_config
    assert not _refuses_unknown(model)
    forbid = type("Forbid" + model.__name__, (model,), {"model_config": ConfigDict(extra="forbid")})
    assert _refuses_unknown(forbid)                       # the mutant goes red


def _pmd(steam):
    return {"steam_id": steam, "display_name": "p" + steam[-1]}


# The least body each report model takes (its required fields), side 1 winning 3-2.
BODIES = {
    "MatchReport": {"player1": _pmd(SA), "player2": _pmd(SB), "p1_rounds_won": 3, "p2_rounds_won": 2,
                    "reported_by_steam_id": SA},
    "TeamMatchReport": {"series_id": "s", "t1a": _pmd(SA), "t1b": _pmd(SB), "t2a": _pmd(SC), "t2b": _pmd(SD),
                        "t1_rounds_won": 3, "t2_rounds_won": 2, "winner_team": 1, "reported_by_steam_id": SA},
    "OvtMatchReport": {"series_id": "s", "solo": _pmd(SA), "duo_a": _pmd(SB), "duo_b": _pmd(SC),
                       "solo_rounds_won": 3, "duo_rounds_won": 2, "winner_side": 1, "reported_by_steam_id": SA},
}
SIDE_NAMES = {m.__name__: f for m, f in SIDE_FIELDS.items()}
NOT_INTS = (True, False, "7", 7.0, 7.5, [1], {"a": 1})
INT32 = range(-2 ** 31, 2 ** 31)     # written out here, never read from schemas


# Two rules hold the six fields, in this order: the one every advisory number of a report stands under
# (schemas.null_scalars_over_bound: no number, a bool, a fraction, an int outside 32 bits), then the field's own
# (schemas._game_points_int_or_none), which alone stops a whole number sent as a float (7.0). Neither refuses a report.
def _six_field_findings(models):
    """What is wrong with the six fields in `models` ({model name: class}): each is optional with default None, has
    no bound, and THROUGH THE MODEL (Python and JSON input) keeps an integer inside 32 bits as sent and turns every
    other value into None, refusing none. [] when all hold."""
    bad = []
    for name, fields in SIDE_NAMES.items():
        model = models[name]
        for f in fields:
            info = model.model_fields[f]
            if info.is_required() or info.default is not None:
                bad.append((name, f, "not optional with default None"))
            if any(getattr(m, a, None) is not None for m in info.metadata for a in ("ge", "gt", "le", "lt")):
                bad.append((name, f, "a bound", info.metadata))
            for v in (-1, 0, 7, 40000, 2 ** 31 - 1, -2 ** 31, 2 ** 31, -2 ** 31 - 1, 10 ** 30, None) + NOT_INTS:
                want = v if type(v) is int and v in INT32 else None
                for how in ("python", "json"):
                    body = dict(BODIES[name], **{f: v})
                    try:
                        got = getattr(model.model_validate(body) if how == "python"
                                      else model.model_validate_json(json.dumps(body)), f)
                    except ValidationError:
                        bad.append((name, f, v, how, "refused"))
                        continue
                    if got != want or type(got) is not type(want):
                        bad.append((name, f, v, how, got))
    return bad


def test_t7_the_six_fields_take_any_integer_through_the_models():
    assert _six_field_findings({n: getattr(schemas, n) for n in SIDE_NAMES}) == []


SCHEMAS_SRC = Path(schemas.__file__).read_text(encoding="utf-8")


def _schemas_mutant(old, new, count=1, more=()):
    """The report models of schemas.py with `old` replaced by `new` (`count` places), and each (old, new) of `more`
    (one place), loaded as a module of their own."""
    src = SCHEMAS_SRC
    for a, b, n in ((old, new, count),) + tuple((a, b, 1) for a, b in more):
        assert src.count(a) == n, (a, src.count(a))
        src = src.replace(a, b)
    name = "schemas_pt_mutant"
    mod = types.ModuleType(name)
    mod.__file__ = schemas.__file__
    sys.modules[name] = mod
    try:
        exec(compile(src, "<schemas mutant>", "exec"), mod.__dict__)
    finally:
        sys.modules.pop(name, None)
    return {n: getattr(mod, n) for n in set(SIDE_NAMES) | set(SWEEP_MODELS)}


def test_t7_control_the_unmutated_copy_is_green():
    """The loader of the mutants, with no change: the same findings as the real module (none)."""
    assert _six_field_findings(_schemas_mutant("class CardPick(BaseModel):", "class CardPick(BaseModel):")) == []


def test_t7_floor_mutant_on_a_production_field_goes_red():
    """lx line 20: a zero floor added to the PRODUCTION field t1_game_points is a finding of the T7 test itself: the
    bound, and -1 emptied by the number rule, which reads the field's bound."""
    got = _six_field_findings(_schemas_mutant("    t1_game_points: int | None = None\n",
                                              "    t1_game_points: int | None = Field(None, ge=0)\n"))
    assert ("TeamMatchReport", "t1_game_points", -1, "python", None) in got, got
    assert any(b[2] == "a bound" for b in got if b[:2] == ("TeamMatchReport", "t1_game_points")), got


NON_INT_RULE = "    if value is None or type(value) is int:\n"
# the number rule's line for a bool, and its form without it
BOOL_RULE = ("    if isinstance(v, bool) or not isinstance(v, (int, float)):\n", "    if not isinstance(v, (int, float)):\n")


def test_t7_true_becomes_one_mutant_goes_red():
    """lx line 16: without the field's own rule the model reads 7.0 as 7. JSON true meets two rules: with either one
    gone it is still None, with both gone it is read as 1."""
    got = _six_field_findings(_schemas_mutant(NON_INT_RULE, "    if True:\n"))
    assert ("MatchReport", "p2_game_points", 7.0, "json", 7) in got, got
    assert not any(b[2] is True for b in got), got
    assert _six_field_findings(_schemas_mutant(*BOOL_RULE)) == []
    got = _six_field_findings(_schemas_mutant(NON_INT_RULE, "    if True:\n", more=(BOOL_RULE,)))
    assert ("MatchReport", "p2_game_points", True, "json", 1) in got, got


def test_t7_the_number_rule_without_its_top_goes_red():
    """An integer outside 32 bits is emptied by the number rule alone: without the rule's top it stays as sent."""
    got = _six_field_findings(_schemas_mutant('        hi = hi or ("le", INT_FIELD_MAX)\n', ""))
    assert ("MatchReport", "p1_game_points", 10 ** 30, "json", 10 ** 30) in got, got
    assert {b[2] for b in got} == {2 ** 31, 10 ** 30}, got


# lx2 line 13: the field's own rule writes one log line for the value it empties, because the ingest helper sees only
# None: 7.0, the one value that reaches it as no int. No line for a value the number rule took before it, for an int or
# for None. What either rule emptied is named by schemas.not_recorded_fields, which the 2v2, 1v2 and FFA routes log.
def _refusal_line_findings(models, capsys):
    bad = []
    capsys.readouterr()
    for name, fields in SIDE_NAMES.items():
        for f in fields:
            want = f"[GAME-POINTS] refused {f} v=not-an-int"
            for v in NOT_INTS + (-1, 7, 40000, 10 ** 30, None):
                sent = dict(BODIES[name], **{f: v})
                report = models[name].model_validate_json(json.dumps(sent))
                lines = [ln for ln in capsys.readouterr().out.splitlines() if "[GAME-POINTS]" in ln]
                expect = [want] if type(v) is float and v.is_integer() else []
                if lines != expect:
                    bad.append((name, f, v, lines))
                named = schemas.not_recorded_fields(report, sent)
                if named != ([] if v is None or type(v) is int and v in INT32 else [f]):
                    bad.append((name, f, v, "named", named))
    return bad


def test_t7_a_value_that_is_not_an_int_writes_the_refusal_line(capsys):
    assert _refusal_line_findings({n: getattr(schemas, n) for n in SIDE_NAMES}, capsys) == []


def test_t7_the_silent_rule_mutant_goes_red(capsys):
    got = _refusal_line_findings(_schemas_mutant('        print(f"[GAME-POINTS] refused {field} v=not-an-int")\n',
                                                 "        pass\n"), capsys)
    assert ("MatchReport", "p2_game_points", 7.0, []) in got, got


def test_t7_a_model_without_the_validator_goes_red():
    """The rule must be attached to each model's two fields: t2_game_points left out of the 2v2 validator is red."""
    got = _six_field_findings(_schemas_mutant('"t1_game_points", "t2_game_points", mode="before"',
                                              '"t1_game_points", mode="before"'))
    assert ("TeamMatchReport", "t2_game_points", 7.0, "json", 7) in got, got
    assert {b[1] for b in got} == {"t2_game_points"}, got


def _loss_by_true_stored(models):
    """lx line 16 end to end: a 1v1 body whose side 2 lost 0-1 sends p2_game_points true; the value the column
    receives is what the HTTP model hands to the ingest helper."""
    body = dict(BODIES["MatchReport"], p1_rounds_won=1, p2_rounds_won=0, p2_game_points=True)
    report = models["MatchReport"].model_validate_json(json.dumps(body))
    return main._game_points_or_none(report.p2_game_points, report.p2_rounds_won, report.p1_rounds_won, "1v1 p2")


def test_t8_true_through_the_http_model_is_stored_as_null():
    assert _loss_by_true_stored({"MatchReport": schemas.MatchReport}) is None
    # either rule alone keeps it out; the mutant without both: true reaches the helper as 1, inside 0..1, and is stored
    assert _loss_by_true_stored(_schemas_mutant(NON_INT_RULE, "    if True:\n")) is None
    assert _loss_by_true_stored(_schemas_mutant(*BOOL_RULE)) is None
    assert _loss_by_true_stored(_schemas_mutant(NON_INT_RULE, "    if True:\n", more=(BOOL_RULE,))) == 1


# ── T9: held reports (lx lines 13 and 15) ────────────────────────────────────

FFA_BODY = {"lobby_id": "l", "players": [{"steam_id": SA}, {"steam_id": SB}], "winner_steam_id": SA,
            "reported_by_steam_id": SA}
HELD_MODELS = {"team": (schemas.TeamMatchReport, BODIES["TeamMatchReport"]),
               "ffa": (schemas.FfaMatchReport, FFA_BODY)}


# The keys migration 441 added, written out here and never read from main (lx2 line 16): a body held before 441
# lacks all six whatever the production list says.
KEYS_441 = ("p1_game_points", "p2_game_points", "t1_game_points", "t2_game_points",
            "solo_game_points", "duo_game_points")


def _held_before_441(model, body):
    """The text a body held before migration 441 has: what _quarantine_report stored (json.dumps of the dump,
    default=str), from a model that had none of the six keys."""
    dumped = model.model_validate(body).model_dump()
    for k in KEYS_441:
        dumped.pop(k, None)
    assert not set(dumped) & set(KEYS_441)
    return json.dumps(dumped, default=str)


def _retry_findings(serialize):
    """For each held mode: an unchanged retry of a report held before 441, serialized by `serialize` as the
    capture does, must compare equal to the held text and be no longer than it. [] when both hold."""
    bad = []
    for mode, (model, body) in HELD_MODELS.items():
        held = _held_before_441(model, body)
        retry = json.dumps(serialize(model.model_validate(body)), default=str)
        if not main._quarantine_same_payload(held, retry):
            bad.append((mode, "a distinct report"))
        if len(retry.encode()) > len(held.encode()):
            bad.append((mode, "longer", len(held.encode()), len(retry.encode())))
    return bad


def test_t9_a_retry_of_a_report_held_before_441_is_the_same_report():
    assert _retry_findings(main._held_report_body) == []
    # a body whose client sent values keeps them
    sent = main._held_report_body(schemas.TeamMatchReport.model_validate(
        dict(BODIES["TeamMatchReport"], t1_game_points=7, t2_game_points=4)))
    assert (sent["t1_game_points"], sent["t2_game_points"]) == (7, 4)


def test_t9_the_plain_dump_mutant_goes_red():
    """The capture before the fix (report.model_dump()) adds two null keys: a longer report (team). (The
    comparison ignores the keys since lx2 line 15, so it is the same report.)"""
    got = _retry_findings(lambda r: r.model_dump())
    assert any(b[:2] == ("team", "longer") for b in got), got


def test_t9_the_helper_without_its_drop_goes_red():
    src = textwrap.dedent(inspect.getsource(main._held_report_body))
    old = "            del body[key]\n"
    assert src.count(old) == 1
    ns = {"_GAME_POINTS_KEYS": main._GAME_POINTS_KEYS}
    exec(compile(src.replace(old, "            pass\n"), "<mutant>", "exec"), ns)
    assert any(b[:2] == ("team", "longer") for b in _retry_findings(ns["_held_report_body"]))


def test_t9_the_production_list_without_a_key_goes_red(monkeypatch):
    """lx2 line 16: t2_game_points taken out of main's own list (the pre-441 body is built without it) turns the
    retry test red: the retry carries t2_game_points null, a longer report. (It is the same report: the
    comparison of the two as today's model stores them reads an absent key as null.)"""
    monkeypatch.setattr(main, "_GAME_POINTS_KEYS", tuple(k for k in main._GAME_POINTS_KEYS if k != "t2_game_points"))
    got = _retry_findings(main._held_report_body)
    assert [b[:2] for b in got] == [("team", "longer")], got


# lx2 line 15: a body an older API held has no *_game_points key (it dropped the unknown key); the same report
# retried after the upgrade carries t1_game_points=7. The two are one report: the comparison ignores a key that one
# side lacks (absent or None). lx3 line 17 (M15): when both sides carry a value, the values are compared.
def _valued_retry_findings(same):
    bad = []
    model, body = HELD_MODELS["team"]
    held = _held_before_441(model, body)
    for extra in ({"t1_game_points": 7}, {"t1_game_points": 7, "t2_game_points": 4}, {"t2_game_points": None},
                  {"t1_game_points": -5}, {"t1_game_points": 40000}):
        retry = json.dumps(main._held_report_body(model.model_validate(dict(body, **extra))), default=str)
        if not same(held, retry) or not same(retry, held):
            bad.append(("held without the key", extra))
        if not same(retry, json.dumps(main._held_report_body(model.model_validate(body)), default=str)):
            bad.append(("held with no value", extra))
    # control: a report that differs in a field that is not a *_game_points key is a distinct report
    other = json.dumps(main._held_report_body(model.model_validate(dict(body, t1_game_points=7, t1_rounds_won=1,
                                                                       t2_rounds_won=3, winner_team=2))), default=str)
    if same(held, other):
        bad.append(("a different result taken as the same report",))
    return bad


def test_t9_a_retry_that_carries_a_game_points_key_is_the_held_report():
    assert _valued_retry_findings(main._quarantine_same_payload) == []


def _same_payload_with(compare):
    """_quarantine_same_payload with both its comparisons (the bodies as sent, and as today's model stores them)
    made by `compare`."""
    src = textwrap.dedent(inspect.getsource(main._quarantine_same_payload))
    assert src.count("_same_game_points_aside(") == 2, "the comparison moved"
    ns = dict(main.__dict__, _same_game_points_aside=compare)
    exec(compile(src, "<mutant>", "exec"), ns)
    return ns["_quarantine_same_payload"]


def test_t9_the_copy_with_mains_own_comparison_is_green():
    same = _same_payload_with(main._same_game_points_aside)
    assert _valued_retry_findings(same) == [] and _two_valued_findings(same) == []


def test_t9_the_comparison_that_reads_the_keys_goes_red():
    got = _valued_retry_findings(_same_payload_with(lambda left, right: left == right))
    assert ("held without the key", {"t1_game_points": 7}) in got, got


def _two_valued_findings(same):
    """lx3 line 17 (M15): two held accounts of a 3-1 team game whose valued game points differ are two accounts;
    the same values, or a value on one side only, are one. [] when all hold."""
    model, body = HELD_MODELS["team"]
    b31 = dict(body, t1_rounds_won=3, t2_rounds_won=1)
    text = lambda **kw: json.dumps(main._held_report_body(model.model_validate(dict(b31, **kw))), default=str)
    bad = []
    for left, right, want in ((text(t1_game_points=6), text(t1_game_points=7), False),
                              (text(t2_game_points=2), text(t2_game_points=3), False),
                              (text(t1_game_points=6, t2_game_points=2), text(t1_game_points=6, t2_game_points=3), False),
                              (text(t1_game_points=6), text(t1_game_points=6), True),
                              (text(t1_game_points=6), text(), True),
                              (text(t1_game_points=6), text(t2_game_points=2), True)):
        for a, b in ((left, right), (right, left)):
            if same(a, b) is not want:
                bad.append((a[-60:], b[-60:], want))
    return bad


def test_t9_two_valued_accounts_that_differ_are_two():
    assert _two_valued_findings(main._quarantine_same_payload) == []


def test_t9_the_comparison_that_ignores_valued_keys_goes_red():
    """The PT3 comparison (the six keys dropped whatever they hold) takes 6 and 7 as one account."""
    aside = main._without_game_points
    got = _two_valued_findings(_same_payload_with(lambda left, right: aside(left) == aside(right)))
    assert len(got) == 6 and all(b[2] is False for b in got), got


def _capture_findings(src):
    """Every _quarantine_report call outside its own body passes payload=_held_report_body(report); the modes
    captured are exactly 1v1, team and ffa (1v2 has no held-report path). [] when all hold."""
    bad, modes = [], set()
    for fn in ast.walk(ast.parse(src)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name == "_quarantine_report":
            continue
        for c in ast.walk(fn):
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_quarantine_report":
                kw = {k.arg: k.value for k in c.keywords}
                modes.add(ast.unparse(kw.get("mode")) if kw.get("mode") is not None else None)
                if ast.unparse(kw.get("payload")) != "_held_report_body(report)":
                    bad.append((fn.name, ast.unparse(kw.get("payload"))))
    if modes != {"'1v1'", "'team'", "'ffa'"}:
        bad.append(("modes", sorted(map(str, modes))))
    return bad


def test_t9_every_capture_stores_the_held_body():
    assert _capture_findings(MAIN_SRC) == []


def test_t9_a_capture_with_the_plain_dump_goes_red():
    old = "status_code=400, payload=_held_report_body(report),"
    assert MAIN_SRC.count(old) == 1
    got = _capture_findings(MAIN_SRC.replace(old, "status_code=400, payload=report.model_dump(),"))
    assert any(b[1] == "report.model_dump()" for b in got), got


# ── T10: no refusal (lx3); the fit at the write, never before the logic (lx4) ──
# lx3 ruling: this lane adds no refusal. A report number that is no result (a points total, a duration, an input
# counter, a card's pick order and round) takes any value through its model, at intake and when a stored body is
# read again, exactly as before the lane. lx4 ruling: every award, achievement, activity, presence, career-record
# and derived computation reads the report as sent; only the values bound into a write are fitted, by one helper
# per write: a total over SMALLINT is stored 0 (NOT NULL, 0 = not recorded), a duration or lone counter over
# INTEGER NULL, a numerator and its denominator NULL together (and both left out of the running sums), a card's
# pick order or round over SMALLINT clamped to 32767 (the row and the order kept). Rounds won and the winner keep
# their bounds.

LEGACY_TOTALS = {"MatchReport": ("p1_points_total", "p2_points_total"),
                 "TeamMatchReport": ("t1_points_total", "t2_points_total"),
                 "OvtMatchReport": ("solo_points_total", "duo_points_total")}
# Written out here, never read from main (the counters PT2 once bounded at INT_MAX).
COUNTERS_1V1 = ("local_shots_fired", "local_blocks_raised", "local_bullets_fired", "local_bullets_hit",
                "local_blocks_activated", "local_blocks_successful", "local_keys_pressed", "opp_bullets_fired",
                "opp_bullets_hit", "opp_blocks_activated", "opp_blocks_successful", "opp_keys_pressed")


def _cards(n, rn=1, name="Buckshot"):
    return [{"card_name": name, "pick_order": n, "round_number": rn}]


def _over_cases():
    """(model name, body change) for every non-result number this lane once bounded, over its column's top."""
    cases = [(n, {f: v}) for n, fs in LEGACY_TOTALS.items() for f in fs for v in (32768, 40000, 10 ** 12)]
    cases += [(n, {"match_duration": 10 ** 12}) for n in LEGACY_TOTALS]
    cases += [("MatchReport", {f: 10 ** 12}) for f in COUNTERS_1V1]
    cases += [("MatchReport", {"player1": dict(_pmd(SA), cards=_cards(40000))}),
              ("MatchReport", {"player2": dict(_pmd(SB), cards=_cards(1, 40000))}),
              ("TeamMatchReport", {"t1a": dict(_pmd(SA), cards=_cards(40000))}),
              # lx3 line 16 (M14): the 1v2 writer stores a card's list position, never its pick order
              ("OvtMatchReport", {"duo_b": dict(_pmd(SC), cards=_cards(40000))})]
    return cases


def _no_refusal_findings(models):
    """Each case of _over_cases, and an FFA body with a duration over INTEGER and a card over SMALLINT, is taken by
    its model (Python and JSON input). [] when all hold."""
    bad = []
    for name, over in _over_cases():
        body = dict(BODIES[name], **over)
        for how in ("python", "json"):
            try:
                (models[name].model_validate(body) if how == "python"
                 else models[name].model_validate_json(json.dumps(body)))
            except ValidationError as e:
                bad.append((name, over, how, e.errors()[:1]))
    ffa = dict(FFA_BODY, match_duration=10 ** 12,
               players=[dict(FFA_BODY["players"][0], cards=_cards(40000, 40000)), FFA_BODY["players"][1]])
    try:
        models["FfaMatchReport"].model_validate(ffa)
    except ValidationError as e:
        bad.append(("FfaMatchReport", e.errors()[:1]))
    return bad


def test_t10_no_number_this_lane_bounded_is_refused():
    assert _no_refusal_findings({n: getattr(schemas, n) for n in SWEEP_MODELS}) == []


def test_t10_a_pick_order_bound_put_back_goes_red():
    """lx3 line 16: the bound PT2 added (le=32767 on pick_order) refuses the 1v2 card its writer ignores."""
    got = _no_refusal_findings(_schemas_mutant("    pick_order: int = Field(..., ge=1, examples=[1])\n",
                                               "    pick_order: int = Field(..., ge=1, le=32767, examples=[1])\n"))
    assert {b[0] for b in got} >= {"MatchReport", "TeamMatchReport", "OvtMatchReport", "FfaMatchReport"}, got
    assert any(b[0] == "OvtMatchReport" and "duo_b" in b[1] for b in got), got


def test_t10_a_total_bound_put_back_goes_red():
    got = _no_refusal_findings(_schemas_mutant("    t1_points_total: int = Field(0, ge=0)\n",
                                               "    t1_points_total: int = Field(0, ge=0, le=32767)\n"))
    assert [b[:2] for b in got if b[2] == "python"] == [
        ("TeamMatchReport", {"t1_points_total": v}) for v in (32768, 40000, 10 ** 12)], got


def test_t10_the_result_fields_keep_their_bounds():
    """Rounds won and the winner are results: their old refusals stand."""
    for name, over in (("MatchReport", {"p1_rounds_won": 11}), ("TeamMatchReport", {"winner_team": 3}),
                       ("TeamMatchReport", {"t2_rounds_won": 11}), ("OvtMatchReport", {"winner_side": 0})):
        with pytest.raises(ValidationError):
            getattr(schemas, name).model_validate(dict(BODIES[name], **over))


def _rep(name, **over):
    return getattr(schemas, name).model_validate(dict(FFA_BODY if name == "FfaMatchReport" else BODIES[name], **over))


def _rep_holding(name, **over):
    """A report that HOLDS `over`, put there past its model. The model empties a duration or counter over INTEGER, and
    both halves of a pair, before any write helper sees it (schemas.null_scalars_over_bound); the helpers are the
    second guard and are tested on their own."""
    return _rep(name).model_copy(update=over)


def _write_fit_findings(ns):
    """lx4: the fit applies only at the write. Each write helper of `ns` (main, or a mutant's copy) stores a value
    over its column's top as its stand-in and keeps one at the top; card positions over SMALLINT are stored at the
    top of the column in their own order (every row and the order kept, lx6 line 17); a numerator and its denominator are stored NULL together, in the match row
    and in the running sums. [] when all hold."""
    bad = []
    big, top = 2 ** 31, 2 ** 31 - 1

    def want(what, got, wanted):
        if got != wanted:
            bad.append((what, got, wanted))

    def cp(*sent):
        stored = ns["_card_positions"](list(sent), "t")
        return [stored[v] for v in sent]
    want("card 40000", cp(40000), [32767])
    want("cards in range", cp(1, 32767, 0, None, 1), [1, 32767, 0, None, 1])
    want("ffa order 1,40000", cp(1, 40000), [1, 32767])
    want("two over", cp(40000, 40001), [32766, 32767])
    want("over beside the top", cp(40001, 32767, 40000, 2, 40001, 32766), [32767, 32765, 32766, 2, 32767, 32764])
    want("no cards", cp(), [])
    fp = ns["_fit_pair"]
    want("pair den over", fp(20, big, "t"), (None, None))
    want("pair num over", fp(big, 5, "t"), (None, None))
    want("pair at top", fp(top, top, "t"), (top, top))
    m = ns["_fit_1v1_match_write"](
        _rep_holding("MatchReport", p1_points_total=40000, p2_points_total=32767, match_duration=big,
                     local_shots_fired=big, local_blocks_raised=top, local_keys_pressed=big, local_active_seconds=60.0),
        (big, 20, 3, 2, 10, 60.0), (5, 4, big, 1, big, 30.0))
    want("1v1 totals", (m["p1_points_total"], m["p2_points_total"]), (0, 32767))
    want("1v1 duration", m["match_duration"], None)
    want("1v1 legacy counters", (m["local_shots_fired"], m["local_blocks_raised"]), (None, top))
    want("1v1 local keys pair", (m["local_keys_pressed"], m["local_active_seconds"]), (None, None))
    want("1v1 p1 seat", m["p1s"], (None, None, 3, 2, 10, 60.0))
    want("1v1 p2 seat", m["p2s"], (5, 4, None, None, None, None))
    s = ns["_fit_1v1_running_sums"](_rep_holding("MatchReport", local_bullets_fired=big, local_bullets_hit=20,
                                                 local_blocks_activated=7, local_blocks_successful=3))
    want("sums: hits never without their shots", s[:4], (None, None, 7, 3))
    t = ns["_fit_team_match_write"](_rep_holding("TeamMatchReport", t1_points_total=40000, t2_points_total=7,
                                                 match_duration=big))
    want("2v2", (t["t1_points_total"], t["t2_points_total"], t["match_duration"]), (0, 7, None))
    o = ns["_fit_ovt_match_write"](_rep_holding("OvtMatchReport", solo_points_total=3, duo_points_total=40000,
                                                match_duration=top))
    want("1v2", (o["solo_points_total"], o["duo_points_total"], o["match_duration"]), (3, 0, top))
    f = ns["_fit_ffa_match_write"](_rep_holding("FfaMatchReport", match_duration=big))
    want("ffa", f["match_duration"], None)
    return bad


def test_t10_each_write_fits_only_its_own_values():
    assert _write_fit_findings(main.__dict__) == []


def test_t10_a_duration_written_as_held_goes_red():
    """The fit over INTEGER put out of force in _column_value: the 1v1, 2v2 and FFA writes are findings. (Through the
    model such a number never reaches them, so they would all pass.)"""
    got = _write_fit_findings(_helper_mutant("_column_value", "    if not _over_top(value, top):\n",
                                             "    if not _over_top(value, top) or top == _INT_TOP:\n"))
    assert {b[0] for b in got} == {"1v1 duration", "1v1 legacy counters", "2v2", "ffa"}, got


def _helper_mutant(fn_name, old, new):
    """Every fit helper re-made in one namespace (so they call each other there), `fn_name` with `old` -> `new`."""
    ns = dict(main.__dict__)
    for name in sorted(FIT_HELPERS):
        src = textwrap.dedent(inspect.getsource(getattr(main, name)))
        if name == fn_name:
            assert src.count(old) == 1, old
            src = src.replace(old, new)
        exec(compile(src, "<mutant>", "exec"), ns)
    return ns


def test_t10_a_card_skipped_or_repositioned_goes_red():
    """lx4 L16: a card over SMALLINT stored as NULL (skipped by its NOT NULL column) or at another position."""
    got = _write_fit_findings(_helper_mutant("_card_positions", "        stored[v] = min(v, ceiling)\n",
                                             "        stored[v] = v if v <= _SMALLINT_TOP else None\n"
                                             "        continue\n"))
    assert ("card 40000", [None], [32767]) in got and ("ffa order 1,40000", [1, None], [1, 32767]) in got, got


def test_t10_two_cards_over_the_top_that_tie_goes_red():
    """lx6 line 17: a plain clamp to the column's top stores pick orders 40000 and 40001 both at 32767."""
    got = _write_fit_findings(_helper_mutant("_card_positions", "        ceiling = stored[v] - 1\n", ""))
    assert ("two over", [32767, 32767], [32766, 32767]) in got, got


def test_t10_the_card_positions_are_taken_over_the_whole_game():
    """Every card site maps the pick orders and the rounds of ALL the game's cards at once, so the order holds
    between two players' cards too."""
    defs = _top_defs(ast.parse(MAIN_SRC))
    for site, need in (("submit_match", ("report.player1.cards", "report.player2.cards")),
                       ("_settle_team_report", ("report.t1a", "report.t1b", "report.t2a", "report.t2b")),
                       ("submit_ffa_match", ("report.players",))):
        text_ = {t.id: ast.unparse(n.value) for n in ast.walk(defs[site]) if isinstance(n, ast.Assign)
                 for t in n.targets if isinstance(t, ast.Name) and t.id in ("_po", "_rn", "_sent_cards")}
        for name, field in (("_po", "pick_order"), ("_rn", "round_number")):
            assert text_[name].startswith("_card_positions([") and field in text_[name], (site, text_)
            assert all(x in text_[name] + text_.get("_sent_cards", "") for x in need), (site, text_)


def test_t10_a_pair_fitted_half_by_half_goes_red():
    """lx4 L18: only the half over the top dropped (25 hits in ten shots)."""
    got = _write_fit_findings(_helper_mutant(
        "_fit_pair", "    if _over_top(num, num_top) or _over_top(den, den_top):\n        _fit_log(where)\n        return None, None\n    return num, den\n",
        "    return (None if _over_top(num, num_top) else num), (None if _over_top(den, den_top) else den)\n"))
    assert ("pair den over", (20, None), (None, None)) in got, got
    assert any(b[0] == "sums: hits never without their shots" for b in got), got


# lx4 ruling (e): nothing that changes a result, rating, gold or award comes from the fit. Proof by construction:
# (1) no settle core rebinds `report` (every award, achievement, Twins, activity, presence, career-record and
#     derived read takes the report as sent);
# (2) a fit helper's result is read only inside a write: an ORM row constructor, a db.execute statement, or the
#     reporter's running-sum update;
# (3) the fit helpers are pure: no await, no database, no other call than each other, print and the builtins.
FIT_HELPERS = {"_over_top", "_fit_log", "_column_value", "_fit_pair", "_card_positions", "_fit_side_counters",
               "_fit_1v1_match_write", "_fit_1v1_running_sums", "_fit_team_match_write", "_fit_ovt_match_write",
               "_fit_ffa_match_write"}
FIT_SITES = ("submit_match", "_settle_team_report", "_settle_ovt_report", "submit_ffa_match", "team_series_report_dc")
WRITE_CALLS = {"Match", "MatchCard", "TeamMatch", "TeamMatchCard"}
PURE_CALLS = FIT_HELPERS | {"print", "type", "dict", "float", "int", "sorted", "min", "any"}


def _fit_reach_findings(src):
    tree = ast.parse(src)
    defs = _top_defs(tree)
    bad = []
    for name in FIT_HELPERS:
        fn = defs.get(name)
        if fn is None:
            bad.append((name, "missing"))
            continue
        for n in ast.walk(fn):
            if isinstance(n, (ast.Await, ast.AsyncFunctionDef)):
                bad.append((name, "not pure", "await"))
            if isinstance(n, ast.Call):
                f = n.func.id if isinstance(n.func, ast.Name) else None
                if f not in PURE_CALLS:
                    bad.append((name, "not pure", ast.unparse(n.func)))
    for site in FIT_SITES:
        fn = defs[site]
        parent = {}
        for p in ast.walk(fn):
            for c in ast.iter_child_nodes(p):
                parent[c] = p
        fitnames = set()
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name) \
                    and n.value.func.id in FIT_HELPERS:
                for t in n.targets:
                    for nm in ([t] if isinstance(t, ast.Name) else getattr(t, "elts", [])):
                        if isinstance(nm, ast.Name):
                            if nm.id == "report":
                                bad.append((site, "report rebound from a fit", n.lineno))
                            fitnames.add(nm.id)

        def in_write(node):
            cur = node
            while cur in parent:
                cur = parent[cur]
                if isinstance(cur, ast.Call):
                    f = cur.func
                    if isinstance(f, ast.Name) and f.id in WRITE_CALLS:
                        return True
                    if isinstance(f, ast.Attribute) and f.attr == "execute":
                        return True
                if isinstance(cur, ast.Assign) and all(
                        isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "reporter"
                        for t in cur.targets):
                    return True
                if isinstance(cur, ast.If) and node_in(cur.test, node) and cur.body and all(
                        isinstance(b, ast.Assign) and all(isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                                                          and t.value.id == "reporter" for t in b.targets)
                        for b in cur.body) and not cur.orelse:
                    return True
                if isinstance(cur, ast.stmt):
                    return False
            return False

        def node_in(tree_, node):
            return any(x is node for x in ast.walk(tree_))

        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in fitnames and not in_write(n):
                bad.append((site, "fit result read outside a write", n.id, getattr(n, "lineno", None)))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FIT_HELPERS:
                p = parent.get(n)
                if not (isinstance(p, ast.Assign) and p.value is n) and not in_write(n):
                    bad.append((site, "fit call outside a write", n.func.id, n.lineno))
    return bad


def test_t10_no_award_result_rating_or_gold_reads_a_fitted_value():
    assert _fit_reach_findings(MAIN_SRC) == []


def test_t10_the_up_front_fit_before_the_awards_goes_red():
    """lx4 L13: the earlier method, the report fitted before the settle logic (its Twins check, awards, gold,
    activity and career records then read fitted cards and counters), is red."""
    anchor = "    _p1s = _loc if reporter_is_p1 else _opp\n"
    assert MAIN_SRC.count(anchor) == 1
    got = _fit_reach_findings(MAIN_SRC.replace(anchor, "    report = _fit_1v1_match_write(report, (), ())\n" + anchor))
    assert any(b[:2] == ("submit_match", "report rebound from a fit") for b in got), got
    # a fitted counter read by a derived computation (the presence check) is red too
    old = "    _w = _fit_1v1_match_write(report, _p1s, _p2s)\n"
    assert MAIN_SRC.count(old) == 1
    got = _fit_reach_findings(MAIN_SRC.replace(old, old + "    _p1s = _w[\"p1s\"]\n"))
    assert any(b[:3] == ("submit_match", "fit result read outside a write", "_w") for b in got), got


def test_t10_twins_reads_the_cards_as_sent(monkeypatch):
    """lx4 L13, the award itself: both players finish with the same five cards, one pick at round 40000; the
    Twins check awards both (the card is never removed before it)."""
    import asyncio
    granted = []

    async def grant(db, pid, key):
        granted.append((pid, key))
    monkeypatch.setattr(main, "_grant_achievement_inline", grant)
    five = [{"card_name": n, "pick_order": i + 1, "round_number": (40000 if i == 4 else i + 1)}
            for i, n in enumerate(("Buckshot", "Leach", "Grow", "Shield", "Bounce"))]
    rep = _rep("MatchReport", player1=dict(_pmd(SA), cards=five), player2=dict(_pmd(SB), cards=five))
    # the report as the 1v1 settle core hands it to the award: before, through the up-front fit (its first
    # statement after the parse), here as sent (no such fit exists, and the reach test proves none feeds an award)
    up_front = getattr(main, "_fit_report_to_columns", None)
    if up_front is not None:
        rep = up_front(rep, "1v1")
    asyncio.run(main._check_twins_achievement(None, rep, "p1", "p2"))
    assert granted == [("p1", "twins"), ("p2", "twins")], granted


# lx3 line 18: the team DC route refuses no total. A custom round's counter over SMALLINT reaches the dc_incomplete
# branch (which stores neither) or the lead-forfeit row (which stores 0 for it, not recorded).
def _dc_findings(fn, src):
    bad = []
    params = inspect.signature(fn).parameters
    for name in ("t1_points_total", "t2_points_total"):
        les = [getattr(m, "le", None) for m in params[name].default.metadata if getattr(m, "le", None) is not None]
        if les:
            bad.append((name, "refused over", les))
    defs = _top_defs(ast.parse(src))
    vals = {}
    for d in ast.walk(defs["team_series_report_dc"]):
        if isinstance(d, ast.Dict) and {"t1p", "t2p"} <= {k.value for k in d.keys if isinstance(k, ast.Constant)}:
            vals = {k.value: ast.unparse(v) for k, v in zip(d.keys, d.values) if isinstance(k, ast.Constant)}
    for key, field in (("t1p", "t1_points_total"), ("t2p", "t2_points_total")):
        if not vals.get(key, "").startswith("_column_value(%s or 0, _SMALLINT_TOP, 0," % field):
            bad.append((key, vals.get(key)))
    if (main._column_value(32768, main._SMALLINT_TOP, 0, "t"), main._column_value(32767, main._SMALLINT_TOP, 0, "t")) \
            != (0, 32767):
        bad.append(("stand-in",))
    return bad


def test_t10_the_dc_route_refuses_no_total():
    assert _dc_findings(main.team_series_report_dc, MAIN_SRC) == []


def test_t10_the_dc_route_with_its_bound_goes_red():
    from fastapi import Query

    async def bounded(t1_points_total: int = Query(0, ge=0, le=32767), t2_points_total: int = Query(0, ge=0)):
        pass
    old = '"t2p": _column_value(t2_points_total or 0, _SMALLINT_TOP, 0, "dc t2_points_total"),'
    assert MAIN_SRC.count(old) == 1
    got = _dc_findings(bounded, MAIN_SRC.replace(old, '"t2p": t2_points_total or 0,'))
    assert got[0][:2] == ("t1_points_total", "refused over") and ("t2p", "t2_points_total or 0") in got, got


# lx2 line 14, the sweep, as lx3 and lx4 change it: every SMALLINT, INTEGER and BIGINT column an ingest site fills
# from a report field (the report model, a card, an offer, a seat's telemetry, an FFA player) takes no value over
# the column's top: the model field has a bound at most that top (a bound that stood before this lane), or the
# write binds its write helper's value for that column (EXPECTED_WRITE). The value expression is followed through the site's own local names,
# tuple positions and helper defs; a *_game_points helper call bounds itself and is outside this check; a value the
# server computes is not a report field. ORM sites read the column type from models.py; the raw INSERT sites (1v2,
# FFA) carry their types here, from the migrations that made the columns (120, 154, 155, 167, 178, 233).
TOPS = {"SMALLINT": 32767, "INTEGER": 2147483647, "BIGINT": 9223372036854775807}
SWEEP_ORM_SITES = (
    ("submit_match", "Match", {"report": "MatchReport"}),
    ("submit_match", "MatchCard", {"card": "CardPick"}),
    ("submit_match", "CardOffer", {"offer": "CardOfferEntry"}),
    ("_settle_team_report", "TeamMatch", {"report": "TeamMatchReport"}),
    ("_settle_team_report", "TeamMatchCard", {"card": "CardPick"}),
    ("_settle_team_report", "TeamMatchTelemetry", {"tele": "TeamPlayerTelemetry"}),
)
SWEEP_DICT_SITES = (
    ("_settle_ovt_report", "sp", {"report": "OvtMatchReport"},
     {"sr": ("ovt_matches.solo_rounds_won", "SMALLINT"), "dr": ("ovt_matches.duo_rounds_won", "SMALLINT"),
      "sp": ("ovt_matches.solo_points_total", "SMALLINT"), "dp": ("ovt_matches.duo_points_total", "SMALLINT"),
      "ws": ("ovt_matches.winner_side", "SMALLINT"), "sf": ("ovt_matches.solo_fps_avg", "SMALLINT"),
      "daf": ("ovt_matches.duo_a_fps_avg", "SMALLINT"), "dbf": ("ovt_matches.duo_b_fps_avg", "SMALLINT"),
      "dur": ("ovt_matches.duration_seconds", "INTEGER")}),
    ("submit_ffa_match", "stf", {"report": "FfaMatchReport"},
     {"dur": ("ffa_matches.duration_seconds", "INTEGER")}),
    ("submit_ffa_match", "gpal", {"p": "FfaPlayerEntry", "tel": "TeamPlayerTelemetry"},
     {"slot": ("ffa_match_players.slot", "SMALLINT"), "rw": ("ffa_match_players.rounds_won", "SMALLINT"),
      "pt": ("ffa_match_players.points_total", "SMALLINT"), "k": ("ffa_match_players.kills", "INTEGER"),
      "fps": ("ffa_match_players.fps_avg", "SMALLINT"), "ping": ("ffa_match_players.ping_avg", "SMALLINT"),
      "bf": ("ffa_match_players.bullets_fired", "INTEGER"), "bh": ("ffa_match_players.bullets_hit", "INTEGER"),
      "ba": ("ffa_match_players.blocks_activated", "INTEGER"),
      "bs": ("ffa_match_players.blocks_successful", "INTEGER"),
      "kp": ("ffa_match_players.keys_pressed", "INTEGER"), "dmg": ("ffa_match_players.damage_dealt", "INTEGER"),
      "gpal": ("ffa_match_players.game_points_at_leave", "SMALLINT")}),
    ("submit_ffa_match", "rl", {"c": "CardPick"},
     {"o": ("ffa_match_cards.pick_order", "SMALLINT"), "rn": ("ffa_match_cards.round_number", "SMALLINT")}),
    ("submit_ffa_match", ("rn", "w"), {"off": "CardOfferEntry"},
     {"rn": ("ffa_card_offers.round_number", "INTEGER")}),
)
SWEEP_MODELS = ("MatchReport", "TeamMatchReport", "OvtMatchReport", "FfaMatchReport", "FfaPlayerEntry",
                "CardPick", "CardOfferEntry", "TeamPlayerTelemetry")
# Columns the table must hold (#342: a sweep that finds nothing proves nothing); pick_order=40000 is lx2 line 14.
SWEEP_REQUIRED = {("MatchCard", "pick_order"), ("MatchCard", "round_number"), ("TeamMatchCard", "pick_order"),
                  ("TeamMatchCard", "round_number"), ("ffa_match_cards.pick_order", "pick_order"),
                  ("Match", "p1_points_total"), ("Match", "match_duration"), ("Match", "p1_bullets_fired"),
                  ("Match", "p1_ping_avg"), ("TeamMatch", "t2_points_total"), ("TeamMatch", "duration_seconds"),
                  ("ovt_matches.duo_points_total", "duo_points_total"), ("ffa_match_players.kills", "kills"),
                  ("TeamMatchTelemetry", "ping_avg"), ("CardOffer", "round_number")}


class _Reads:
    """The report fields a value expression of one site reads: {(model name, field)}."""

    def __init__(self, fn, names):
        self.names = names
        self.assigns, self.defs = {}, {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    for nm in ([t] if isinstance(t, ast.Name) else
                               [e for e in getattr(t, "elts", []) if isinstance(e, ast.Name)]):
                        self.assigns.setdefault(nm.id, []).append(n.value)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not fn:
                self.defs[n.name] = n

    def of(self, node, idx=None, seen=frozenset()):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            f = node.func.id
            if f == "_game_points_or_none":
                return set()
            if (f == "getattr" and len(node.args) >= 2 and isinstance(node.args[0], ast.Name)
                    and node.args[0].id in self.names and isinstance(node.args[1], ast.Constant)):
                return {(self.names[node.args[0].id], node.args[1].value)}
            if f in self.defs and idx is not None:
                return self._through_def(self.defs[f], node, idx, seen)
            return set().union(set(), *(self.of(a, None, seen) for a in
                                        list(node.args) + [k.value for k in node.keywords]))
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in self.names:
                return {(self.names[node.value.id], node.attr)}
            return self.of(node.value, None, seen)
        if isinstance(node, ast.Name):
            key = (node.id, idx)
            if node.id in self.names or key in seen:
                return set()
            return set().union(set(), *(self.of(v, idx, seen | {key}) for v in self.assigns.get(node.id, [])))
        if isinstance(node, ast.Subscript):
            k = node.slice
            if isinstance(k, ast.Constant) and type(k.value) is int:
                return self.of(node.value, k.value, seen)
            return self.of(node.value, None, seen)
        if isinstance(node, ast.Tuple) and idx is not None:
            return self.of(node.elts[idx], None, seen) if idx < len(node.elts) else set()
        if isinstance(node, ast.IfExp):
            return self.of(node.body, idx, seen) | self.of(node.orelse, idx, seen)
        if isinstance(node, ast.Compare):
            return set()                 # a truth value, never a column's number
        return set().union(set(), *(self.of(c, None, seen) for c in ast.iter_child_nodes(node)))

    def _through_def(self, fn, call, idx, seen):
        params = [a.arg for a in fn.args.args]
        out = set()
        for r in (n for n in ast.walk(fn) if isinstance(n, ast.Return) and n.value is not None):
            for v in ([r.value.body, r.value.orelse] if isinstance(r.value, ast.IfExp) else [r.value]):
                el = v.elts[idx] if isinstance(v, ast.Tuple) and idx < len(v.elts) else v
                if isinstance(el, ast.Name) and el.id in params and params.index(el.id) < len(call.args):
                    out |= self.of(call.args[params.index(el.id)], None, seen)
                elif not isinstance(el, ast.Name):
                    out |= self.of(el, None, seen)
        return out


def _numeric(model, field):
    import typing
    info = model.model_fields.get(field)
    if info is None:
        return False
    ann = info.annotation
    kinds = set(typing.get_args(ann)) or {ann}
    return bool(kinds & {int, float}) and not kinds - {int, float, type(None)}


def _le_of(model, field):
    les = [m.le for m in model.model_fields[field].metadata if getattr(m, "le", None) is not None]
    les += [m.lt - 1 for m in model.model_fields[field].metadata if getattr(m, "lt", None) is not None]
    return min(les) if les else None


def _sql_type(coltype):
    from sqlalchemy import BigInteger, Integer, SmallInteger
    if isinstance(coltype, SmallInteger):
        return "SMALLINT"
    if isinstance(coltype, BigInteger):
        return "BIGINT"
    return "INTEGER" if isinstance(coltype, Integer) else None


def _int_column_table(src, models):
    """[(function, column, sql type, model, field, bound)] for every integer column an ingest site fills from a
    report field."""
    import models as orm
    defs = _top_defs(ast.parse(src))
    rows = []
    for fname, cls, names in SWEEP_ORM_SITES:
        reads = _Reads(defs[fname], names)
        table = getattr(orm, cls).__table__
        calls = [c for c in ast.walk(defs[fname]) if isinstance(c, ast.Call)
                 and isinstance(c.func, ast.Name) and c.func.id == cls]
        assert calls, (fname, cls)
        for call in calls:
            for k in call.keywords:
                if k.arg is None or k.arg not in table.c or _sql_type(table.c[k.arg].type) is None:
                    continue
                for mname, field in sorted(reads.of(k.value)):
                    if _numeric(models[mname], field):
                        rows.append((fname, cls, k.arg, _sql_type(table.c[k.arg].type), mname, field,
                                     _le_of(models[mname], field)))
    for fname, marker, names, params in SWEEP_DICT_SITES:
        reads = _Reads(defs[fname], names)
        want = set(marker) if isinstance(marker, tuple) else {marker}   # the keys that name the site's one dict
        ds = [d for d in ast.walk(defs[fname]) if isinstance(d, ast.Dict)
              and want <= {k.value for k in d.keys if isinstance(k, ast.Constant)}]
        assert len(ds) == 1, (fname, marker, len(ds))
        vals = {k.value: v for k, v in zip(ds[0].keys, ds[0].values) if isinstance(k, ast.Constant)}
        for key, (column, sqltype) in params.items():
            for mname, field in sorted(reads.of(vals[key])):
                if _numeric(models[mname], field):
                    rows.append((fname, column, key, sqltype, mname, field, _le_of(models[mname], field)))
    return sorted(set(rows))


# lx4: a column the lane's write helpers fit, and the exact value expression its write must bind (the helper's own
# key for that column, or the clamp). A row for one of these passes only on that text; the helper's behaviour is
# test_t10_each_write_fits_only_its_own_values. Keys: (site, ORM class or dict column, column or dict key).
_W1 = {"p1_points_total": "_w['p1_points_total']", "p2_points_total": "_w['p2_points_total']",
       "match_duration": "_w['match_duration']", "duration_seconds": "_w['match_duration']",
       "local_bullets_fired": "_w['local_shots_fired']", "local_blocks_raised": "_w['local_blocks_raised']",
       "local_keys_pressed": "_w['local_keys_pressed'] if report.local_macro_suspect_seconds is not None else None"}
for _seat in ("p1", "p2"):
    for _i, _col in enumerate(("bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful",
                               "keys_pressed")):
        _W1["%s_%s" % (_seat, _col)] = "_w['%ss'][%d]" % (_seat, _i)
EXPECTED_WRITE = {("submit_match", "Match", c): t for c, t in _W1.items()}
EXPECTED_WRITE.update({
    ("submit_match", "MatchCard", "pick_order"): "_po[card.pick_order]",
    ("submit_match", "MatchCard", "round_number"): "_rn[card.round_number]",
    ("_settle_team_report", "TeamMatch", "t1_points_total"): "_wt['t1_points_total']",
    ("_settle_team_report", "TeamMatch", "t2_points_total"): "_wt['t2_points_total']",
    ("_settle_team_report", "TeamMatch", "duration_seconds"): "_wt['match_duration']",
    ("_settle_team_report", "TeamMatchCard", "pick_order"): "_po[card.pick_order]",
    ("_settle_team_report", "TeamMatchCard", "round_number"): "_rn[card.round_number]",
    ("_settle_ovt_report", "ovt_matches.solo_points_total", "sp"): "_wo['solo_points_total']",
    ("_settle_ovt_report", "ovt_matches.duo_points_total", "dp"): "_wo['duo_points_total']",
    ("_settle_ovt_report", "ovt_matches.duration_seconds", "dur"): "_wo['match_duration']",
    ("submit_ffa_match", "ffa_matches.duration_seconds", "dur"): "_fit_ffa_match_write(report)['match_duration']",
    ("submit_ffa_match", "ffa_match_cards.pick_order", "o"): "_po[getattr(c, 'pick_order', i) or i]",
    ("submit_ffa_match", "ffa_match_cards.round_number", "rn"): "_rn[getattr(c, 'round_number', None)]",
})


def _site_values(src):
    """{(site, class or dict column, column or key): the unparsed value expression} for every sweep site."""
    import models as orm
    defs = _top_defs(ast.parse(src))
    out = {}
    for fname, cls, _names in SWEEP_ORM_SITES:
        for call in (c for c in ast.walk(defs[fname]) if isinstance(c, ast.Call)
                     and isinstance(c.func, ast.Name) and c.func.id == cls):
            for k in call.keywords:
                if k.arg is not None:
                    out.setdefault((fname, cls, k.arg), set()).add(ast.unparse(k.value))
    for fname, marker, _names, params in SWEEP_DICT_SITES:
        want = set(marker) if isinstance(marker, tuple) else {marker}
        for d in (d for d in ast.walk(defs[fname]) if isinstance(d, ast.Dict)
                  and want <= {k.value for k in d.keys if isinstance(k, ast.Constant)}):
            vals = {k.value: v for k, v in zip(d.keys, d.values) if isinstance(k, ast.Constant)}
            for key, (column, _t) in params.items():
                if key in vals:
                    out.setdefault((fname, column, key), set()).add(ast.unparse(vals[key]))
    return out


def _int_column_findings(rows, src=None):
    """A row is a finding when its model field has no bound at most the column's top and its column is not one the
    write helpers fit; a fitted column is a finding when any write binds another expression than EXPECTED_WRITE's.
    [] when all hold."""
    src = MAIN_SRC if src is None else src
    vals = _site_values(src)
    bad = [r for r in rows if (r[6] is None or r[6] > TOPS[r[3]]) and (r[0], r[1], r[2]) not in EXPECTED_WRITE]
    for key, text in EXPECTED_WRITE.items():
        if vals.get(key) != {text}:
            bad.append(("write", key, sorted(vals.get(key, ()))))
    got = {(r[1], r[2] if r[1][0].isupper() else r[5]) for r in rows}
    got |= {(k[1], k[2]) if k[1][0].isupper() else (k[1], k[1].split(".")[1]) for k in EXPECTED_WRITE}
    return bad + [("required", req) for req in sorted(SWEEP_REQUIRED - got)]


def test_t10_every_integer_column_fed_from_a_report_field_fits():
    rows = _int_column_table(MAIN_SRC, {n: getattr(schemas, n) for n in SWEEP_MODELS})
    for r in rows:                     # the paper's table (HANDBACK-PT-1220, lx4 fixes)
        if (r[0], r[1], r[2]) not in EXPECTED_WRITE:
            print("SWEEP", " | ".join(map(str, r)))
    for key, text in sorted(EXPECTED_WRITE.items()):
        print("SWEEP-FIT", " | ".join(map(str, key)), "|", text)
    assert _int_column_findings(rows) == [], _int_column_findings(rows)
    assert len(rows) >= 80, len(rows)


def test_t10_a_write_that_binds_the_raw_value_goes_red():
    """A total bound as sent (no fit at the write) and a card position bound as sent: both are findings."""
    old = '        t2_points_total=_wt["t2_points_total"],\n'
    assert MAIN_SRC.count(old) == 1
    src = MAIN_SRC.replace(old, "        t2_points_total=report.t2_points_total,\n")
    old2 = "            pick_order=_po[card.pick_order],\n"
    assert src.count(old2) == 3                    # both 1v1 lists, then (deeper) the 2v2 one
    src = src.replace(old2, "            pick_order=card.pick_order,\n", 1)
    rows = _int_column_table(src, {n: getattr(schemas, n) for n in SWEEP_MODELS})
    bad = [b for b in _int_column_findings(rows, src) if b[0] == "write"]
    keys = {b[1] for b in bad}
    assert keys == {("_settle_team_report", "TeamMatch", "t2_points_total"),
                    ("submit_match", "MatchCard", "pick_order")}, bad


def test_t10_a_write_bound_to_another_key_goes_red():
    old = '               "sp": _wo["solo_points_total"], "dp": _wo["duo_points_total"],'
    assert MAIN_SRC.count(old) == 1
    src = MAIN_SRC.replace(old, '               "sp": _wo["solo_points_total"], "dp": _wo["solo_points_total"],')
    rows = _int_column_table(src, {n: getattr(schemas, n) for n in SWEEP_MODELS})
    bad = [b for b in _int_column_findings(rows, src) if b[0] == "write"]
    assert [b[1] for b in bad] == [("_settle_ovt_report", "ovt_matches.duo_points_total", "dp")], bad


# ── T11: the old columns' comments name the recovery rows (lx line 21) ──────

SQL_DIR = BACKEND / "sql"


def _comment(sql, column):
    m = re.search(r"COMMENT ON COLUMN %s IS\s*'((?:[^']|'')*)';" % re.escape(column), sql)
    return m.group(1).replace("''", "'") if m else None


def _recovery_findings(sql):
    bad = []
    for col in ("team_matches.t1_points_total", "team_matches.t2_points_total"):
        c = _comment(sql, col)
        if c is None or "077" not in c or "ROUNDS WON" not in c:
            bad.append((col, c))
    return bad


def test_t11_the_team_totals_comments_say_what_077_stored():
    m077 = (SQL_DIR / "077_recover_sid_2v2_matches_2026_05_09.sql").read_text(encoding="utf-8")
    # what the comment claims: 077 put each team's rounds won into its points total
    assert re.search(r"t1_rounds_won,\s*t2_rounds_won,\s*t1_points_total,\s*t2_points_total", m077)
    assert "m.t1r, m.t2r, m.t1r, m.t2r" in m077
    assert _recovery_findings((SQL_DIR / "441_game_points.sql").read_text(encoding="utf-8")) == []


def test_t11_a_comment_without_the_recovery_rows_goes_red():
    sql = (SQL_DIR / "441_game_points.sql").read_text(encoding="utf-8")
    cut = re.sub(r" Rows written by a recovery migration differ:(?:[^']|'')*", "", sql)
    assert cut != sql
    assert len(_recovery_findings(cut)) == 2


# ── T12: a stored body is read back as before the lane (lx3 lines 15 and 19) ─────────────────────────────────────
# A report window or journal stores a body and validates it again when it settles. A body stored before 441 or with
# a number over its column's top (t1_points_total=40000, a pick order of 40000) validates exactly as it did before
# this lane, and settles: the settle core stores a stand-in (T10). The database half (team and 1v2 windows, the
# janitor and a receipt) is test_game_points_window_pg.py; the FFA journal's real rows are test_game_points_ffa_pg.py.

STORED_OVER = (
    ("team", "TeamMatchReport", {"t1_points_total": 40000}),
    ("team", "TeamMatchReport", {"t1a": dict(_pmd(SA), cards=_cards(40000))}),
    ("ovt", "OvtMatchReport", {"solo_points_total": 40000}),
    ("ovt", "OvtMatchReport", {"duo_b": dict(_pmd(SC), cards=_cards(40000))}),
)


def _stored_findings(models):
    """Each stored body over a column's top, read back from its JSON text as the window does, validates. []"""
    bad = []
    for mode, name, over in STORED_OVER:
        text = json.dumps(dict(BODIES[name], **over))
        try:
            models[name].model_validate(json.loads(text))
        except ValidationError as e:
            bad.append((mode, over, e.errors()[:1]))
    return bad


def test_t12_a_stored_body_over_a_column_validates_as_before():
    assert _stored_findings({n: getattr(schemas, n) for n in SWEEP_MODELS}) == []
    # the window's replay reads the stored body with the bare model, as before the lane (no refusal of its own)
    src = inspect.getsource(main._report_window_settle)
    assert "model.model_validate(" in src and "_stored_report" not in MAIN_SRC, "a replay refusal came back"


def test_t12_a_bound_at_replay_goes_red():
    got = _stored_findings(_schemas_mutant("    solo_points_total: int = Field(0, ge=0)\n",
                                           "    solo_points_total: int = Field(0, ge=0, le=32767)\n"))
    assert [b[:2] for b in got] == [("ovt", {"solo_points_total": 40000})], got


# lx4 L17: the FFA order case settles for real (two agreeing lagged reports, rated, gold paid, the card clamped) in
# test_game_points_ffa_pg.py::test_pt5_two_agreeing_lagged_reports_settle_rated_in_either_order, with its mutant
# (the chooser settling them unrated) red inside the same body.


# ── T13: the quarantine digest's bound is settlement's (lx4 L24) ───────────────────────────────────────────────────

def _digest_findings(read):
    bad = []
    for v in (0, 10000, 10001, 32767, 40000):
        body = dict(BODIES["TeamMatchReport"], t1_points_total=v, t2_points_total=4, photon_room_id="room_123456_r4")
        row = {"id": "r1", "mode": "team", "reason": "series_completed", "group_id": None,
               "photon_room_id": "room_123456_r4", "payload": json.dumps(body), "review_note": None,
               "scrub_record": None}
        b = read(dict(row))
        if not b.get("ok"):
            bad.append((v, b.get("why")))
    return bad


def test_t13_the_digest_reads_every_total_settlement_takes():
    assert _digest_findings(main._qdig_read_body) == []


def test_t13_a_digest_ceiling_of_its_own_goes_red():
    src = textwrap.dedent(inspect.getsource(main._qdig_read_sides))
    old = '        _qdig_need(_qdig_int(pts, lo, hi), "field_range")\n'
    assert src.count(old) == 1
    ns = dict(main.__dict__)
    exec(compile(src.replace(old, '        _qdig_need(_qdig_int(pts, lo, hi if hi is not None else 10000), "field_range")\n'),
                 "<mutant>", "exec"), ns)
    reader_src = textwrap.dedent(inspect.getsource(main._qdig_read_body))
    exec(compile(reader_src, "<mutant>", "exec"), ns)
    assert _digest_findings(ns["_qdig_read_body"]) == [(10001, "field_range"), (32767, "field_range"),
                                                        (40000, "field_range")]


# ── T9 (lx4 L22): a row held before 441 keeps the first valued retry ───────────────────────────────────────────────

class _QResult:
    def __init__(self, value=None, rows=()):
        self.value, self.rows = value, list(rows)

    def scalar(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return self.rows


class _QDb:
    """match_report_quarantine as _quarantine_on_file sees it: one keyed row, no variants; an UPDATE replaces it."""

    def __init__(self, stored):
        self.stored = stored

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        if sql.startswith("UPDATE match_report_quarantine SET payload") and "photon_room_id = :room" in sql:
            self.stored = params["pl"]
            return _QResult()
        if "SELECT payload FROM match_report_quarantine" in sql:
            return _QResult(rows=[]) if "photon_room_id IS NULL" in sql else _QResult(self.stored)
        return _QResult()


def _valued_retries_findings(on_file):
    import asyncio
    model, body = HELD_MODELS["team"]
    b31 = dict(body, t1_rounds_won=3, t2_rounds_won=1)
    retry = lambda **kw: json.dumps(main._held_report_body(model.model_validate(dict(b31, **kw))), default=str)
    db = _QDb(_held_before_441(model, b31))
    got = [asyncio.run(on_file(db, mode="team", room="room_123456_r4", group_id=None, body=retry(t1_game_points=v)))
           for v in (6, 6, 7)]
    want = [("already", True), ("already", True), (None, True)]
    bad = [] if got == want else [("outcomes", got)]
    if json.loads(db.stored).get("t1_game_points") != 6:
        bad.append(("held row keeps the first valued retry", json.loads(db.stored).get("t1_game_points")))
    return bad


def test_t9_a_pre_441_row_keeps_the_first_valued_retry():
    assert _valued_retries_findings(main._quarantine_on_file) == []


def test_t9_a_pre_441_row_that_matches_every_value_goes_red():
    src = textwrap.dedent(inspect.getsource(main._quarantine_on_file))
    old = "        fill = _game_points_fill(stored, body)\n"
    assert src.count(old) == 1
    ns = dict(main.__dict__)
    exec(compile(src.replace(old, "        fill = None\n"), "<mutant>", "exec"), ns)
    got = _valued_retries_findings(ns["_quarantine_on_file"])
    assert ("outcomes", [("already", True)] * 3) in got, got


# ── T14: awards read the report as sent, never the fitted row (lx5 Q7) ───────────────────────────────────────────

# The ORM rows the settle cores build from a write helper, and the calls that may take such a row as it is: they
# store it or read only columns no fit touches (checked below on their own bodies).
ROW_PLAIN_CALLS = {"_flush_new_match", "db.add", "_check_anti_cheat", "_check_fps_lag_flags", "_recorded_for_nobody"}
FITTED_1V1 = {"p1_points_total", "p2_points_total", "match_duration", "duration_seconds", "local_bullets_fired",
              "local_blocks_raised", "local_keys_pressed", "local_active_seconds"} | {
    "%s_%s" % (pre, col) for pre in ("p1", "p2") for col in (
        "bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful", "keys_pressed", "active_seconds")}


# The columns a settle core may read from the stored row by name: its ids, its invalidation, the XP it was given. No
# fit touches one of them.
ROW_PLAIN_ATTRS = {"id", "series_id", "invalidated_at", "invalidation_reason", "p1_xp_gained", "p2_xp_gained"}


def _row_reader_findings(src):
    """Every call in a settle core that passes the stored row (the name bound to Match(...) or TeamMatch(...)) is
    a plain call (ROW_PLAIN_CALLS) or passes it through an _as_sent_*_row view; every title-ladder game row is
    built from such a view; a plain call's own body reads no fitted column from its row parameter. lx6 line 15: the
    row is used in no other way. A core reads only ROW_PLAIN_ATTRS from it by name, so no value taken from it can
    overwrite one of an as-sent row afterwards, and the row gets no second name."""
    bad = []
    tree = ast.parse(src)
    defs = _top_defs(tree)
    for fname, fn in defs.items():
        rows = {t.id for n in ast.walk(fn) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                and ast.unparse(n.value.func) in ("Match", "TeamMatch") for t in n.targets if isinstance(t, ast.Name)}
        for n in ast.walk(fn):
            if not isinstance(n, ast.Call):
                continue
            callee = ast.unparse(n.func)
            if callee.startswith("title_ladders.game_row"):
                first = n.args[0] if n.args else None
                if not (isinstance(first, ast.Call) and ast.unparse(first.func).startswith("_as_sent_")):
                    bad.append((fname, "ladder row from", ast.unparse(first) if first is not None else None))
            if not rows:
                continue
            for a in list(n.args) + [k.value for k in n.keywords]:
                if isinstance(a, ast.Name) and a.id in rows and callee not in ROW_PLAIN_CALLS \
                        and not callee.startswith("_as_sent_"):
                    bad.append((fname, "row passed to", callee))
        if not rows:
            continue
        seen = {id(a) for n in ast.walk(fn) if isinstance(n, ast.Call)
                for a in list(n.args) + [k.value for k in n.keywords]}           # judged above
        for n in ast.walk(fn):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in rows:
                seen.add(id(n.value))
                if isinstance(n.ctx, ast.Load) and n.attr not in ROW_PLAIN_ATTRS:
                    bad.append((fname, "reads from the stored row", n.attr))
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and n.id in rows and isinstance(n.ctx, ast.Load) and id(n) not in seen:
                bad.append((fname, "the stored row used as a value", n.id))
    for name in ROW_PLAIN_CALLS:
        fn = defs.get(name)
        if fn is None:
            continue
        params = [a.arg for a in fn.args.args]
        rp = "match" if "match" in params else None
        if rp is None:
            continue
        for n in ast.walk(fn):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == rp \
                    and n.attr in FITTED_1V1:
                bad.append((name, "reads fitted", n.attr))
    return bad


def test_t14_no_award_reads_a_fitted_counter_from_the_row():
    assert _row_reader_findings(MAIN_SRC) == []


def test_t14_the_ladder_row_from_the_fitted_match_goes_red():
    old = "_as_sent_1v1_row(match, report, _p1s, _p2s), p1.id,"
    assert MAIN_SRC.count(old) == 1, "the ladder row moved"
    got = _row_reader_findings(MAIN_SRC.replace(old, "match, p1.id,"))
    assert ("submit_match", "ladder row from", "match") in got, got


OVERWRITES = (
    ("_lrows[str(p1.id)]['shots'] = match.p1_bullets_fired", ("reads from the stored row", "p1_bullets_fired")),
    ("_lrows[str(p1.id)].update(shots=match.p1_bullets_fired)", ("reads from the stored row", "p1_bullets_fired")),
    ("_lrows[str(p1.id)]['shots'] = getattr(match, 'p1_bullets_fired')", ("row passed to", "getattr")),
    ("_lrows[str(p1.id)]['shots'] = match.__dict__['p1_bullets_fired']", ("reads from the stored row", "__dict__")),
    ("_stored = match", ("the stored row used as a value", "match")),
)


def test_t14_an_as_sent_value_overwritten_from_the_stored_row_goes_red():
    """lx6 line 15, on the real tree: after the ladder rows are built from the as-sent view, one of their values is
    overwritten from the stored (fitted) row, by each route to it (all five in one mutant: one parse of main.py)."""
    old = "            async with db.begin_nested():\n                await title_ladders.record_completed_games(\n" \
          "                    db, _lpids, mode=\"1v1\""
    assert MAIN_SRC.count(old) == 1, "the 1v1 ladder credit moved"
    got = _row_reader_findings(MAIN_SRC.replace(old, "".join("            " + x + "\n" for x, _w in OVERWRITES) + old))
    assert sorted(got) == sorted(("submit_match",) + w for _x, w in OVERWRITES), got


def test_t14_the_as_sent_view_covers_every_fitted_column():
    """Every Match column the 1v1 write fits (bound from _w) reads the report's value through the view."""
    fn = _top_defs(ast.parse(MAIN_SRC))["submit_match"]
    fitted = {k.arg for n in ast.walk(fn) if isinstance(n, ast.Call) and ast.unparse(n.func) == "Match"
              for k in n.keywords if "_w[" in ast.unparse(k.value)}
    assert fitted and fitted <= FITTED_1V1, fitted
    view = main._as_sent_1v1_row(types.SimpleNamespace(), _rep("MatchReport"), (1,) * 6, (2,) * 6)
    assert fitted <= set(view._sent), sorted(fitted - set(view._sent))


def _sniper_credit(view_of, shots, intake=True):
    """A ranked Sniper win with 1,000,000,000 hits in `shots` shots, as the ladder scores it. The counters come
    from the report as the model took it in; without `intake` they are the ones sent."""
    sent = dict(local_bullets_fired=shots, local_bullets_hit=10 ** 9)
    rep = _rep("MatchReport", reported_by_steam_id=SA, **sent)
    if not intake:
        rep = rep.model_copy(update=sent)
    p1s = (rep.local_bullets_fired, rep.local_bullets_hit, None, None, None, None)
    p2s = (50, 10, None, None, None, None)
    w = main._fit_1v1_match_write(rep, p1s, p2s)
    row = types.SimpleNamespace(player1_id="p1", player2_id="p2", winner_id="p1", point_timeline=None,
                                p1_rounds_won=3, p2_rounds_won=2, duration_seconds=w["match_duration"],
                                match_duration=w["match_duration"],
                                **{"p1_" + c: v for c, v in zip(main._SIDE_COUNTER_COLUMNS, w["p1s"])},
                                **{"p2_" + c: v for c, v in zip(main._SIDE_COUNTER_COLUMNS, w["p2s"])})
    import title_ladders
    return title_ladders.meets_sniper(title_ladders.game_row_1v1(view_of(row, rep, p1s, p2s), "p1"))


def test_t14_a_count_over_the_ceiling_is_no_sniper_award():
    """Intake clears both counters of a pair when one is over INT_FIELD_MAX, so the win earns no Sniper credit;
    at the ceiling it does."""
    top = schemas.INT_FIELD_MAX
    rep = _rep("MatchReport", local_bullets_fired=top + 1, local_bullets_hit=10 ** 9)
    assert (rep.local_bullets_fired, rep.local_bullets_hit) == (None, None)
    assert _sniper_credit(main._as_sent_1v1_row, top) is True
    assert _sniper_credit(main._as_sent_1v1_row, top + 1) is False
    # the mutant: counters that skip intake reach the award
    assert _sniper_credit(main._as_sent_1v1_row, top + 1, intake=False) is True


def test_t14_the_ladder_reads_the_counters_as_sent():
    """The as-sent view, given counters over the column, scores them; the fitted row (both halves NULL) does not."""
    over = schemas.INT_FIELD_MAX + 1
    assert _sniper_credit(main._as_sent_1v1_row, over, intake=False) is True
    assert _sniper_credit(lambda row, rep, p1s, p2s: row, over, intake=False) is False


# ── T15: one answer for a game on record, from the stored row (lx5 Q3, Q9, Q10, Q11) ────────────────────────────

def _answer_findings(src, mrw_src):
    bad = []
    tree = ast.parse(src)
    defs = _top_defs(tree)
    # R1: every duplicate answer (a match response that says the game is already recorded) is built by
    # _stored_game_answer alone
    owners = {}
    for fname, fn in defs.items():
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and ast.unparse(n.func) in ("TeamMatchResponse", "OvtMatchResponse"):
                msg = [k.value for k in n.keywords if k.arg == "message"]
                text_ = msg[0].value if msg and isinstance(msg[0], ast.Constant) else ""
                if "already recorded" in str(text_).lower() or "duplicate" in str(text_).lower():
                    owners.setdefault(fname, 0)
                    owners[fname] += 1
    if set(owners) != {"_stored_game_answer"}:
        bad.append(("R1 duplicate answers built in", sorted(owners)))
    # R2: the answer reads the stored row and the series row, never the report's claimed result or a new id
    fn = defs.get("_stored_game_answer")
    if fn is not None:
        for n in ast.walk(fn):
            if isinstance(n, ast.Attribute) and ast.unparse(n) in (
                    "report.winner_team", "report.winner_side", "report.t1_rounds_won", "report.solo_rounds_won"):
                bad.append(("R2 reads the claim", ast.unparse(n)))
            if isinstance(n, ast.Name) and n.id == "match_id":
                bad.append(("R2 reads a new id", n.id))
    # R3 (lx6 line 10): "journaled" is said in two places only, each after it has compared this payload with the
    # reporter's journal row: _journaled_answer (2v2 and 1v2) and _ffa_report_gate
    says = {}
    for fname, fn_ in defs.items():
        for n in ast.walk(fn_):
            if isinstance(n, ast.Dict):
                for k, v in zip(n.keys, n.values):
                    if isinstance(k, ast.Constant) and k.value == "status" and isinstance(v, ast.Constant) \
                            and v.value == "journaled":
                        says.setdefault(fname, []).append(n.lineno)
    if set(says) != {"_journaled_answer", "_ffa_report_gate"}:
        bad.append(("R3 journaled said in", sorted(says)))
    for fname, at in says.items():
        held = [n.lineno for n in ast.walk(defs[fname]) if isinstance(n, ast.If)
                and "not _journal_holds_report(" in ast.unparse(n.test)]
        if not held or min(at) < min(held):
            bad.append(("R3 journaled without the comparison", fname))
    # R4: the window driver settles stored reports only through _settle_expired (the receipt's own refusal alone
    # re-raised), and answers journaled only after this report's journal row exists
    mfn = _top_defs(ast.parse(mrw_src))["_receive"]
    calls = [n for n in ast.walk(mfn) if isinstance(n, ast.Call)]
    if any(ast.unparse(c.func) == "_settle_locked" for c in calls):
        bad.append(("R4 _settle_locked in _receive",))
    exp = sorted((c.lineno, {k.arg: ast.unparse(k.value) for k in c.keywords}.get("own"))
                 for c in calls if ast.unparse(c.func) == "_settle_expired")
    jl = [c.lineno for c in calls if ast.unparse(c.func) == "journal"]
    if len(exp) != 2 or len(jl) != 1 or not (exp[0][0] < jl[0] < exp[1][0]) \
            or exp[0][1] is not None or exp[1][1] != "reporter_id":
        bad.append(("R4 settles", exp, jl))
    for n in ast.walk(mfn):
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict):
            kv = {k.value: v for k, v in zip(n.value.keys, n.value.values) if isinstance(k, ast.Constant)}
            if isinstance(kv.get("status"), ast.Constant) and kv["status"].value == "journaled" \
                    and jl and n.lineno < jl[0]:
                bad.append(("R4 journaled before the journal", n.lineno))
    return bad


MRW_SRC = (Path(main.__file__).parent / "match_report_window.py").read_text(encoding="utf-8")


def test_t15_every_late_answer_comes_from_the_stored_game():
    assert _answer_findings(MAIN_SRC, MRW_SRC) == []


def test_t15_mutants_go_red():
    # the earlier 1v2 retry answer (the report's winner and a new id)
    old = "        return await _stored_game_answer(db, \"ovt\", report, stored)\n"
    assert MAIN_SRC.count(old) == 1
    m1 = MAIN_SRC.replace(old, old + (
        "        return OvtMatchResponse(match_id=match_id, series_id=series_uuid, series_status='x',\n"
        "            series_score='0-0', winner_side=report.winner_side, message=\"Already recorded\")\n"))
    assert ("R1 duplicate answers built in", ["_settle_ovt_report", "_stored_game_answer"]) in \
        _answer_findings(m1, MRW_SRC)
    # the answer built from the claim
    old2 = "            winner_team=mine if won else theirs,\n"
    assert MAIN_SRC.count(old2) == 1
    assert ("R2 reads the claim", "report.winner_team") in \
        _answer_findings(MAIN_SRC.replace(old2, "            winner_team=report.winner_team,\n"), MRW_SRC)
    # lx6 line 10: a journaled answer beside the one place that compares, and that place without its comparison
    old3 = '            return await _journaled_answer(db, room, g, report, {"state": "superseded"})\n'
    assert MAIN_SRC.count(old3) == 1
    assert ("R3 journaled said in", ["_ffa_report_gate", "_journaled_answer", "_report_window_receive"]) in \
        _answer_findings(MAIN_SRC.replace(old3, (
            '            return JSONResponse(status_code=202,\n'
            '                                content={"status": "journaled", "state": "superseded"})\n')), MRW_SRC)
    for site, old5 in (("_journaled_answer", '    if not _journal_holds_report(row["payload"], report):\n'),
                       ("_ffa_report_gate",
                        '    if own is not None and not _journal_holds_report(own["payload"], report):\n')):
        assert MAIN_SRC.count(old5) == 1
        assert ("R3 journaled without the comparison", site) in \
            _answer_findings(MAIN_SRC.replace(old5, "    if False:\n"), MRW_SRC)
    # the expired branch settling another stored report outside its savepoint (that report's 400 escapes)
    old4 = "        done, closed = await _settle_expired(\n            db, window, room=room, game_id=game_id, now=now, settle=settle)\n"
    assert MRW_SRC.count(old4) == 1
    got = _answer_findings(MAIN_SRC, MRW_SRC.replace(old4, (
        "        done, closed = await _settle_locked(\n"
        "            db, window, room=room, game_id=game_id, now=now, settle=settle), False\n")))
    assert ("R4 _settle_locked in _receive",) in got, got


class _AnswerDb:
    """The two reads of _stored_game_answer: the series rows by id, and the reporter's player id."""

    def __init__(self, series):
        self.series = series

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if "FROM players" in sql:
            return types.SimpleNamespace(scalar=lambda: "pa")
        row = self.series.get(str(params["sid"]))
        return types.SimpleNamespace(mappings=lambda: types.SimpleNamespace(first=lambda: row))


NAMED, OWN = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"
STORED_ID = "00000000-0000-4000-8000-000000000003"


def _own_series_findings(answer):
    """lx6 line 8: the request names the continuation NAMED (active, 0-0); the stored game is of OWN (completed,
    the reporter's side won 2-1). Every field comes from the stored game and OWN. A stored game with no series
    answers with no status and no score of another series."""
    import asyncio
    bad = []
    cont = {"status": "active", "t1a_id": "pa", "t1b_id": "pb", "t1_series_wins": 0, "t2_series_wins": 0,
            "solo_series_wins": 0, "duo_series_wins": 0}
    own = dict(cont, status="completed", t1_series_wins=2, t2_series_wins=1, solo_series_wins=2, duo_series_wins=1)
    db = _AnswerDb({NAMED: cont, OWN: own})
    for mode, model, seats, won in (
            ("team", "TeamMatchReport", {"t1a_id": "pa", "t1b_id": "pb", "winner_team": 1}, "winner_team"),
            ("ovt", "OvtMatchReport", {"solo_id": "pa", "winner_side": 1}, "winner_side")):
        rep = _rep(model, series_id=NAMED, reported_by_steam_id=SA)
        for series, want in ((OWN, (STORED_ID, OWN, "completed", "2-1", 1)),
                             (None, (STORED_ID, NAMED, "none", "0-0", 1))):
            a = asyncio.run(answer(db, mode, rep, dict(seats, id=STORED_ID, series_id=series)))
            got = (str(a.match_id), str(a.series_id), a.series_status, a.series_score, getattr(a, won))
            if got != want:
                bad.append((mode, series, got))
    return bad


def test_t15_the_answer_reads_the_stored_games_own_series():
    assert _own_series_findings(main._stored_game_answer) == []


def test_t15_the_answer_from_the_named_series_goes_red():
    src = textwrap.dedent(inspect.getsource(main._stored_game_answer))
    old = '    series_id = row["series_id"]'      # the statement, not what follows it on the line
    assert src.count(old) == 1
    ns = dict(main.__dict__)
    exec(compile(src.replace(old, "    series_id = report.series_id"), "<mutant>", "exec"), ns)
    got = _own_series_findings(ns["_stored_game_answer"])
    assert [b[:2] for b in got] == [("team", OWN), ("team", None), ("ovt", OWN), ("ovt", None)], got


def _holds_findings(holds):
    """lx6 line 10: is this the payload the journal row holds?"""
    bad = []
    for name in ("TeamMatchReport", "OvtMatchReport", "FfaMatchReport"):
        rep = _rep(name)
        body = rep.model_dump(mode="json")
        keyed = [k for k in body if k.endswith("_game_points")]
        old = {k: v for k, v in body.items() if k not in keyed}       # as an API before 441 stored it
        for what, stored, want in (
                ("itself", body, True), ("as JSON text", json.dumps(body), True),
                ("with the hold's stamp", dict(body, _causal_hold_id="h"), True),
                ("stored before 441", old, True),
                ("another room", dict(body, photon_room_id="room_999999_r9"), False),
                ("another duration", dict(body, match_duration=77), False),
                ("nothing readable", None, False), ("not a report", {"a": 1}, False)):
            if holds(stored, rep) is not want:
                bad.append((name, what))
    return bad


def test_t15_the_journal_holds_only_the_same_payload():
    assert _holds_findings(main._journal_holds_report) == []
    # the mutant: any row of this reporter counts
    assert len(_holds_findings(lambda stored, report: True)) == 12
