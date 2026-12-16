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
this tree. A plant that holds no edit, and one whose edits leave a file as it
was, is refused too: it plants nothing, whatever its old text says.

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
  ends and a byte order mark, an old text that stands 0, 1 and 2 times, a row
  that wants 2, two edits where the first makes or removes the second's
  place, a rename before the site, and edits on two files. Both have to place
  the same texts, or refuse for the same reason. The runners' git and pytest
  steps are replaced there, so no process starts.
  The copies: rdm_controls.apply_edits, cf_controls.apply_edits,
  rj_triage_controls.plan, ticket_redaction_controls.plan,
  janitor_selftest_controls.run (it refuses a file with mixed line ends; so
  does this), mutation_runner.run_plant, and discord_collection_controls
  .read_text and .span_of over the base (see below).

Discord spans: every edit is placed by the runner's apply_edit, with span_of
answered from names and lines that the census read by a copy of its walk, in
its words. For the first edit of a plant on a file they come from the base's
one parse; for every later one from a parse of the edited text, as the runner
makes it, and for a file that begins with a byte order mark too, which that
parse refuses. On main.py such a parse takes seconds. The names of the last
edited text are kept, because rows that share their first edit leave the same
text to the second. The census prints the count of these parses as
"reparsed".

The parse of the changed parts. Each edited .py file must still parse. main.py
is about 94,000 lines and one ast.parse of it takes seconds; with several
hundred plants on it, a whole parse per plant would take far longer than the
test may. So the base file is parsed once, for its bounds. A line start is a
bound when the first token of a top-level statement stands there, at column 0
(the "@" of its first decorator, when it has one), every earlier top-level
statement ends on an earlier line, and the line before does not end in a
backslash. A file with a lone carriage return, which ends a line for the
parser and not here, has its two ends and no bound between them. Per plant
only the changed parts are parsed: each runs from the last bound before a
character that differs to the next line start where a later bound statement
of the base stands again. What lies between two parts is base text from bound
to bound, which parses. A part that parses alone leaves no bracket, string or
continuation open (the parser refuses a text that ends in a continued line),
so at every bound the parser starts a new statement at column 0 and the file's
statements are the parts' statements one after the other: the edited file
parses when every part does. When a part does not parse, the whole edited file
is parsed, and that decides. One test holds this rule against the whole text's
parse, for every edit of a few characters in small texts. Neither way covers
what ast.parse accepts and only compile() refuses, such as "return" or "await"
outside a function, "break" outside a loop, "nonlocal" at module level, or a
late "from __future__" import.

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

The last part holds two rules that the runners keep by themselves, on made-up
files and results: what bug391_mutation_controls.main writes, restores and
leaves standing, and which red discord_collection_controls.judge takes for
the row's own.
"""

import ast
import bisect
import contextlib
import functools
import io
import json
import os
import random
import re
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
_LAST = {}      # "text": the last edited text that _names_of parsed, "names": its defs and assignments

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
    except SystemExit as refused:       # "anchor not found in <key>:\n<old>" or "mixed line ends in <key>: ..."
        words = str(refused)
        key = words.partition(":")[0].rpartition(" ")[2]
        what = "MIXED" if words.startswith("mixed line ends in ") else "STALE"
        return [], [(what, row, kind, _BUG391_RELS.get(key, key), words)]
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


def _names_of(text):
    """_named of a text as it stands, parsed as span_of parses it: what
    ast.parse refuses, a byte order mark too, raises here as it does there.
    The names of the last text are kept, the tree is not."""
    if _LAST.get("text") != text:
        _LAST.clear()
        _LAST.update(names=_named(ast.parse(text).body), text=text)
    return _LAST["names"]


def _span(rel, names, name):
    """span_of(text, name, rel) read from the names of the text: the same walk
    (a def or class matches by name at every step, an assignment only at the
    last), the same lines and the same words when the name is not one."""
    parts, scope, node = name.split("."), names, None
    for i, part in enumerate(parts):
        hits = [n for n in scope if part in n[1] and (n[0] or i == len(parts) - 1)]
        if len(hits) != 1:
            raise ValueError(f"{rel}: {len(hits)} definitions of {'.'.join(parts[:i + 1])}")
        node = hits[0]
        scope = node[4]
    return node[2], node[3]


def _apply_at_span(rel, text, edit, names):
    """discord_collection_controls.apply_edit itself, with its span_of answered
    from the names of the text: the runner's own placing, without a second
    parse of the same text."""
    runner = discord_collection_controls
    real = runner.span_of
    runner.span_of = lambda _text, name, _path: _span(rel, names, name)
    try:
        return runner.apply_edit(text, edit)
    finally:
        runner.span_of = real


def _apply_in_span(plant, tally):
    """(edited texts by path, problems) for one variant, as
    discord_collection_controls.mutated_files makes it: per file, in the order
    the files first appear, its read_text (a file with mixed line ends is
    refused; CRLF read as LF and written back), then each edit of the file in
    order through apply_edit. The first edit's names come from the base's
    parse, every later one's from a parse of the edited text. The base's parse
    leaves out a byte order mark, which the runner's own parse refuses, so
    the names of a text that begins with one come from _names_of too."""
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
                if k == 0 and not text.startswith(chr(0xFEFF)):
                    _bounds(rel)
                    names = _SPANS[rel]
                else:
                    tally["reparsed"] += _LAST.get("text") != text
                    names = _names_of(text)
                text, _ = _apply_at_span(rel, text, edit, names)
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
    """The first line of a definition as discord_collection_controls.span_of
    takes it: a decorator counts by its expression, which can stand below its
    "@"."""
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", ())])


def _ends_in_backslash(text, end):
    """Whether the last line of text[:end] ends in a backslash."""
    return text.endswith(("\\\n", "\\\r\n"), 0, end)


def _bounds(rel):
    """The bounds of the base text, as the head states them, with 0 and the
    text's length. "x = (\\n 1); y = 2\\n" has none inside: y starts on the
    line where x ends. The same parse fills _SPANS[rel] for _apply_in_span."""
    if rel not in _BOUNDS:
        base = _source(rel)
        skip = 1 if base.startswith(chr(0xFEFF)) else 0      # a byte order mark: ast.parse takes none in a str
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(base[skip:], filename=rel)
        starts, inner, ended = _line_starts(base), set(), 0
        # A lone carriage return ends a line in the parser's count and not in starts: no bound inside.
        for node in tree.body if base.count("\r") == base.count("\r\n") else ():
            line, first = _first_line(node), node.col_offset == 0
            if getattr(node, "decorator_list", ()):
                # Between the "@" and its expression stand brackets, comments and line ends alone, so the
                # first line above that begins with "@" is the statement's own.
                while line > ended and not base.startswith("@", starts[line - 1]):
                    line -= 1
                first = line > ended
            if line > ended and first and not _ends_in_backslash(base, starts[line - 1]):
                inner.add(starts[line - 1])
            ended = max(ended, node.end_lineno)
        _SPANS[rel] = _named(tree.body)
        del tree
        _BOUNDS[rel] = sorted({0, len(base)} | inner)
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


def _parse_problem(rel, edited):
    """The edited text's syntax error, or None. A part can fail alone where
    the whole text parses (its end fell inside a string, after a decorator, or
    after a backslash that goes on into the next line, which the part does not
    hold); then the whole text goes to the parser and decides."""
    for start, end in _changed_parts(rel, edited):
        if _syntax_error(rel, edited[start:end]) is not None:
            return _syntax_error(rel, edited)
    return None


# -- the census -------------------------------------------------------------------

def _tally():
    return {"rows": set(), "plants": 0, "edits": 0, "frozen": 0, "reparsed": 0, "parsed": 0, "unparsed": 0}


def _outcome(name, plant, tally):
    """(edited texts by path, problems) of one plant: its edits applied by its
    registry's rule, then each edited file held to a change and, for a .py
    file, to the parse. A plant that holds no edit leaves no file to hold to
    anything, so it is a problem by itself."""
    row, kind, _ = plant
    edited, found = APPLIERS[name](plant, tally)
    problems = [(name,) + p for p in found]
    if not problems and not edited:
        problems = [(name, "NO EDIT", row, kind, "", "the plant holds no edit")]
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


@contextlib.contextmanager
def _sources(files):
    """Made-up texts by path as the census's sources, for the block alone."""
    _TEXT.update(files)
    try:
        yield
    finally:
        for kept in (_TEXT, _BOUNDS, _SPANS):
            for rel in files:
                kept.pop(rel, None)


def test_the_parse_reads_every_changed_part_and_the_whole_text_decides():
    """The parse's own controls, on a made-up file of nine functions, then the
    review's example: two statements that share a line."""
    rel = "made up for this test.py"
    one = "def f%d():\n    return %d\n\n\n"
    base = "".join(one % (n, n) for n in range(9))
    with _sources({rel: base}):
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
        # A part whose last line ends in a backslash goes on into "def f3():", which it does not hold. The
        # parser refuses such a part by itself, so the whole text decides, and that does not parse.
        slashed = base.replace("    return 2\n\n\n", "    return 22\n\n\nz = 1 \\\n")
        assert parts(slashed) == ["def f2():\n    return 22\n\n\nz = 1 \\\n"], parts(slashed)
        assert _syntax_error(rel, parts(slashed)[0]) is not None and _syntax_error(rel, slashed) is not None
        assert _parse_problem(rel, slashed) == _syntax_error(rel, slashed)
    # The review's example: y starts on the line where x ends, so that line start is no bound,
    # and the edit of "x = (" to "x = 0" is parsed with the line after it, and refused.
    base = "x = (\n 1); y = 2\n"
    with _sources({rel: base}):
        assert _bounds(rel) == [0, len(base)]
        edited = base.replace("x = (", "x = 0")
        assert [edited[a:b] for a, b in _changed_parts(rel, edited)] == [edited]
        assert _parse_problem(rel, edited).startswith("does not parse at line "), _parse_problem(rel, edited)


# Small texts, each with the lines after its first at which it has a bound. In each a statement begins, or a line
# ends, in a way that the line numbers of the parse alone do not show.
_SMALL = {
    "a decorator's expression below its @": ("a = 1\n@(\n  d\n)\ndef f(): pass\nb = 2\n", [2, 6]),
    "an @ with a backslash after it": ("a = 1\n@\\\nd\nclass C:\n  def m(s): pass\nb = 2\n", [2, 6]),
    "two decorators, and a second def": ("@d\n@(\ne)\ndef f(): pass\n@d\ndef g(): pass\n", [5]),
    "a statement on the line where one ends": ("a = (\n 1); b = 2\nc = 3\n", [3]),
    "a backslash after a semicolon, then a tab": ("a = 1; \\\n\tb = 2\nc = 3\n", [3]),
    "a backslash after a semicolon, then a form feed": ("a = 1; \\\n\x0c\tb = 2\nc = 3\n", [3]),
    "a backslash after a semicolon, then no space": ("a = 1; \\\nb = 2\nc = 3\n", [3]),
    "a string that holds a statement": ('a = """\nb = 2\n"""\nb = 2\nc = 3\n', [4, 5]),
    "an if and its else": ("if a:\n  b = 1\nelse:\n  b = 2\nc = 3\n", [5]),
    "a comment and a line that end in a backslash": ("a = 1\n# c \\\nb = 2\n\\\nc = 3\nd = 4\n", [6]),
    "a form feed before a statement": ("a = 1\n\x0cb = 2\nc = 3\n", [3]),
    "comments, a semicolon, no last line end": ("a = 1  # c\n\n# c\nb = 2;\nc = 3", [4, 5]),
    "a class and what follows it": ("class C:\n  def m(s):\n    return 1\n\n  x = 1\nb = 2\n", [6]),
    "CRLF": ("a = 1\r\n@(\r\n d)\r\ndef f(): pass\r\nb = 2\r\n", [2, 5]),
    "a lone carriage return": ("a = 1\rb = (\n 2)\nc = 3\n", []),
    "a byte order mark": (chr(0xFEFF) + "a = 1\nb = 2\nc = 3\n", [2, 3]),
}
_PIECES = ("", "#", "\\", "\\\n", "(", ")", '"', "\n", "\n ", ";", ":", " ", "\t", "\x0c", "\r", "@", chr(0xFEFF))


def test_the_parts_and_the_whole_text_always_give_one_answer():
    """The rule of the head against ast.parse of the whole text. In each small
    text none to three characters are replaced at every place by each of a few
    short pieces, then, at places drawn with a fixed seed, at two places at
    once: _parse_problem must refuse exactly what the whole text's parse
    refuses, in its words. Then the review's two examples: the "@(" above a
    decorator's expression turned into a comment, and the semicolon and the
    backslash taken out before an indented statement. The last one is a
    statement after such a backslash, at column 0, turned into an "if", which
    parses alone and not after a semicolon."""
    rel, draw, parses, refused = "made up for this test.py", random.Random(1216), 0, 0
    for name, (base, lines) in _SMALL.items():
        with _sources({rel: base}):
            assert _syntax_error(rel, base) is None, name
            starts = _line_starts(base)
            assert _bounds(rel) == [0] + [starts[line - 1] for line in lines] + [len(base)], (name, _bounds(rel))
            texts = {base[:at] + piece + base[at + size:]
                     for at in range(len(base) + 1) for size in range(4) for piece in _PIECES}
            for _ in range(300):
                at, then = sorted(draw.randrange(len(base) + 1) for _ in range(2))
                texts.add(base[:at] + draw.choice(_PIECES) + base[min(at + draw.randrange(4), then):then]
                          + draw.choice(_PIECES) + base[then + draw.randrange(4):])
            for text in texts:
                want = _syntax_error(rel, text)
                assert _parse_problem(rel, text) == want, (name, text, want)
                parses, refused = parses + (want is None), refused + (want is not None)
    assert parses > 5000 and refused > 5000, (parses, refused)
    for base, old, new in (("@(\n    deco\n)\ndef f(): pass\n", "@(", "#"),
                           ("a = 1; \\\n\tb = 2\n", "; \\", ""), ("a = 1; \\\n\x0c\tb = 2\n", "; \\", ""),
                           ("a = 1; \\\ni = 2\n", "i = 2", "if i: 2")):
        with _sources({rel: base}):
            got = _parse_problem(rel, base.replace(old, new))
            assert got is not None and got.startswith("does not parse at line "), (base, got)


def test_the_span_rule_counts_inside_its_definition_alone():
    """The negative controls of the span rule, on a small made-up file. An old
    text that stands in f is refused as STALE, in the runner's own words,
    under the name of another definition and under one that is defined
    nowhere, and placed under f. A second edit that looks for what the first
    one wrote is placed, on one parse of the edited file; a plant that begins
    with the same edit, as two rows of the registry do, makes no second parse
    of the same text."""
    name, rel, old = "discord_collection_controls", _MADE_UP, "    a = 1\n"
    with _sources({rel: _LF}):
        for span, words in (("k", "anchor occurs 0 times"), ("h", "0 definitions of h")):
            _, problems = _census(name, [("row", "wrong", [(rel, old, "    a = 2\n", span)])])
            assert [p[:5] for p in problems] == [(name, "STALE", "row", "wrong", rel)], problems
            assert words in problems[0][5], (words, problems)
        tally, problems = _census(name, [("row", "as it stands", [(rel, old, "    a = 2\n", "f")])])
        assert problems == [] and tally["edits"] == 1 and tally["reparsed"] == 0, (problems, tally)
        mark = "    # placed by the first edit\n"
        first, once = (rel, old, mark + old, "f"), _LF.replace(old, mark + old)
        _LAST.clear()
        for second, want, parses in (((rel, mark, "\n" + mark, "f"), once.replace(mark, "\n" + mark), 1),
                                     ((rel, "def k():\n", "def k(b):\n", "k"), once.replace("k()", "k(b)"), 0)):
            tally = _tally()
            got = _apply_in_span(("row", "two edits", [first, second]), tally)
            assert got == ([(rel, want)], []) and tally["reparsed"] == parses, (got, tally)


def test_the_census_refuses_a_stale_row_and_an_edit_that_does_not_parse():
    """The negative controls, in memory. A real rdm row's mutant whose first old
    text is changed so that it stands nowhere is refused as STALE with both
    counts. The same row's mutant with an unclosed bracket added after its
    first old text is refused as SYNTAX by the changed-part parse, and with a
    new text equal to the old one as NO CHANGE. bug391's apply_all takes an old
    text that stands one time or more and refuses one that stands nowhere, in
    its own words. The row's own twin, the control of the control, passes, and
    a plant that holds no edit is refused as NO EDIT beside it and by every
    registry's rule."""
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

    empty = (row["row"], "mutant", [])
    tally, problems = _census("rdm_controls", [empty, twin])
    assert problems == [("rdm_controls", "NO EDIT", row["row"], "mutant", "", "the plant holds no edit")], problems
    assert tally["plants"] == 2 and tally["edits"] == len(row["twin"]), tally
    assert [p[1] for name in APPLIERS for p in _census(name, [empty])[1]] == ["NO EDIT"] * len(APPLIERS)


# -- the copies held against their runners, on made-up files -----------------------

_MADE_UP = "made_up_for_the_cross_test.py"
_BESIDE = "made_up_beside_it.py"
_LF = "def f():\n    a = 1\n    return a\n\n\ndef k():\n    return a\n"
_LF_BESIDE = "x = 1\ny = 1\n"
# The ways in which a checkout or an editor can have written a file.
_FORMS = {
    "LF": lambda text: text,
    "CRLF": lambda text: text.replace("\n", "\r\n"),
    "mixed, one CRLF": lambda text: text.replace("\n", "\r\n", 1),
    "mixed, one LF": lambda text: text.replace("\n", "\r\n").replace("\r\n", "\n", 1),
    "one lone carriage return": lambda text: text.replace("\n", "\r", 1),
    "a byte order mark": lambda text: chr(0xFEFF) + text,
}
# Edits as the census holds them: (file, old text, new text, how often the old text has to stand).
_EDIT_SETS = {
    "stands once": [(_MADE_UP, "    a = 1\n", "    a = 2\n", 1)],
    "stands nowhere": [(_MADE_UP, "    a = 3\n", "    a = 4\n", 1)],
    "stands twice": [(_MADE_UP, "    return a\n", "    return -a\n", 1)],
    "stands twice and is wanted twice": [(_MADE_UP, "    return a\n", "    return -a\n", 2)],
    "stands once and is wanted twice": [(_MADE_UP, "    a = 1\n", "    a = 2\n", 2)],
    "a part of a line": [(_MADE_UP, "a = 1", "a = 8", 1)],
    "across lines": [(_MADE_UP, "    return a\n\n\ndef k():\n", "    return a\n\n\ndef k2():\n", 1)],
    "written in CRLF": [(_MADE_UP, "    a = 1\r\n", "    a = 7\r\n", 1)],
    "the first makes the second's place": [(_MADE_UP, "    a = 1\n", "    a = 1\n    b = 2\n", 1),
                                           (_MADE_UP, "    b = 2\n", "    b = 3\n", 1)],
    "the first removes the second's place": [(_MADE_UP, "    a = 1\n", "    a = 0\n", 1),
                                             (_MADE_UP, "    a = 1\n", "    a = 5\n", 1)],
    "a rename before the site": [(_MADE_UP, "def f():\n", "def g():\n", 1),
                                 (_MADE_UP, "    a = 1\n", "    a = 6\n", 1)],
    "two files": [(_MADE_UP, "    a = 1\n", "    a = 2\n", 1), (_BESIDE, "y = 1\n", "y = 2\n", 1)],
    "two files, then the first again": [(_MADE_UP, "    a = 1\n", "    a = 2\n", 1), (_BESIDE, "y = 1\n", "y = 2\n", 1),
                                        (_MADE_UP, "def k():\n", "def k2():\n", 1)],
    "two files, the second's text stands nowhere": [(_MADE_UP, "    a = 1\n", "    a = 2\n", 1),
                                                    (_BESIDE, "y = 3\n", "y = 4\n", 1)],
}


class _Planted(Exception):
    """Raised in place of a runner's diff: after the runner wrote the plant, before its pytest."""


def _reason(problem):
    """What a problem of the census says, as the functions below read it from a
    runner's refusal. A syntax error is told by its line: the runner's names
    no file, and the census words it in two ways."""
    what, _, _, rel, words = problem[:5]
    if what == "SYNTAX":
        return what, re.search(r"line \d+", words).group(0)
    return (what, rel) if what == "NO CHANGE" else (what, rel, words)


def _census_side(name, files, plant_edits, judged=False):
    """("placed", [(path, text)]) or ("refused", reasons): the census on
    made-up files, by the registry's rule alone, or with the change and the
    parse checks too (judged)."""
    plant = ("made up", "made up", plant_edits)
    with _sources(files):
        if judged:
            edited, problems = _outcome(name, plant, _tally())
            problems = [p[1:] for p in problems]
        else:
            edited, problems = APPLIERS[name](plant, _tally())
    return ("refused", [_reason(p) for p in problems]) if problems else ("placed", edited)


def _write_made_up(tmp, files):
    for rel, text in files.items():
        (tmp / rel).write_bytes(text.encode("utf-8"))


def _read_made_up(tmp, rel):
    return (tmp / rel).read_bytes().decode("utf-8")


def _by_apply_edits(runner):
    """rdm_controls.apply_edits or cf_controls.apply_edits, on a made-up tree."""
    def run(tmp, monkeypatch, files, edits):
        _write_made_up(tmp, files)
        try:
            runner.apply_edits(str(tmp), edits)
        except runner.Stale as refused:
            rel, found, want = re.fullmatch(r"(.+?): (\d+) occurrence\(s\) of .+, want (\d+)", str(refused)).groups()
            return "refused", [("STALE", rel, "found %s, want %s" % (found, want))]
        return "placed", [(rel, _read_made_up(tmp, rel)) for rel in dict.fromkeys(e[0] for e in edits)]
    return run


def _by_plan(runner, plant_of, after_of):
    """rj_triage_controls.plan or ticket_redaction_controls.plan, with WT the
    made-up tree (plan reads the file and writes nothing)."""
    def run(tmp, monkeypatch, files, edits):
        _write_made_up(tmp, files)
        monkeypatch.setattr(runner, "WT", tmp)
        try:
            planned = runner.plan(plant_of([e[:3] for e in edits]))
        except runner.Refused as refused:
            found, rel = re.match(r"made up: old text occurs (\d+) times in (.+), not exactly once",
                                  str(refused)).groups()
            return "refused", [("STALE", rel, "found %s, want 1" % found)]
        return "placed", [after_of(p) for p in planned]
    return run


def _by_janitor_run(tmp, monkeypatch, files, edits):
    """janitor_selftest_controls.run itself, with its git answered (a clean
    tree) and its diff stopping the run after the plant is written. The text
    is read from the file there, before the run puts the original back."""
    ((rel, old, new, _),) = edits
    _write_made_up(tmp, files)
    seen = {}

    def diff_then_stop(*args, **kwargs):
        seen["text"] = _read_made_up(tmp, rel)
        raise _Planted()
    monkeypatch.setattr(janitor_selftest_controls, "ROOT", str(tmp))
    monkeypatch.setattr(janitor_selftest_controls, "_git", lambda *args: "" if args[0] == "status" else "made up\n")
    monkeypatch.setattr(janitor_selftest_controls, "difflib", types.SimpleNamespace(unified_diff=diff_then_stop))
    plant = {"name": "made up", "why": "made up", "file": rel, "old": old, "new": new, "red": [], "green": []}
    try:
        verdict = janitor_selftest_controls.run(plant, io.StringIO(), None)
    except _Planted:
        return "placed", [(rel, seen["text"])]
    mixed = re.fullmatch(r"FAILED \((.+ mixes line endings: no needle can be placed)\)", verdict)
    if mixed:
        return "refused", [("MIXED", rel, mixed.group(1))]
    found = re.fullmatch(r"FAILED \(old text occurs (\d+) times\)", verdict).group(1)
    return "refused", [("STALE", rel, "found %s, want 1" % found)]


def _by_run_plant(tmp, monkeypatch, files, edits):
    """mutation_runner.run_plant itself, with its git answered (a clean tree
    at the pinned head) and its diff stopping the run after the plant is
    written. The text is read from the file there, before the run puts the
    original back."""
    ((rel, old, new, _),) = edits
    _write_made_up(tmp, files)
    seen = {}

    def diff_then_stop(*args, **kwargs):
        seen["text"] = _read_made_up(tmp, rel)
        raise _Planted()
    monkeypatch.setattr(mutation_runner, "WT", tmp)
    monkeypatch.setattr(mutation_runner, "clean_tree", lambda log, where: True)
    monkeypatch.setattr(mutation_runner, "git", lambda log, args, echo=True: (0, "made up"))
    monkeypatch.setattr(mutation_runner, "diff", diff_then_stop)
    log = mutation_runner.Log(tmp / "made_up.log", [], quiet=True)
    plant = mutation_runner.Plant(name="made up", kind="control", target="wt:" + rel, old=old, new=new)
    try:
        ok = mutation_runner.run_plant(log, 1, plant, {}, {}, "made up")
    except _Planted:
        return "placed", [(rel, seen["text"])]
    assert ok is False, log.buf.getvalue()
    found = re.search(r"-- occurrences of the plant's old text in (.+): (\d+) \(wants exactly 1\)", log.buf.getvalue())
    return "refused", [("STALE", found.group(1), "found %s, want 1" % found.group(2))]


def _any_edits(edits):
    return True


def _each_text_once(edits):
    return all(e[3] == 1 for e in edits)


def _one_edit(edits):
    return len(edits) == 1 and _each_text_once(edits)


# name -> (the runner's own function, made to run on a made-up tree; which edits a plant of it can hold)
_RUNNERS = {
    "rdm_controls": (_by_apply_edits(rdm_controls), _any_edits),
    "cf_controls_rows": (_by_apply_edits(cf_controls), _any_edits),
    "rj_triage_controls": (_by_plan(rj_triage_controls,
                                    lambda edits: rj_triage_controls.Plant("made up", "made up", "mutant", "",
                                                                           edits, []),
                                    lambda p: (p[0], p[3].decode("utf-8"))), _each_text_once),
    "ticket_redaction_controls": (_by_plan(ticket_redaction_controls,
                                           lambda edits: ticket_redaction_controls.Plant(
                                               "made up", "made up", "mutant", "", edits, []),
                                           lambda p: (p[1], p[3].decode("utf-8"))), _each_text_once),
    "janitor_selftest_controls": (_by_janitor_run, _one_edit),
    "mutation_runner": (_by_run_plant, _one_edit),
}


def _seen(side):
    return {"placed"} if side[0] == "placed" else {reason[0] for reason in side[1]}


def test_each_copied_rule_does_what_its_runner_does(tmp_path, monkeypatch):
    """Each copy against its runner's own function, on every form of the
    made-up files and every edit set that a plant of it can hold: both place
    the same texts, or both refuse for the same reason. Each registry must
    both place and refuse, so that the comparison is seen to compare."""
    differ, seen = [], {}
    for name, (runner, holds) in _RUNNERS.items():
        for form_name, form in _FORMS.items():
            files = {_MADE_UP: form(_LF), _BESIDE: form(_LF_BESIDE)}
            for set_name, edits in _EDIT_SETS.items():
                if not holds(edits):
                    continue
                ours = _census_side(name, files, edits)
                theirs = runner(tmp_path, monkeypatch, files, edits)
                seen.setdefault(name, set()).update(_seen(theirs))
                if ours != theirs:
                    differ.append((name, form_name, set_name, ours, theirs))
    assert differ == [], differ
    assert seen == dict({name: {"placed", "STALE"} for name in _RUNNERS},
                        janitor_selftest_controls={"placed", "STALE", "MIXED"}), seen


_SPAN_LF = ("LIMIT = 3\nother = 4\n\n\n"
            "def f():\n    a = 1\n    return a\n\n\n"
            "def k():\n    return a\n\n\n"
            "class C:\n    size = 1\n\n    def m(self):\n        return 1\n\n\n"
            "def twice():\n    return 1\n\n\n"
            "def twice():\n    return 2\n\n\n"
            "@(\n    staticmethod\n)\ndef d():\n    return 4\n")


def _in(span, old, new, rel=_MADE_UP):
    """An edit as _discord_plants yields it: its fourth place names the definition."""
    return rel, old, new, span


# Each set has one reason at most to be refused for.
_SPAN_SETS = {
    "stands once": [_in("f", "    a = 1\n", "    a = 2\n")],
    "stands nowhere in its span": [_in("k", "    a = 1\n", "    a = 2\n")],
    "stands twice in its span": [_in("f", "a", "b")],
    "the span's last line end": [_in("f", "    return a\n", "    return b\n")],
    "a name defined nowhere": [_in("h", "    a = 1\n", "    a = 2\n")],
    "a name defined twice": [_in("twice", "return 1", "return 3")],
    "an assignment of the module": [_in("LIMIT", "3", "5")],
    "a name below an assignment": [_in("LIMIT.x", "3", "5")],
    "a class": [_in("C", "size = 1", "size = 2")],
    "an assignment of a class": [_in("C.size", "1", "2")],
    "a method": [_in("C.m", "return 1", "return 2")],
    "a method that its class does not hold": [_in("C.n", "return 1", "return 2")],
    "a decorator's expression below its @": [_in("d", "    staticmethod\n", "    classmethod\n")],
    "an @ above its expression": [_in("d", "@(", "@(  # c")],
    "an edit that changes nothing": [_in("f", "    a = 1\n", "    a = 1\n")],
    "an edit that breaks the parse": [_in("f", "    a = 1\n", "    a = (\n")],
    "the first makes the second's place": [_in("f", "    a = 1\n", "    a = 1\n    b = 2\n"),
                                           _in("f", "    b = 2\n", "    b = 3\n")],
    "the first removes the second's place": [_in("f", "    a = 1\n", "    a = 0\n"),
                                             _in("f", "    a = 1\n", "    a = 5\n")],
    "a rename before the span": [_in("f", "def f():\n", "def g():\n"), _in("f", "    a = 1\n", "    a = 6\n")],
    "a rename, then the renamed span": [_in("f", "def f():\n", "def g():\n"), _in("g", "    a = 1\n", "    a = 6\n")],
    "an edit that moves the next span": [_in("f", "    a = 1\n", "    a = 1\n    c = 0\n"),
                                         _in("k", "return a", "return 0")],
    "an edit that breaks the parse, then another": [_in("f", "    a = 1\n", "    a = (\n"),
                                                    _in("k", "return a", "return 0")],
    "two files": [_in("f", "    a = 1\n", "    a = 2\n"), _in("y", "1", "2", _BESIDE)],
    "two files, then the first again": [_in("f", "    a = 1\n", "    a = 2\n"), _in("y", "1", "2", _BESIDE),
                                        _in("k", "return a", "return 0")],
    "two files, a name defined nowhere in the second": [_in("f", "    a = 1\n", "    a = 2\n"),
                                                        _in("z", "1", "2", _BESIDE)],
}


def _by_mutated_files(tmp, monkeypatch, files, edits):
    """discord_collection_controls.mutated_files itself, with ROOT the made-up
    tree (it reads the files, parses the results and writes nothing)."""
    _write_made_up(tmp, files)
    monkeypatch.setattr(discord_collection_controls, "ROOT", tmp)
    variant = {"edits": [discord_collection_controls.E(rel, span, old, new) for rel, old, new, span in edits]}
    try:
        planted = discord_collection_controls.mutated_files(variant)
    except SyntaxError as refused:
        return "refused", [("SYNTAX", "line %d" % refused.lineno)]
    except (ValueError, SystemExit) as refused:
        words, rel = str(refused), str(refused).partition(":")[0]
        if words == rel + ": the mutation changed nothing":
            return "refused", [("NO CHANGE", rel)]
        return "refused", [("MIXED", rel, words) if isinstance(refused, SystemExit)
                           else ("STALE", rel, "ValueError: " + words)]
    return "placed", [(rel, after.decode("utf-8")) for rel, (_, after, _) in planted.items()]


def test_the_span_rule_does_what_its_runner_does(tmp_path, monkeypatch):
    """The census's discord rule (each span from names that the census read,
    apply_edit for every placing, its own read_text) against the runner's
    mutated_files, on every form of the made-up files and every span set:
    both place the same texts, or both refuse for the same reason. Then the
    review's example in the runner's own words: an edit that renames def f to
    def g, and one that looks inside f."""
    name = "discord_collection_controls"
    differ, seen = [], set()
    for form_name, form in _FORMS.items():
        files = {_MADE_UP: form(_SPAN_LF), _BESIDE: form(_LF_BESIDE)}
        for set_name, edits in _SPAN_SETS.items():
            ours = _census_side(name, files, edits, judged=True)
            theirs = _by_mutated_files(tmp_path, monkeypatch, files, edits)
            seen |= _seen(theirs)
            if ours != theirs:
                differ.append((form_name, set_name, ours, theirs))
    assert differ == [], differ
    assert seen == {"placed", "STALE", "MIXED", "SYNTAX", "NO CHANGE"}, seen
    ours = _census_side(name, {_MADE_UP: _LF}, _SPAN_SETS["a rename before the span"], judged=True)
    assert ours == ("refused", [("STALE", _MADE_UP, "ValueError: %s: 0 definitions of f" % _MADE_UP)]), ours


# -- what two runners keep by themselves -------------------------------------------

def test_bug391_plants_go_in_with_the_line_ends_of_the_checkout(monkeypatch):
    """bug391_mutation_controls holds its texts in LF and main() keeps the line
    ends that the checkout gave each file. On a made-up text in LF and on the
    same text in CRLF, apply_all plants each edit set of one that stands, one
    line or several, with that text's own line ends and changes no other line.
    A text that mixes line ends is refused whole, with its counts, also where
    the old text stands: an edit goes in with one line end, so of three places
    it could plant one. The census gives that refusal as MIXED."""
    apply_all = bug391_mutation_controls.apply_all
    for set_name in ("stands once", "across lines", "the first makes the second's place"):
        edits = [(old, new) for _, old, new, _ in _EDIT_SETS[set_name]]
        want = _LF
        for old, new in edits:
            assert want.count(old) == 1, (set_name, old)
            want = want.replace(old, new)
        for form in ("LF", "CRLF"):
            assert apply_all({"main": _FORMS[form](_LF)}, edits) == {"main": _FORMS[form](want)}, (set_name, form)
    for form in ("LF", "CRLF"):
        with pytest.raises(SystemExit, match="^anchor not found in main:\n"):
            apply_all({"main": _FORMS[form](_LF)}, [("    a = 3\n", "    a = 4\n")])
    rel = _BUG391_RELS["main"]
    for form, counts in (("mixed, one CRLF", "1 CRLF, 6 LF, 0 CR"), ("mixed, one LF", "6 CRLF, 1 LF, 0 CR"),
                         ("one lone carriage return", "0 CRLF, 6 LF, 1 CR")):
        words = "mixed line ends in main: %s; nothing is planted" % counts
        with pytest.raises(SystemExit) as refused:
            apply_all({"main": _FORMS[form](_LF)}, [("a = 1", "a = 2")])
        assert str(refused.value) == words, (form, str(refused.value))
        monkeypatch.setitem(_TEXT, rel, _FORMS[form](_LF))
        got = _apply_bug391(("row", "red", [("a = 1", "a = 2")]), _tally())
        assert got == ([], [("MIXED", "row", "red", rel, words)]), got


_BACKUP = ".bug391-mutation-backup"
_OF_391 = {"main.py": "a = 1\r\nb = 1\r\n", "suite.py": "def test_a():\n    assert True\n"}


def _bug391_main(tmp, monkeypatch, capsys, suite, fails=lambda name, nth: False):
    """bug391_mutation_controls.main on the files main.py and suite.py of tmp,
    with one plant ("a = 1" to "a = 2", killed by test_a) and one inert twin:
    (what it returned, or the OSError it raised; what it printed; the name of
    each file it wrote to, in order). It connects to nothing; suite(tmp) gives
    the names of the tests that fail, in the place of the suite's run. A write
    for which fails(file name, how many so far) holds cuts its file short and
    raises, as a write to a full disk does."""
    runner, written, write = bug391_mutation_controls, [], Path.write_text

    def write_text(path, text, *args, **kwargs):
        written.append(path.name)
        if fails(path.name, len(written)):
            path.write_bytes(b"")
            raise OSError("made up: the disk is full")
        return write(path, text, *args, **kwargs)

    def ran():
        return {"failed": suite(tmp), "errored": set(), "collect_errors": [], "counts": {"passed": 2}, "ran": 2,
                "tail": "2 made-up tests", "rc": 0}
    with monkeypatch.context() as patch:
        patch.setenv("BUG391_TEST_PG_DSN", "made up: nothing connects")
        patch.setattr(Path, "write_text", write_text)
        patch.setattr(runner, "FILES", {"main": tmp / "main.py", "suite": tmp / "suite.py"})
        patch.setattr(runner, "MUTATIONS", [("M", "made up", [("a = 1\n", "a = 2\n")], ["test_a"]),
                                            ("TWIN", "made up", [("a = 1\n", "a = 1  # c\n")], [runner.ALL_GREEN])])
        patch.setattr(runner, "clean_slate", lambda: "")
        patch.setattr(runner, "run_suite", ran)
        try:
            out = runner.main()
        except OSError as error:
            out = error
    return out, capsys.readouterr().out, written


def _read_all(tmp):
    return {path.name: path.read_bytes().decode("utf-8") for path in tmp.iterdir()}


def _fails_when_planted(tmp):
    return {"test_a"} if "a = 2" in _read_made_up(tmp, "main.py") else set()


def test_bug391_main_writes_the_planted_file_alone_and_puts_it_back(tmp_path, monkeypatch, capsys):
    """Both rows behave; main.py is written for each plant and put back, with
    its own line ends; the file that no plant is in is never written; and the
    backups go when every file is proven the original."""
    _write_made_up(tmp_path, _OF_391)
    out, printed, written = _bug391_main(tmp_path, monkeypatch, capsys, _fails_when_planted)
    assert out == 0 and "2/2 controls behaved as required" in printed, (out, printed)
    assert written == ["main.py" + _BACKUP, "suite.py" + _BACKUP] + ["main.py"] * 4, written
    assert _read_all(tmp_path) == _OF_391


def test_bug391_main_writes_no_source_on_a_red_baseline(tmp_path, monkeypatch, capsys):
    """Nothing was planted, so there is nothing to put back: a source that is
    not written cannot be cut short."""
    _write_made_up(tmp_path, _OF_391)
    out, printed, written = _bug391_main(tmp_path, monkeypatch, capsys, lambda tmp: {"test_a"})
    assert out == 2 and "baseline is not a green verdict: ['test_a']" in printed, (out, printed)
    assert written == ["main.py" + _BACKUP, "suite.py" + _BACKUP], written
    assert _read_all(tmp_path) == _OF_391


def test_bug391_main_puts_back_a_file_that_a_failed_write_cut_short(tmp_path, monkeypatch, capsys):
    """The plant's own write fails with the file cut short: the file is put
    back, proven, and only then its backup goes."""
    _write_made_up(tmp_path, _OF_391)
    out, _, written = _bug391_main(tmp_path, monkeypatch, capsys, _fails_when_planted, lambda name, nth: nth == 3)
    assert isinstance(out, OSError) and written[2:] == ["main.py"] * 2, (out, written)
    assert _read_all(tmp_path) == _OF_391


def test_bug391_main_keeps_the_backups_when_a_file_cannot_be_put_back(tmp_path, monkeypatch, capsys):
    """Every write to main.py fails: the file is left cut short and the
    backups stand. The next start finds them and refuses, so that no new
    backup takes the place of the only good copy."""
    _write_made_up(tmp_path, _OF_391)
    out, _, _ = _bug391_main(tmp_path, monkeypatch, capsys, _fails_when_planted, lambda name, nth: name == "main.py")
    left = dict(_OF_391, **{"main.py": ""}, **{name + _BACKUP: text for name, text in _OF_391.items()})
    assert isinstance(out, OSError) and _read_all(tmp_path) == left, (out, _read_all(tmp_path))
    out, printed, written = _bug391_main(tmp_path, monkeypatch, capsys, _fails_when_planted)
    assert out == 2 and written == [] and "a backup of an earlier run stands: [" in printed, (out, written, printed)
    assert _read_all(tmp_path) == left


def test_bug391_main_names_a_file_that_moved_and_keeps_its_backup(tmp_path, monkeypatch, capsys):
    """The suite's file changes under the run: exit 3, its name and its
    backup's, which stands; the other file's backup goes."""
    def changes_its_own_file(tmp):
        (tmp / "suite.py").write_bytes(b"changed\n")
        return _fails_when_planted(tmp)
    _write_made_up(tmp_path, _OF_391)
    out, printed, _ = _bug391_main(tmp_path, monkeypatch, capsys, changes_its_own_file)
    assert out == 3 and "['suite'] DID NOT come back byte-identical" in printed, (out, printed)
    assert _read_all(tmp_path) == {"main.py": _OF_391["main.py"], "suite.py": "changed\n",
                                   "suite.py" + _BACKUP: _OF_391["suite.py"]}


def test_bug391_main_refuses_a_source_that_mixes_line_ends(tmp_path, monkeypatch, capsys):
    """Before the baseline and before a backup is written."""
    files = dict(_OF_391, **{"main.py": "a = 1\r\nb = 1\n"})
    _write_made_up(tmp_path, files)
    out, printed, written = _bug391_main(tmp_path, monkeypatch, capsys, _fails_when_planted)
    assert out == 2 and "mixed line ends in main: 1 CRLF, 1 LF, 0 CR; nothing is planted" in printed, (out, printed)
    assert written == [] and _read_all(tmp_path) == files, written


def test_the_discord_judge_takes_the_rows_own_assertion_alone():
    """Row 15 of discord_collection_controls, judged on made-up results. It is
    MET by the assertion that it states, with its control green. A test that
    goes red by anything else (a lost connection, a fixture's error, a
    pytest.fail) is NOT-ASSERTED, and an assertion that says something else is
    an EXPECT-MISS, also when the quoted source holds the stated words."""
    row = dict(next(v for v in discord_collection_controls.ROWS if v["row"] == "15"), controls=["a control"])
    lease = "0f3a2b4c-1111-4222-8333-444455556666"
    own = "AssertionError: (['%s'], [])\nassert [] == ['%s']" % (lease, lease)

    def judged(outcome, message, text="", control="passed"):
        named = {"outcome": outcome, "message": message, "text": text, "stdout": ""}
        results = {row["named"]: named, "a control": dict(named, outcome=control)}
        return discord_collection_controls.judge(row, results, 1)[0]
    assert judged("failed", own) == "MET"
    assert judged("failed", own, control="failed") == "CONTROL-RED"
    assert judged("failed", "ConnectionRefusedError: [Errno 111] Connect call failed") == "NOT-ASSERTED"
    assert judged("error", "failed on setup with \"%s\"" % own) == "NOT-ASSERTED"
    assert judged("error", own) == "NOT-ASSERTED"
    assert judged("failed", "Failed: the database gate refuses this name") == "NOT-ASSERTED"
    quoted = "    assert [] == ['%s']\nE   AssertionError: no lease was taken\nE   assert []" % lease
    assert judged("failed", "AssertionError: no lease was taken\nassert []", quoted) == "EXPECT-MISS"
    assert judged("passed", "") == "NOT-RED"
    assert discord_collection_controls.judge(row, {}, 1)[0] == "NO-RESULT"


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
