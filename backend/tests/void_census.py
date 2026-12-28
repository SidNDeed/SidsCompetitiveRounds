"""VOID-COUNTERS-1: the census of the statements that read the four tables a
void writes (matches, ranked_series, team_matches, team_series), by class.

The rules (C1-C3):
  - every statement the scan finds is classed by KEY = (file, enclosing
    function, tables), with a count: never by a line number;
  - a SHOWS-AS-PLAYED statement ruled IN holds the void test on every alias
    of a watched table (C2);
  - the void test counts only where it filters: `<alias>.invalidated_at IS
    NULL` in a WHERE, an ON, a HAVING or a FILTER (WHERE ...). The last branch
    REFUSES: anywhere else (a CASE, a select list, an ORDER BY, a function's
    arguments) it is not counted (C3);
  - an OUT statement that shares its key with an IN one is named by an ANCHOR,
    a text found exactly once among that key's statements; missing or doubled
    is red, never a skip (C1).

Further rules (B and C):
  - B: the record gains one number per key, `tests`: the void tests that
    stand in a counted clause (C3's rule, unchanged) in the key's statements,
    with any alias or with none; for an ORM statement, its is-None tests on
    invalidated_at. A comment is never counted. The freeze refuses a key
    whose statements that hold at least one such test (`seen`, not frozen)
    are fewer than its class's ALREADY-FILTERED count (a count of
    statements, not of tests: a sum would let a statement with two tests hide a
    sibling with none), unless NAMED names it: a key whose filter is not in
    the statement at all, named as FRAGMENT is (file, function, and the text
    that carries the filter, found exactly once in that function; missing or
    doubled is red). `filtered` keeps its meaning (C2); `tests` is a second
    fact beside it.
  - C: a comment is never read as tokens. One pass knows string literals,
    `--` line comments and `/* */` block comments (nested, as PostgreSQL
    reads them) together: two hyphens inside a string stay in the string, and
    an apostrophe inside a comment opens nothing. SELECT, the key's tables and
    the watched aliases read the token half too (choice (i)):
    a comment names no table and no alias.
  - r1: the reader knows a quoting form
    or refuses it. It knows a string literal ('' inside), an E-prefixed
    literal (a backslash takes the next character with it) and a
    double-quoted name ("" inside; one token, which opens nothing). It
    refuses a dollar-quoted body ($$ or $tag$): DOLLAR QUOTE in refusals().
    A literal's text is never read as SQL: _code writes
    every literal as '', so the reads on it see no word inside a literal.
  - r3 (point 4): `completed` and the anchors read the token half too, as
    walks of tokens (status, =, the literal; an anchor's run of tokens). An
    ORM statement's `completed` reads its Python lines with each comment cut.
  - The scan refuses, at its file:line,
    every string expression that passes its raw filter and holds a
    dollar-quoted body, or a double-quoted name whose text is a watched
    table's name, whether or not the rest is a statement (quoting_lines:
    DOLLAR QUOTE AT and QUOTED NAME AT, in refusals()). A quoted name hides
    its table from the FROM or JOIN read, so no key would hold it.
  - The scan also refuses a string that
    names a watched table after FROM or JOIN (in the token half) and holds
    no SELECT token, unless NO_SELECT lists it (no_select_lines: NO SELECT
    AT; NO SELECT LISTED when a listed text stands more or fewer times than
    listed). A line number is never a key.

r4 (R1-R6, F1-F10, and amendments A
and B): the test is asked of every READ in its own SCOPE, not of the name.
  - A READ is one FROM or JOIN of a watched table; its NAME is (alias, table),
    the table's own name where no alias stands. Its SCOPE is the nearest
    SELECT that holds it (the top level, or a "(" whose next token is SELECT
    or WITH) and, inside that, its arm of a UNION, INTERSECT or EXCEPT
    (_scopes). Plain parentheses, FILTER ( and a function's ( are no scope.
  - Each read is in one of three states (amendment A): TESTED, by a counted
    IS NULL row test on its alias in its own scope (R2), by a filter test
    there when every aggregate of that scope (AGGREGATES, a window aggregate
    of the set too) carries a FILTER that tests the alias or is pinned on
    UNFILTERED (R3), by VIA's mapped alias tested so in the scope that holds
    the derived table (F3), or, for `seen` and PARTLY only, by a test with no
    alias in a scope that holds exactly one read (R5); COUNTS VOIDED, by a
    counted IS NOT NULL test on its alias in its own scope and no IS NULL
    test there; BARE otherwise.
  - `filtered`: no read is BARE and at least one is TESTED by an aliased test.
    `seen`: at least one name with a TESTED read and no BARE read.
  - It REFUSES (scope_findings, in refusals()): PARTLY TESTED, a name with a
    TESTED and a BARE read, unless PARTLY lists it (its anchor found once and
    its pair of numbers equal at every run; else PARTLY LISTED); UNFILTERED,
    an anchor found other than once or not on an unfiltered aggregate of a
    FILTER scope; FILTER OUTSIDE THE SET; WINDOW IN A FILTER SCOPE, a call
    outside the set followed by OVER in a scope that holds a filter test,
    unless UNFILTERED pins it.
  - The GATE anchor is red on ANY counted test in its statement (amendment B:
    void_test_count, any name, any scope, with or without an alias).
  - A1: `python -B backend/tests/void_census.py --reads` prints one line per
    read (and one per ORM statement), with each token's source line from a
    position map that no verdict reads (F1).

A STATEMENT is one Python string expression (a literal, an f-string, an
implicit or `+` concatenation of them) whose text holds SELECT and a FROM or
JOIN of a watched table; or an ORM `query(Model...)` / `select(Model...)` on a
watched model. (The definition of the census before this one.)
ovt_* and ffa_* are not watched: they have no void writer.

The frozen record is void_census_frozen.json, written ONLY by
    python -B backend/tests/void_census.py --freeze
which refuses (exit 2) when a key has no class, when an IN statement fails
the void test, when an anchor is missing, doubled or filters, when a NAMED
text is missing or doubled, or when fewer of a key's statements hold a
counted void test than its ALREADY-FILTERED count and NAMED does not name it,
or when a statement holds a dollar-quoted body, or when any string
expression that passes the raw filter holds one or a double-quoted watched
name, at its file:line, or when a string names a watched table after FROM or
JOIN, holds no SELECT and NO_SELECT does not list it (refusals()).
    python -B backend/tests/void_census.py --diff
writes nothing: it prints every key whose numbers move against the frozen
record (each moved statement with its comments), every statement that holds a
void test inside a comment, every key the freeze would refuse, and the keys
whose `filtered` is below their class; it exits 3 when a key's `filtered`
goes DOWN, which is a finding before any freeze is written.
"""
import ast
import bisect
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
API_DIR = os.path.join(REPO, "backend", "api")
CLASSES = os.path.join(HERE, "void_census_classes.tsv")
FROZEN = os.path.join(HERE, "void_census_frozen.json")

WATCH = ("matches", "ranked_series", "team_matches", "team_series")
WATCH_MODELS = {"Match": "matches", "RankedSeries": "ranked_series",
                "TeamMatch": "team_matches", "TeamSeries": "team_series"}
_TAB_RE = re.compile(r"\b(?:FROM|JOIN)\s+(%s)\b" % "|".join(WATCH), re.I)
_ALIAS_RE = re.compile(r"\b(?:FROM|JOIN)\s+(%s)\b(?:\s+(?:AS\s+)?([A-Za-z_]\w*))?" % "|".join(WATCH), re.I)
_SEL_RE = re.compile(r"\bSELECT\b", re.I)
# (i): a text is lexed for the key's tables only when it holds "select" and a
# watched table's name as substrings. Every token is a substring of the text,
# so a text without them has no such token: the filter only saves time.
_PRE_SEL_RE = re.compile(r"select", re.I)
_PRE_TAB_RE = re.compile("|".join(WATCH), re.I)
_VOID_IN_COMMENT_RE = re.compile(r"(?:\b([A-Za-z_]\w*)\s*\.\s*)?\binvalidated_at\s+IS\s+NULL\b", re.I)
_STR_RE = re.compile(r"'(?:[^']|'')*'")
# r1: the quoting forms the reader knows besides '...' (see _lex), the one it
# refuses, and the characters a word may hold (a form opens only where a word
# could start).
_E_STR_RE = re.compile(r"[eE]'(?:[^'\\]|\\.|'')*'", re.S)
_NAME_RE = re.compile(r'"(?:[^"]|"")*"')
_DOLLAR_RE = re.compile(r"\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$")
_IDENT = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$")
_COMPLETED_RE = re.compile(r"status\s*=\s*'completed'")
_WORD_RE = re.compile(r"[A-Za-z_]\w*|[(),]|\S")
_ORM_TEST_RE = re.compile(r"\binvalidated_at\s*(?:\.\s*is_\(\s*None\s*\)|==\s*None\b)")
_NOT_ALIAS = {"where", "join", "left", "right", "inner", "outer", "full", "on", "group", "order",
              "limit", "cross", "union", "and", "or", "using", "for", "window", "having",
              "offset", "natural", "lateral", "returning", "set", "values"}
_COUNTED = {"WHERE", "ON", "HAVING"}
_REFUSED = {"SELECT", "BY", "THEN", "WHEN", "ELSE", "CASE", "SET", "VALUES", "RETURNING", "AS"}

# C1: the OUT statements that share a key with an IN statement, each by an
# anchor (whitespace collapsed) found once among its key's statements. Each
# keeps today's count: it must NOT hold the void test (the 2v2 list leaves a
# voided series out by its status). No GATE stands here any more: the board, its
# count, the podium, the page's standing and the cards' board all count valid
# games and series only (REVERSALS 5), so each holds the test as an IN statement.
ANCHORS = {
    ("backend/api/main.py", "get_player_team_stats", "team_series"):
        [("2V2-STATUS", "ELSE 0 END) AS losses FROM team_series s WHERE s.status = 'completed'")],
}
# The fragment a text census cannot reach (built at import from pieces); its
# text holds the void test, and the test keeps it named.
FRAGMENT = ("backend/api/review_measures.py", "rs.status = 'completed' AND rs.invalidated_at IS NULL")

# B: the keys whose filter is not in the statement at all. The report route
# reads the series row by the statement and answers its one 404 when the row
# is voided, so the filter stands in the function that reads it. Each is named
# by (file, function, text): the text (whitespace collapsed) is found exactly
# once in that function's source; missing or doubled is red.
NAMED = {
    ("backend/api/main.py", "const:_REPORT_RS_SQL", "ranked_series"): (
        "backend/api/main.py", "_report_series_set",
        'rs = await _report_rows(db, _REPORT_RS_SQL, {"key": key}) if rs: set_row = rs[0] '
        'if set_row["invalidated_at"] is not None: '
        'raise HTTPException(status_code=404, detail=_REPORT_NOT_FOUND)'),
    ("backend/api/main.py", "const:_REPORT_TS_SQL", "team_series"): (
        "backend/api/main.py", "_report_series_set",
        'ts = await _report_rows(db, _REPORT_TS_SQL, {"key": key}) if ts: set_row = ts[0] '
        'if set_row["invalidated_at"] is not None: '
        'raise HTTPException(status_code=404, detail=_REPORT_NOT_FOUND)'),
}

# The strings that name a watched table after
# FROM or JOIN and hold no SELECT, each read (five lines when the list was
# first written), keyed by (file, owner, the text with whitespace collapsed):
# (how many such strings stand under the key, the disposition). A line number
# is never a key. Any other such string refuses (no_select_lines). There were
# five; get_card_stats' two offers joins left the list when the card stats fix
# wrote that join into the statement itself, where the census reads it.
NO_SELECT = {
    ("backend/api/main.py", "const:_PC_VOID_SWEEP_SQL",
     "UPDATE pc_packs p SET status = 'voided', voided_at = now() FROM ranked_series s "
     "WHERE p.source = 'earned' AND p.status = 'unopened' AND p.mode = '1v1' "
     "AND p.reference_id = CONCAT('1v1:', CAST(s.id AS text)) AND s.invalidated_at IS NOT NULL "
     "RETURNING p.id"): (
        1, "a write of the void path itself: it reads the stamp to act on voided series and "
           "counts nothing a player sees"),
    ("backend/api/main.py", "const:_PC_VOID_SWEEP_SQL",
     "UPDATE pc_packs p SET status = 'voided', voided_at = now() FROM team_series s "
     "WHERE p.source = 'earned' AND p.status = 'unopened' AND p.mode = 'team' "
     "AND p.reference_id = CONCAT('team:', CAST(s.id AS text)) AND s.invalidated_at IS NOT NULL "
     "RETURNING p.id"): (
        1, "a write of the void path itself: it reads the stamp to act on voided series and "
           "counts nothing a player sees"),
    ("backend/api/review_measures.py", "<module>", "JOIN ranked_series rs ON rs.id = m.series_id"): (
        1, "the join beside FRAGMENT's text in the same _sitting_sql call; its filter is the "
           "fragment FRAGMENT names"),
    ("backend/api/review_calibrate.py", "<module>", "md5 acb84e0453bcac93ecded32829066a2f"): (
        1, "the module's own opening text: English, no statement"),
}


def _flatten(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{}"
                       for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _flatten(node.left), _flatten(node.right)
        if a is not None or b is not None:
            return (a or "{}") + (b or "{}")
    return None


def scan_source(path, src, refused=None, where=None):
    """[(key, text)] for every watched statement of one file's source. With a
    list as `where`, it gets each statement's (first line, last line) of its
    node, in the same order (A1's lines only). With a
    list as `refused`, the same walk adds to it the scan's own lines:
    quoting_lines for every string expression that passes the raw filter,
    statement or not , and no_select_lines
    for the file's strings that name a watched table after FROM or JOIN and
    hold no SELECT (these are asked of every string that
    holds a watched name)."""
    tree = ast.parse(src)
    lines = src.splitlines()
    out, stack, consts, found = [], [], [], []

    def visit(node, consumed):
        is_fn = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if is_fn:
            stack.append(node)
        is_const = (not stack) and isinstance(node, (ast.Assign, ast.AnnAssign))
        if is_const:
            tg = node.targets[0] if isinstance(node, ast.Assign) else node.target
            consts.append(tg.id if isinstance(tg, ast.Name) else "?")
        txt = _flatten(node) if id(node) not in consumed else None
        if txt is not None:
            for ch in ast.walk(node):
                consumed.add(id(ch))
            if _PRE_TAB_RE.search(txt) and (refused is not None or _PRE_SEL_RE.search(txt)):
                fn = stack[-1].name if stack else ("const:" + consts[-1] if consts else "<module>")
                code = _code(txt)
                tabs = sorted(set(t.lower() for t in _TAB_RE.findall(code)))
                has_sel = _SEL_RE.search(code)
                if refused is not None:
                    if _PRE_SEL_RE.search(txt):
                        refused.extend(quoting_lines("%s:%d" % (path, node.lineno), fn, txt))
                    if tabs and not has_sel:
                        found.append((node.lineno, fn, ",".join(tabs), txt))
                if _PRE_SEL_RE.search(txt) and has_sel and tabs:
                    out.append(((path, fn, ",".join(tabs)), txt))
                    if where is not None:
                        where.append((node.lineno, node.end_lineno or node.lineno))
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            if name in ("query", "select") and node.args:
                a = node.args[0]
                mname = a.attr if isinstance(a, ast.Attribute) else (a.id if isinstance(a, ast.Name) else "")
                if mname in WATCH_MODELS:
                    seg = "\n".join(lines[node.lineno - 1: (node.end_lineno or node.lineno) + 6])
                    fn = stack[-1].name if stack else "<module>"
                    out.append(((path, fn, WATCH_MODELS[mname]), "ORM " + seg))
                    if where is not None:
                        where.append((node.lineno, node.end_lineno or node.lineno))
        for ch in ast.iter_child_nodes(node):
            visit(ch, consumed)
        if is_fn:
            stack.pop()
        if is_const:
            consts.pop()

    visit(tree, set())
    if refused is not None:
        refused.extend(no_select_lines(path, found))
    return out


def scan_tree(overrides=None, refused=None):
    """Every watched statement of backend/api, as [(key, text)]. `overrides`
    maps a relative path to a source text that replaces the file's (mutants).
    A list as `refused` gets the scan's own lines (scan_source)."""
    overrides = overrides or {}
    out = []
    for name in sorted(os.listdir(API_DIR)):
        if not name.endswith(".py"):
            continue
        rel = "backend/api/" + name
        src = overrides.get(rel)
        if src is None:
            with open(os.path.join(API_DIR, name), encoding="utf-8") as fh:
                src = fh.read()
        out += scan_source(rel, src, refused)
    return out


def _norm(txt):
    return re.sub(r"\s+", " ", txt).strip()


def _lex(txt):
    """C and r1: (tokens, comments) of a statement's text, in ONE pass that
    knows every quoting form PostgreSQL reads, or marks the one it refuses.
    The list that sentence rests on (one branch of _lex for each):
      - a string literal: '' inside one is a quote;
      - an E-prefixed literal (E'...' or e'...', where a word could start): a
        backslash takes the next character with it, and '' is a quote; one
        token;
      - the other prefixed literals, U&'...', B'...', X'...' and N'...' (in
        either case): no branch of their own. Each is a word (U, then & as a
        token of its own; or B, X or N) and a plain literal with the same
        ends. U&"..." is likewise a word, & and a double-quoted name;
      - a double-quoted name: "" inside one is a quote; one token, so an
        apostrophe or two hyphens inside it open nothing;
      - a dollar-quoted body ($$ ... $$ or $tag$ ... $tag$, a tag of ASCII
        letters, digits and _ that does not start with a digit, where a word
        could start): one token, to its closing tag or the end. Its text is
        never read: refusals() refuses its statement (DOLLAR QUOTE), and the
        scan its string expression, at its file:line (DOLLAR QUOTE AT);
      - a `--` line comment (to the end of the line) and a `/* */` block
        comment (nested, as PostgreSQL reads them; an unclosed one runs to the
        end);
      - an unclosed quote or name (a ' or a " with no closing one): it stands
        alone, as before, as a token of one character, and the text after it
        is read as code. An E literal with no closing quote, as the E reading
        counts it, is the word E and then its quote read as a plain one: a
        plain literal where one closes, or a quote alone.
    A comment yields no token, so an apostrophe inside one opens nothing and a
    test inside one is never read; two hyphens inside a string stay part of
    the string. The other tokens are the rule's of before: a word, ( ) or a
    comma, or any other single non-space character."""
    tokens, comments = [], []
    i, n = 0, len(txt)
    while i < n:
        ch = txt[i]
        at_word = i == 0 or txt[i - 1] not in _IDENT
        if ch.isspace():
            i += 1
        elif ch == "'":
            m = _STR_RE.match(txt, i)
            j = m.end() if m else i + 1
            tokens.append(txt[i:j])
            i = j
        elif txt.startswith("--", i):
            j = txt.find("\n", i)
            j = n if j < 0 else j
            comments.append(txt[i:j])
            i = j
        elif txt.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if txt.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif txt.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            comments.append(txt[i:j])
            i = j
        elif ch == '"':
            m = _NAME_RE.match(txt, i)
            j = m.end() if m else i + 1
            tokens.append(txt[i:j])
            i = j
        elif ch == "$" and at_word and _DOLLAR_RE.match(txt, i):
            tag = _DOLLAR_RE.match(txt, i).group(0)
            j = txt.find(tag, i + len(tag))
            j = n if j < 0 else j + len(tag)
            tokens.append(txt[i:j])
            i = j
        elif ch in "eE" and at_word and _E_STR_RE.match(txt, i):
            j = _E_STR_RE.match(txt, i).end()
            tokens.append(txt[i:j])
            i = j
        else:
            m = _WORD_RE.match(txt, i)
            if m is None:
                i += 1
                continue
            tokens.append(m.group(0))
            i = m.end()
    return tokens, comments


def _tokens(txt):
    return _lex(txt)[0]


def _is_literal(tok):
    """A string constant among _lex's tokens: a closed '...' literal, an E'...'
    literal or a dollar-quoted body. A lone unclosed quote is not one, and no
    word holds an apostrophe or starts with $."""
    return len(tok) > 1 and (tok[0] in "'$" or tok[:2] in ("E'", "e'"))


def _code(txt):
    """(i): the token half of a statement's
    text as one string, for the reads that match the text rather than walk its
    tokens: SELECT, the key's tables and the watched aliases. A comment yields
    no token, so it names no table and no alias. Every literal is written as an
    empty one, '' (a literal's text is
    never read as SQL), so a JOIN inside a literal names none either."""
    return " ".join("''" if _is_literal(t) else t for t in _tokens(txt))


def _dollar_bodies(txt):
    """r1: the dollar-quoted bodies of a text (a statement's, or for
    quoting_lines any string expression's), each one token of _lex (no other
    token is longer than one character and starts with $). An ORM statement
    is Python, not SQL: none."""
    if txt.startswith("ORM "):
        return []
    return [t for t in _tokens(txt) if len(t) > 1 and t.startswith("$")]


def _counted_at(tokens, i):
    """C3: does the void test whose first token is tokens[i] stand in a WHERE,
    an ON, a HAVING or a FILTER (WHERE ...)? Walk back over the expression it
    belongs to; anything else refuses."""
    return _clause_at(tokens, i) >= 0


def _clause_at(tokens, i):
    """C3's walk, unchanged (r4 needs the word it ends on): the index of the
    WHERE, ON or HAVING the test whose first token is tokens[i] stands in, or
    -1 where it is not counted."""
    depth = case_skip = 0
    j = i - 1
    while j >= 0:
        tok = tokens[j]
        up = tok.upper()
        if case_skip:
            if up == "END":
                case_skip += 1
            elif up == "CASE":
                case_skip -= 1
        elif tok == ")":
            depth += 1
        elif tok == "(":
            if depth:
                depth -= 1
        elif depth:
            pass
        elif up == "END":
            case_skip = 1
        elif tok == ",":
            return -1
        elif up in _COUNTED:
            return j
        elif up in _REFUSED:
            return -1
        j -= 1
    return -1


def void_tested_aliases(txt, negated=False):
    """The aliases that hold a COUNTED `<alias>.invalidated_at IS NULL` (with
    negated=True: IS NOT NULL, an alias that COUNTS voided rows, such as the
    `voided_games` sub-select, and reads no row as played)."""
    tokens = _tokens(txt)
    tail = ("IS", "NOT", "NULL") if negated else ("IS", "NULL")
    got = set()
    for k in range(len(tokens) - 2 - len(tail)):
        if (tokens[k + 1] == "." and tokens[k + 2].lower() == "invalidated_at"
                and tuple(t.upper() for t in tokens[k + 3:k + 3 + len(tail)]) == tail
                and _counted_at(tokens, k)):
            got.add(tokens[k].lower())
    return got


def _py_code(seg):
    """An ORM statement's source lines with each Python comment cut: a `#`
    outside a quoted string, to the end of its line."""
    out = []
    for line in seg.split("\n"):
        quote, k = None, 0
        while k < len(line):
            ch = line[k]
            if quote:
                if ch == "\\":
                    k += 1
                elif ch == quote:
                    quote = None
            elif ch in "'\"":
                quote = ch
            elif ch == "#":
                line = line[:k]
                break
            k += 1
        out.append(line)
    return "\n".join(out)


def void_test_count(txt):
    """B: the void tests of one statement that stand in a counted clause (C3's
    rule, unchanged): `<alias>.invalidated_at IS NULL` with any alias, and
    `invalidated_at IS NULL` with none. For an ORM statement, its is-None
    tests on invalidated_at. A comment is never counted (C)."""
    if txt.startswith("ORM "):
        return len(_ORM_TEST_RE.findall(_py_code(txt[4:])))
    tokens = _tokens(txt)
    count = 0
    for k, tok in enumerate(tokens):
        if tok.lower() != "invalidated_at" or [t.upper() for t in tokens[k + 1:k + 3]] != ["IS", "NULL"]:
            continue
        first = k - 2 if k >= 2 and tokens[k - 1] == "." else k
        if _counted_at(tokens, first):
            count += 1
    return count


def watched_aliases(txt):
    """The alias of every FROM or JOIN of a watched table, read from the token
    half (_code): a JOIN inside a comment is no alias (choice (i))."""
    out = []
    for m in _ALIAS_RE.finditer(_code(txt)):
        alias = m.group(2)
        if not alias or alias.lower() in _NOT_ALIAS:
            alias = m.group(1)
        out.append(alias.lower())
    return out


# The board's statement filters its two ranked_series arms through the derived
# table `sub` (the gate keeps the arms whole): the alias the test reads for rs.
# No statement needs one now: the board tests rs in each arm.
VIA = {}


def holds_void_test(key, txt):
    """C2 in r4's form (amendment A's `filtered`): no read of a watched table
    is BARE, and at least one is TESTED by an aliased test (_walk). An ORM
    statement holds none, as before."""
    if txt.startswith("ORM "):
        return False
    return _filtered(_walk(key, txt))


# ---- r4: every read in its own scope (module docstring) ----

# F4: the aggregates a FILTER scope must account for: VC's set and the
# nineteen more. A name of the set followed by OVER counts too.
AGGREGATES = frozenset({
    "COUNT", "SUM", "AVG", "MIN", "MAX", "BOOL_AND", "BOOL_OR", "EVERY", "ARRAY_AGG",
    "STRING_AGG", "JSON_AGG", "JSONB_AGG", "JSON_OBJECT_AGG", "JSONB_OBJECT_AGG", "BIT_AND",
    "BIT_OR", "PERCENTILE_CONT", "PERCENTILE_DISC", "MODE", "STDDEV", "STDDEV_POP",
    "STDDEV_SAMP", "VARIANCE", "VAR_POP", "VAR_SAMP",
    "ANY_VALUE", "BIT_XOR", "XMLAGG", "RANGE_AGG", "RANGE_INTERSECT_AGG", "CORR", "COVAR_POP",
    "COVAR_SAMP", "REGR_AVGX", "REGR_AVGY", "REGR_COUNT", "REGR_INTERCEPT", "REGR_R2",
    "REGR_SLOPE", "REGR_SXX", "REGR_SXY", "REGR_SYY", "JSON_ARRAYAGG", "JSON_OBJECTAGG"})
_SET_OPS = frozenset({"UNION", "INTERSECT", "EXCEPT"})
# Words that stand before "(" and are not a call's name.
_NOT_CALLS = frozenset({"FILTER", "OVER", "GROUP", "WITHIN"})
_WORD_TOKEN = re.compile(r"[A-Za-z_]\w*$")

KEY_BOARD = ("backend/api/main.py", "get_leaderboard", "matches,ranked_series")

# F5: the aggregates of a FILTER scope that must see voided rows, by key: an
# anchor (a run of tokens found once among the key's statements, whose first
# token is the aggregate's name) and why.
# None now: the board's gate counts what the board shows (REVERSALS 5).
UNFILTERED = {}

# R6: the names whose untested scope must see voided rows, by key: (name, an
# anchor found once among the key's statements, reads r, tested s, why). The
# pair is compared at every run.
PARTLY = {
    ("backend/api/main.py", "_void_recount", "matches"): [
        (("m", "matches"), "(m.invalidated_at IS NULL) AS valid", 2, 1,
         "CTE r reads every game of the player with its flag valid in its select list, so the "
         "records' walk tells voided games from valid ones; CTE g holds the test"),
    ],
}


def _close_of(tokens, i):
    """The index of the ")" that closes the "(" at tokens[i], or None."""
    depth = 0
    for j in range(i, len(tokens)):
        if tokens[j] == "(":
            depth += 1
        elif tokens[j] == ")":
            depth -= 1
            if not depth:
                return j
    return None


def _scopes(tokens):
    """R1 and F2: (scope, parent, opener). scope[i] is token i's scope as (sid,
    arm). A scope opens at the top level (sid 0) and at every "(" whose next
    token is SELECT or WITH; that "(" and its ")" stand in the outer scope.
    UNION, INTERSECT or EXCEPT advances the arm of the scope that holds it.
    Plain parentheses, `FILTER (` and a function's "(" open none; "{}" holds
    nothing. parent[sid] is the (sid, arm) that holds its "(" (None for 0);
    opener[sid] is the index of its first token."""
    scope, parent, opener, arms = [], {0: None}, {0: 0}, {0: 0}
    stack, cur = [], 0
    for i, tok in enumerate(tokens):
        if tok == "(":
            scope.append((cur, arms[cur]))
            nxt = tokens[i + 1].upper() if i + 1 < len(tokens) else ""
            if nxt in ("SELECT", "WITH"):
                sid = len(parent)
                parent[sid], opener[sid], arms[sid] = (cur, arms[cur]), i + 1, 0
                stack.append((True, cur))
                cur = sid
            else:
                stack.append((False, cur))
            continue
        if tok == ")" and stack:
            opened, outer = stack.pop()
            if opened:
                cur = outer
        elif tok.upper() in _SET_OPS:
            arms[cur] += 1
        scope.append((cur, arms[cur]))
    return scope, parent, opener


def _reads(tokens, scope):
    """R1 and F6: every FROM or JOIN of a watched table, as a dict: i (its table
    token), alias (watched_aliases' rule over tokens: the table's own name
    where none stands), table and scope."""
    out = []
    for i in range(len(tokens) - 1):
        if tokens[i].upper() not in ("FROM", "JOIN") or tokens[i + 1].lower() not in WATCH:
            continue
        table = tokens[i + 1].lower()
        k = i + 2
        if k + 1 < len(tokens) and tokens[k].upper() == "AS" and _WORD_TOKEN.match(tokens[k + 1]):
            k += 1
        alias = tokens[k] if k < len(tokens) and _WORD_TOKEN.match(tokens[k]) else ""
        if not alias or alias.lower() in _NOT_ALIAS:
            alias = table
        out.append({"i": i + 1, "alias": alias.lower(), "table": table, "scope": scope[i + 1]})
    return out


def _tests(tokens, scope):
    """R2, R3 and amendment A: every COUNTED test (C3's walk, unchanged), as a
    dict: i (its first token), alias (None where none stands), null (True for
    IS NULL, False for IS NOT NULL), kind ("filter" where WHERE stands right
    after `FILTER (`, else "row"), clause (the index of its clause word) and
    scope (its first token's)."""
    out = []
    for k, tok in enumerate(tokens):
        if tok.lower() != "invalidated_at":
            continue
        tail = [t.upper() for t in tokens[k + 1:k + 4]]
        if tail[:2] == ["IS", "NULL"]:
            null = True
        elif tail == ["IS", "NOT", "NULL"]:
            null = False
        else:
            continue
        aliased = k >= 2 and tokens[k - 1] == "."
        first = k - 2 if aliased else k
        c = _clause_at(tokens, first)
        if c < 0:
            continue
        kind = ("filter" if tokens[c].upper() == "WHERE" and c >= 2 and tokens[c - 1] == "("
                and tokens[c - 2].upper() == "FILTER" else "row")
        out.append({"i": first, "alias": tokens[k - 2].lower() if aliased else None, "null": null,
                    "kind": kind, "clause": c, "scope": scope[first]})
    return out


def _aggs(tokens, scope):
    """F4: every call that is an aggregate of the set, carries a FILTER or is
    followed by OVER, as a dict: i (its name's token), name, scope, inset,
    filter (the index of the token right after its `FILTER (`, or None) and
    over. WITHIN GROUP ( ... ) may stand between the call and its FILTER."""
    out, n = [], len(tokens)
    for i in range(n - 1):
        tok = tokens[i]
        if tokens[i + 1] != "(" or not _WORD_TOKEN.match(tok) or tok.upper() in _NOT_CALLS:
            continue
        if i and tokens[i - 1] == ".":
            continue
        j = _close_of(tokens, i + 1)
        if j is None:
            continue
        j += 1
        if (j + 2 < n and tokens[j].upper() == "WITHIN" and tokens[j + 1].upper() == "GROUP"
                and tokens[j + 2] == "("):
            g = _close_of(tokens, j + 2)
            if g is None:
                continue
            j = g + 1
        where = None
        if j + 1 < n and tokens[j].upper() == "FILTER" and tokens[j + 1] == "(":
            where = j + 2
            f = _close_of(tokens, j + 1)
            j = n if f is None else f + 1
        over = j < n and tokens[j].upper() == "OVER"
        inset = tok.upper() in AGGREGATES
        if inset or where is not None or over:
            out.append({"i": i, "name": tok.upper(), "scope": scope[i], "inset": inset,
                        "filter": where, "over": over})
    return out


def _runs(tokens, piece):
    """The indexes where the token list `piece` starts, contiguous, in `tokens`."""
    m = len(piece)
    return [k for k in range(len(tokens) - m + 1) if tokens[k:k + m] == piece] if m else []


def _walk(key, txt):
    """One statement read scope by scope (r4): its tokens, scopes, reads (each
    with its state, how it is tested and by which test), tests, aggregates,
    pins (the first token of every UNFILTERED anchor of its key that stands
    in it) and the scopes that hold a filter test."""
    tokens = _tokens(txt)
    scope, parent, opener = _scopes(tokens)
    reads, tests, aggs = _reads(tokens, scope), _tests(tokens, scope), _aggs(tokens, scope)
    pins = set()
    for anchor, _why in UNFILTERED.get(key, []):
        pins.update(_runs(tokens, _tokens(anchor)))

    def accounted(alias, sc):
        """R3: every aggregate of the set in scope sc carries a FILTER that
        holds an IS NULL test on `alias`, or is pinned."""
        return all(g["i"] in pins or (g["filter"] is not None and any(
            t["clause"] == g["filter"] and t["null"] and t["alias"] == alias for t in tests))
            for g in aggs if g["inset"] and g["scope"] == sc)

    def tested(alias, sc):
        """R2, then R3: (how, test) for `alias` in scope sc, or (None, None)."""
        for t in tests:
            if t["null"] and t["alias"] == alias and t["scope"] == sc:
                if t["kind"] == "row":
                    return "row", t
                if accounted(alias, sc):
                    return "filter", t
        return None, None

    via = VIA.get(key, {})
    for r in reads:
        a, sc = r["alias"], r["scope"]
        how, t = tested(a, sc)
        if how is None and a in via and parent.get(sc[0]) is not None:
            how, t = tested(via[a], parent[sc[0]])
            how = ("via " + via[a]) if how else None
        if how is None and sum(1 for x in reads if x["scope"] == sc) == 1:
            t = next((x for x in tests if x["null"] and x["alias"] is None and x["scope"] == sc
                      and (x["kind"] == "row" or accounted(None, sc))), None)
            how = "no alias" if t else None
        voided = [x for x in tests if x["alias"] == a and x["scope"] == sc and not x["null"]]
        if how:
            r["state"], r["how"], r["test"] = "TESTED", how, t
        elif voided and not any(x["alias"] == a and x["scope"] == sc and x["null"] for x in tests):
            r["state"], r["how"], r["test"] = "COUNTS VOIDED", "", voided[0]
        else:
            r["state"], r["how"], r["test"] = "BARE", "", None
    return {"tokens": tokens, "scope": scope, "parent": parent, "opener": opener, "reads": reads,
            "tests": tests, "aggs": aggs, "pins": pins,
            "filter_scopes": {t["scope"] for t in tests if t["kind"] == "filter"}}


def _aliased(r):
    return r["state"] == "TESTED" and r["how"] != "no alias"


def _filtered(w):
    """Amendment A's `filtered` (SAP-IN): no read is BARE (a read credited only
    by a test with no alias counts as BARE here, R5), and at least one read is
    TESTED by an aliased test (R4)."""
    reads = w["reads"]
    return (bool(reads) and all(_aliased(r) or r["state"] == "COUNTS VOIDED" for r in reads)
            and any(_aliased(r) for r in reads))


def _names(w):
    """{(alias, table): [its reads, in order]}."""
    out = {}
    for r in w["reads"]:
        out.setdefault((r["alias"], r["table"]), []).append(r)
    return out


def _seen(w):
    """Amendment A's `seen` (ALREADY-FILTERED): at least one name with a TESTED
    read (R5's credit counted) and no BARE read."""
    return any(any(r["state"] == "TESTED" for r in rs) and not any(r["state"] == "BARE" for r in rs)
               for rs in _names(w).values())


def _pair(reads):
    """F6 and amendment A: (r, s) for one name: its reads less the ones that
    count voided rows, and the TESTED among them."""
    kept = [r for r in reads if r["state"] != "COUNTS VOIDED"]
    return len(kept), sum(1 for r in kept if r["state"] == "TESTED")


def _name_str(name):
    return "(%s, %s)" % name


def scope_findings(by_key):
    """r4's refusals, one line each: FILTER OUTSIDE THE SET; WINDOW IN A FILTER
    SCOPE (unless UNFILTERED pins the call); PARTLY TESTED (unless a PARTLY
    entry lifts it: its anchor found once among the key's statements, and the
    name's pair in that statement equal to the entry's); PARTLY LISTED (an
    entry whose anchor is not found once, or whose pair differs); UNFILTERED
    (an anchor not found once, or not on an unfiltered aggregate of a FILTER
    scope). A key UNFILTERED names that the scan lacks reads "found 0 times",
    as ANCHORS do."""
    out = []
    for key, d in sorted(by_key.items()):
        ks = key_str(key)
        texts = [t for t in d["texts"] if not t.startswith("ORM ")]
        lifted = set()
        for name, anchor, r, s, _why in PARTLY.get(key, []):
            piece = _tokens(anchor)
            counts = [_count_run(_tokens(t), piece) for t in texts]
            if sum(counts) != 1:
                out.append("PARTLY LISTED %s | %s | %s: found %d times" % (ks, _name_str(name), anchor, sum(counts)))
                continue
            txt = texts[[c > 0 for c in counts].index(True)]
            got = _pair(_names(_walk(key, txt)).get(name, []))
            if got != (r, s):
                out.append("PARTLY LISTED %s | %s: reads %d | tested %d, listed reads %d | tested %d"
                           % (ks, _name_str(name), got[0], got[1], r, s))
                continue
            lifted.add((txt, name))
        for txt in texts:
            w = _walk(key, txt)
            for g in w["aggs"]:
                if g["filter"] is not None and not g["inset"]:
                    out.append("FILTER OUTSIDE THE SET %s | %s" % (ks, g["name"]))
                if (g["over"] and not g["inset"] and g["scope"] in w["filter_scopes"]
                        and g["i"] not in w["pins"]):
                    out.append("WINDOW IN A FILTER SCOPE %s | %s" % (ks, g["name"]))
            for name, rs in sorted(_names(w).items()):
                r, s = _pair(rs)
                if 0 < s < r and (txt, name) not in lifted:
                    out.append("PARTLY TESTED %s | %s | reads %d | tested %d" % (ks, _name_str(name), r, s))
    for key, pins in sorted(UNFILTERED.items()):
        ks = key_str(key)
        texts = [t for t in by_key.get(key, {}).get("texts", []) if not t.startswith("ORM ")]
        for anchor, _why in pins:
            piece = _tokens(anchor)
            counts = [_count_run(_tokens(t), piece) for t in texts]
            if sum(counts) != 1:
                out.append("UNFILTERED %s | %s: found %d times" % (ks, anchor, sum(counts)))
                continue
            w = _walk(key, texts[[c > 0 for c in counts].index(True)])
            at = _runs(w["tokens"], piece)[0]
            if not [g for g in w["aggs"] if g["i"] == at and (g["inset"] or g["over"])
                    and g["filter"] is None and g["scope"] in w["filter_scopes"]]:
                out.append("UNFILTERED %s | %s: not an unfiltered aggregate of a FILTER scope" % (ks, anchor))
    return out


def _completed(txt):
    """r3: does the
    statement test status = 'completed'? A walk of its tokens for `status`,
    `=` and the literal 'completed', so a comment is never read and no joined
    text is matched. An ORM statement reads its Python lines with each comment
    cut. That ORM half reads the SQL spelling only, as before (`status`, one
    `=` and 'completed' in single quotes, _COMPLETED_RE): a Python `==` test,
    or a "completed" in double quotes, is not read: the ORM
    residual."""
    if txt.startswith("ORM "):
        return bool(_COMPLETED_RE.search(_py_code(txt[4:])))
    tokens = _tokens(txt)
    return any(tokens[k].lower() == "status" and tokens[k + 1:k + 3] == ["=", "'completed'"]
               for k in range(len(tokens)))


def measure(statements):
    """{key: {"n", "filtered", "completed", "tests", "seen", "texts"}}. `tests`
    sums the counted void tests of the key's statements (frozen). r4:
    `filtered` and `seen` count the statements that pass amendment A's
    readings (_filtered, _seen; `seen` is the refusal's number, not frozen).
    An ORM statement is never `filtered` and is `seen` when it holds a test,
    as before."""
    by_key = {}
    for key, txt in statements:
        d = by_key.setdefault(key, {"n": 0, "filtered": 0, "completed": 0, "tests": 0, "seen": 0,
                                    "texts": []})
        count = void_test_count(txt)
        if txt.startswith("ORM "):
            filtered, seen = False, count > 0
        else:
            w = _walk(key, txt)
            filtered, seen = _filtered(w), _seen(w)
        d["n"] += 1
        d["filtered"] += 1 if filtered else 0
        d["completed"] += 1 if _completed(txt) else 0
        d["tests"] += count
        d["seen"] += 1 if seen else 0
        d["texts"].append(txt)
    return by_key


def _count_run(tokens, piece):
    """How many times the token list `piece` stands, contiguous, in `tokens`."""
    m = len(piece)
    return sum(1 for k in range(len(tokens) - m + 1) if tokens[k:k + m] == piece) if m else 0


def anchor_findings(by_key):
    """[(key, kind, anchor, problem)] for every anchor that is missing, doubled,
    or on a statement that holds a counted void test (GATE; amendment B: any
    test void_test_count counts, any name, any scope, with or without an
    alias) or lacks the 'completed' status test (2V2-STATUS). r3: an anchor is
    a run of tokens (the anchor and the statement both read by _lex), so a
    comment neither holds nor breaks it, and a literal is matched whole, as a
    literal."""
    bad = []
    for key, anchors in ANCHORS.items():
        texts = by_key.get(key, {}).get("texts", [])
        for kind, anchor in anchors:
            piece = _tokens(anchor)
            counts = [_count_run(_tokens(t), piece) for t in texts]
            hits = [t for t, c in zip(texts, counts) if c]
            total = sum(counts)
            if total != 1:
                bad.append((key, kind, anchor, "found %d times" % total))
                continue
            t = hits[0]
            if kind == "GATE" and void_test_count(t) > 0:
                bad.append((key, kind, anchor, "the gate holds a counted void test"))
            if kind == "2V2-STATUS" and not _completed(t):
                bad.append((key, kind, anchor, "no 'completed' status test"))
    return bad


def function_source(src, name):
    """The source of the top-level function `name`: its def line (at column 0)
    to the line before the next statement at column 0. None unless the def is
    found exactly once."""
    lines = src.split("\n")
    head = re.compile(r"(?:async\s+)?def\s+%s\s*\(" % re.escape(name))
    starts = [i for i, ln in enumerate(lines) if head.match(ln)]
    if len(starts) != 1:
        return None
    end = starts[0] + 1
    while end < len(lines) and not re.match(r"[A-Za-z_@]", lines[end]):
        end += 1
    return "\n".join(lines[starts[0]:end])


def named_findings(overrides=None):
    """[(key, problem)] for every NAMED text that is not found exactly once in
    its function. `overrides` maps a relative path to a source text (mutants)."""
    overrides = overrides or {}
    bad = []
    for key, (path, fn, text) in sorted(NAMED.items()):
        src = overrides.get(path)
        if src is None:
            with open(os.path.join(REPO, path), encoding="utf-8") as fh:
                src = fh.read()
        body = function_source(src, fn)
        if body is None:
            bad.append((key, "function %s not found once" % fn))
            continue
        total = _norm(body).count(_norm(text))
        if total != 1:
            bad.append((key, "found %d times in %s" % (total, fn)))
    return bad


def read_classes():
    out = {}
    with open(CLASSES, encoding="utf-8") as fh:
        for ln in fh:
            if ln.strip():
                f, fn, tabs, cls = ln.rstrip("\n").split("\t")
                out[(f, fn, tabs)] = cls
    return out


def sap_in_count(cls):
    m = re.search(r"SAP-IN (\d+)", cls)
    return int(m.group(1)) if m else 0


def af_count(cls):
    m = re.search(r"ALREADY-FILTERED (\d+)", cls)
    return int(m.group(1)) if m else 0


def filter_not_seen(by_key, classes):
    """B: one line for every classed key
    whose statements that hold at least one counted void test (`seen`) are
    fewer than its class's ALREADY-FILTERED count, unless NAMED names it. The
    count is of statements, not of tests: a statement with two tests does not
    stand in for a sibling with none."""
    out = []
    for key, d in sorted(by_key.items()):
        cls = classes.get(key)
        if cls is None or key in NAMED:
            continue
        if d["seen"] < af_count(cls):
            out.append("FILTER NOT SEEN %s: statements with a test %d, ALREADY-FILTERED %d"
                       % (key_str(key), d["seen"], af_count(cls)))
    return out


def quoting_refusals(by_key):
    """r1: the reader knows a quoting form
    or refuses it. One line for every statement that holds a dollar-quoted
    body, which the reader does not read: its md5 and the head of its text.
    The scan also refuses its string expression, at its file:line
    (quoting_lines)."""
    out = []
    for key, d in sorted(by_key.items()):
        for txt in d["texts"]:
            if _dollar_bodies(txt):
                out.append("DOLLAR QUOTE %s: %s %s" % (
                    key_str(key), hashlib.md5(txt.encode("utf-8")).hexdigest()[:8], _norm(txt)[:60]))
    return out


def quoting_lines(where, fn, txt):
    """The scan refuses every string
    expression that passes its raw filter (`select` and a watched name, as
    scan_source asks) and holds a dollar-quoted body (_dollar_bodies), or a
    double-quoted name whose text, each "" read as one quote, is a watched
    table's name exactly, whether or not the rest is a statement. A quoted
    name hides its table from the FROM or JOIN read (_TAB_RE), so no key
    would hold it. One line each, at the expression's file:line (`where`),
    with its function and the head of its text; refusals() holds them, so the
    freeze refuses on them and --diff prints them. The kinds are
    DOLLAR and QUOTED NAME."""
    head = _norm(txt)[:60]
    out = []
    if _dollar_bodies(txt):
        out.append("DOLLAR QUOTE AT %s | %s: %s" % (where, fn, head))
    names = set(t for t in _tokens(txt) if len(t) > 1 and t[0] == '"' and t[-1] == '"'
                and t[1:-1].replace('""', '"') in WATCH)
    for name in sorted(names):
        out.append("QUOTED NAME AT %s | %s | %s: %s" % (where, fn, name, head))
    return out


def no_select_lines(path, found):
    """The scan refuses a string that names a
    watched table after FROM or JOIN in its token half (_TAB_RE on _code) and
    holds no SELECT token, unless NO_SELECT lists it by (file, owner, the text
    with whitespace collapsed, or "md5 " and that text's md5). `found` holds one file's such strings, as
    (line, owner, tables, text). One line for every string no entry lists, at
    its file:line (NO SELECT AT). One line for every entry of this file whose
    strings stand more or fewer times than listed (NO SELECT LISTED): a copy
    of a listed text refuses, and so does an entry whose text is gone."""
    out, at = [], {}
    for line, fn, tabs, txt in found:
        key = (path, fn, _norm(txt))
        if key not in NO_SELECT:   # a long text is listed by its md5
            key = (path, fn, "md5 " + hashlib.md5(_norm(txt).encode("utf-8")).hexdigest())
        if key in NO_SELECT:
            at.setdefault(key, []).append(line)
        else:
            out.append("NO SELECT AT %s:%d | %s | %s: %s" % (path, line, fn, tabs, _norm(txt)[:60]))
    for key, (count, _why) in sorted(NO_SELECT.items()):
        got = at.get(key, [])
        if key[0] == path and len(got) != count:
            out.append("NO SELECT LISTED %s | %s: found %d (lines %s), listed %d: %s" % (
                path, key[1], len(got), ",".join(str(n) for n in got) or "none", count, key[2][:60]))
    return out


def source_refusals(path, src):
    """The scan's own lines (quoting_lines, no_select_lines) for one file's
    source: scan_source's walk, with a list as `refused`."""
    refused = []
    scan_source(path, src, refused)
    return refused


def refusals(by_key, classes, refused=()):
    """Every line on which the freeze refuses (exit 2, nothing written); --diff
    prints the same lines as WOULD REFUSE. `refused` is the scan's own lines
    (quoting_lines, no_select_lines), from the walk that gave by_key's
    statements."""
    problems = []
    for key in sorted(by_key):
        if key not in classes:
            problems.append("UNCLASSED %s" % key_str(key))
        elif by_key[key]["filtered"] < sap_in_count(classes[key]):
            problems.append("IN WITHOUT THE VOID TEST %s" % key_str(key))
    problems += filter_not_seen(by_key, classes)
    problems += quoting_refusals(by_key)
    problems += scope_findings(by_key)
    problems += list(refused)
    problems += ["CLASSED BUT ABSENT %s" % key_str(k) for k in sorted(classes) if k not in by_key]
    problems += ["ANCHOR %s %s: %s" % (key_str(k), kind, why) for k, kind, _a, why in anchor_findings(by_key)]
    problems += ["NAMED %s: %s" % (key_str(k), why) for k, why in named_findings()]
    return problems


def key_str(key):
    return " | ".join(key)


def freeze():
    refused = []
    by_key = measure(scan_tree(refused=refused))
    classes = read_classes()
    problems = refusals(by_key, classes, refused)
    if problems:
        for p in problems:
            print(p)
        return 2
    doc = {key_str(k): {"n": d["n"], "filtered": d["filtered"], "completed": d["completed"],
                        "tests": d["tests"], "classes": classes[k]} for k, d in sorted(by_key.items())}
    with open(FROZEN, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print("frozen keys %d, statements %d, tests %d" % (
        len(doc), sum(d["n"] for d in doc.values()), sum(d["tests"] for d in doc.values())))
    return 0


def _comment_tests(txt):
    """The void tests that stand inside a comment of one statement, by alias
    ('' for a test with no alias); for an ORM statement, one '' per is-None
    test inside a Python comment."""
    if txt.startswith("ORM "):
        cut = len(_ORM_TEST_RE.findall(txt[4:])) - len(_ORM_TEST_RE.findall(_py_code(txt[4:])))
        return [""] * cut
    return [(m.group(1) or "").lower() for c in _lex(txt)[1] for m in _VOID_IN_COMMENT_RE.finditer(c)]


def _outside_tests(txt):
    """IN A COMMENT's twin: the aliases ('' for none) of the void tests counted
    outside the comments, by void_test_count's own walk."""
    tokens = _tokens(txt)
    out = set()
    for k, tok in enumerate(tokens):
        if tok.lower() != "invalidated_at" or [t.upper() for t in tokens[k + 1:k + 3]] != ["IS", "NULL"]:
            continue
        aliased = k >= 2 and tokens[k - 1] == "."
        if _counted_at(tokens, k - 2 if aliased else k):
            out.add(tokens[k - 2].lower() if aliased else "")
    return out


def _statement_line(txt):
    """One line on one statement for --diff: its md5, the head of its text, and
    what its comments hold (C's why)."""
    head = _norm(txt)[:60]
    md5 = hashlib.md5(txt.encode("utf-8")).hexdigest()[:8]
    if txt.startswith("ORM "):
        return "%s ORM, tests %d, tests in comments %s: %s" % (
            md5, void_test_count(txt), sorted(_comment_tests(txt)), head)
    _tok, comments = _lex(txt)
    return ("%s tested %s, tests %d, comments %d, apostrophes in comments %d, tests in comments %s: %s"
            % (md5, sorted(void_tested_aliases(txt)), void_test_count(txt), len(comments),
               sum(c.count("'") for c in comments), sorted(_comment_tests(txt)), head))


def diff():
    """Before a freeze: every key whose numbers move against the frozen record,
    each of its statements with C's why; every statement that holds a void
    test inside a comment (IN A COMMENT), moved or not, with "twin NO" when a
    test inside a comment has no counted test of the same alias (or of none)
    outside them; every line the freeze would refuse on (refusals()); and the
    keys whose `filtered` stands below their class's ALREADY-FILTERED and
    SAP-IN statements, with their `tests` and `seen` (B's guard). Writes
    nothing; exit 3 when a key's `filtered` goes down, else 0."""
    with open(FROZEN, encoding="utf-8") as fh:
        frozen = json.load(fh)
    refused = []
    by_key = measure(scan_tree(refused=refused))
    classes = read_classes()
    moved = down = 0
    for key, d in sorted(by_key.items()):
        ks = key_str(key)
        f = frozen.get(ks)
        if f is None:
            print("NEW %s: n %d, filtered %d, completed %d, tests %d"
                  % (ks, d["n"], d["filtered"], d["completed"], d["tests"]))
            continue
        moves = ["%s %d -> %d" % (fld, f[fld], d[fld]) for fld in ("n", "filtered", "completed")
                 if f[fld] != d[fld]]
        if "tests" in f and f["tests"] != d["tests"]:
            moves.append("tests %d -> %d" % (f["tests"], d["tests"]))
        if not moves:
            continue
        moved += 1
        is_down = d["filtered"] < f["filtered"]
        down += 1 if is_down else 0
        print("MOVED %s: %s%s" % (ks, "; ".join(moves), " FILTERED DOWN" if is_down else ""))
        for txt in d["texts"]:
            print("   " + _statement_line(txt))
    for ks in sorted(set(frozen) - {key_str(k) for k in by_key}):
        print("GONE %s" % ks)
    commented = untwinned = 0
    for key, d in sorted(by_key.items()):
        for txt in d["texts"]:
            in_comments = _comment_tests(txt)
            if not in_comments:
                continue
            commented += 1
            if txt.startswith("ORM "):
                twin = void_test_count(txt) > 0
            else:
                outside = _outside_tests(txt)
                twin = all(a in outside for a in in_comments)
            untwinned += 0 if twin else 1
            print("IN A COMMENT %s: twin %s: %s" % (key_str(key), "yes" if twin else "NO", _statement_line(txt)))
    for p in refusals(by_key, classes, refused):
        print("WOULD REFUSE: " + p)
    below = 0
    for key, d in sorted(by_key.items()):
        cls = classes.get(key, "")
        want = min(af_count(cls) + sap_in_count(cls), d["n"])
        if d["filtered"] < want:
            below += 1
            print("A %s | n %d | filtered %d | tests %d | seen %d | %s%s"
                  % (key_str(key), d["n"], d["filtered"], d["tests"], d["seen"], cls,
                     " | NAMED" if key in NAMED else ""))
    print("keys %d, statements %d, moved %d, filtered down %d, in a comment %d, no twin %d, A keys %d, tests %d"
          % (len(by_key), sum(d["n"] for d in by_key.values()), moved, down, commented, untwinned, below,
             sum(d["tests"] for d in by_key.values())))
    return 3 if down else 0


def _line_starts(src):
    starts, k = [0], src.find("\n")
    while k >= 0:
        starts.append(k + 1)
        k = src.find("\n", k + 1)
    return starts


def _positions(src, starts, first, last, tokens):
    """F1, for A1's lines only (no verdict reads it): each token's source line,
    searched forward through the node's lines (first to last) from the last
    token found; None where it is not found there, and for a placeholder's
    braces."""
    cur = starts[first - 1]
    end = starts[last] if last < len(starts) else len(src)
    out = []
    for tok in tokens:
        k = -1 if tok in ("{", "}") else src.find(tok, cur, end)
        if k < 0:
            out.append(None)
            continue
        out.append(bisect.bisect_right(starts, k))
        cur = k + len(tok)
    return out


def _scope_head(w, sc):
    """The index of a scope's SELECT (or WITH): the first such token of that
    scope and arm, else the scope's first token."""
    for k, at in enumerate(w["scope"]):
        if at == sc and w["tokens"][k].upper() in ("SELECT", "WITH"):
            return k
    return w["opener"][sc[0]]


def reads_lines():
    """A1 (F1): one line per read of every statement of backend/api: the
    statement's file:line, its function, the name, the read's line, its
    scope (its SELECT's line and arm), its state (TESTED by row, by filter, by
    via <alias> or by no alias; COUNTS VOIDED; BARE), the test's line, and
    whether the read's line holds its token. One line per ORM statement."""
    out = []
    for name in sorted(os.listdir(API_DIR)):
        if not name.endswith(".py"):
            continue
        rel = "backend/api/" + name
        with open(os.path.join(API_DIR, name), encoding="utf-8") as fh:
            src = fh.read()
        where = []
        statements = scan_source(rel, src, where=where)
        starts = _line_starts(src)
        for (key, txt), (first, last) in zip(statements, where):
            if txt.startswith("ORM "):
                out.append("ORM %s:%d | %s | %s | tests %d" % (rel, first, key[1], key[2], void_test_count(txt)))
                continue
            w = _walk(key, txt)
            pos = _positions(src, starts, first, last, w["tokens"])
            for r in w["reads"]:
                t = r["test"]
                out.append("READ %s:%d | %s | %s | read line %s | scope line %s arm %d | %s | test line %s"
                           " | line holds its token: %s" % (
                               rel, first, key[1], _name_str((r["alias"], r["table"])),
                               pos[r["i"]] or "?", pos[_scope_head(w, r["scope"])] or "?", r["scope"][1],
                               r["state"] + (" by " + r["how"] if r["how"] else ""),
                               (pos[t["i"]] or "?") if t else "-", "yes" if pos[r["i"]] else "NO"))
    return out


def reads():
    lines = reads_lines()
    for ln in lines:
        print(ln)
    states = [ln.split(" | ")[5] for ln in lines if ln.startswith("READ ")]
    print("reads %d: tested %d, counts voided %d, bare %d; orm statements %d" % (
        len(states), sum(1 for s in states if s.startswith("TESTED")),
        states.count("COUNTS VOIDED"), states.count("BARE"),
        sum(1 for ln in lines if ln.startswith("ORM "))))
    return 0


if __name__ == "__main__":
    if "--freeze" in sys.argv:
        sys.exit(freeze())
    if "--diff" in sys.argv:
        sys.exit(diff())
    if "--reads" in sys.argv:
        sys.exit(reads())
    print(__doc__)
