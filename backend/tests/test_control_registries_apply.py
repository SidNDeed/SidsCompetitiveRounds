"""Every plant of nine control registries, applied in memory.

A control registry plants a known defect (a MUTANT) and an inert edit at the
same site (a TWIN) in a copy of the source, by exact text replacements. Each
replacement states how often its old text stands. When the code moves on, an
old text can stand no more and the plant can no longer be made: the row is
stale. Each runner refuses such a row, but only when it is run by hand.
test_srv_registry_seat.test_srv_registry_census checks srv_stage_controls
and the match-hold runner on every full run; this file checks the other nine:
rdm_controls, cf_controls_rows (run by cf_controls), cf_controls_client,
rj_triage_controls, ticket_redaction_controls, janitor_selftest_controls,
discord_collection_controls, bug391_mutation_controls and mutation_runner.
Two plants of mutation_runner stay out: they edit notes that are not part of
this tree. A plant whose edits leave a file as it was is refused too: it
plants nothing, whatever its old text says.

Static: no database, no process, no copy of the tree. Each source file is
read once, as bytes decoded as UTF-8 (line ends kept). Each plant's edits are
applied to strings in memory by the registry's own rule for line ends and
for the order of edits (the rules are named at each registry below), and
each old text must stand exactly as often as the edit says.

Each edited .py file must still parse. main.py is about 94,000 lines and one
ast.parse of it takes seconds; with several hundred plants on it, a whole
parse per plant would take far longer than the test may. So the base file is
parsed once, for the start of each top-level statement, and per plant only
the changed parts are parsed: each runs from the last statement start before
a character that differs to the next line start where a later statement of
the base stands again. What lies between two parts is whole statements of the
base, which parse. Whole statements that parse each also parse one after the
other, so the edited file parses when every part does. When a part does not,
the whole edited file is parsed, and that decides.

The registries are imported by module name, as cf_controls imports
cf_controls_rows and srv_stage_controls imports rdm_controls. Importing them
reads source files (cf_controls_client derives its client edits from the
tree at import) and writes nothing. cf edits on "@pin/main.py" and
"@pre/main.py" target main.py at a fixed commit, which cf_controls reads by
git show; a fixed commit's text cannot move, so those edits are counted and
not applied.

A failure names the registry, the row, the kind, the file and both counts.
"""

import ast
import bisect
import json
import os
import sys
import time
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import bug391_mutation_controls  # noqa: E402
import cf_controls  # noqa: E402  (imports cf_controls_rows, which imports cf_controls_client)
import cf_controls_client  # noqa: E402
import cf_controls_rows  # noqa: E402
import discord_collection_controls  # noqa: E402
import janitor_selftest_controls  # noqa: E402
import mutation_runner  # noqa: E402
import rdm_controls  # noqa: E402
import rj_triage_controls  # noqa: E402
import ticket_redaction_controls  # noqa: E402

_TEXT = {}      # repository-relative path -> the file's text
_BOUNDS = {}    # repository-relative path -> sorted top-level statement start offsets
_SPANS = {}     # repository-relative path -> {name: (start, end) of its one definition, None when it has more}


def _source(rel):
    if rel not in _TEXT:
        _TEXT[rel] = (ROOT / rel).read_bytes().decode("utf-8")
    return _TEXT[rel]


# -- the plants of each registry, as (row, kind, edits) with 4-tuple edits -----

def _rdm_plants():
    """rdm_controls.ROWS: each row's "mutant" and "twin" (the twin is built at
    import by _site_twin)."""
    for r in rdm_controls.ROWS:
        for kind in ("mutant", "twin"):
            yield r["row"], kind, list(r[kind])


def _cf_plants(client):
    """cf_controls_rows.ROWS, as cf_controls.cmd_check walks them: every
    mutant, the twin when there is one, and every class control. The client
    rows are the ones cf_controls_client registered (extra == its XT)."""
    for r in cf_controls_rows.ROWS:
        if (tuple(r.get("extra") or ()) == tuple(cf_controls_client.XT)) != client:
            continue
        members = ([("mutant", m) for m in r["mutants"]]
                   + ([("twin", r["twin"])] if r["twin"] else [])
                   + [("class", m) for m in r.get("classes", ())])
        for kind, m in members:
            yield r["row"], "%s %s" % (kind, m["id"]), list(m["edits"])


def _plan_plants(plants):
    """rj_triage_controls.P and ticket_redaction_controls.PLANTS: 3-tuple
    edits, each old text exactly once. The row is the plant's control."""
    for p in plants:
        yield p.control, "%s %s" % (p.kind, p.name), [(rel, old, new, 1) for rel, old, new in p.edits]


def _janitor_plants():
    """janitor_selftest_controls.PLANTS: one edit each, its old text exactly
    once (run and --sites both count through _site)."""
    for p in janitor_selftest_controls.PLANTS:
        yield p["name"], "red" if p["red"] else "inert", [(p["file"], p["old"], p["new"], 1)]


def _mutation_runner_plants():
    """mutation_runner.PLANTS on a file of this tree (target "wt:<path>"): the
    old text exactly once. The plants on the notes (target "notes:") take
    their texts from a file outside the tree and are left out."""
    for p in mutation_runner.PLANTS:
        place, _, rel = p.target.partition(":")
        if place == "wt":
            yield p.name, p.kind, [(rel, p.old, p.new, 1)]


def _bug391_plants():
    """bug391_mutation_controls.MUTATIONS as apply_all reads them: an edit is
    (key, old, new), or (old, new) for main.py; the old text stands at least
    once (want None) and is replaced wherever it stands."""
    rels = {key: path.resolve().relative_to(ROOT).as_posix()
            for key, path in bug391_mutation_controls.FILES.items()}
    for label, _, edits, red in bug391_mutation_controls.MUTATIONS:
        kind = "inert" if red == [bug391_mutation_controls.ALL_GREEN] else "red"
        yield label, kind, [(rels[e[0] if len(e) == 3 else "main"], e[-2], e[-1], None) for e in edits]


def _discord_plants():
    """discord_collection_controls.ROWS: each edit is bounded to the span of
    one named definition, its old text exactly once inside it. The fourth
    place of an edit holds that name; _apply_in_span reads it."""
    for v in discord_collection_controls.ROWS:
        yield (v["row"], discord_collection_controls.variant_id(v),
               [(e["path"], e["old"], e["new"], e["span"]) for e in v["edits"]])


# -- the registries' rules for line ends and the order of edits ----------------

def _normalized(text, old, new):
    """rdm_controls.apply_edits and cf_controls.apply_edits: both sides read in
    the line ends of the text being edited, idempotently. The four registries
    added last are written with LF alone, and this reads them in the file's
    line ends as their runners do (bug391's reads the file as it is, so it
    finds its texts in an LF checkout only)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    return (old.replace("\r\n", "\n").replace("\n", nl),
            new.replace("\r\n", "\n").replace("\n", nl))


def _rendered(original, old, new):
    """rj_triage_controls.render and ticket_redaction_controls.render: LF
    written as CRLF when the file as read holds CRLF."""
    if "\r\n" in original:
        return old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    return old, new


RULES = {
    # Edits in order, each on the text the earlier edits left; replace all.
    "in order, normalized": ("sequential", _normalized, None),
    # rj_triage_controls.plan: in order, each on the text the earlier edits
    # left; CRLF decided by the original file; replace once.
    "in order, rendered": ("sequential", _rendered, 1),
    # ticket_redaction_controls.plan: each edit on the untouched file; replace once.
    "each on the file, rendered": ("independent", _rendered, 1),
    # discord_collection_controls.apply_edit: in order, inside a named span;
    # _apply_in_span does it, and the two other places are not read.
    "in order, in its span": ("span", _normalized, 1),
}


def _apply(rule, plant, frozen, tally):
    """(edited texts by path, problems) for one plant under one rule."""
    order, line_ends, limit = RULES[rule]
    row, kind, edits = plant
    texts, problems, results = {}, [], []
    for rel, old, new, want in edits:
        if rel in frozen:
            tally["frozen"] += 1
            continue
        try:
            original = _source(rel)
        except (OSError, UnicodeDecodeError) as error:
            problems.append(("MISSING", row, kind, rel, repr(error)))
            break
        current = texts.get(rel, original) if order == "sequential" else original
        old_t, new_t = line_ends(current if line_ends is _normalized else original, old, new)
        found = current.count(old_t)
        tally["edits"] += 1
        if found != want if want is not None else not found:
            why = old[len("\x00STALE: "):] if old.startswith("\x00STALE: ") else old[:80]
            # The runners stop a plant at its first stale edit; so does this.
            problems.append(("STALE", row, kind, rel, "found %d, want %s"
                             % (found, "one at least" if want is None else want), why))
            break
        edited = current.replace(old_t, new_t) if limit is None else current.replace(old_t, new_t, limit)
        if order == "sequential":
            texts[rel] = edited
        else:
            results.append((rel, edited))
    return (list(texts.items()) if order == "sequential" else results), problems


def _apply_in_span(plant, tally):
    """(edited texts by path, problems) for one variant of
    discord_collection_controls, as its apply_edit places it: edits in order,
    each old text exactly once inside the lines of its named definition. The
    runner parses the text again after each edit to find the next span; here
    the base's spans move with the edits before them."""
    row, kind, edits = plant
    texts, moved, problems = {}, {}, []
    for rel, old, new, span in edits:
        _bounds(rel)
        owner = span.rpartition(".")[0]     # the class of a method must be the one definition of its name too
        where = _SPANS[rel].get(span) if not owner or _SPANS[rel].get(owner) else None
        tally["edits"] += 1
        if where is None:
            problems.append(("STALE", row, kind, rel, "not one definition of %s" % span, old[:80]))
            break
        start, end = where
        for at, delta in moved.get(rel, ()):
            if at < start:
                start, end = start + delta, end + delta
            elif at < end:
                end += delta
        current = texts.get(rel, _source(rel))
        old_t, new_t = _normalized(current, old, new)
        found = current.count(old_t, start, end)
        if found != 1:
            problems.append(("STALE", row, kind, rel, "found %d in %s, want 1" % (found, span), old[:80]))
            break
        at = current.index(old_t, start, end)
        texts[rel] = current[:at] + new_t + current[at + len(old_t):]
        moved.setdefault(rel, []).append((at, len(new_t) - len(old_t)))
    return list(texts.items()), problems


# -- the parse of the changed parts ----------------------------------------------

def _line_starts(text):
    out = [0]
    i = text.find("\n")
    while i >= 0:
        out.append(i + 1)
        i = text.find("\n", i + 1)
    return out


def _first_line(node):
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", ())])


def _names(node):
    """The names that discord_collection_controls.span_of finds a statement by."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return list({t.id for t in targets if isinstance(t, ast.Name)})
    return []


def _bounds(rel):
    """The offsets in the base text where a top-level statement (with its
    decorators) starts, with 0 and the text's length. The same parse fills
    _SPANS[rel]: each top-level name and each Class.name, with the offsets of
    its lines, decorators included and the last line's end left out."""
    if rel not in _BOUNDS:
        base = _source(rel)
        skip = 1 if base.startswith(chr(0xFEFF)) else 0      # a byte order mark: ast.parse takes none in a str
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(base[skip:], filename=rel)
        starts = _line_starts(base)
        ends = starts[1:] + [len(base) + 1]
        spans = {}
        for node in tree.body:
            inside = [("%s." % node.name, n) for n in node.body] if isinstance(node, ast.ClassDef) else []
            for prefix, n in [("", node)] + inside:
                last = ends[n.end_lineno - 1] - 1
                if base[last - 1:last] == "\r":
                    last -= 1
                for name in _names(n):
                    spans[prefix + name] = (None if prefix + name in spans
                                            else (starts[_first_line(n) - 1], last))
        lines = {_first_line(n) for n in tree.body}
        del tree
        _SPANS[rel] = spans
        _BOUNDS[rel] = sorted({0, len(base)} | {starts[line - 1] for line in lines})
    return _BOUNDS[rel]


def _same_length(equal, n):
    """The length of the longest run, from offset 0 in equal's coordinates,
    over which equal(lo, hi) holds, up to n. Blocks of 64 KiB, then halving."""
    done, step = 0, 1 << 16
    while done < n:
        hi = min(done + step, n)
        if equal(done, hi):
            done = hi
            continue
        lo = done
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if equal(lo, mid):
                lo = mid
            else:
                hi = mid
        return lo
    return n


def _changed_parts(rel, edited):
    """(start, end) in the edited text of each part that is not whole
    statements of the base: from the last statement start before a character
    that differs to the next line start where a later statement of the base
    stands again, or to the end of the text."""
    base, bounds = _source(rel), _bounds(rel)
    b = e = 0       # both texts are read up to here, and a statement of the base starts at b
    while True:
        left = min(len(base) - b, len(edited) - e)
        same = _same_length(lambda lo, hi: base[b + lo:b + hi] == edited[e + lo:e + hi], left)
        if same == len(base) - b == len(edited) - e:
            return
        i = bisect.bisect_left(bounds, b + same)
        start = e + (bounds[i - 1] - b if i else 0)
        for j in range(bisect.bisect_right(bounds, b + same), len(bounds) - 1):
            statement = base[bounds[j]:bounds[j + 1]]
            at = edited.find(statement, start + 1)
            while at >= 0 and edited[at - 1] != "\n":
                at = edited.find(statement, at + 1)
            if at >= 0:
                yield start, at
                b, e = bounds[j], at
                break
        else:
            yield start, len(edited)
            return


def _syntax_error(rel, text):
    if text.startswith(chr(0xFEFF)):
        text = text[1:]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ast.parse(text, filename=rel)
    except SyntaxError as error:
        return "does not parse at line %s: %s" % (error.lineno, error.msg)
    return None


def _parse_problem(rel, edited):
    """The edited text's syntax error, or None. A part can fail alone where
    the whole text parses (its end fell inside a string, or after a
    decorator), so a failing part sends the whole text to the parser."""
    if all(_syntax_error(rel, edited[start:end]) is None for start, end in _changed_parts(rel, edited)):
        return None
    return _syntax_error(rel, edited)


# -- the census -------------------------------------------------------------------

def _census(name, rule, plants, frozen=()):
    tally = {"rows": set(), "plants": 0, "edits": 0, "frozen": 0, "parsed": 0}
    problems = []
    for plant in plants:
        row, kind, _ = plant
        tally["rows"].add(row)
        tally["plants"] += 1
        if RULES[rule][0] == "span":
            edited, found = _apply_in_span(plant, tally)
        else:
            edited, found = _apply(rule, plant, frozen, tally)
        problems += [(name,) + p for p in found]
        if found:
            continue
        for rel, text in edited:
            if text == _source(rel):
                problems.append((name, "NO CHANGE", row, kind, rel, "the edits leave the file as it was"))
            elif rel.endswith(".py"):
                tally["parsed"] += 1
                why = _parse_problem(rel, text)
                if why:
                    problems.append((name, "SYNTAX", row, kind, rel, why))
    tally["rows"] = len(tally["rows"])
    return tally, problems


def _run(name, rule, plants, capsys, frozen=()):
    t0 = time.monotonic()
    tally, problems = _census(name, rule, list(plants), frozen)
    with capsys.disabled():
        print("REGISTRY APPLY " + json.dumps(dict(tally, registry=name, problems=len(problems),
                                                  seconds=round(time.monotonic() - t0, 1)),
                                             sort_keys=True), flush=True)
        for p in problems:      # pytest shortens a long list in its message; here each stands whole
            print("REGISTRY PROBLEM " + json.dumps(p), flush=True)
    assert tally["plants"] > 0 and tally["edits"] > 0, ("registry yields no plant", name, tally)
    assert not problems, problems


def test_rdm_controls_every_plant_applies(capsys):
    _run("rdm_controls", "in order, normalized", _rdm_plants(), capsys)


def test_cf_controls_rows_every_plant_applies(capsys):
    _run("cf_controls_rows", "in order, normalized", _cf_plants(client=False), capsys,
         frozen=set(cf_controls.SRC))


def test_cf_controls_client_every_plant_applies(capsys):
    _run("cf_controls_client", "in order, normalized", _cf_plants(client=True), capsys,
         frozen=set(cf_controls.SRC))


def test_rj_triage_controls_every_plant_applies(capsys):
    _run("rj_triage_controls", "in order, rendered", _plan_plants(rj_triage_controls.P), capsys)


def test_ticket_redaction_controls_every_plant_applies(capsys):
    _run("ticket_redaction_controls", "each on the file, rendered",
         _plan_plants(ticket_redaction_controls.PLANTS), capsys)


def test_janitor_selftest_controls_every_plant_applies(capsys):
    _run("janitor_selftest_controls", "in order, normalized", _janitor_plants(), capsys)


def test_discord_collection_controls_every_plant_applies(capsys):
    assert len({v["row"] for v in discord_collection_controls.ROWS}) == discord_collection_controls.EXPECTED_ROWS
    _run("discord_collection_controls", "in order, in its span", _discord_plants(), capsys)


def test_bug391_mutation_controls_every_plant_applies(capsys):
    _run("bug391_mutation_controls", "in order, normalized", _bug391_plants(), capsys)


def test_mutation_runner_every_plant_on_this_tree_applies(capsys):
    plants = list(_mutation_runner_plants())
    assert len(plants) == len(mutation_runner.PLANTS) - 2, [p[0] for p in plants]
    _run("mutation_runner", "in order, normalized", plants, capsys)


def test_the_parse_reads_every_changed_part_and_the_whole_text_decides():
    """The parse's own controls, on a made-up file of nine functions."""
    rel = "made up for this test.py"
    one = "def f%d():\n    return %d\n\n\n"
    base = _TEXT[rel] = "".join(one % (n, n) for n in range(9))
    try:
        def parts(text):
            return [text[a:b] for a, b in _changed_parts(rel, text)]

        assert parts(base) == []
        two = base.replace("return 2\n", "return 22\n").replace("return 7\n", "return 77\n")
        assert parts(two) == ["def f2():\n    return 22\n\n\n", "def f7():\n    return 77\n\n\n"]
        assert _parse_problem(rel, two) is None
        # A bracket left open at the second place alone, at the last statement, and a statement that only starts.
        for old, new in (("return 7\n", "return (7\n"), ("return 8\n", "return (8\n"), (one % (4, 4), "def f4():\n")):
            broken = base.replace("return 2\n", "return 22\n").replace(old, new)
            assert len(parts(broken)) == 2 and _parse_problem(rel, broken).startswith("does not parse at line "), new
        # A statement taken out, one put in at the end, and the text cut short.
        assert _parse_problem(rel, base.replace(one % (4, 4), "")) is None
        assert parts(base + "x = 1\n") == [one % (8, 8) + "x = 1\n"]
        assert _parse_problem(rel, base[:-1]) is None and len(parts(base[:-1])) == 1
        # The text of f6 inside a string before f5: the part ends in the string, and the whole text parses.
        quoted = base.replace(one % (5, 5), 'note = """\n%s"""\n' % (one % (6, 6)) + one % (5, 5))
        assert any(_syntax_error(rel, part) for part in parts(quoted)) and _parse_problem(rel, quoted) is None
    finally:
        for kept in (_TEXT, _BOUNDS, _SPANS):
            kept.pop(rel, None)


def test_the_span_rule_counts_inside_its_definition_alone():
    """The negative controls of the span rule, in memory, on a real row. Its
    old text under the name of another definition, and under a name that is
    defined nowhere, is refused as STALE; a second edit in the same span that
    looks for what the first one wrote is placed; and the row as it stands
    passes."""
    name = "discord_collection_controls"
    v = next(v for v in discord_collection_controls.ROWS if len(v["edits"]) == 1)
    (e,) = v["edits"]
    rel, old, new, span = e["path"], e["old"], e["new"], e["span"]
    other = next(n for n, where in sorted(_SPANS[rel].items() if _bounds(rel) else ())
                 if where and n != span and "." not in n
                 and _normalized(_source(rel), old, old)[0] not in _source(rel)[where[0]:where[1]])
    for wrong, why in ((other, "found 0 in %s, want 1" % other),
                       ("_no_such_definition", "not one definition of _no_such_definition")):
        _, problems = _census(name, "in order, in its span", [("row", "wrong", [(rel, old, new, wrong)])])
        assert problems == [(name, "STALE", "row", "wrong", rel, why, old[:80])], problems
    mark = "# placed by the first edit\n"
    twice = [(rel, old, mark + old, span), (rel, mark, "\n" + mark, span)]
    edited, problems = _apply_in_span(("row", "twice", twice), {"edits": 0})
    assert problems == [] and [r for r, _ in edited] == [rel]
    assert len(edited[0][1].replace("\r\n", "\n")) == len(_source(rel).replace("\r\n", "\n")) + len(mark) + 1
    tally, problems = _census(name, "in order, in its span", [("row", "as it stands", [(rel, old, new, span)])])
    assert problems == [] and tally["edits"] == 1, (problems, tally)


def test_the_census_refuses_a_stale_row_and_an_edit_that_does_not_parse():
    """The negative controls, in memory. A real rdm row's mutant whose first old
    text is changed so that it stands nowhere is refused as STALE with both
    counts. The same row's mutant with an unclosed bracket added after its
    first old text is refused as SYNTAX by the changed-part parse, and with a
    new text equal to the old one as NO CHANGE. A want of None (bug391) takes
    one place or more and refuses none. The row's own twin, the control of the
    control, passes."""
    row = next(r for r in rdm_controls.ROWS if r["mutant"][0][0] == rdm_controls.MAIN)
    rel, old, new, want = row["mutant"][0]

    stale = (row["row"], "mutant", [(rel, old + "\x00 made stale\n", new, want)])
    tally, problems = _census("rdm_controls", "in order, normalized", [stale])
    assert problems == [("rdm_controls", "STALE", row["row"], "mutant", rel,
                         "found 0, want %d" % want, (old + "\x00 made stale\n")[:80])], problems

    broken = (row["row"], "mutant", [(rel, old, old + "    _never_closed = (\n", want)])
    tally, problems = _census("rdm_controls", "in order, normalized", [broken])
    assert [p[:5] for p in problems] == [("rdm_controls", "SYNTAX", row["row"], "mutant", rel)], problems
    assert tally["parsed"] == 1

    idle = (row["row"], "mutant", [(rel, old, old, want)])
    tally, problems = _census("rdm_controls", "in order, normalized", [idle])
    assert [p[:5] for p in problems] == [("rdm_controls", "NO CHANGE", row["row"], "mutant", rel)], problems

    for text, bad in ((old, []), (old + "\x00 made stale\n", ["found 0, want one at least"])):
        _, problems = _census("rdm_controls", "in order, normalized", [(row["row"], "any", [(rel, text, new, None)])])
        assert [p[5] for p in problems] == bad, problems

    twin = (row["row"], "twin", list(row["twin"]))
    tally, problems = _census("rdm_controls", "in order, normalized", [twin])
    assert problems == [] and tally["parsed"] == 1 and tally["edits"] == len(row["twin"]), (problems, tally)
