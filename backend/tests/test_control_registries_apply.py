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

A tenth registry stays out by name: tools/train_pin/train_controls.py. Its
rows are exact text replacements too, but its runner train_mutations.py
applies every one of them to scripts/deploy/release_train.py, and that file
is not part of this tree (its runner says so: "the train is untracked").
There is no text here to apply them to. The last test fails on the day the
train enters the tree, so that the registry joins the census then.

No database and no copy of the tree. Each source file is read once, as bytes
decoded as UTF-8 (line ends kept). Each plant's edits are applied to strings
in memory, and each runner's rule decides, two ways:
- Where the runner has a function that takes texts and edits and gives texts,
  and reads, writes and starts nothing, the census calls THAT function:
  bug391_mutation_controls.apply_all, and discord_collection_controls
  .apply_edit for the placing of every edit.
- Where the runner's function also reads or writes files or runs git, the
  census keeps its own copy of the rule, calls whatever pure part the runner
  has (rj's and ticket's render, the janitor's _eol_of, mutation_runner's
  eol_of), and a cross test holds the copy against the runner's own function
  on small made-up files under pytest's tmp_path: LF, CRLF and mixed line
  ends, an old text that stands 0, 1 and 2 times, two edits where the first
  makes or removes the second's place, and a rename before the site. The
  runners' git and pytest steps are replaced there, so no process starts.
  The copies: rdm_controls.apply_edits, cf_controls.apply_edits,
  rj_triage_controls.plan, ticket_redaction_controls.plan,
  janitor_selftest_controls.run (it refuses a file with mixed line ends; so
  does this), mutation_runner.run_plant, and discord_collection_controls
  .read_text and .span_of over the base (see below).

Discord spans: the first edit of a plant on a file finds its span in the
base's parse, read once (a copy of span_of's walk, with its words); every
later edit of the same plant on the same file goes through apply_edit on the
edited text, which parses that text again, as the runner does. On main.py
that parse takes seconds, and the census prints the count of such edits as
"reparsed".

The parse of the changed parts. Each edited .py file must still parse. main.py
is about 94,000 lines and one ast.parse of it takes seconds; with several
hundred plants on it, a whole parse per plant would take far longer than the
test may. So the base file is parsed once, for its bounds: a line start is a
bound only when a top-level statement (with its decorators) starts on that
line AND every earlier top-level statement ends on an earlier line. Per plant
only the changed parts are parsed: each runs from the last bound before a
character that differs to the next line start where a later bound statement
of the base stands again. What lies between two parts is base text from bound
to bound, which parses. A part that parses alone and whose last line does not
end in a backslash leaves no bracket, string or continuation open, so at
every bound the parser starts a new statement at column 0 and the file's
statements are the parts' statements one after the other: the edited file
parses when every part does. When a part does not parse, or its last line ends
in a backslash, the whole edited file is parsed, and that decides. Neither
way covers what ast.parse accepts and only compile() refuses, such as
"return" or "await" outside a function, "break" outside a loop, "nonlocal"
at module level, or a late "from __future__" import.

Files that are not Python (the client's .cs files, notes, SQL) are applied
and checked for a change, and not parsed; the tally counts each such edited
file as "unparsed", as it counts each parsed one as "parsed", so that the
number is seen.

The registries are imported by module name, as cf_controls imports
cf_controls_rows and srv_stage_controls imports rdm_controls. Importing them
reads source files (cf_controls_client derives its client edits from the
tree at import) and writes nothing. cf edits on "@pin/main.py" and
"@pre/main.py" target main.py at a fixed commit. They are applied like every
other edit, on that commit's text: the census runs the same git show that
cf_controls.prepare_sources runs (that function also writes the text to a
file, so it is not called), once per commit, and decodes the bytes as UTF-8,
as cf_controls.apply_edits decodes them. When git cannot give the text, each
plant on it is a MISSING problem with git's words; there is no skip. The
tally counts these edits as "frozen", and they are in "edits" too.

A failure names the registry, the row, the kind, the file and both counts.
"""

import ast
import bisect
import functools
import io
import json
import os
import subprocess
import sys
import time
import types
import warnings
from pathlib import Path

import pytest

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

_TEXT = {}      # repository-relative path (or a cf_controls.SRC name) -> the file's text
_UNREAD = {}    # a cf_controls.SRC name -> the error git gave, so that git is asked once
_BOUNDS = {}    # repository-relative path -> sorted bound offsets (see the head)
_SPANS = {}     # repository-relative path -> the base's defs and assignments, as span_of walks them

TRAIN_REGISTRY = "tools/train_pin/train_controls.py"
TRAIN_RUNNER = "tools/train_pin/train_mutations.py"
TRAIN_FILE = "scripts/deploy/release_train.py"


def _at_commit(name):
    """The text of main.py at the commit cf_controls.SRC names: the git show of
    cf_controls.prepare_sources, decoded as cf_controls.apply_edits decodes."""
    if name not in _UNREAD:
        _, commit, _ = cf_controls.SRC[name]
        try:
            got = subprocess.run(["git", "-C", cf_controls.ROOT, "show", commit + ":backend/api/main.py"],
                                 capture_output=True)
            if got.returncode != 0:
                raise OSError("git show %s:backend/api/main.py exited %d: %s"
                              % (commit, got.returncode, got.stderr.decode("utf-8", "replace").strip()))
            return got.stdout.decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            _UNREAD[name] = error
    raise _UNREAD[name]


def _source(rel):
    if rel not in _TEXT:
        if rel in cf_controls.SRC:
            _TEXT[rel] = _at_commit(rel)
        else:
            _TEXT[rel] = (ROOT / rel).read_bytes().decode("utf-8")
    return _TEXT[rel]


# -- the plants of each registry, as (row, kind, edits): 4-tuple edits, but bug391's as its runner holds them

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


_BUG391_RELS = {key: path.resolve().relative_to(ROOT).as_posix()
                for key, path in bug391_mutation_controls.FILES.items()}


def _bug391_plants():
    """bug391_mutation_controls.MUTATIONS with their edits as the runner holds
    them, (key, old, new) or (old, new) for main.py: _apply_bug391 hands them
    to the runner's apply_all."""
    for label, _, edits, red in bug391_mutation_controls.MUTATIONS:
        kind = "inert" if red == [bug391_mutation_controls.ALL_GREEN] else "red"
        yield label, kind, list(edits)


def _discord_plants():
    """discord_collection_controls.ROWS: each edit is bounded to the span of
    one named definition, its old text exactly once inside it. The fourth
    place of an edit holds that name; _apply_in_span reads it."""
    for v in discord_collection_controls.ROWS:
        yield (v["row"], discord_collection_controls.variant_id(v),
               [(e["path"], e["old"], e["new"], e["span"]) for e in v["edits"]])


# -- the copies: runners whose own function also reads or writes files -----------
#
# Each line-end rule takes (the text being edited, the file as read, an old or
# new text) and gives that text as the runner matches it, or None where the
# runner places no edit at all.

def _normalized(current, original, text):
    """rdm_controls.apply_edits and cf_controls.apply_edits: read in the line
    ends of the text being edited (each edit re-reads the file the earlier
    ones wrote), idempotently, so an anchor written in LF or in CRLF matches."""
    nl = "\r\n" if "\r\n" in current else "\n"
    return text.replace("\r\n", "\n").replace("\n", nl)


def _rendered_by(runner):
    """rj_triage_controls.plan and ticket_redaction_controls.plan: the runner's
    own render, CRLF when the file as read holds CRLF."""
    return lambda current, original, text: runner.render(text, "\r\n" in original)


def _janitor_eol(current, original, text):
    """janitor_selftest_controls._site: the runner's own _eol_of on the file's
    bytes; None, so no edit, when the file mixes line ends."""
    eol = janitor_selftest_controls._eol_of(original.encode("utf-8"))
    return None if eol is None else text.replace("\n", eol)


def _majority_eol(current, original, text):
    """mutation_runner.run_plant: the runner's own eol_of on the file's text."""
    return text.replace("\n", mutation_runner.eol_of(original))


COPIES = {
    # (order of edits, line ends, how many places one replace takes; None = all)
    # rdm_controls.apply_edits: in order, each on the file the earlier ones
    # wrote; the edit's count must stand; replace all.
    "rdm_controls": ("sequential", _normalized, None),
    # cf_controls.apply_edits: the same rule (its "@pin" and "@pre" files too).
    "cf_controls": ("sequential", _normalized, None),
    # rj_triage_controls.plan: in order, each on the text the earlier ones left,
    # CRLF decided by the file as read; exactly once; replace once.
    "rj_triage_controls": ("sequential", _rendered_by(rj_triage_controls), 1),
    # ticket_redaction_controls.plan: each edit on the untouched file; exactly
    # once; replace once.
    "ticket_redaction_controls": ("independent", _rendered_by(ticket_redaction_controls), 1),
    # janitor_selftest_controls.run: one edit; a file with mixed line ends is
    # refused; exactly once; replace once.
    "janitor_selftest_controls": ("sequential", _janitor_eol, 1),
    # mutation_runner.run_plant: one edit; exactly once; replace all.
    "mutation_runner": ("sequential", _majority_eol, None),
}


def _apply(rule, plant, tally):
    """(edited texts by path, problems) for one plant under one copied rule."""
    order, line_ends, limit = COPIES[rule]
    row, kind, edits = plant
    texts, problems, results = {}, [], []
    for rel, old, new, want in edits:
        tally["edits"] += 1
        if rel in cf_controls.SRC:
            tally["frozen"] += 1
        try:
            original = _source(rel)
        except (OSError, UnicodeDecodeError) as error:
            problems.append(("MISSING", row, kind, rel, repr(error)))
            break
        current = texts.get(rel, original) if order == "sequential" else original
        old_t, new_t = line_ends(current, original, old), line_ends(current, original, new)
        if old_t is None:
            problems.append(("MIXED", row, kind, rel, "%s mixes line endings: no needle can be placed" % rel))
            break
        found = current.count(old_t)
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


# -- the runners' own functions --------------------------------------------------

def _apply_bug391(plant, tally):
    """bug391_mutation_controls.apply_all itself, on the files as its main()
    reads them (UTF-8, line ends kept): each old text replaced wherever it
    stands, and one that stands nowhere refused in the runner's words."""
    row, kind, edits = plant
    keys = list(dict.fromkeys(e[0] if len(e) == 3 else "main" for e in edits))
    tally["edits"] += len(edits)
    originals = {}
    for key in keys:
        try:
            originals[key] = _source(_BUG391_RELS[key])
        except (OSError, UnicodeDecodeError) as error:
            return [], [("MISSING", row, kind, _BUG391_RELS[key], repr(error))]
    try:
        out = bug391_mutation_controls.apply_all(originals, edits)
    except SystemExit as refused:       # "anchor not found in <key>:\n<old>"
        words = str(refused)
        key = words.partition(":")[0].rpartition(" ")[2]
        return [], [("STALE", row, kind, _BUG391_RELS.get(key, key), words)]
    return [(_BUG391_RELS[key], out[key]) for key in keys], []


def _named(body):
    """The defs, classes and assignments of a body, as discord_collection_controls
    .span_of walks them: (a def or class?, its names, first line with its
    decorators, last line, the same of its own body)."""
    out = []
    for n in body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.append((True, (n.name,), _first_line(n), n.end_lineno, _named(n.body)))
        elif isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            names = tuple(t.id for t in targets if isinstance(t, ast.Name))
            out.append((False, names, _first_line(n), n.end_lineno, []))
    return out


def _base_span(rel, name):
    """span_of(base, name, rel) read from the base's one parse: the same walk
    (a def or class matches by name at every step, an assignment only at the
    last), the same lines and the same words when the name is not one."""
    _bounds(rel)
    parts, scope, node = name.split("."), _SPANS[rel], None
    for i, part in enumerate(parts):
        hits = [n for n in scope if part in n[1] and (n[0] or i == len(parts) - 1)]
        if len(hits) != 1:
            raise ValueError(f"{rel}: {len(hits)} definitions of {'.'.join(parts[:i + 1])}")
        node = hits[0]
        scope = node[4]
    return node[2], node[3]


def _apply_at_base_span(rel, text, edit):
    """discord_collection_controls.apply_edit itself, on a text that is still
    the base, with its span_of answered from the base's parse: the runner's
    own placing, without a second parse of the same text."""
    runner = discord_collection_controls
    real = runner.span_of
    runner.span_of = lambda _text, name, _path: _base_span(rel, name)
    try:
        return runner.apply_edit(text, edit)
    finally:
        runner.span_of = real


def _apply_in_span(plant, tally):
    """(edited texts by path, problems) for one variant, as
    discord_collection_controls.mutated_files makes it: per file, in the order
    the files first appear, its read_text (a file with mixed line ends is
    refused; CRLF read as LF and written back), then each edit of the file in
    order through apply_edit. The first edit's span comes from the base's
    parse; every later one's from apply_edit's own parse of the edited text."""
    row, kind, edits = plant
    out = []
    for rel in dict.fromkeys(e[0] for e in edits):
        try:
            raw = _source(rel).encode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            return [], [("MISSING", row, kind, rel, repr(error))]
        crlf, lf = raw.count(b"\r\n"), raw.count(b"\n")
        if crlf and crlf != lf:
            return [], [("MIXED", row, kind, rel, f"{rel}: mixed line endings ({crlf} CRLF of {lf} LF), "
                                                  "refusing to edit")]
        text = raw.decode("utf-8").replace("\r\n", "\n")
        for k, (_, old, new, span) in enumerate(e for e in edits if e[0] == rel):
            edit = discord_collection_controls.E(rel, span, old, new)
            tally["edits"] += 1
            try:
                if k == 0:
                    text, _ = _apply_at_base_span(rel, text, edit)
                else:
                    tally["reparsed"] += 1
                    text, _ = discord_collection_controls.apply_edit(text, edit)
            except (ValueError, SyntaxError) as error:
                what = "SYNTAX" if isinstance(error, SyntaxError) else "STALE"
                return [], [(what, row, kind, rel, "%s: %s" % (type(error).__name__, error), old[:80])]
        out.append((rel, text.replace("\n", "\r\n") if crlf else text))
    return out, []


APPLIERS = {
    "rdm_controls": functools.partial(_apply, "rdm_controls"),
    "cf_controls_rows": functools.partial(_apply, "cf_controls"),
    "cf_controls_client": functools.partial(_apply, "cf_controls"),
    "rj_triage_controls": functools.partial(_apply, "rj_triage_controls"),
    "ticket_redaction_controls": functools.partial(_apply, "ticket_redaction_controls"),
    "janitor_selftest_controls": functools.partial(_apply, "janitor_selftest_controls"),
    "discord_collection_controls": _apply_in_span,
    "bug391_mutation_controls": _apply_bug391,
    "mutation_runner": functools.partial(_apply, "mutation_runner"),
}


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


def _bounds(rel):
    """The bounds of the base text, with 0 and the text's length: the start of
    each line on which a top-level statement (with its decorators) starts and
    every earlier top-level statement has already ended. "x = (\\n 1); y = 2\\n"
    has none inside: y starts on the line where x ends. The same parse fills
    _SPANS[rel] for _base_span."""
    if rel not in _BOUNDS:
        base = _source(rel)
        skip = 1 if base.startswith(chr(0xFEFF)) else 0      # a byte order mark: ast.parse takes none in a str
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(base[skip:], filename=rel)
        starts = _line_starts(base)
        lines, ended = set(), 0
        for node in tree.body:
            if _first_line(node) > ended:
                lines.add(_first_line(node))
            ended = max(ended, node.end_lineno)
        _SPANS[rel] = _named(tree.body)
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


def _changed_parts(rel, edited):
    """(start, end) in the edited text of each part that is not base text from
    bound to bound: from the last bound before a character that differs to the
    next line start where the base's text from a later bound to the one after
    it stands again, or to the end of the text."""
    base, bounds = _source(rel), _bounds(rel)
    b = e = 0       # both texts are read up to here, and b is a bound of the base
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


def _ends_in_backslash(part):
    return part.endswith(("\\\n", "\\\r\n"))


def _parse_problem(rel, edited):
    """The edited text's syntax error, or None. A part can fail alone where
    the whole text parses (its end fell inside a string, or after a
    decorator), and a part whose last line ends in a backslash goes on into
    the next line, which it does not hold; either sends the whole text to the
    parser, and the whole text decides."""
    for start, end in _changed_parts(rel, edited):
        part = edited[start:end]
        if _ends_in_backslash(part) or _syntax_error(rel, part) is not None:
            return _syntax_error(rel, edited)
    return None


# -- the census -------------------------------------------------------------------

def _tally():
    return {"rows": set(), "plants": 0, "edits": 0, "frozen": 0, "reparsed": 0, "parsed": 0, "unparsed": 0}


def _outcome(name, plant, tally):
    """(edited texts by path, problems) of one plant: its edits applied by its
    registry's rule, then each edited file held to a change and, for a .py
    file, to the parse."""
    row, kind, _ = plant
    edited, found = APPLIERS[name](plant, tally)
    problems = [(name,) + p for p in found]
    if problems:
        return edited, problems
    for rel, text in edited:
        if text == _source(rel):
            problems.append((name, "NO CHANGE", row, kind, rel, "the edits leave the file as it was"))
        elif rel.endswith(".py"):
            tally["parsed"] += 1
            why = _parse_problem(rel, text)
            if why:
                problems.append((name, "SYNTAX", row, kind, rel, why))
        else:
            tally["unparsed"] += 1
    return edited, problems


def _census(name, plants):
    tally, problems = _tally(), []
    for plant in plants:
        tally["rows"].add(plant[0])
        tally["plants"] += 1
        problems += _outcome(name, plant, tally)[1]
    tally["rows"] = len(tally["rows"])
    return tally, problems


def _run(name, plants, capsys):
    t0 = time.monotonic()
    tally, problems = _census(name, list(plants))
    with capsys.disabled():
        print("REGISTRY APPLY " + json.dumps(dict(tally, registry=name, problems=len(problems),
                                                  seconds=round(time.monotonic() - t0, 1)),
                                             sort_keys=True), flush=True)
        for p in problems:      # pytest shortens a long list in its message; here each stands whole
            print("REGISTRY PROBLEM " + json.dumps(p), flush=True)
    assert tally["plants"] > 0 and tally["edits"] > 0, ("registry yields no plant", name, tally)
    assert not problems, problems
    return tally


def test_rdm_controls_every_plant_applies(capsys):
    _run("rdm_controls", _rdm_plants(), capsys)


def test_cf_controls_rows_every_plant_applies(capsys):
    tally = _run("cf_controls_rows", _cf_plants(client=False), capsys)
    # S33 edits @pin/main.py; a census that met no such edit applied none.
    assert tally["frozen"] > 0, tally


def test_cf_controls_client_every_plant_applies(capsys):
    _run("cf_controls_client", _cf_plants(client=True), capsys)


def test_rj_triage_controls_every_plant_applies(capsys):
    _run("rj_triage_controls", _plan_plants(rj_triage_controls.P), capsys)


def test_ticket_redaction_controls_every_plant_applies(capsys):
    _run("ticket_redaction_controls", _plan_plants(ticket_redaction_controls.PLANTS), capsys)


def test_janitor_selftest_controls_every_plant_applies(capsys):
    _run("janitor_selftest_controls", _janitor_plants(), capsys)


def test_discord_collection_controls_every_plant_applies(capsys):
    assert len({v["row"] for v in discord_collection_controls.ROWS}) == discord_collection_controls.EXPECTED_ROWS
    _run("discord_collection_controls", _discord_plants(), capsys)


def test_bug391_mutation_controls_every_plant_applies(capsys):
    _run("bug391_mutation_controls", _bug391_plants(), capsys)


def test_mutation_runner_every_plant_on_this_tree_applies(capsys):
    plants = list(_mutation_runner_plants())
    assert len(plants) == len(mutation_runner.PLANTS) - 2, [p[0] for p in plants]
    _run("mutation_runner", plants, capsys)


def test_the_parse_reads_every_changed_part_and_the_whole_text_decides():
    """The parse's own controls, on a made-up file of nine functions, then the
    review's example: two statements that share a line."""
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
        # A part whose last line ends in a backslash: it goes on into "def f3():", which it does not
        # hold, so the whole text decides, and the whole text does not parse.
        slashed = base.replace("    return 2\n\n\n", "    return 22\n\n\nz = 1 + \\\n")
        assert parts(slashed) == ["def f2():\n    return 22\n\n\nz = 1 + \\\n"], parts(slashed)
        assert _ends_in_backslash(parts(slashed)[0])
        assert _syntax_error(rel, slashed) is not None
        assert _parse_problem(rel, slashed) == _syntax_error(rel, slashed)
    finally:
        for kept in (_TEXT, _BOUNDS, _SPANS):
            kept.pop(rel, None)
    # The review's example: y starts on the line where x ends, so that line start is no bound,
    # and the edit of "x = (" to "x = 0" is parsed with the line after it, and refused.
    rel = "made up, two statements on one line.py"
    base = _TEXT[rel] = "x = (\n 1); y = 2\n"
    try:
        assert _bounds(rel) == [0, len(base)]
        edited = base.replace("x = (", "x = 0")
        assert [edited[a:b] for a, b in _changed_parts(rel, edited)] == [edited]
        assert _parse_problem(rel, edited).startswith("does not parse at line "), _parse_problem(rel, edited)
    finally:
        for kept in (_TEXT, _BOUNDS, _SPANS):
            kept.pop(rel, None)


def test_the_span_rule_counts_inside_its_definition_alone():
    """The negative controls of the span rule, in memory, on a real row. Its
    old text under the name of another definition, and under a name that is
    defined nowhere, is refused as STALE in the runner's own words; a second
    edit in the same span that looks for what the first one wrote is placed
    (by apply_edit, on its own parse of the edited file); and the row as it
    stands passes."""
    name = "discord_collection_controls"
    v = next(v for v in discord_collection_controls.ROWS if len(v["edits"]) == 1)
    (e,) = v["edits"]
    rel, old, new, span = e["path"], e["old"], e["new"], e["span"]
    _bounds(rel)
    lines = _source(rel).replace("\r\n", "\n").split("\n")
    # A def or class whose name nothing else at the top level takes, and whose lines do not hold old.
    other = next(n[1][0] for n in _SPANS[rel]
                 if n[0] and n[1][0] != span and sum(n[1][0] in m[1] for m in _SPANS[rel]) == 1
                 and old not in "\n".join(lines[n[2] - 1:n[3]]))
    for wrong, words in ((other, "anchor occurs 0 times"), ("_no_such_definition",
                                                            "0 definitions of _no_such_definition")):
        _, problems = _census(name, [("row", "wrong", [(rel, old, new, wrong)])])
        assert [p[:5] for p in problems] == [(name, "STALE", "row", "wrong", rel)], problems
        assert words in problems[0][5], (words, problems)
    mark = "# placed by the first edit\n"
    twice = [(rel, old, mark + old, span), (rel, mark, "\n" + mark, span)]
    tally = _tally()
    edited, problems = _apply_in_span(("row", "twice", twice), tally)
    assert problems == [] and [r for r, _ in edited] == [rel] and tally["reparsed"] == 1, (problems, tally)
    assert len(edited[0][1].replace("\r\n", "\n")) == len(_source(rel).replace("\r\n", "\n")) + len(mark) + 1
    tally, problems = _census(name, [("row", "as it stands", [(rel, old, new, span)])])
    assert problems == [] and tally["edits"] == 1 and tally["reparsed"] == 0, (problems, tally)


def test_the_census_refuses_a_stale_row_and_an_edit_that_does_not_parse():
    """The negative controls, in memory. A real rdm row's mutant whose first old
    text is changed so that it stands nowhere is refused as STALE with both
    counts. The same row's mutant with an unclosed bracket added after its
    first old text is refused as SYNTAX by the changed-part parse, and with a
    new text equal to the old one as NO CHANGE. bug391's apply_all takes an old
    text that stands one time or more and refuses one that stands nowhere, in
    its own words. The row's own twin, the control of the control, passes."""
    row = next(r for r in rdm_controls.ROWS if r["mutant"][0][0] == rdm_controls.MAIN)
    rel, old, new, want = row["mutant"][0]

    stale = (row["row"], "mutant", [(rel, old + "\x00 made stale\n", new, want)])
    tally, problems = _census("rdm_controls", [stale])
    assert problems == [("rdm_controls", "STALE", row["row"], "mutant", rel,
                         "found 0, want %d" % want, (old + "\x00 made stale\n")[:80])], problems

    broken = (row["row"], "mutant", [(rel, old, old + "    _never_closed = (\n", want)])
    tally, problems = _census("rdm_controls", [broken])
    assert [p[:5] for p in problems] == [("rdm_controls", "SYNTAX", row["row"], "mutant", rel)], problems
    assert tally["parsed"] == 1

    idle = (row["row"], "mutant", [(rel, old, old, want)])
    tally, problems = _census("rdm_controls", [idle])
    assert [p[:5] for p in problems] == [("rdm_controls", "NO CHANGE", row["row"], "mutant", rel)], problems

    # The longest whole line of the old text, so that it stands in main.py in either line end, and a
    # comment after it changes the file and nothing the parser reads.
    line = max((part for part in old.split("\n")[:-1] if part.strip() and not part.endswith("\\")), key=len)
    for text, bad in ((line, []), (line + "\x00 made stale", ["STALE"])):
        _, problems = _census("bug391_mutation_controls", [(row["row"], "any", [(text, text + "  # any")])])
        assert [p[1] for p in problems] == bad, problems
        assert all(p[5].startswith("anchor not found in main:\n") and p[4] == rel for p in problems), problems

    twin = (row["row"], "twin", list(row["twin"]))
    tally, problems = _census("rdm_controls", [twin])
    assert problems == [] and tally["parsed"] == 1 and tally["edits"] == len(row["twin"]), (problems, tally)


# -- the copies held against their runners, on made-up files -----------------------

_MADE_UP = "made_up_for_the_cross_test.py"
_LF = "def f():\n    a = 1\n    return a\n\n\ndef k():\n    return a\n"
_TEXTS = {"LF": _LF, "CRLF": _LF.replace("\n", "\r\n"), "mixed": _LF.replace("\n", "\r\n", 1)}
_EDIT_SETS = {
    "stands once": [("    a = 1\n", "    a = 2\n")],
    "stands nowhere": [("    a = 3\n", "    a = 4\n")],
    "stands twice": [("    return a\n", "    return -a\n")],
    "across lines": [("    return a\n\n\ndef k():\n", "    return a\n\n\ndef k2():\n")],
    "written in CRLF": [("    a = 1\r\n", "    a = 7\r\n")],
    "the first makes the second's place": [("    a = 1\n", "    a = 1\n    b = 2\n"), ("    b = 2\n", "    b = 3\n")],
    "the first removes the second's place": [("    a = 1\n", "    a = 0\n"), ("    a = 1\n", "    a = 5\n")],
    "a rename before the site": [("def f():\n", "def g():\n"), ("    a = 1\n", "    a = 6\n")],
}


class _Planted(Exception):
    """Raised in place of a runner's diff: after the runner wrote the plant, before its pytest."""


def _forget_made_up():
    for kept in (_TEXT, _BOUNDS, _SPANS):
        kept.pop(_MADE_UP, None)


def _census_side(name, text, plant_edits, judged=False):
    """("placed", [(path, text)]) or ("refused", problems): the census on one
    made-up file, by the registry's rule alone, or with the change and the
    parse checks too (judged)."""
    _TEXT[_MADE_UP] = text
    try:
        plant = ("made up", "made up", plant_edits)
        edited, problems = (_outcome(name, plant, _tally()) if judged else APPLIERS[name](plant, _tally()))
    finally:
        _forget_made_up()
    return ("refused", problems) if problems else ("placed", edited)


def _write_made_up(tmp, text):
    (tmp / _MADE_UP).write_bytes(text.encode("utf-8"))


def _by_apply_edits(runner):
    """rdm_controls.apply_edits or cf_controls.apply_edits, on a made-up tree."""
    def run(tmp, monkeypatch, text, edits):
        _write_made_up(tmp, text)
        try:
            runner.apply_edits(str(tmp), [(_MADE_UP, old, new, 1) for old, new in edits])
        except runner.Stale as refused:
            return "refused", str(refused)
        return "placed", [(_MADE_UP, (tmp / _MADE_UP).read_bytes().decode("utf-8"))]
    return run


def _by_plan(runner, plant_of, after_of):
    """rj_triage_controls.plan or ticket_redaction_controls.plan, with WT the
    made-up tree (plan reads the file and writes nothing)."""
    def run(tmp, monkeypatch, text, edits):
        _write_made_up(tmp, text)
        monkeypatch.setattr(runner, "WT", tmp)
        try:
            planned = runner.plan(plant_of([(_MADE_UP, old, new) for old, new in edits]))
        except runner.Refused as refused:
            return "refused", str(refused)
        return "placed", [after_of(p) for p in planned]
    return run


def _by_janitor_run(tmp, monkeypatch, text, edits):
    """janitor_selftest_controls.run itself, with its git answered (a clean
    tree) and its diff stopping the run after the plant is written."""
    ((old, new),) = edits
    _write_made_up(tmp, text)
    seen = {}

    def diff_then_stop(before, after, *args, **kwargs):
        seen["text"] = "".join(after)
        raise _Planted()
    monkeypatch.setattr(janitor_selftest_controls, "ROOT", str(tmp))
    monkeypatch.setattr(janitor_selftest_controls, "_git", lambda *args: "" if args[0] == "status" else "made up\n")
    monkeypatch.setattr(janitor_selftest_controls, "difflib", types.SimpleNamespace(unified_diff=diff_then_stop))
    plant = {"name": "made up", "why": "made up", "file": _MADE_UP, "old": old, "new": new, "red": [], "green": []}
    try:
        verdict = janitor_selftest_controls.run(plant, io.StringIO(), None)
    except _Planted:
        return "placed", [(_MADE_UP, seen["text"])]
    assert verdict.startswith("FAILED ("), verdict
    return "refused", verdict


def _by_run_plant(tmp, monkeypatch, text, edits):
    """mutation_runner.run_plant itself, with its git answered (a clean tree
    at the pinned head) and its diff stopping the run after the plant is
    written."""
    ((old, new),) = edits
    _write_made_up(tmp, text)
    seen = {}

    def diff_then_stop(log, rel, before, after):
        seen["text"] = after
        raise _Planted()
    monkeypatch.setattr(mutation_runner, "WT", tmp)
    monkeypatch.setattr(mutation_runner, "clean_tree", lambda log, where: True)
    monkeypatch.setattr(mutation_runner, "git", lambda log, args, echo=True: (0, "made up"))
    monkeypatch.setattr(mutation_runner, "diff", diff_then_stop)
    log = mutation_runner.Log(tmp / "made_up.log", [], quiet=True)
    plant = mutation_runner.Plant(name="made up", kind="control", target="wt:" + _MADE_UP, old=old, new=new)
    try:
        ok = mutation_runner.run_plant(log, 1, plant, {}, {}, "made up")
    except _Planted:
        return "placed", [(_MADE_UP, seen["text"])]
    assert ok is False, log.buf.getvalue()
    return "refused", log.buf.getvalue()


# name -> (the runner's own function, made to run on a made-up tree; does a plant carry several edits?)
_RUNNERS = {
    "rdm_controls": (_by_apply_edits(rdm_controls), True),
    "cf_controls_rows": (_by_apply_edits(cf_controls), True),
    "rj_triage_controls": (_by_plan(rj_triage_controls,
                                    lambda edits: rj_triage_controls.Plant("made up", "made up", "mutant", "",
                                                                           edits, []),
                                    lambda p: (p[0], p[3].decode("utf-8"))), True),
    "ticket_redaction_controls": (_by_plan(ticket_redaction_controls,
                                           lambda edits: ticket_redaction_controls.Plant(
                                               "made up", "made up", "mutant", "", edits, []),
                                           lambda p: (p[1], p[3].decode("utf-8"))), True),
    "janitor_selftest_controls": (_by_janitor_run, False),
    "mutation_runner": (_by_run_plant, False),
}


def test_bug391_plants_go_in_with_the_line_ends_of_the_checkout():
    """bug391_mutation_controls holds its texts in LF and main() keeps the line
    ends that the checkout gave each file. On a made-up text in LF and on the
    same text in CRLF, apply_all plants each edit set of one that stands, one
    line or several, with that text's own line ends and changes no other line.
    Without the runner's _with_line_ends_of an edit of a whole line or more is
    refused on the CRLF text."""
    apply_all = bug391_mutation_controls.apply_all
    for set_name in ("stands once", "across lines", "the first makes the second's place"):
        edits = _EDIT_SETS[set_name]
        want = _LF
        for old, new in edits:
            assert want.count(old) == 1, (set_name, old)
            want = want.replace(old, new)
        assert apply_all({"main": _TEXTS["LF"]}, edits) == {"main": want}, set_name
        assert apply_all({"main": _TEXTS["CRLF"]}, edits) == {"main": want.replace("\n", "\r\n")}, set_name
    for text in _TEXTS.values():
        with pytest.raises(SystemExit, match="anchor not found in main"):
            apply_all({"main": text}, _EDIT_SETS["stands nowhere"])


def test_each_copied_rule_does_what_its_runner_does(tmp_path, monkeypatch):
    """Each copy against its runner's own function, on every made-up text and
    edit set (the one-edit registries take the one-edit sets): both refuse, or
    both place the same text. Each registry must both place and refuse, so
    that the comparison is seen to compare."""
    differ, kinds = [], {}
    for name, (runner, several) in _RUNNERS.items():
        for text_name, text in _TEXTS.items():
            for set_name, edits in _EDIT_SETS.items():
                if len(edits) > 1 and not several:
                    continue
                ours = _census_side(name, text, [(_MADE_UP, old, new, 1) for old, new in edits])
                theirs = runner(tmp_path, monkeypatch, text, edits)
                kinds.setdefault(name, set()).add(theirs[0])
                if ours[0] != theirs[0] or (ours[0] == "placed" and ours[1] != theirs[1]):
                    differ.append((name, text_name, set_name, ours, theirs))
    assert differ == [], differ
    assert kinds == {name: {"placed", "refused"} for name in _RUNNERS}, kinds


_SPAN_SETS = {
    "stands once": [("f", "    a = 1\n", "    a = 2\n")],
    "stands nowhere in its span": [("k", "    a = 1\n", "    a = 2\n")],
    "stands twice in its span": [("f", "a", "b")],
    "the span's last line end": [("f", "    return a\n", "    return b\n")],
    "a name defined nowhere": [("h", "    a = 1\n", "    a = 2\n")],
    "the first makes the second's place": [("f", "    a = 1\n", "    a = 1\n    b = 2\n"),
                                           ("f", "    b = 2\n", "    b = 3\n")],
    "the first removes the second's place": [("f", "    a = 1\n", "    a = 0\n"), ("f", "    a = 1\n", "    a = 5\n")],
    "a rename before the span": [("f", "def f():\n", "def g():\n"), ("f", "    a = 1\n", "    a = 6\n")],
    "a rename, then the renamed span": [("f", "def f():\n", "def g():\n"), ("g", "    a = 1\n", "    a = 6\n")],
    "an edit that moves the next span": [("f", "    a = 1\n", "    a = 1\n    c = 0\n"), ("k", "return a", "return 0")],
    "an edit that breaks the parse, then another": [("f", "    a = 1\n", "    a = (\n"), ("k", "return a", "return 0")],
}


def _by_mutated_files(tmp, monkeypatch, text, edits):
    """discord_collection_controls.mutated_files itself, with ROOT the made-up
    tree (it reads the file, parses the result and writes nothing)."""
    _write_made_up(tmp, text)
    monkeypatch.setattr(discord_collection_controls, "ROOT", tmp)
    variant = {"edits": [discord_collection_controls.E(_MADE_UP, span, old, new) for span, old, new in edits]}
    try:
        files = discord_collection_controls.mutated_files(variant)
    except (ValueError, SyntaxError, SystemExit) as refused:
        return "refused", "%s: %s" % (type(refused).__name__, refused)
    return "placed", [(path, after.decode("utf-8")) for path, (_, after, _) in files.items()]


def test_the_span_rule_does_what_its_runner_does(tmp_path, monkeypatch):
    """The census's discord rule (the base's span for a first edit, apply_edit
    for every placing, its own read_text) against the runner's mutated_files,
    on every made-up text and span set: both refuse, or both place the same
    text. Then the review's example: an edit that renames def f to def g and
    one that looks inside f are refused, with the runner's own words."""
    name = "discord_collection_controls"
    differ, kinds = [], set()
    for text_name, text in _TEXTS.items():
        for set_name, edits in _SPAN_SETS.items():
            ours = _census_side(name, text, [(_MADE_UP, old, new, span) for span, old, new in edits], judged=True)
            theirs = _by_mutated_files(tmp_path, monkeypatch, text, edits)
            kinds.add(theirs[0])
            if ours[0] != theirs[0] or (ours[0] == "placed" and ours[1] != theirs[1]):
                differ.append((text_name, set_name, ours, theirs))
    assert differ == [], differ
    assert kinds == {"placed", "refused"}, kinds
    edits = _SPAN_SETS["a rename before the span"]
    ours = _census_side(name, _LF, [(_MADE_UP, old, new, span) for span, old, new in edits], judged=True)
    theirs = _by_mutated_files(tmp_path, monkeypatch, _LF, edits)
    assert theirs == ("refused", "ValueError: %s: 0 definitions of f" % _MADE_UP), theirs
    assert ours == ("refused", [(name, "STALE", "made up", "made up", _MADE_UP, theirs[1], "    a = 1\n")]), ours


def test_the_train_registry_edits_a_file_this_tree_does_not_hold():
    """Why the tenth registry is not in the census, held: its runner edits
    scripts/deploy/release_train.py alone, and git holds no such file in this
    tree. When the train enters the tree this fails; then add
    tools/train_pin/train_controls.py to the census in its runner's rule
    (train_mutations.main: each row's old text exactly once in the train,
    src.replace(old, new) for the mutant and twin_source for the twin, each
    on the pristine train)."""
    runner = (ROOT / TRAIN_RUNNER).read_text(encoding="utf-8")
    assert 'TRAIN = ROOT / "scripts" / "deploy" / "release_train.py"' in runner
    assert (ROOT / TRAIN_REGISTRY).is_file()
    got = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "--", TRAIN_FILE],
                         capture_output=True, text=True)
    assert got.returncode == 1 and "did not match" in got.stderr, (got.returncode, got.stderr)
