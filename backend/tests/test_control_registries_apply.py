"""Every plant of five control registries, applied in memory.

A control registry plants a known defect (a MUTANT) and an inert edit at the
same site (a TWIN) in a copy of the source, by exact text replacements. Each
replacement states how often its old text stands. When the code moves on, an
old text can stand no more and the plant can no longer be made: the row is
stale. Each runner refuses such a row, but only when it is run by hand.
test_srv_registry_seat.test_srv_registry_census checks srv_stage_controls
and the match-hold runner on every full run; this file checks the other five:
rdm_controls, cf_controls_rows (run by cf_controls), cf_controls_client,
rj_triage_controls and ticket_redaction_controls.

Static: no database, no process, no copy of the tree. Each source file is
read once, as bytes decoded as UTF-8 (line ends kept). Each plant's edits are
applied to strings in memory by the registry's own rule for line ends and
for the order of edits (the rules are named at each registry below), and
each old text must stand exactly as often as the edit says.

Each edited .py file must still parse. main.py is about 94,000 lines and one
ast.parse of it takes seconds; with several hundred plants on it, a whole
parse per plant would take far longer than the test may. So the base file is
parsed once, for the start of each top-level statement, and per plant only
the top-level statements the plant changed are parsed: from the last
statement start before the first changed character to the first statement
start after the last one (one more statement on each side when a change
touches a boundary). The rest of the file is the base's text, which parses;
so the edited file parses when that part does.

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

import cf_controls  # noqa: E402  (imports cf_controls_rows, which imports cf_controls_client)
import cf_controls_client  # noqa: E402
import cf_controls_rows  # noqa: E402
import rdm_controls  # noqa: E402
import rj_triage_controls  # noqa: E402
import ticket_redaction_controls  # noqa: E402

_TEXT = {}      # repository-relative path -> the file's text
_BOUNDS = {}    # repository-relative path -> sorted top-level statement start offsets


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


# -- the registries' rules for line ends and the order of edits ----------------

def _normalized(text, old, new):
    """rdm_controls.apply_edits and cf_controls.apply_edits: both sides read in
    the line ends of the text being edited, idempotently."""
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
        if found != want:
            why = old[len("\x00STALE: "):] if old.startswith("\x00STALE: ") else old[:80]
            # The runners stop a plant at its first stale edit; so does this.
            problems.append(("STALE", row, kind, rel, "found %d, want %d" % (found, want), why))
            break
        edited = current.replace(old_t, new_t) if limit is None else current.replace(old_t, new_t, limit)
        if order == "sequential":
            texts[rel] = edited
        else:
            results.append((rel, edited))
    return (list(texts.items()) if order == "sequential" else results), problems


# -- the parse of the changed top-level statements -----------------------------

def _line_starts(text):
    out = [0]
    i = text.find("\n")
    while i >= 0:
        out.append(i + 1)
        i = text.find("\n", i + 1)
    return out


def _bounds(rel):
    """The offsets in the base text where a top-level statement (with its
    decorators) starts, with 0 and the text's length."""
    if rel not in _BOUNDS:
        base = _source(rel)
        skip = 1 if base.startswith(chr(0xFEFF)) else 0      # a byte order mark: ast.parse takes none in a str
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(base[skip:], filename=rel)
        starts = _line_starts(base)
        lines = {min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", ())])
                 for n in tree.body}
        del tree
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


def _changed_part(rel, edited):
    """(start, the edited text from the last statement start before the first
    changed character to the first statement start after the last one), or
    None when nothing changed."""
    base = _source(rel)
    if edited == base:
        return None
    lb, le = len(base), len(edited)
    head = _same_length(lambda lo, hi: base[lo:hi] == edited[lo:hi], min(lb, le))
    tail = _same_length(lambda lo, hi: base[lb - hi:lb - lo] == edited[le - hi:le - lo],
                        min(lb, le) - head)
    bounds = _bounds(rel)
    i = bisect.bisect_left(bounds, head)
    start = bounds[i - 1] if i > 0 else 0
    j = bisect.bisect_right(bounds, lb - tail)
    end_base = bounds[j] if j < len(bounds) else lb
    return start, edited[start:end_base - lb + le]


def _parse_problem(rel, edited):
    part = _changed_part(rel, edited)
    if part is None:
        return None
    start, text = part
    if start == 0 and text.startswith(chr(0xFEFF)):
        text = text[1:]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ast.parse(text, filename=rel)
    except SyntaxError as error:
        line = edited.count("\n", 0, start) + (error.lineno or 0)
        return "does not parse at line %d: %s" % (line, error.msg)
    return None


# -- the census -------------------------------------------------------------------

def _census(name, rule, plants, frozen=()):
    tally = {"rows": set(), "plants": 0, "edits": 0, "frozen": 0, "parsed": 0}
    problems = []
    for plant in plants:
        row, kind, _ = plant
        tally["rows"].add(row)
        tally["plants"] += 1
        edited, found = _apply(rule, plant, frozen, tally)
        problems += [(name,) + p for p in found]
        if found:
            continue
        for rel, text in edited:
            if rel.endswith(".py"):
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


def test_the_census_refuses_a_stale_row_and_an_edit_that_does_not_parse():
    """The negative controls, in memory. A real rdm row's mutant whose first old
    text is changed so that it stands nowhere is refused as STALE with both
    counts. The same row's mutant with an unclosed bracket added after its
    first old text is refused as SYNTAX by the changed-part parse. The row's
    own twin, the control of the control, passes."""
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

    twin = (row["row"], "twin", list(row["twin"]))
    tally, problems = _census("rdm_controls", "in order, normalized", [twin])
    assert problems == [] and tally["parsed"] == 1 and tally["edits"] == len(row["twin"]), (problems, tally)
