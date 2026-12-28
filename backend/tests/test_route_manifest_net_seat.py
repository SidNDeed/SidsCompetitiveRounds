"""Exhaustive API-route and formatter non-consumer gate for W1 telemetry."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha1
import ast
import inspect
import contextlib
import sys
import textwrap
import json
import typing
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.routing import APIRoute, APIWebSocketRoute
from starlette.routing import Mount

import flag_evidence
import main
from net_seat_contract import (
    STORAGE_FIELDS,
    assert_no_net_seat_sentinels,
    storage_sentinels,
)


MANIFEST_PATH = Path(__file__).with_name("route_manifest_net_seat.json")

# The closed class-to-schema table (admin evidence design 4.7 item 1): the
# fields each manifest row of a class carries, in order. The loader, the
# allowed-class assertion and the repinner all read this one table; a class
# not in it is refused everywhere, and a fingerprinted class is one whose
# schema ends in `source_sha1`.
#   sentinel-exercised        checked by being RUN with all 50 sentinels
#   statically-nonconsumer    a static source review cleared its output
#   admin-authorized-consumer serves W1 columns, but only to an internal-key
#                             caller whose actor resolves to an admin
_IDENTITY_FIELDS = ("path", "methods", "module", "qualname")
ROUTE_CLASS_SCHEMA = {
    "sentinel-exercised": _IDENTITY_FIELDS,
    "statically-nonconsumer": _IDENTITY_FIELDS + ("source_sha1",),
    "admin-authorized-consumer": _IDENTITY_FIELDS + ("source_sha1",),
}
FINGERPRINTED_CLASSES = frozenset(
    cls for cls, fields in ROUTE_CLASS_SCHEMA.items() if "source_sha1" in fields)
# The enumeration is only exhaustive on the PINNED FastAPI: 0.141+ wraps
# include_router() targets as _IncludedRouter entries that app.routes never
# flattens, which silently drops every tournaments route from this gate.
PINNED_FASTAPI = next(
    line.split("==")[1].strip()
    for line in (Path(__file__).parents[1] / "api" / "requirements.txt").read_text(encoding="utf-8").splitlines()
    if line.startswith("fastapi==")
)

API_DIR = (Path(__file__).parents[1] / "api").resolve()

# ── The binding index ────────────────────────────────────────────────────
#
# r14 M7. Every previous version of this walk resolved a NAME to an OBJECT and
# then asked `inspect` for that object's source. An object has already thrown
# away the statement that bound it, and that erasure was the defect: a
# dataclass default that decides every persisted bracket row survived only
# because it happens to live inside a class, whose statement inspect can still
# recover. A raw SQL string 32 routes execute, a rank-tier table, a rate-limit
# tuple and a partial are the identical defect with no class to hide in -- all
# of them outside every fingerprint while this gate reported all-clear.
#
# So the node type is a first-party module-level BINDING, not a first-party
# object, and the source comes from parsing the module rather than from
# introspecting a value. The rule then never has to ask what KIND of thing a
# name denotes.
#
# Measured on this tree: 8 modules, 1282 bindings, ~5.3 s to build once per
# process. Re-measure when the index changes shape; a stale figure here is the
# kind of claim this gate exists to catch.

_DEF_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_BINDING_INDEX = {}


def _is_script_guard(node):
    """`if __name__ == ...:` -- a block that does not exist when the api imports
    the module.

    Indexed like any other guard until r15, which is how ordinary names from a
    bracket self-test (rows, ids, extras, sus) ended up inside two hundred route
    fingerprints: the cross-module walk resolves a handler's local name against
    every module, and a script-only binding is a binding as far as the index is
    concerned."""
    return (isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
            # r16: the exemption is for the canonical script guard ONLY. A `!=`
            # or an `in` on __name__ RUNS at import and stays indexed.
            and len(node.test.ops) == 1
            and isinstance(node.test.ops[0], ast.Eq)
            and len(node.test.comparators) == 1
            and isinstance(node.test.comparators[0], ast.Constant)
            and node.test.comparators[0].value == "__main__")


def _index_module(path):
    """{name: (kind, source segment, referenced names)} for every MODULE-SCOPE
    binding in one file.

    `kind` is "def" for FunctionDef/AsyncFunctionDef/ClassDef and "data" for
    Assign/AnnAssign. A def's segment starts at its first DECORATOR line, so a
    route's own decorator -- which carries its path and response_model -- is
    inside its fingerprint.

    Module-level If/Try/With bodies are recursed into, which is not optional:
    main binds `_PIL_AVAILABLE`/`_PILImage` inside a try/except, and 4 routes
    cover them. The block's CONTROLLING HEADER is prepended to every binding
    inside it, because the condition a binding exists under is part of what was
    reviewed -- without it the except clause deciding whether Pillow is
    available could be rewritten with no fingerprint moving.

    `if __name__ == "__main__":` is the one guard NOT recursed into. Its body
    does not exist when the api imports the module, and tournament_bracket's
    self-test binds ordinary names -- rows, ids, real, extras, s1, s2, sus --
    that a handler's own locals reference. Measured before this exclusion: 1008
    occurrences over 10 names, `sus` inside 194 route fingerprints. Editing a
    bracket self-test moved two hundred routes.

    A name bound more than once at module scope CONCATENATES its segments rather
    than replacing them, so a conditional rebinding cannot hide half its
    source."""
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    table = {}

    def segment(node):
        start = node.lineno
        for decorator in getattr(node, "decorator_list", ()):
            start = min(start, decorator.lineno)
        # `ast` ends a node at its last STATEMENT, but a binding's SOURCE runs
        # to the end of its block -- so a comment sitting after the last
        # statement, still inside the function, is dropped. That is exactly
        # where a rule gets written down, and the fidelity control below caught
        # it on this file's first run. Absorb trailing lines that are blank or
        # comments indented INSIDE the binding, and stop at the first line that
        # is anything else; buffered, so trailing blanks alone are not swept in.
        end = node.end_lineno
        pending = []
        for offset in range(node.end_lineno, len(lines)):
            stripped = lines[offset].strip()
            if not stripped:
                pending.append(offset)
                continue
            indent = len(lines[offset]) - len(lines[offset].lstrip())
            if stripped.startswith("#") and indent > node.col_offset:
                pending.append(offset)
                end = offset + 1
                continue
            break
        del pending
        return "".join(lines[start - 1:end])

    def referenced(node):
        names = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name):
                names.add(sub.id)
            elif isinstance(sub, ast.Attribute):
                names.add(sub.attr)
        return names

    def header_refs(node):
        """r2 (Sept 6): the names a block HEADER references -- the `if` test,
        the `with` expressions. `try:` has none of its own; each handler adds
        its exception type below. A header's TEXT was already fingerprinted,
        but the object a name in it denotes was not part of the closure: a
        tuple of exception classes or a feature flag could change what the
        block admits with no fingerprint moving."""
        if isinstance(node, ast.If):
            return referenced(node.test)
        if isinstance(node, ast.With):
            names = set()
            for item in node.items:
                names |= referenced(item.context_expr)
            return names
        return set()

    def guard_header(node):
        """The controlling line(s) of a module-level block -- `if ...:`,
        `try:`, `with ...:` -- down to its first statement. Prepended to every
        binding inside, because the condition a binding exists under is part
        of what was reviewed."""
        return "".join(lines[node.lineno - 1:node.body[0].lineno - 1])

    def handler_header(handler):
        """r16: an `except ...:` header, down to the handler's first
        statement. `guard_header` alone reused the `try:` line for every
        handler, so `except Exception` could become `except ImportError` --
        a different set of failures reaching a different binding -- with no
        fingerprint moving."""
        return "".join(lines[handler.lineno - 1:handler.body[0].lineno - 1])

    def part_header(previous, part):
        """r16: the `else:` / `finally:` header of a block's later part. The
        ast gives those parts no node of their own, so the header is the
        source between the last statement of the part before and the first
        statement of this one."""
        if not part:
            return ""
        return "".join(lines[previous.end_lineno:part[0].lineno - 1])

    def bind(name, kind, node, guard="", guard_refs=frozenset()):
        text, refs = guard + segment(node), referenced(node) | set(guard_refs)
        if name in table:
            prev_kind, prev_text, prev_refs = table[name]
            table[name] = (prev_kind, prev_text + text, prev_refs | refs)
        else:
            table[name] = (kind, text, refs)

    def visit(body, guard="", guard_refs=frozenset()):
        for node in body:
            if isinstance(node, _DEF_NODES):
                bind(node.name, "def", node, guard, guard_refs)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Name):
                            bind(sub.id, "data", node, guard, guard_refs)
            elif isinstance(node, ast.AnnAssign):
                if isinstance(node.target, ast.Name):
                    bind(node.target.id, "data", node, guard, guard_refs)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                # r15. An import binds a name, and WHICH object a name denotes
                # is part of what a handler does. Removing a batch-added
                # `DBAPIError` import moved no fingerprint at all, while the
                # deadlock path naming it stopped being a rollback-and-retry.
                #
                # Given their own kind so the affordability bound can count
                # them separately: a route references ~40 imported names, which
                # inflates the CLOSURE without inflating the DRIFT, because
                # import lines change far more rarely than code does.
                for alias in node.names:
                    bind(alias.asname or alias.name.split(".")[0], "import", node,
                         guard, guard_refs)
            elif isinstance(node, (ast.If, ast.Try, ast.With)):
                if _is_script_guard(node):
                    continue
                inner = guard + guard_header(node)
                inner_refs = guard_refs | header_refs(node)
                visit(node.body, inner, inner_refs)
                # r16: each later part carries ITS OWN header on top of the
                # block's, walked in source order so "the statement before"
                # is always the one the header follows.
                last = node.body[-1]
                for handler in getattr(node, "handlers", []):
                    handler_refs = inner_refs | (
                        referenced(handler.type) if handler.type is not None else set())
                    visit(handler.body, inner + handler_header(handler), handler_refs)
                    last = handler.body[-1]
                orelse = getattr(node, "orelse", [])
                if orelse:
                    visit(orelse, inner + part_header(last, orelse), inner_refs)
                    last = orelse[-1]
                finalbody = getattr(node, "finalbody", [])
                if finalbody:
                    visit(finalbody, inner + part_header(last, finalbody), inner_refs)

    visit(ast.parse(source).body)
    return {name: (kind, text, frozenset(refs))
            for name, (kind, text, refs) in table.items()}


def _binding_index():
    """{module stem: bindings} over every .py file in backend/api.

    Discovered from the DIRECTORY rather than from the modules the app happens
    to have imported: which files serve routes is a fact about today's routing
    table, and a helper does not stop being ours because the route that reached
    it moved."""
    if not _BINDING_INDEX:
        for path in sorted(API_DIR.glob("*.py")):
            _BINDING_INDEX[path.stem] = _index_module(path)
    return _BINDING_INDEX


_SEGMENT_MEMO = {}


def _segment(module, name):
    """THE source-text seam.

    Every byte that reaches a fingerprint comes through here, and every
    mutation control in this file patches THIS rather than `inspect.getsource`.
    That is what makes the controls test the shipped rule: a control that
    patches a function the rule no longer calls passes for the wrong reason.
    The memo is keyed, so a control evicts one key and restores it."""
    key = (module, name)
    if key not in _SEGMENT_MEMO:
        binding = _binding_index().get(module, {}).get(name)
        _SEGMENT_MEMO[key] = "" if binding is None else binding[1]
    return _SEGMENT_MEMO[key]


@contextlib.contextmanager
def _mutated_segment(module, name):
    """Edit ONE binding's source through the seam every fingerprint reads.

    Every mutation control in this file uses this. The previous controls
    patched `inspect.getsource`, which the rule called until this range and
    does not call now -- so they would have gone on passing while testing
    nothing at all. Patching the memo instead means a control can only pass if
    the shipped rule really does read that binding's text."""
    key = (module, name)
    original = _segment(module, name)
    assert original, f"{module}.{name} is not an indexed binding"
    _SEGMENT_MEMO[key] = original + "\n# mutation\n"
    try:
        yield
    finally:
        _SEGMENT_MEMO[key] = original


def _route_fingerprint(route):
    for entry in _route_identities([route]):
        return entry["source_sha1"]
    raise AssertionError("the route did not enumerate")


def _binding_kind(module, name):
    binding = _binding_index().get(module, {}).get(name)
    return None if binding is None else binding[0]


def _is_ours(obj):
    """Whether an object's source is ours to review. Used only to turn the
    app's own objects (endpoints, dependencies, response models, middleware)
    into index keys -- never to decide what the walk may step through."""
    try:
        return Path(inspect.getfile(obj)).resolve().parent == API_DIR
    except (TypeError, OSError):
        return False


def _binding_key(obj):
    """(module, name) for a first-party object, or None."""
    if not _is_ours(obj):
        return None
    module = getattr(obj, "__module__", None)
    name = getattr(obj, "__name__", None)
    if not module or not name:
        return None
    return (module, name)


def _walk_bindings(seeds, index=None):
    """{(module, name): kind} for every binding the seeds reach, seeds included.

    THREE TIERS, and the middle one is what keeps this affordable. A def or
    class is EXPANDED THROUGH -- every name inside it is followed. A data
    binding is followed only into OTHER DATA BINDINGS. An import is a leaf,
    except for the guards that SELECT it (Group 2 review, Sept 6).

    The middle tier is the whole cost control, not a compromise: letting a data
    binding follow names of any kind makes `app = FastAPI(...)` a hub that every
    route decorator references, and the measured median closure goes from 20 to
    179 -- every route dragging in most of the app, a fingerprint that certifies
    nothing because it always moves.

    Data-into-data was missing until r15 found what it cost: a data binding
    COMPOSED from other data bindings showed only the NAME of what it composed.
    `_DC_ELIGIBLE_TERMS` is built by concatenating `_DC_EVIDENCE_TERM`, so
    rewriting the rule that decides whether a disconnect report is accepted
    moved NO route fingerprint -- measured, 0 of 309 routes covered it. That is
    exactly the raw-SQL hole this method exists to close, one level of
    indirection further down.

    A bare name is resolved in the module it is written in first and then in
    every other indexed module, and EVERY match is folded in rather than the
    first -- on a name two modules share, both enter. That widens the reviewed
    surface rather than narrowing it, which is the only direction this gate may
    be wrong in."""
    index = _binding_index() if index is None else index
    reached = {}
    frontier = list(seeds)
    while frontier:
        key = frontier.pop()
        if key in reached:
            continue
        module, name = key
        binding = index.get(module, {}).get(name)
        if binding is None:
            continue
        kind, _text, refs = binding
        reached[key] = kind
        # An import names something defined outside this api. Its own line is
        # fingerprinted; there is nothing of ours beneath it to follow -- EXCEPT
        # the guards that select it (Group 2 review, Sept 6): under
        # `if FEATURE: import fast as engine / else: import slow as engine`
        # FEATURE decides which implementation a route runs. An import's refs
        # are only ever its block headers' names (r2), so following them costs
        # nothing on an unguarded import and closes the hole on a guarded one.
        order = [module] + [other for other in index if other != module]
        for ref in refs:
            for other in order:
                if ref not in index[other] or (other, ref) in reached:
                    continue
                if kind == "data" and index[other][ref][0] != "data":
                    continue
                frontier.append((other, ref))
    return reached


def _route_seeds(route):
    """Every first-party binding a route enters through, not just its handler.

    Recovered computedly from the app, never listed. A route's behaviour is
    also decided by the dependencies FastAPI resolves before the handler runs
    and by the response model it serialises through, and neither of those is
    referenced by name inside the handler body -- they are written in the
    decorator and the signature."""
    seeds = []
    endpoint = getattr(route, "endpoint", None)
    if endpoint is not None:
        key = _binding_key(endpoint)
        if key is not None:
            seeds.append(key)
    dependant = getattr(route, "dependant", None)
    if dependant is not None:
        stack = list(getattr(dependant, "dependencies", ()) or ())
        while stack:
            dependency = stack.pop()
            call = getattr(dependency, "call", None)
            if call is not None:
                key = _binding_key(call)
                if key is not None:
                    seeds.append(key)
            stack.extend(getattr(dependency, "dependencies", ()) or ())
    model = getattr(route, "response_model", None)
    if model is not None:
        pending = [model]
        while pending:
            annotation = pending.pop()
            args = typing.get_args(annotation)
            if args:
                pending.extend(a for a in args if a is not type(None))
                continue
            key = _binding_key(annotation)
            if key is not None:
                seeds.append(key)
    return sorted(set(seeds))


_CLOSURE_CACHE = {}


def _reached(seeds):
    """Memoised: the same seeds are asked for by the manifest build, by the
    affordability bound and by several assertions below."""
    key = tuple(seeds)
    cached = _CLOSURE_CACHE.get(key)
    if cached is None:
        cached = _walk_bindings(seeds)
        _CLOSURE_CACHE[key] = cached
    return cached


def _fingerprint_text(seeds):
    """The reviewed surface as text: every reached binding's segment, in a
    fixed order so the fingerprint does not depend on walk order."""
    return "".join(_segment(module, name)
                   for module, name in sorted(_reached(seeds)))


def _helper_closure(endpoint):
    """The identities a ROUTE HANDLER reaches, sorted, excluding its own seeds.
    Kept in this shape because several assertions below are written against
    it."""
    seeds = [_binding_key(endpoint)] if _binding_key(endpoint) else []
    return sorted(set(_reached(seeds)) - set(seeds))


# ── Entry points that are not routes ─────────────────────────────────────
#
# A route table is not the whole app. Middleware runs on every request,
# exception handlers decide what a failure returns, and the lifespan starts
# the background work. None of them appears in `app.routes`, so before this
# range every one of them was outside every fingerprint: editing the
# rate-limit gate moved nothing anywhere.


def _middleware_entry_points():
    """The first-party dispatch functions of the app's own middleware."""
    keys = []
    for middleware in getattr(main.app, "user_middleware", ()) or ():
        dispatch = (getattr(middleware, "kwargs", None) or {}).get("dispatch")
        if dispatch is not None:
            key = _binding_key(dispatch)
            if key is not None:
                keys.append(key)
    # SORTED, not `sorted(set(...))`. How many times a dispatch is registered
    # is part of what the app does to a request: registering the rate-limit
    # gate twice sends every request through the limiter twice, so a nominal
    # 20-per-10-seconds starts refusing at 11 — and a set erased the second
    # registration, leaving the manifest unmoved and this gate silent.
    return sorted(keys)


def _exception_handler_entry_points():
    """First-party exception handlers.

    The day predicted below arrived: RJ-4 registered
    `main._ffa_report_refusal_handler` for `FfaReportRefusal`, and the
    exhaustiveness assertion below caught it exactly as it was written to --
    two red tests on a manifest nobody had edited, which is what a gate that
    fails closed is for. It is a REQUEST-PATH surface: every FFA report
    refusal is serialised by it, so its body shape is reviewed here and
    fingerprinted like a route.

    ZERO-BYTE-2 registered the second, `main._storable_text_refusal_handler`
    for SQLAlchemy's `DBAPIError`. It answers 422 for the driver's refusal of
    text no bind can carry, in an http request, and raises every other error
    again (test_storable_text_gate.py, test_backstop_*).

    The assertion this replaces was "the section is empty". That was correct
    while it was true and is now the wrong shape, because it would have to be
    re-written for every handler ever added. What is asserted instead is the
    property that made the old one safe: the RAW handler set must be non-empty,
    proving the recovery still sees handlers at all, and the recovered
    first-party set must equal the manifest -- which the generic loop already
    checks for every section. A handler appearing or leaving therefore stays a
    review item, answerable only by editing the manifest's identity list by
    hand (repin_route_manifest.py refuses to do it)."""
    keys = []
    for handler in (getattr(main.app, "exception_handlers", None) or {}).values():
        key = _binding_key(handler)
        if key is not None:
            keys.append(key)
    return sorted(set(keys))


def _background_entry_points():
    """The first-party lifespan, recovered through the wrappers FastAPI puts
    around it.

    `app.router.lifespan_context` is not the app's lifespan: FastAPI merges
    lifespans, so what is stored is `merged_lifespan` closing over another
    `merged_lifespan` closing over ours. A one-level `__closure__` read finds
    nothing at all, which is a recovery that silently fingerprints an empty
    set. The walk below descends through nested closures and through
    `__wrapped__`/`func` wrappers, bounded by identity and depth.

    THE DEPTH IS NOT A COST CONTROL AND MUST NOT BE TUNED LIKE ONE. `seen` is
    what bounds the work -- every object is visited once -- so depth only
    decides how deep the chain may be before the recovery gives up. The chain
    grows by ONE LEVEL PER `include_router`, and `lifespan` itself is behind a
    `@asynccontextmanager` wrapper, so the real function sits one hop below the
    level that carries its name. At a bound of 8 it sat exactly at the edge:
    mounting one more router pushed it past, `_is_ours` refused the contextlib
    helper that was left, and this returned [] -- the empty set this docstring
    warns about, arrived at by a number rather than by a missing lifespan.
    (Measured on the wave B/C tree: four routers, the wrapper at depth 8 and
    the function at 9.) The bound is now far above any plausible router count,
    and `test_the_manifest_covers_every_non_route_entry_point` asserts the
    recovery is NON-EMPTY, so a future chain that outgrows even this fails
    loudly instead of fingerprinting nothing."""
    found, seen = [], set()

    def descend(obj, depth):
        if depth > 64 or id(obj) in seen or not callable(obj):
            return
        seen.add(id(obj))
        key = _binding_key(obj)
        if key is not None:
            found.append(key)
        for cell in (getattr(obj, "__closure__", None) or ()):
            try:
                value = cell.cell_contents
            except ValueError:
                continue
            if callable(value):
                descend(value, depth + 1)
        for attribute in ("__wrapped__", "func"):
            wrapped = getattr(obj, attribute, None)
            if callable(wrapped):
                descend(wrapped, depth + 1)

    descend(getattr(main.app.router, "lifespan_context", None), 0)
    return sorted(set(found))


def _entry_point_sections():
    """{section name: [(module, name)]} -- the three non-route sections."""
    return {
        "middleware": _middleware_entry_points(),
        "exception_handlers": _exception_handler_entry_points(),
        "background_entry_points": _background_entry_points(),
    }


MODULE_SRC = (Path(__file__).parents[1] / "api" / "main.py").read_text(encoding="utf-8")

SENTINEL_ROUTE = {
    "path": "/api/v1/matches/by-code/{code}",
    "methods": ["GET"],
    "module": "main",
    "qualname": "get_match_by_code",
}


def _joined_path(prefix: str, path: str) -> str:
    if not prefix:
        return path
    if path == "/":
        return prefix or "/"
    return prefix.rstrip("/") + "/" + path.lstrip("/")


def _route_identities(routes, prefix=""):
    identities = []
    for route in routes:
        if isinstance(route, Mount):
            identities.extend(
                _route_identities(route.routes, _joined_path(prefix, route.path))
            )
            continue
        if not isinstance(route, (APIRoute, APIWebSocketRoute)):
            continue
        path = _joined_path(prefix, route.path)
        if not path.startswith("/api/v1/"):
            continue
        endpoint = route.endpoint
        # A handler's fingerprint covers every module-level BINDING it reaches,
        # transitively — an extracted helper must not become a fingerprint
        # hole, and neither must a raw SQL string or a table of constants moved
        # out of the body. Sorted inside _fingerprint_text, so the value does
        # not depend on walk order.
        source_text = _fingerprint_text(_route_seeds(route))
        identities.append(
            {
                "path": path,
                "methods": sorted(getattr(route, "methods", ()) or ()),
                "module": endpoint.__module__,
                "qualname": endpoint.__qualname__,
                "source_sha1": sha1(source_text.encode("utf-8")).hexdigest(),
            }
        )
    return sorted(
        identities,
        key=lambda item: (
            item["path"],
            item["methods"],
            item["module"],
            item["qualname"],
        ),
    )


def _route_registration_order():
    """Route identities in the order Starlette will try to match them.

    r15. The manifest sorts, and sorting discards the one property that decides
    WHICH handler a request reaches: first match wins. Moving a dynamic
    `/players/{steam_id}` above a static `/players/search` leaves every identity
    and every fingerprint in this file untouched, while `/players/search`
    quietly starts being served as `steam_id="search"`.

    Rendered as strings so a reordering shows up in a diff as the two lines that
    swapped, rather than as a wall of moved JSON."""
    order = []

    def walk(routes, prefix=""):
        for route in routes:
            if isinstance(route, Mount):
                walk(route.routes, _joined_path(prefix, route.path))
                continue
            if not isinstance(route, (APIRoute, APIWebSocketRoute)):
                continue
            path = _joined_path(prefix, route.path)
            if not path.startswith("/api/v1/"):
                continue
            methods = ",".join(sorted(getattr(route, "methods", ()) or ())) or "WS"
            order.append("%s %s -> %s.%s" % (methods, path,
                                             route.endpoint.__module__,
                                             route.endpoint.__qualname__))

    walk(main.app.routes)
    return order


def _shadowing_pairs(order):
    """Pairs where an earlier dynamic path can swallow a later literal one.

    The concrete harm, not a general worry about ordering: `/a/{x}` registered
    before `/a/search` means `/a/search` is dead."""
    parsed = []
    for position, line in enumerate(order):
        methods, path = line.split(" ", 1)[0], line.split(" ")[1]
        parsed.append((position, frozenset(methods.split(",")), path.split("/")))
    pairs = []
    for early, early_methods, early_parts in parsed:
        if not any(part.startswith("{") for part in early_parts):
            continue
        for late, late_methods, late_parts in parsed:
            if late <= early or not (early_methods & late_methods):
                continue
            if len(early_parts) != len(late_parts):
                continue
            if all(a == b or (a.startswith("{") and not b.startswith("{"))
                   for a, b in zip(early_parts, late_parts)):
                pairs.append((order[early], order[late]))
    return pairs


def _manifest_id(entry):
    return {key: entry[key] for key in ("path", "methods", "module", "qualname")}


def _load_manifest():
    document = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    identity_fields = document["identity_fields"]
    assert identity_fields == ["path", "methods", "module", "qualname"]
    static_review_fields = document["static_review_fields"]
    assert static_review_fields == ["source_sha1"]
    assert tuple(identity_fields) == _IDENTITY_FIELDS
    entries = []
    for group in document["groups"]:
        classification = group["classification"]
        assert classification in ROUTE_CLASS_SCHEMA, (
            "unknown route classification %r" % (classification,))
        route_fields = list(ROUTE_CLASS_SCHEMA[classification])
        for route_values in group["routes"]:
            entry = dict(zip(route_fields, route_values, strict=True))
            entry["classification"] = group["classification"]
            entry["reason"] = group["reason"]
            entries.append(entry)
    return entries


def test_route_manifest_net_seat_is_exhaustive_and_fails_closed_on_drift():
    import fastapi
    assert fastapi.__version__ == PINNED_FASTAPI, (
        f"route enumeration requires fastapi=={PINNED_FASTAPI} (installed {fastapi.__version__})"
    )
    manifest = _load_manifest()
    live_routes = _route_identities(main.app.routes)
    actual = [_manifest_id(entry) for entry in live_routes]
    expected = sorted(
        (_manifest_id(entry) for entry in manifest),
        key=lambda item: (
            item["path"],
            item["methods"],
            item["module"],
            item["qualname"],
        ),
    )

    assert actual == expected
    # main d889294's history: 886bed8 r5: +1, the read-only team series status route (377 before); card trading: +7 (the five player trade routes and the two admin trade routes; 370 before); Discord collection reveal: +4 (the packs JSON and strip image routes, the binder JSON and page image routes; 366 before); title-ladder read route: +1 (365 before); quarantine triage: +3 (the two admin triage views and the internal digest; 362 before); Sept 12 pack history: +1 (361 before); portraits: +9 (the writer, the admin clear, the lease triple, four face routes; 352 before); Sept 10 Player Cards: +15 (pc/*, admin/pc/snapshot, internal/pc/*); room rules: +3 (334 before)
    # lane be70f04's history: connect-failure: +4 (the three assembly routes and the G3 seat admin route; 366 before); title-ladder read route: +1 (365 before); quarantine triage: +3 (the two admin triage views and the internal digest; 362 before); Sept 12 pack history: +1 (361 before); portraits: +9 (the writer, the admin clear, the lease triple, four face routes; 352 before); Sept 10 Player Cards: +15 (pc/*, admin/pc/snapshot, internal/pc/*); room rules: +3 (334 before)
    # connect-failure LAND (2026-09-29): main d889294's 378 + the lane's 4 new routes, the union, confirmed by the re-pin dry run
    # main cd8d846's history (via claude/janitor-selftest 17ca44d): dance cards: +5 (the motion upload, the selection, the motion read, the atlas, the motion preview GIF; 378 before); 886bed8 r5: +1, the read-only team series status route (377 before); card trading: +7 (the five player trade routes and the two admin trade routes; 370 before); Discord collection reveal: +4 (the packs JSON and strip image routes, the binder JSON and page image routes; 366 before); title-ladder read route: +1 (365 before); quarantine triage: +3 (the two admin triage views and the internal digest; 362 before); Sept 12 pack history: +1 (361 before); portraits: +9 (the writer, the admin clear, the lease triple, four face routes; 352 before); Sept 10 Player Cards: +15 (pc/*, admin/pc/snapshot, internal/pc/*); room rules: +3 (334 before)
    # lane side before sitting 3: 387 (connect-failure LAND, sitting 2 (2026-09-30): main cd8d846's 383 + the lane's 4 new routes, the union, confirmed by the re-pin dry run)
    # main 0e751993's side: 384 (LAND of main cd8d846: dance cards' +5 (the motion upload, the selection, the motion read, the atlas, the motion preview GIF; 379 before); LAND of main 82c0da6: 886bed8 r5's +1, the read-only team series status route (378 before); Discord fix round 1: +1 (the bot's pack open, internal/pc/packs/open; 377 before); card trading: +7 (the five player trade routes and the two admin trade routes; 370 before); Discord collection reveal: +4 (the packs JSON and strip image routes, the binder JSON and page image routes; 366 before); title-ladder read route: +1 (365 before); quarantine triage: +3 (the two admin triage views and the internal digest; 362 before); Sept 12 pack history: +1 (361 before); portraits: +9 (the writer, the admin clear, the lease triple, four face routes; 352 before); Sept 10 Player Cards: +15 (pc/*, admin/pc/snapshot, internal/pc/*); room rules: +3 (334 before))
    # connect-failure LAND, sitting 3 (2026-09-30): the union of the lane's 387 and main 0e751993's 384 over
    # their shared 383 (main cd8d846) is 388: the lane's 4 new routes plus the Discord fix's 1, confirmed by
    # the re-pin dry run
    # trunk fold (2026-10-15), main 9267b1fe into the merged client lane at 92f46014: the union of the
    # lane's 396 and main's 396 over their shared 388 (main e9a3f1e1) is 402: the lane's 6 (the three
    # mail relay routes, the pending-DM recheck, the face preview, the batch discard) plus main's 6
    # verified-reads control routes; the auto-log upload and prune, added on both sides, count once.
    # The two sides' own histories follow: the lane's on the assertion, main's below it.
    # 1v1 movement (migration 477): 472 plus POST /api/v1/matches/movement-evidence (statically-nonconsumer, a
    # group of its own, its first fingerprint by the re-pin tool).
    # The drop tool's mark: 473 plus POST /api/v1/internal/beta-build (statically-nonconsumer, a group of its own,
    # its first fingerprint by the re-pin tool).
        # The tournament batch: 474 and 5, five internal routes (GET /api/v1/internal/tournaments/noshow-asks/outbox, POST .../{ask_id}/delivery, .../{ask_id}/answer, .../{ask_ref}/organizer-decision and POST /api/v1/internal/tournaments/stuck/{match_ref}/advance).
    assert len(manifest) == 479   # Before it: A1-LAND (migration 440), computed at the join: 467 plus the five POST /api/v1/matches/team-evidence/ routes (statically-nonconsumer, a group of their own, their fingerprints by the re-pin tool). Before them: The Cheats tab's second slice (22 Dec 2026): 465 plus GET /api/v1/admin/cheat-tab/play (AUDIT-L2, in the tab's group) and POST /api/v1/admin/cheat-tab/own-build (PAGE-2, a group of its own), both statically-nonconsumer, their fingerprints by the re-pin tool. Before them: landing 2 on main (22 Dec 2026), computed at the join: main's 460 plus the player report form's five routes (GET /api/v1/admin/player-reports, POST its /{report_id}/close, GET its /{report_id}/log, POST /api/v1/player-reports, GET /api/v1/player-reports/games), statically-nonconsumer, a group of their own
    # main's line (7fdbe8cf), kept as text: len(manifest) == 460   # CHEAT-TAB (20 Dec 2026): 454 plus the mod's Cheats tab's six GET /api/v1/admin/cheat-tab/ reads (statically-nonconsumer, a group of their own, first fingerprints by the re-pin tool). Re-pinned with them, classification and reason unchanged: every route and entry point that reaches read_gate.py (ADMIN_SIGNED and WRITE_REVIEWED name the tab's reads; the decision for every earlier route is unchanged) and main.health_check (HealthResponse gained cheat_tab_build). Before it: LEAVE-FREE-1 (migration 438): 450 plus POST /api/v1/team/queue/room-exit and POST /api/v1/ranked/queue/room-exit (statically-nonconsumer, a group of their own, first fingerprints by the re-pin tool, confirmed by its dry run after the write); the stack claude/stack-1129, closing commit: 447 plus ADMIN-OVERVIEW-1's three admin read routes (GET /api/v1/admin/overview, /admin/bans/ended, /admin/player-file); TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 445 plus POST /api/v1/admin/pc/trades/gold-pause and POST /api/v1/admin/pc/trades/review-params (statically-nonconsumer, in the group of the trade reversal, their rows carried from the lane's manifest; the re-pin tool measures the same fingerprints on the merged tree); BAN-MAIL-1 step 6: 444 plus GET /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 5: 443 plus POST /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 4: 442 plus GET /api/v1/ban/me (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 3: 441 plus POST /api/v1/auth/steam/banned (statically-nonconsumer, first fingerprint by the re-pin tool); ALT-BAN-1 (turn 2, step 6): 440 plus GET /api/v1/admin/bans/links (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-RECORD-1 (migration 429): 439 plus POST /api/v1/admin/ban/details (statically-nonconsumer, first fingerprint by the re-pin tool); QAPPLY-1: 438 plus the held-report Credit route (statically-nonconsumer, in the group of Accept and Discard); MODLOG-1 at its merge of main ac07e3e5 (migration 420): 436 plus the moderator log's two read routes (statically-nonconsumer); QDIG-1 (migration 419): 435 plus the digest posted route (statically-nonconsumer); lobby invites (migration 416): 430 plus the five invite routes; first fingerprints by the re-pin tool, confirmed by its dry run after the write
    # the client's line (cafc9ee9), kept as text: len(manifest) == 459   # the client fold 7 backend pins (5 Dec 2026), measured on the merged tree b804456f: B f6f351f1's 450 plus main c1a6ba97's four routes (ROSTER-OWNER-1's two admin roster writes, LEAVE-FREE-1's two room exits) and the client fold f1a83592's five player report routes (ask 14), nine different routes; the four rows of main's routes taken from main's blob, the fold's five from its blob, ROUTE ORDER 459 by repin_route_manifest.py
    # the client fold's line (f1a83592), kept as text: len(manifest) == 455   # the trial join of the client fold and the stack (claude/b11-trial-1201, 1 Dec 2026): the stack's 450 plus the fold's five player report routes (ask 14), 436 + 5 + 14 over main 07087fe3, read from the manifest's groups
    # main's line (c1a6ba97), kept as text: len(manifest) == 454   # LEAVE-FREE-1 (migration 438): 450 plus POST /api/v1/team/queue/room-exit and POST /api/v1/ranked/queue/room-exit (statically-nonconsumer, a group of their own, first fingerprints by the re-pin tool, confirmed by its dry run after the write); the stack claude/stack-1129, closing commit: 447 plus ADMIN-OVERVIEW-1's three admin read routes (GET /api/v1/admin/overview, /admin/bans/ended, /admin/player-file); TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 445 plus POST /api/v1/admin/pc/trades/gold-pause and POST /api/v1/admin/pc/trades/review-params (statically-nonconsumer, in the group of the trade reversal, their rows carried from the lane's manifest; the re-pin tool measures the same fingerprints on the merged tree); BAN-MAIL-1 step 6: 444 plus GET /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 5: 443 plus POST /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 4: 442 plus GET /api/v1/ban/me (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 3: 441 plus POST /api/v1/auth/steam/banned (statically-nonconsumer, first fingerprint by the re-pin tool); ALT-BAN-1 (turn 2, step 6): 440 plus GET /api/v1/admin/bans/links (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-RECORD-1 (migration 429): 439 plus POST /api/v1/admin/ban/details (statically-nonconsumer, first fingerprint by the re-pin tool); QAPPLY-1: 438 plus the held-report Credit route (statically-nonconsumer, in the group of Accept and Discard); MODLOG-1 at its merge of main ac07e3e5 (migration 420): 436 plus the moderator log's two read routes (statically-nonconsumer); QDIG-1 (migration 419): 435 plus the digest posted route (statically-nonconsumer); lobby invites (migration 416): 430 plus the five invite routes; first fingerprints by the re-pin tool, confirmed by its dry run after the write
    # the stack's line, kept as text: len(manifest) == 450   # the stack claude/stack-1129, closing commit: 447 plus ADMIN-OVERVIEW-1's three admin read routes (GET /api/v1/admin/overview, /admin/bans/ended, /admin/player-file); TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 445 plus POST /api/v1/admin/pc/trades/gold-pause and POST /api/v1/admin/pc/trades/review-params (statically-nonconsumer, in the group of the trade reversal, their rows carried from the lane's manifest; the re-pin tool measures the same fingerprints on the merged tree); BAN-MAIL-1 step 6: 444 plus GET /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 5: 443 plus POST /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 4: 442 plus GET /api/v1/ban/me (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 3: 441 plus POST /api/v1/auth/steam/banned (statically-nonconsumer, first fingerprint by the re-pin tool); ALT-BAN-1 (turn 2, step 6): 440 plus GET /api/v1/admin/bans/links (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-RECORD-1 (migration 429): 439 plus POST /api/v1/admin/ban/details (statically-nonconsumer, first fingerprint by the re-pin tool); QAPPLY-1: 438 plus the held-report Credit route (statically-nonconsumer, in the group of Accept and Discard); MODLOG-1 at its merge of main ac07e3e5 (migration 420): 436 plus the moderator log's two read routes (statically-nonconsumer); QDIG-1 (migration 419): 435 plus the digest posted route (statically-nonconsumer); lobby invites (migration 416): 430 plus the five invite routes; first fingerprints by the re-pin tool, confirmed by its dry run after the write
    # the team evidence lane's line (7d7fe4d9), kept as text: len(manifest) == 465   # A1-LAND (migration 440) with main 8b20bd3c merged in: 460 plus the five POST /api/v1/matches/team-evidence/ routes (statically-nonconsumer, a group of their own, first fingerprints by the re-pin tool). Before it: CHEAT-TAB (20 Dec 2026): 454 plus the mod's Cheats tab's six GET /api/v1/admin/cheat-tab/ reads (statically-nonconsumer, a group of their own, first fingerprints by the re-pin tool). Re-pinned with them, classification and reason unchanged: every route and entry point that reaches read_gate.py (ADMIN_SIGNED and WRITE_REVIEWED name the tab's reads; the decision for every earlier route is unchanged) and main.health_check (HealthResponse gained cheat_tab_build). Before it: LEAVE-FREE-1 (migration 438): 450 plus POST /api/v1/team/queue/room-exit and POST /api/v1/ranked/queue/room-exit (statically-nonconsumer, a group of their own, first fingerprints by the re-pin tool, confirmed by its dry run after the write); the stack claude/stack-1129, closing commit: 447 plus ADMIN-OVERVIEW-1's three admin read routes (GET /api/v1/admin/overview, /admin/bans/ended, /admin/player-file); TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 445 plus POST /api/v1/admin/pc/trades/gold-pause and POST /api/v1/admin/pc/trades/review-params (statically-nonconsumer, in the group of the trade reversal, their rows carried from the lane's manifest; the re-pin tool measures the same fingerprints on the merged tree); BAN-MAIL-1 step 6: 444 plus GET /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 5: 443 plus POST /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 4: 442 plus GET /api/v1/ban/me (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 3: 441 plus POST /api/v1/auth/steam/banned (statically-nonconsumer, first fingerprint by the re-pin tool); ALT-BAN-1 (turn 2, step 6): 440 plus GET /api/v1/admin/bans/links (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-RECORD-1 (migration 429): 439 plus POST /api/v1/admin/ban/details (statically-nonconsumer, first fingerprint by the re-pin tool); QAPPLY-1: 438 plus the held-report Credit route (statically-nonconsumer, in the group of Accept and Discard); MODLOG-1 at its merge of main ac07e3e5 (migration 420): 436 plus the moderator log's two read routes (statically-nonconsumer); QDIG-1 (migration 419): 435 plus the digest posted route (statically-nonconsumer); lobby invites (migration 416): 430 plus the five invite routes; first fingerprints by the re-pin tool, confirmed by its dry run after the write
    # the lane's own line (ADMIN-OVERVIEW-1), kept as text: len(manifest) == 448   # ADMIN-OVERVIEW-1 (migration 432) on its merge of main 68c0ef63: 445 plus GET /api/v1/admin/overview, GET /api/v1/admin/bans/ended and GET /api/v1/admin/player-file (statically-nonconsumer, a group of their own, first fingerprints by the re-pin tool); BAN-MAIL-1 step 6: 444 plus GET /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 5: 443 plus POST /api/v1/ban/appeal (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 4: 442 plus GET /api/v1/ban/me (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-MAIL-1 step 3: 441 plus POST /api/v1/auth/steam/banned (statically-nonconsumer, first fingerprint by the re-pin tool); ALT-BAN-1 (turn 2, step 6): 440 plus GET /api/v1/admin/bans/links (statically-nonconsumer, first fingerprint by the re-pin tool); BAN-RECORD-1 (migration 429): 439 plus POST /api/v1/admin/ban/details (statically-nonconsumer, first fingerprint by the re-pin tool); QAPPLY-1: 438 plus the held-report Credit route (statically-nonconsumer, in the group of Accept and Discard); MODLOG-1 at its merge of main ac07e3e5 (migration 420): 436 plus the moderator log's two read routes (statically-nonconsumer); QDIG-1 (migration 419): 435 plus the digest posted route (statically-nonconsumer); lobby invites (migration 416): 430 plus the five invite routes; first fingerprints by the re-pin tool, confirmed by its dry run after the write
    # the client fold's line, kept as text: len(manifest) == 441   # client fold 2: 436 plus ask 14's five player report routes (the lane measured its 5 on its own base: 430 plus 5); QDIG-1 (migration 419): 435 plus the digest posted route (statically-nonconsumer); lobby invites (migration 416): 430 plus the five invite routes; first fingerprints by the re-pin tool, confirmed by its dry run after the write
    # admin evidence report re-land (2026-10-29), claude/admin-evidence-server refit onto main 3fc331e2: main's 426 plus the lane's 4 (the four GET report routes under /api/v1/internal/evidence-report/: game, series, pair and player, the admin-authorized-consumer class), confirmed by the re-pin dry run
    # combat evidence re-land (2026-10-29), claude/combat-evidence-server refit onto main 3f4c9fc9: main's 424 plus the lane's 2 (the combat record route and the admin combat-evidence view), confirmed by the re-pin dry run
    # card draw evidence re-land (2026-10-29), claude/card-draw-server refit onto main 15da9a83: main's 421 plus the lane's 3 (the card record route, the admin card-evidence view and the card-pool census registration), measured by the step 5 dry re-pin of the refit (424 live) and written by its commit (b)
    # identity-clock evidence re-land (2026-10-29), claude/identity-clock-server refit onto main a38a6b5a: main's 418 plus the lane's 3 (the identity-clock record route, the admin identity-clock view and the game-file digest registration), confirmed by the re-pin dry run
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547: main's 406 plus the lane's 12 (the two FFA readmit routes and the ten match hold routes), carried by the structural row union and confirmed by the re-pin dry run
    # v1.41.0 release merge (2026-10-27), main 0f36f018 into the candidate f7ea51c4: main's 400 plus the candidate's 6 routes main did not have, measured by the re-pin (406 recorded, 406 live)
    # main's side before the fold:
    # automatic log upload revival (2026-10-05): main e9a3f1e1's 388 + the autolog lane's 2 new routes
    # (POST /logs/auto and the internal prune; 362 -> 364 on the lane's own side), the union is 390
    # lane 7c1d803b's side: 390 (verified reads: +6 (the read-gate probe, the operator list, key issue and revoke, the read census, the read-gate mode; 384 before); LAND of main cd8d846: dance cards' +5 (the motion upload, the selection, the motion read, the atlas, the motion preview GIF; 379 before); LAND of main 82c0da6: 886bed8 r5's +1, the read-only team series status route (378 before); Discord fix round 1: +1 (the bot's pack open, internal/pc/packs/open; 377 before); card trading: +7 (the five player trade routes and the two admin trade routes; 370 before); Discord collection reveal: +4 (the packs JSON and strip image routes, the binder JSON and page image routes; 366 before); title-ladder read route: +1 (365 before); quarantine triage: +3 (the two admin triage views and the internal digest; 362 before); Sept 12 pack history: +1 (361 before); portraits: +9 (the writer, the admin clear, the lease triple, four face routes; 352 before); Sept 10 Player Cards: +15 (pc/*, admin/pc/snapshot, internal/pc/*); room rules: +3 (334 before))
    # verified reads LAND merge pass (2026-10-05), merge main e9a3f1e1 into the lane: the union of the
    # lane's 390 and main e9a3f1e1's 388 over their shared 384 (main 0e751993) is 394: the lane's 6
    # control routes plus the connect-failure landing's 4, confirmed by the re-pin dry run
    # auto-log LAND merge pass (2026-10-08), merge main 6bb8208f into the
    # lane: the union of the lane's 390 and main 6bb8208f's 394 over their
    # shared 388 (main e9a3f1e1) is 396: the trunk's 394 plus the lane's 2,
    # confirmed by the re-pin dry run
    # seat evidence V2 (claude/seat-evidence-server-v2): +4 (the seat record and compat outcome routes, the
    # admin seat-evidence view and the release digest registration; 388 before)
    # seat evidence LAND merge pass (2026-10-19), merge of the lane 520d5d31 with main ca00e375: the
    # union of main's 396 and the lane's 392 over their shared 388 (14127702) is 400: the trunk's 396
    # plus the lane's 4, measured by the precommit route measurement and confirmed by the re-pin dry run
    # the RJ server lane's side (0d61570f, 408 before its re-land):
    # FFA mid-game readmission (2026-10-17): +2, the readmit step route and
    # the offer read (396 before), confirmed by the re-pin dry run
    # Stage 2 match hold routes (RJ server staging, 2026-10-19): +10, the
    # match_hold router NX1 mounted (game/start, hold/open, beat, end, claim,
    # bind, entered, state, by-room, mine; 398 before), confirmed by the
    # re-pin dry run
    # the lane's side (claude/admin-evidence-server, 400 at its tip 39367600):
    # admin evidence report 1a-5 (lane claude/admin-evidence-server, base main
    # 9267b1fe's 396): +4, the four GET report routes R1 to R4 under
    # /api/v1/internal/evidence-report/ (game, series, pair, player), all
    # admin-authorized-consumer, confirmed by the re-pin dry run
    assert len({json.dumps(item, sort_keys=True) for item in expected}) == len(expected)
    assert all(entry["classification"] in ROUTE_CLASS_SCHEMA for entry in manifest)
    assert all(isinstance(entry["reason"], str) and entry["reason"].strip() for entry in manifest)

    exercised = [entry for entry in manifest if entry["classification"] == "sentinel-exercised"]
    static = [entry for entry in manifest if entry["classification"] == "statically-nonconsumer"]
    assert len(exercised) == 1
    # main d889294's history: 886bed8 r5: +1, the read-only team series status route -- a fixed projection of team_series columns, no private Match column reachable (376 before); card trading: +7 (369 before); Discord collection reveal: +4 (365 before); title-ladder read route: +1 (364 before); quarantine triage: +3 (361 before); Sept 12 pack history: +1 (360 before); portraits: +9 (351 before); Sept 10 Player Cards: +15; room rules: +3 (333 before)
    # lane be70f04's history: connect-failure: +4 (365 before); title-ladder read route: +1 (364 before); quarantine triage: +3 (361 before); Sept 12 pack history: +1 (360 before); portraits: +9 (351 before); Sept 10 Player Cards: +15; room rules: +3 (333 before)
    # connect-failure LAND (2026-09-29): main d889294's 377 + the lane's 4 (all statically-nonconsumer), confirmed by the re-pin dry run
    # main cd8d846's history (via claude/janitor-selftest 17ca44d): dance cards: +5 (377 before); 886bed8 r5: +1, the read-only team series status route -- a fixed projection of team_series columns, no private Match column reachable (376 before); card trading: +7 (369 before); Discord collection reveal: +4 (365 before); title-ladder read route: +1 (364 before); quarantine triage: +3 (361 before); Sept 12 pack history: +1 (360 before); portraits: +9 (351 before); Sept 10 Player Cards: +15; room rules: +3 (333 before)
    # lane side before sitting 3: 386 (connect-failure LAND, sitting 2 (2026-09-30): main cd8d846's 382 + the lane's 4 (all statically-nonconsumer), confirmed by the re-pin dry run)
    # main 0e751993's side: 383 (LAND of main cd8d846: dance cards' +5 (378 before); LAND of main 82c0da6: 886bed8 r5's +1, the read-only team series status route -- a fixed projection of team_series columns, no private Match column reachable (377 before); Discord fix round 1: +1 (376 before); card trading: +7 (369 before); Discord collection reveal: +4 (365 before); title-ladder read route: +1 (364 before); quarantine triage: +3 (361 before); Sept 12 pack history: +1 (360 before); portraits: +9 (351 before); Sept 10 Player Cards: +15; room rules: +3 (333 before))
    # connect-failure LAND, sitting 3 (2026-09-30): the union of the lane's 386 and main 0e751993's 383 over
    # their shared 382 is 387: the lane's 4 plus the Discord fix's 1 (all statically-nonconsumer), confirmed
    # by the re-pin dry run
    # trunk fold (2026-10-15): the union of the lane's 395 and main's 395 over their shared 387 is
    # 401: the lane's 6 plus main's 6 plus the 2 auto-log routes both sides added (all
    # statically-nonconsumer). The lane's history is on the assertion, main's below it.
    # 1v1 movement (migration 477): 467 plus the 1v1 movement route.
    # The drop tool's mark: 468 plus its one route.
        # The tournament batch: 469 and 5, five internal routes (GET /api/v1/internal/tournaments/noshow-asks/outbox, POST .../{ask_id}/delivery, .../{ask_id}/answer, .../{ask_ref}/organizer-decision and POST /api/v1/internal/tournaments/stuck/{match_ref}/advance).
    assert len(static) == 474   # Before it: A1-LAND (migration 440), computed at the join: 462 plus the five POST /api/v1/matches/team-evidence/ routes (statically-nonconsumer, a group of their own, their fingerprints by the re-pin tool). Before them: The Cheats tab's second slice (22 Dec 2026): 460 plus GET /api/v1/admin/cheat-tab/play (AUDIT-L2, in the tab's group) and POST /api/v1/admin/cheat-tab/own-build (PAGE-2, a group of its own), both statically-nonconsumer, their fingerprints by the re-pin tool. Before them: landing 2 on main (22 Dec 2026), computed at the join: main's 455 plus the player report form's five routes (GET /api/v1/admin/player-reports, POST its /{report_id}/close, GET its /{report_id}/log, POST /api/v1/player-reports, GET /api/v1/player-reports/games), statically-nonconsumer, a group of their own
    # main's line (7fdbe8cf), kept as text: len(static) == 455   # CHEAT-TAB (20 Dec 2026): 449 plus the mod's Cheats tab's six GET reads, statically-nonconsumer (first fingerprints by the re-pin tool). Before it: LEAVE-FREE-1 (migration 438): 445 plus the 2v2 and the ranked room-exit routes; the stack claude/stack-1129, closing commit: 442 plus ADMIN-OVERVIEW-1's three admin read routes; TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 440 plus the trade gold pause and review parameters routes; BAN-MAIL-1 step 6: 439 plus GET /api/v1/ban/appeal; BAN-MAIL-1 step 5: 438 plus POST /api/v1/ban/appeal; BAN-MAIL-1 step 4: 437 plus GET /api/v1/ban/me; BAN-MAIL-1 step 3: 436 plus the ban session mint; ALT-BAN-1 (turn 2, step 6): 435 plus the ban links route; BAN-RECORD-1 (migration 429): 434 plus the ban details route; QAPPLY-1: 433 plus the held-report Credit route; MODLOG-1 at its merge of main ac07e3e5 (migration 420): 431 plus the moderator log's two read routes; QDIG-1 (migration 419): 430 plus the digest posted route; lobby invites (migration 416): 425 plus the five invite routes; all statically-nonconsumer (first fingerprints by the re-pin tool)
    # the client's line (cafc9ee9), kept as text: len(static) == 454   # the client fold 7 backend pins (5 Dec 2026), measured on the merged tree b804456f: B f6f351f1's 445 plus main c1a6ba97's four routes (ROSTER-OWNER-1's two admin roster writes, LEAVE-FREE-1's two room exits) and the client fold f1a83592's five player report routes (ask 14), nine different routes; all nine new routes statically-nonconsumer
    # the client fold's line (f1a83592), kept as text: len(static) == 450   # the trial join of the client fold and the stack (claude/b11-trial-1201, 1 Dec 2026): the stack's 445 plus the fold's five, all statically-nonconsumer, 431 + 5 + 14 over main 07087fe3, read from the manifest's groups
    # main's line (c1a6ba97), kept as text: len(static) == 449   # LEAVE-FREE-1 (migration 438): 445 plus the 2v2 and the ranked room-exit routes; the stack claude/stack-1129, closing commit: 442 plus ADMIN-OVERVIEW-1's three admin read routes; TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 440 plus the trade gold pause and review parameters routes; BAN-MAIL-1 step 6: 439 plus GET /api/v1/ban/appeal; BAN-MAIL-1 step 5: 438 plus POST /api/v1/ban/appeal; BAN-MAIL-1 step 4: 437 plus GET /api/v1/ban/me; BAN-MAIL-1 step 3: 436 plus the ban session mint; ALT-BAN-1 (turn 2, step 6): 435 plus the ban links route; BAN-RECORD-1 (migration 429): 434 plus the ban details route; QAPPLY-1: 433 plus the held-report Credit route; MODLOG-1 at its merge of main ac07e3e5 (migration 420): 431 plus the moderator log's two read routes; QDIG-1 (migration 419): 430 plus the digest posted route; lobby invites (migration 416): 425 plus the five invite routes; all statically-nonconsumer (first fingerprints by the re-pin tool)
    # the stack's line, kept as text: len(static) == 445   # the stack claude/stack-1129, closing commit: 442 plus ADMIN-OVERVIEW-1's three admin read routes; TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 440 plus the trade gold pause and review parameters routes; BAN-MAIL-1 step 6: 439 plus GET /api/v1/ban/appeal; BAN-MAIL-1 step 5: 438 plus POST /api/v1/ban/appeal; BAN-MAIL-1 step 4: 437 plus GET /api/v1/ban/me; BAN-MAIL-1 step 3: 436 plus the ban session mint; ALT-BAN-1 (turn 2, step 6): 435 plus the ban links route; BAN-RECORD-1 (migration 429): 434 plus the ban details route; QAPPLY-1: 433 plus the held-report Credit route; MODLOG-1 at its merge of main ac07e3e5 (migration 420): 431 plus the moderator log's two read routes; QDIG-1 (migration 419): 430 plus the digest posted route; lobby invites (migration 416): 425 plus the five invite routes; all statically-nonconsumer (first fingerprints by the re-pin tool)
    # the team evidence lane's line (7d7fe4d9), kept as text: len(static) == 460   # A1-LAND (migration 440) with main 8b20bd3c merged in: 455 plus the five POST /api/v1/matches/team-evidence/ routes (first fingerprints by the re-pin tool). Before it: CHEAT-TAB (20 Dec 2026): 449 plus the mod's Cheats tab's six GET reads, statically-nonconsumer (first fingerprints by the re-pin tool). Before it: LEAVE-FREE-1 (migration 438): 445 plus the 2v2 and the ranked room-exit routes; the stack claude/stack-1129, closing commit: 442 plus ADMIN-OVERVIEW-1's three admin read routes; TRADE-GOLD-1 (migration 434) with main 68c0ef63 merged in: 440 plus the trade gold pause and review parameters routes; BAN-MAIL-1 step 6: 439 plus GET /api/v1/ban/appeal; BAN-MAIL-1 step 5: 438 plus POST /api/v1/ban/appeal; BAN-MAIL-1 step 4: 437 plus GET /api/v1/ban/me; BAN-MAIL-1 step 3: 436 plus the ban session mint; ALT-BAN-1 (turn 2, step 6): 435 plus the ban links route; BAN-RECORD-1 (migration 429): 434 plus the ban details route; QAPPLY-1: 433 plus the held-report Credit route; MODLOG-1 at its merge of main ac07e3e5 (migration 420): 431 plus the moderator log's two read routes; QDIG-1 (migration 419): 430 plus the digest posted route; lobby invites (migration 416): 425 plus the five invite routes; all statically-nonconsumer (first fingerprints by the re-pin tool)
    # the lane's own line (ADMIN-OVERVIEW-1), kept as text: len(static) == 443   # ADMIN-OVERVIEW-1 (migration 432): 440 plus the admin pages' three read routes; BAN-MAIL-1 step 6: 439 plus GET /api/v1/ban/appeal; BAN-MAIL-1 step 5: 438 plus POST /api/v1/ban/appeal; BAN-MAIL-1 step 4: 437 plus GET /api/v1/ban/me; BAN-MAIL-1 step 3: 436 plus the ban session mint; ALT-BAN-1 (turn 2, step 6): 435 plus the ban links route; BAN-RECORD-1 (migration 429): 434 plus the ban details route; QAPPLY-1: 433 plus the held-report Credit route; MODLOG-1 at its merge of main ac07e3e5 (migration 420): 431 plus the moderator log's two read routes; QDIG-1 (migration 419): 430 plus the digest posted route; lobby invites (migration 416): 425 plus the five invite routes; all statically-nonconsumer (first fingerprints by the re-pin tool)
    # the client fold's line, kept as text: len(static) == 436   # client fold 2: 431 plus ask 14's five, all statically-nonconsumer; QDIG-1 (migration 419): 430 plus the digest posted route; lobby invites (migration 416): 425 plus the five invite routes; all statically-nonconsumer (first fingerprints by the re-pin tool)
    # combat evidence re-land (2026-10-29): main's 423 plus the lane's 2, both statically-nonconsumer (426 rows, one sentinel-exercised)
    # card draw evidence re-land (2026-10-29): main's 420 plus the lane's 3, all statically-nonconsumer (424 rows, one sentinel-exercised; measured by the step 5 dry re-pin of the refit, written by its commit (b))
    # identity-clock evidence re-land (2026-10-29): main's 417 plus the lane's 3, all statically-nonconsumer (421 rows, one sentinel-exercised)
    # RJ server re-land (2026-10-28): main's 405 plus the lane's 12, all statically-nonconsumer (418 rows, one sentinel-exercised)
    # v1.41.0 release merge (2026-10-27): main's 399 plus the candidate's 6, all statically-nonconsumer (406 rows, one sentinel-exercised)
    # main's side before the fold:
    # automatic log upload revival (2026-10-05): main e9a3f1e1's 387 + the autolog lane's 2 (both
    # statically-nonconsumer), the union is 389
    # lane 7c1d803b's side: 389 (verified reads: +6, the probe answers a fixed body and the five admin-signed control routes read no Match column (383 before); LAND of main cd8d846: dance cards' +5 (378 before); LAND of main 82c0da6: 886bed8 r5's +1, the read-only team series status route -- a fixed projection of team_series columns, no private Match column reachable (377 before); Discord fix round 1: +1 (376 before); card trading: +7 (369 before); Discord collection reveal: +4 (365 before); title-ladder read route: +1 (364 before); quarantine triage: +3 (361 before); Sept 12 pack history: +1 (360 before); portraits: +9 (351 before); Sept 10 Player Cards: +15; room rules: +3 (333 before))
    # verified reads LAND merge pass (2026-10-05): the union of the lane's 389 and main e9a3f1e1's 387
    # over their shared 383 is 393: the lane's 6 plus the connect-failure landing's 4 (all
    # statically-nonconsumer), confirmed by the re-pin dry run
    # auto-log LAND merge pass (2026-10-08): the union of the lane's 389
    # and main 6bb8208f's 393 over their shared 387 is 395: the trunk's 393
    # plus the lane's 2 (both statically-nonconsumer), confirmed by the
    # re-pin dry run
    # seat evidence V2 (claude/seat-evidence-server-v2): +4, all statically-nonconsumer (387 before)
    # seat evidence LAND merge pass (2026-10-19): the union of main's 395 and the lane's 391 over their
    # shared 387 is 399: the trunk's 395 plus the lane's 4 (all statically-nonconsumer), measured by
    # the precommit route measurement and confirmed by the re-pin dry run
    # the RJ server lane's side (407 before its re-land):
    # FFA mid-game readmission (2026-10-17): +2, both statically-nonconsumer:
    # the step answers a fixed readmit projection and the offer a fixed
    # projection of seat columns; neither reads the matches table (395 before)
    # Stage 2 match hold routes (2026-10-19): +10, all statically-nonconsumer:
    # every answer is a fixed projection (_state_payload's named fields or a
    # literal dict) and no handler reads the matches table (397 before)
    assert _manifest_id(exercised[0]) == SENTINEL_ROUTE
    # admin evidence report 1a-5: the class holds exactly R1 to R4, each run
    # with all 50 sentinels by
    # test_admin_authorized_consumers_serve_sentinels_only_to_admins
    # (test_admin_evidence_routes_pg.py) and fingerprinted like a static row.
    authorized = [entry for entry in manifest
                  if entry["classification"] == "admin-authorized-consumer"]
    assert sorted(_manifest_id(entry)["qualname"] for entry in authorized) == [
        "evidence_report_game", "evidence_report_pair", "evidence_report_player",
        "evidence_report_series"]
    assert {entry["module"] for entry in authorized} == {"admin_evidence"}
    assert len(manifest) == len(exercised) + len(static) + len(authorized)

    actual_by_identity = {
        json.dumps(_manifest_id(entry), sort_keys=True): entry for entry in live_routes
    }
    fingerprinted = [entry for entry in manifest
                     if entry["classification"] in FINGERPRINTED_CLASSES]
    assert len(fingerprinted) == len(static) + len(authorized)
    for entry in fingerprinted:
        identity = _manifest_id(entry)
        live = actual_by_identity[json.dumps(identity, sort_keys=True)]
        assert entry["source_sha1"] == live["source_sha1"], (
            f"{identity['methods']} {identity['path']} source fingerprint changed; "
            "re-review this handler"
        )


def test_one_row_per_class_round_trips_through_the_class_schema(tmp_path, monkeypatch):
    """Admin evidence design 4.7 item 4. The first row of each class, loaded
    and re-written through `ROUTE_CLASS_SCHEMA`, is the row in the file; every
    class of the table occurs. A row missing its class's field and a class the
    table does not name are refused by the loader itself (a stale digest is
    refused by the exhaustive test's fingerprint loop)."""
    document = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    loaded = {json.dumps(_manifest_id(e), sort_keys=True): e for e in _load_manifest()}
    seen = {}
    for group in document["groups"]:
        cls = group["classification"]
        if cls in seen:
            continue
        row = group["routes"][0]
        entry = loaded[json.dumps(dict(zip(_IDENTITY_FIELDS, row[:4])), sort_keys=True)]
        assert entry["classification"] == cls
        assert [entry[field] for field in ROUTE_CLASS_SCHEMA[cls]] == row, cls
        seen[cls] = row
    assert sorted(seen) == sorted(ROUTE_CLASS_SCHEMA)

    def refused(mutate):
        doc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        group = next(g for g in doc["groups"]
                     if g["classification"] == "admin-authorized-consumer")
        mutate(group)
        path = tmp_path / ("m%d.json" % len(list(tmp_path.iterdir())))
        path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        monkeypatch.setattr(sys.modules[__name__], "MANIFEST_PATH", path)
        try:
            _load_manifest()
        except (AssertionError, ValueError):
            return True
        finally:
            monkeypatch.undo()
        return False

    assert refused(lambda g: g["routes"][0].pop())          # missing source_sha1
    assert refused(lambda g: g.update(classification="admin-authorised-consumer"))
    assert not refused(lambda g: None)                      # the control loads


EVIDENCE_HANDLERS = frozenset({
    ("admin_evidence", "evidence_report_game"), ("admin_evidence", "evidence_report_series"),
    ("admin_evidence", "evidence_report_pair"), ("admin_evidence", "evidence_report_player")})
# The bot's evidence handlers (1a-6): the four `/evidence` subcommands and
# the raw component listener that routes an `aer:` page button to
# `_aer_click`. Every other function of discord_bot.py stays off `_aer_*`.
EVIDENCE_BOT_HANDLERS = frozenset({"evidence_game", "evidence_series", "evidence_pair",
                                   "evidence_player", "on_interaction"})
# The one AER helper another bot surface may name, and the exact functions
# that may name it, each with its reason. `_aer_local_gate` is the admin
# channel check (the guild and ADMIN_CHANNEL_ID): the moderator log
# (MODLOG-1) answers only in the admin channel, as the evidence report does,
# so it applies the same check rather than a second copy of it. Only this
# helper is shared: every other `_aer_*` name stays with the evidence handlers.
AER_SHARED_CALLERS = {
    "_aer_local_gate": {
        "_modlog_command": "the /modlog command answers only in the admin channel",
        "_modlog_click": "a /modlog page button is checked again on every press",
    },
}


def _bot_aer_outside(tree, shared=None):
    """Every `_aer_*` name in discord_bot.py's tree outside the `_aer_*`
    functions and the evidence handlers, as (function, name, line), less the
    shared helper names each listed function may use (AER_SHARED_CALLERS)."""
    shared = AER_SHARED_CALLERS if shared is None else shared
    outside = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name.startswith("_aer_") or node.name in EVIDENCE_BOT_HANDLERS:
            continue
        for sub in ast.walk(node):
            name = (sub.id if isinstance(sub, ast.Name)
                    else sub.attr if isinstance(sub, ast.Attribute) else None)
            if name and name.startswith("_aer_") and node.name not in shared.get(name, {}):
                outside.append((node.name, name, sub.lineno))
    # nested functions inside an allowed handler are walked as their own
    # nodes too; a nested def is allowed only by its own name
    return outside


def _bot_tree():
    return ast.parse((Path(__file__).parents[1] / "discord_bot.py").read_text(encoding="utf-8"))


def test_aer_helpers_are_reached_only_from_the_evidence_handlers():
    """Admin evidence design 4.7 item 6. No route other than R1 to R4 reaches
    an `_aer_*` binding through its reviewed closure (the gate's own walk,
    which follows attribute names, so `_admin_evidence._aer_x(...)` from a
    main.py handler counts), and in discord_bot.py only `_aer_*` functions
    and the evidence handlers name one, save the shared admin channel check
    `_aer_local_gate`, which exactly the functions AER_SHARED_CALLERS lists
    may name."""
    reaching = []
    evidence_seen = set()
    for route in main.app.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None:
            continue
        key = _binding_key(endpoint)
        if key in EVIDENCE_HANDLERS:
            evidence_seen.add(key)
            assert any(n.startswith("_aer_") for _m, n in _reached(_route_seeds(route)))
            continue
        hits = sorted(n for _m, n in _reached(_route_seeds(route)) if n.startswith("_aer_"))
        if hits:
            reaching.append((getattr(route, "path", "?"), hits[:3]))
    assert evidence_seen == EVIDENCE_HANDLERS
    assert reaching == [], reaching[:5]

    outside = _bot_aer_outside(_bot_tree())
    assert outside == [], outside[:5]


def test_the_shared_aer_gate_admits_exactly_its_listed_callers():
    """The allowance of AER_SHARED_CALLERS, each way it can fail: a third
    function naming `_aer_local_gate` is refused; a listed modlog function
    naming any other AER helper is refused; each listed caller is refused
    once its own entry is taken away; the real tree passes."""
    assert set(AER_SHARED_CALLERS) == {"_aer_local_gate"}
    assert set(AER_SHARED_CALLERS["_aer_local_gate"]) == {"_modlog_command", "_modlog_click"}
    assert all(isinstance(r, str) and r for r in AER_SHARED_CALLERS["_aer_local_gate"].values())

    def fns(tree):
        return {n.name: n for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    # the control: both real callers name the gate, and the rule passes them
    tree = _bot_tree()
    for name in ("_modlog_command", "_modlog_click"):
        assert any(isinstance(s, ast.Name) and s.id == "_aer_local_gate"
                   for s in ast.walk(fns(tree)[name])), name
    assert _bot_aer_outside(tree) == []

    # a planted third caller of the gate is refused
    tree = _bot_tree()
    tree.body.append(ast.parse("def _modlog_planted(i):\n    return _aer_local_gate(i)\n").body[0])
    assert [(f, n) for f, n, _l in _bot_aer_outside(tree)] == [("_modlog_planted", "_aer_local_gate")]

    # a planted call of another AER helper from each modlog handler is refused
    for name in ("_modlog_command", "_modlog_click"):
        tree = _bot_tree()
        fns(tree)[name].body.insert(0, ast.parse("_aer_message(None, None)").body[0])
        assert [(f, n) for f, n, _l in _bot_aer_outside(tree)] == [(name, "_aer_message")], name

    # each real caller is refused once its own entry is taken away
    for name in ("_modlog_command", "_modlog_click"):
        less = {"_aer_local_gate": {k: v for k, v in AER_SHARED_CALLERS["_aer_local_gate"].items()
                                    if k != name}}
        assert [(f, n) for f, n, _l in _bot_aer_outside(_bot_tree(), less)] == \
            [(name, "_aer_local_gate")], name


def test_the_helper_surface_is_computed_and_not_hand_curated():
    """r11. The coverage rule was a dict with one entry, so it failed exactly
    where it was written to help: this range moved _pick_room_region, which
    decides the region both seats of a pair are told to connect to, and the two
    routes that return it kept their pre-range fingerprints because their own
    source had not changed. A list of exceptions is a hole the next extraction
    reopens silently."""
    assert not hasattr(main, "ROUTE_HELPER_DEPENDENCIES")
    assert "ROUTE_HELPER_DEPENDENCIES" not in MODULE_SRC, (
        "the hand-curated list came back"
    )
    # The closure is real: the two queue routes now carry the region helpers
    # they delegate to, transitively.
    for route_name, expected in (
        ("queue_poll", {"_pick_room_region", "_region_agreed", "_region_corroborated"}),
        ("queue_ready", {"_pick_room_region", "_region_agreed", "_region_corroborated"}),
        # the sighting moved off queue_join in r13: an established session
        # binds the speaker, not the region named in the sentence
        ("submit_match", {"_note_region_seen", "_region_token"}),
    ):
        closure = set(_helper_closure(getattr(main, route_name)))
        want = {("main", name) for name in expected}
        assert want <= closure, (
            f"{route_name} does not cover {sorted(want - closure)}"
        )

    # r12 MEDIUM: and the closure leaves `main`. A tournaments route reaches
    # the tournaments helpers that compose its response, so editing one of
    # those moves that route's fingerprint.
    tournament_routes = [
        r for r in main.app.routes
        if isinstance(r, APIRoute)
        and getattr(r.endpoint, "__module__", "") == "tournaments"
    ]
    assert tournament_routes, "the tournaments router is part of this app"
    crossed = [(m, n) for r in tournament_routes
               for (m, n) in _helper_closure(r.endpoint) if m != "main"]
    assert crossed, "the closure never left main -- helpers there are unfingerprinted"

    # r13 MEDIUM: and it reaches helpers that are IMPORTED rather than defined
    # in the module serving the route. `tournaments` calls
    # tournament_bracket.build_double_elim_bracket from a route; keeping only
    # functions whose __module__ matched the module they were found in put that
    # function -- which decides a bracket's shape -- in no fingerprint at all.
    imported = [ident for r in tournament_routes
                for ident in _helper_closure(r.endpoint)
                if ident[0] not in ("main", "tournaments")]
    assert imported, "the closure never left the two route-serving modules"


def test_a_helper_in_another_module_moves_its_routes_fingerprint():
    """The mutation the previous test's shape is for. Edit a binding in
    `tournaments` that a route reaches and that route's source_sha1 must move;
    the negative control is the same route with nothing edited."""
    target = None
    for route in main.app.routes:
        if not isinstance(route, APIRoute):
            continue
        if getattr(route.endpoint, "__module__", "") != "tournaments":
            continue
        reached = [n for (m, n) in _helper_closure(route.endpoint) if m == "tournaments"]
        if reached:
            target = (route, sorted(reached)[0])
            break
    assert target, "no tournaments route reaches a tournaments binding"
    route, name = target

    before = _route_fingerprint(route)
    assert before == _route_fingerprint(route), (
        "negative control: unedited source must not move"
    )
    with _mutated_segment("tournaments", name):
        after = _route_fingerprint(route)
    assert after != before, (
        f"editing tournaments.{name} left {route.path} certified unchanged"
    )
    assert _route_fingerprint(route) == before, (
        "the mutation did not unwind -- every later assertion in this file "
        "would be reading a poisoned memo"
    )


def test_the_helper_closure_stays_affordable():
    """A fingerprint that pulls half the app in drifts on every commit, and a
    gate that always fires is a gate nobody reads.

    MEASURED when these bounds were set (Sept 4 batch, r14 M7) at the shipped
    two-tier rule: median 15, p90 49, worst 190 (/api/v1/matches) of 1282
    indexed bindings, with the walk itself taking 0.1 s once the index is built
    (~5.3 s, once per process). The bounds below sat above those with room, so
    this fails on a walk that has gone wrong rather than on ordinary growth;
    the worst-route bounds, and the two p90 bounds (on the card trading lane
    and, independently and to the same values, at the Discord collection
    landing, then at the merge of the two), have since moved for measured
    growth in bindings routes really run, each move recorded with its
    measurement at its assertion.

    The second tier is exactly what these numbers pay for. Expanding data
    bindings as well as def/class ones makes `app = FastAPI(...)` a hub that
    every route decorator references, and the same measurement gives median
    179 / worst 279 -- every route dragging in most of the app, which is a
    fingerprint that certifies nothing because it always moves."""
    routes = [r for r in main.app.routes
              if isinstance(r, APIRoute) and r.path.startswith("/api/v1/")]
    assert routes
    total = sum(len(names) for names in _binding_index().values())

    def percentiles(counts):
        counts = sorted(counts)
        return (counts[len(counts) // 2],
                counts[min(len(counts) - 1, int(len(counts) * 0.9))],
                counts[-1])

    reached = [_reached(_route_seeds(route)) for route in routes]
    code_median, code_p90, code_worst = percentiles(
        sum(1 for kind in r.values() if kind != "import") for r in reached)
    all_median, all_p90, all_worst = percentiles(len(r) for r in reached)

    # The CODE tier is the one that drifts, and the r15 repairs left its bounds
    # alone: measured 20 / 55 / 198 with data-into-data expansion, against
    # 16 / 48 / 191 before it.
    #
    # Verified reads (2026-10-01): ALL SIX bounds in this test move, for one
    # reason. Every GET now carries the read gate as a FastAPI dependency
    # (read_gate.ReadGateRoute prepends Depends(read_gate.read_gate)), and
    # _route_seeds seeds dependencies, so each of the 184 GET routes reaches
    # the gate's own closure: 68 code bindings (111 whole), all in read_gate
    # plus database.async_session / engine / DATABASE_URL and main.IS_REPLICA
    # -- the mode read, the credential checks and caches, the census. Every
    # one runs on every GET. The same walk with the same route seeds:
    #
    #   tree                                routes  code m / p90 / worst   whole m / p90 / worst
    #   base 0e75199                           383  22 / 88 / 328         76 / 171 / 461
    #   lane tip, read_gate seed removed       389  24 / 90 / 330         86 / 185 / 475
    #   lane tip, as built                     389  73 / 124 / 370        130 / 220 / 511
    #
    # GET routes measure a code median of 80 and the 205 other routes 29; the
    # median of the population sits on the GET side because the gate is on
    # half the routes. The worst route is now GET /api/v1/pc/packs/result
    # (the pack outcome read plus the gate), ahead of POST pc/packs/open.
    # Without the gate seed the code tier stays under the old bounds; every
    # route reaching main.app gains two data bindings, title_ladders.router
    # and tournaments.router, which main.app reaches through the bare name in
    # `app.router.route_class = ...` and which now name ReadGateRoute; the whole
    # tier's +10 there is read_gate's import lines (datetime, Request,
    # HTTPException, os, ...), folded in by name the way main.case was at the
    # Sept 14 merge. Two shared names that folded read_gate's census into 43
    # unrelated routes and its replica flag into 126 were renamed before this
    # measurement (count -> census_add, IS_REPLICA -> REPLICA_NODE).
    #
    # Each bound moves to ~5% over its measurement, the headroom the moves
    # below gave: code 77 / 130 / 389, whole 137 / 231 / 537. The hub case
    # in the docstring (code median 179) still fails the median first.
    # Auto-log LAND merge pass (2026-10-08): 76 measured (GET
    # /api/v1/releases/recent: 6 at the base and on the lane, 75 on the
    # trunk, + auto_logs.router); inside 77, so the bound stays. The table
    # is at the code worst bound.
    # Trunk fold (2026-10-15, the table at the code p90 bound): 77 measured
    # (position 201 of 401, GET /api/v1/ffa/queue/list: 6 at the base and on
    # the lane, 76 on the trunk, the read gate every GET carries), at the
    # bound, which it does not exceed, so the bound stays.
    # RJ server staging (2026-10-19, the fold of the FFA readmission and
    # Stage 2 hold lanes): the same walk with the same route seeds over each
    # tree's own backend/api:
    #
    #   tree                               routes   code m / p90 / worst   whole m / p90 / worst
    #   base 9267b1fe                         395   76 / 141 / 422          146 / 244 / 579
    #   FFA lane 5208f4d0                     397   76 / 141 / 422          146 / 244 / 579
    #   Stage 2 lane 373c370e                 395   78 / 143 / 424          160 / 267 / 595
    #   fold 41c8ae04 (hold routes mounted)   407   78 / 140 / 424          160 / 261 / 595
    #   fold c27cb1c2 (report windows)        407   78 / 152 / 424          160 / 276 / 595
    #   fold tip                              407   78 / 152 / 424          160 / 276 / 595
    #
    # The median moved on the Stage 2 lane alone: 386 of its 395 routes gain
    # 1 to 4 code bindings and 8 gain 9 or 10, the match_hold and
    # match_report_window names main reaches (match_hold.router and MODES,
    # data; their import lines, whole tier only): GET
    # /api/v1/releases/recent, the base median route, 76 -> 78 (whole
    # 143 -> 156).
    # Every one is a binding main really holds; no route crossed into a hub.
    # The bound moves to 82, ~5% over the measurement, for that reason and
    # no other.
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # measured 79 / 157 / 481 of 4294 indexed bindings over 417 routes,
    # against 77 / 144 / 476 of 4027 over 405 on main and 78 / 152 / 424 of
    # 3767 over 407 on the lane. The median route is GET
    # /api/v1/tournaments/history on main and at the merge, 77 -> 79: the
    # match_hold router and MODES, which every route reaches once main holds
    # the lane's modules. Inside 82, so the bound stays.
    # combat evidence re-land (2026-10-29), claude/combat-evidence-server refit
    # onto main 3f4c9fc9: 83 measured at GET /api/v1/cards/pickers-summary
    # (80 on main; main's rank route GET /api/v1/artist/status/{steam_id}
    # 80 -> 83) of 5137 indexed bindings over 425 routes, against 80 of 4761
    # over 423 on main. +3 on the route at the rank by shared names, none
    # executed by it: build_manifest.encode (a method name its source
    # carries), card_measures.dumps and combat_measures.dumps. Over the 423
    # shared routes: +3 on 282, +2 on 56, 0 on 36, more only where a combat
    # helper's name is reached. The rank position moves 211 -> 212 with the
    # two new routes. The bound moves to 87, ~5% over the measurement, for
    # that reason and no other.
    # admin evidence report re-land (2026-10-29), claude/admin-evidence-server
    # refit onto main 3fc331e2: 85 measured at GET /api/v1/release-notes/{locale}
    # (83 on main; main's rank route GET /api/v1/cards/leaders-summary 83 -> 85)
    # of 5319 indexed bindings over 429 routes, against 83 of 5137 over 425 on
    # main. +2 on the route at the rank: the report router's two data bindings
    # (admin_evidence.router and EVIDENCE_ROOT), which every route reaching
    # main.app folds in by name, neither executed by it. Over the 425 shared
    # routes: +2 on 423, +4 on the health route (the admin_evidence health
    # word it runs and the word's route tuple), 0 on one. No other binding
    # of admin_evidence is reached from outside its four routes: this walk
    # resolves bare and attribute names across modules, so the module's
    # helpers carry a lane prefix wherever a same-named binding exists
    # elsewhere (_aer_player_id against match_hold's _player_id, _aer_deadline
    # against a _deadline name in main's handlers, AER_CONTRACT_BOUNDS and
    # AerEntry against review_measures' and review_rules', _AER_HEX against
    # build_manifest's, card_measures' and review_rules', AER_SEATS against
    # combat_measures', review_measures' and seat_evidence's, _aer_clock
    # against combat_measures', _aer_log against review_rules'); with the
    # lane's own names the hold, match, queue and lobby routes measured +6 to
    # +12 here and reached _aer_rows and _aer_fail. The four report routes
    # measure 218 and enter above the rank; the rank position moves
    # 212 -> 214. Inside 87, so the bound stays.
    # The review counting program (review_calibrate.py, a program the server
    # verb starts; no app module imports it) joins backend/api: 93 measured
    # at GET /api/v1/i18n/pack/{locale} of 5986 indexed bindings over 438
    # routes, against 86 at GET /api/v1/read-gate/probe of 5855 on main
    # e36c1dcb, the rank position 219 on both. +7 on the median route by
    # shared names, none executed by it: the route's closure names _refuse
    # (read_gate's helper), which folds in the program's _refuse, and through
    # it the names Refused and EXIT_USAGE, which fold in the program's own and
    # review_rules', apt_lock's and build_manifest's Refused and review_rules'
    # EXIT_USAGE. The sum was written before the measurement: 86 + 7 = 93.
    # The bound moves to 98, ~5% over the measurement, for that reason and no
    # other.
    # The counting program's carry (RULING-CARRY-9): the program's fourteen
    # module-level names the walk entered by shared names take its mark
    # (calibrate_cli, calibrate_render, _calibrate_refuse, CalibrateRefused,
    # CALIBRATE_EXIT_USAGE and the rest), so the seven names of the move to
    # 98 above are gone, and no route's closure holds a code binding of the
    # program (the holder in test_review_calibrate_build.py). 86 measured at
    # GET /api/v1/read-gate/probe, position 219 of 438, the same route and
    # value as on main e36c1dcb. The bound goes back to 87, main's bound, for
    # that reason and no other; the move to 98 stays in the history.
    # BAN-MAIL-1 step 2 (the read gate's BAN class): the same walk with the
    # same route seeds over the lane's tree, 440 routes: 87 measured at
    # GET /api/v1/tournaments/players/{steam_id}/tournaments of 6239 indexed
    # bindings with step 1's read_gate.py, 89 at
    # GET /api/v1/tournaments/internal/watch of 6241 with step 2's, the rank
    # position 220 on both. +2 on every GET route: the gate's two new names,
    # C_BAN and the set BAN, which route_class runs on every GET (and
    # _presence_class and read_gate test). Executed, not folded by a shared
    # name. The bound moves to 93, ~5% over the measurement, for that reason
    # and no other.
    # The stack claude/stack-1129 (its closing commit over merge 5 aa1a0b00,
    # 30 Nov 2026): the same walk with the same route seeds over each tree's
    # own backend/api, all six tiers measured before any bound moved:
    #
    #   tree                       routes  code m / p90 / worst  all m / p90 / worst
    #   main 05c4a5f1 (B)             446  89 / 234 / 665        251 / 438 / 959
    #   item 43 80d01b7e (base e36c1dcb 86/228/601, 242/423/865)
    #                                 438  86 / 230 / 603        242 / 435 / 867
    #   SESSION-STATS-1 91adcf88 (base 59210725 86/228/600, 242/423/864)
    #                                 438  86 / 228 / 661        242 / 423 / 931
    #   ADMIN-OVERVIEW-1 6b673803 (base 68c0ef63 89/230/650, 252/433/942)
    #                                 447  89 / 230 / 651        256 / 437 / 949
    #   PC-TRADE-ANSWER-1 44e3736a    446  89 / 234 / 665        251 / 438 / 959
    #   TEAM-POLL-ANSWER-1 64814c5a   446  89 / 234 / 665        251 / 438 / 959
    #   merged aa1a0b00               449  89 / 243 / 760        256 / 465 / 1068
    #
    # The worst route is GET /api/v1/health on every tree. Its code closure on
    # the merged tree holds B's 665 bindings and 95 more: each lane's own step
    # (item 43's 2, SESSION-STATS-1's 61, ADMIN-OVERVIEW-1's 1, the same
    # bindings each lane's walk adds), the stack's build marker
    # _SESSION_STATS_BUILD, and 30 that no single side's walk reaches:
    # admin_overview.py's 29 (ADMIN-OVERVIEW-1's module) and modlog's
    # READ_ACTIONS, joined to the health route only where the lanes meet. The
    # p90 tiers move by rank with the routes the lanes bring together. No
    # count is added up from two lanes' numbers. The four bounds a tier passes
    # (code p90 and worst, all p90 and worst) move to the measured values, for
    # that reason and no other; both medians stay under theirs, and the route
    # counts are 450 rows and 445 static (B's 447 and 442 plus
    # ADMIN-OVERVIEW-1's three admin read routes).
    # The stack claude/stack-1201 (2026-12-02), BAN-LEFT-CLOCK-1, QCLOSE-1,
    # ROSTER-OWNER-1 and LEAVE-FREE-1 over main f6f351f1, closing commit: the
    # six tiers measured by this file's own walk at main and at the merged
    # tree 883ce567 (routes; code median/p90/worst; all median/p90/worst):
    #   main f6f351f1                 449  89 / 243 / 760        256 / 465 / 1068
    #   merged 883ce567               453  89 / 239 / 764        256 / 457 / 1072
    #
    # The worst route is GET /api/v1/health on both trees. Its code closure on
    # the merged tree holds main's 760 bindings and four more, the four lanes'
    # build markers (_BAN_LEFT_CLOCK_BUILD, _QCLOSE_BUILD, _ROSTER_OWNER_BUILD,
    # _LEAVE_FREE_BUILD), each read by the health route in both arms; no
    # binding leaves it and none joins it that no single lane's walk reaches
    # (the merged dump minus main's is those four names, main's minus the
    # merged is empty). Each lane alone measured 761 and 1069. The two worst
    # bounds move to the measured values, 764 and 1072, for that reason and no
    # other. The four new routes (ROSTER-OWNER-1's two admin roster writes,
    # LEAVE-FREE-1's two room exits) enter below the p90 rank, so both p90
    # tiers measure lower than main's (239 and 457) and stay under their
    # bounds, as both medians do; no count is added up from the lanes'
    # numbers. The route counts are 454 rows and 449 static (main's 450 and
    # 445 plus the four routes, all statically-nonconsumer).
    # The client fold 7 backend pins (5 Dec 2026): the client fold f1a83592 and
    # main c1a6ba97 (the stack above) in one tree, b804456f. The six tiers
    # measured by this file's own walk at B and at the merged tree (routes;
    # code median/p90/worst; all median/p90/worst):
    #   B f6f351f1                    449  89 / 243 / 760        256 / 465 / 1068
    #   merged b804456f               458  89 / 239 / 768        257 / 465 / 1077
    #
    # The worst route is GET /api/v1/health on both trees. Its code closure on
    # the merged tree holds B's 760 bindings and 8 more, by name:
    #   main._BAN_LEFT_CLOCK_BUILD, main._LEAVE_FREE_BUILD,
    #   main._QCLOSE_BUILD, main._REPORT_OVT_TELE_SQL,
    #   main._ROSTER_OWNER_BUILD, main._report_1v1_kills,
    #   main._report_death_events, main._report_sides.
    # Four are main's build markers (the stack's lanes), four the client fold's
    # session report helpers, as each side's own paragraph names them; none
    # leaves (the merged dump minus B's is those names, B's minus the merged
    # is empty). The whole tier reads 9 over B's: those code bindings and
    # 1 import-tier binding(s), the fold's schemas.functools by its paragraph
    # below. The two worst bounds move to the measured values, 768 and 1077, for
    # that reason and no other; the medians and p90s measure at or under their
    # bounds and stand. No count is added up from the sides' numbers. The
    # route counts are 459 rows and 454 static.
    # Set 5 (25 Dec 2026), the median: 95 of 8401 indexed bindings, measured on the joined tree. Every GET route
    # reaches read_gate.read_gate, and the walk folds in every module's binding of a name the gate uses. Set 5
    # brings five of them: identity_clock_measures._census with icm_named and ICM_FIELDS, team_attach._SEEN and
    # team_pairs.MODES. Each GET grows by these five at the least, and the median stands on the GET side: that is the
    # whole of its growth. The six new routes, all POST, do not move it. The gate runs none of the five: they are in
    # the surface by name alone. The bound moves from 93 to 95, the measured value, with no room above it, for that reason.
    # The tournament part (27 Dec 2026), the median: 98 of 9057, measured on its tree. The gate's text uses the names
    # `router` and `OPEN`; the walk folds in every module's binding of such a name, and the part brings three:
    # tournament_noshow.router, tournament_stuck.router and tournament_stuck.OPEN. That is the whole of the growth
    # (95 + 3); the gate runs none of them. The bound moves from 95 to 98, the measured value, for that reason.
    # The tournament part (measured on 27 Dec 2026), the median: 98 of 9057. The gate's text uses the names `router`
    # and `OPEN`; the walk folds in every module's binding of such a name, and the part brings three:
    # tournament_noshow.router, tournament_stuck.router and tournament_stuck.OPEN. That is the whole of the growth
    # (95 + 3); the gate runs none of them. The limit is the measured value, for that reason.
    assert code_median <= 98, f"median code closure {code_median} of {total}"
    # Discord collection landing (2026-09-26): the p90 moved for measured
    # growth. The same walk with the same route seeds over each tree:
    #
    #   tree                               routes   code median / p90 / worst
    #   main 9a1dd9d                          365   21 / 69 / 326
    #   lane 5868131                          369   21 / 73 / 326
    #   LAND-1 74af3f6 (7541261 merged)       369   21 / 73 / 326
    #   LAND-2 852f4be through 9f52e03        369   21 / 76 / 326
    #
    # Main alone passes and the lane alone passes; the landed tree is the sum
    # of the two landings. The p90 is a rank statistic -- the value at sorted
    # position int(0.9 * n) -- and it moved while the route AT that position
    # did not: GET /api/v1/admin/quarantine/triage/{mode}/{group_id} measures
    # 76 on every tree above. What moved is how many routes sit above 75: 37
    # of 369 on the landed tree, exactly the count that puts position 332 on
    # that route (main: 33 of 365; the lane: 35 of 369). Four of the 37 are
    # the lane's new internal routes: the collection binder (117) and its page
    # image (280), the pack list (123) and its strip image (280), the two
    # images reaching the card-face rendering their tiles are composited from.
    # Two crossed 75 on main's title-ladder hook: POST
    # /api/v1/team/series/{series_id}/report-dc 72 -> 80 and POST
    # /api/v1/admin/team/series/{series_id}/resolve 74 -> 82, each +8 in
    # title_ladders (record_completed_games, the three lookups it runs and the
    # four rung tables they read) -- the ladder credit their completion paths
    # now give. Every one is a binding its route really runs, and the median
    # has not moved, which is where a walk gone wrong shows first (the hub
    # case in the docstring measured median 179).
    #
    # The bound moves to 80, 5% over the measurement -- the ~5-6% headroom the
    # worst bounds keep over theirs; the median and worst bounds stay.
    #
    # Card trading LAND (2026-09-27): measured 21 / 76 / 326 of 2654 indexed
    # bindings over 372 routes at the merge of main 9a1dd9d into the trading
    # lane, against 21 / 73 / 326 over the lane tip 93227a8 (372 routes) and
    # 21 / 69 / 326 over main 9a1dd9d (365 routes), the same walk with the
    # same route seeds over each tree's own backend/api. Neither side passes
    # 75; the composition does. The ladder hook gives two routes at the
    # lane's p90 rank the eight title_ladders bindings a rated completion
    # really runs (POST /api/v1/team/series/{series_id}/report-dc 72 -> 80,
    # POST /api/v1/admin/team/series/{series_id}/resolve 74 -> 82), both rise
    # past the rank, and the 90th percentile becomes the next route up, GET
    # /api/v1/admin/quarantine/triage/{mode}/{group_id} at 76, unchanged
    # itself. On main alone the rank sits lower (69); the five player trade
    # routes above it are what put it in this band.
    #
    # The bound moves to 80 -- ~5% over the measurement, the headroom the
    # other moves in this test gave -- for that reason and no other; the
    # median and worst bounds stay.
    #
    # The two moves above were made independently, one on each side of the
    # merge of main 36e8493 into the card trading lane (2026-09-27), and both
    # chose 80.
    #
    # Card trading LAND, second merge (2026-09-27): measured 22 / 82 / 326
    # of 2716 indexed bindings over 376 routes at the merge of main 36e8493
    # into the trading lane (9a5b081), against 21 / 76 / 326 over the lane
    # tip a666517 (372 routes) and over main 36e8493 (369 routes), the same
    # walk with the same route seeds over each tree's own backend/api.
    # Neither side passes 80; the composition does, by rank alone. The p90
    # is the value at sorted position int(0.9 * n), the 38th route from the
    # top at n = 376. Each side adds routes far above it -- the lane its five
    # player trade routes (132 to 158), main its four collection routes (117
    # to 280) -- and each side alone keeps 76 at its rank (37 and 36 routes
    # above 76); the merged tree carries all nine, 38 routes sit above 80,
    # and the 38th from the top is POST
    # /api/v1/admin/team/series/{series_id}/resolve at 82, 82 on both sides
    # too. No count is the merge's own: every route measures what it
    # measures on the side that has it (the six that differ from main are
    # the lane's trading reads, at their lane counts).
    #
    # The bound moves to 86 -- ~5% over the measurement, the headroom the
    # moves above gave -- for that reason and no other; the median (22) and
    # worst bounds stay.
    # v1.41.0 merge pass 3 (2026-09-30), main cd8d846 into the beta at
    # 54fec71: measured, the same walk with the same route seeds over each
    # tree's own backend/api,
    #
    #   tree                         routes   code median / p90 / worst   all median / p90 / worst
    #   beta 54fec71                    373   21 / 75 / 326               89 / 163 / 480
    #   main cd8d846                    382   22 / 83 / 326               76 / 167 / 459
    #   the merge                       390   22 / 90 / 326               93 / 196 / 482
    #
    # Over the 365 routes all three trees share, the merge measures 21 / 75 /
    # 326 (code) and 91 / 165 / 482 (all), against the beta's 21 / 75 / 326
    # and 90 / 163 / 480 on the same routes: no shared route's surface moved
    # by more than a leaf or two, and the six bindings a shared route reaches
    # on neither side are import leaves of auto_logs and mail_discord. What
    # moved is the population. Main's seventeen new routes join it -- the
    # dance cards' motion routes, card trading's five player routes, the
    # Discord collection reveal's four -- and thirteen of them sit above 174
    # overall and above 86 in code (binder page 435 / 280, pack strip 434 /
    # 280, motion preview 418 / 282, motion atlas 411 / 285, the trade routes
    # 251 to 279): each reaches the card-face rendering the beta's own
    # Settings card preview reaches (432 / 282 here). On main alone the same
    # routes sit among routes without the beta's import leaves (main's median
    # is 76); on the merged tree they join the beta's, and the ranks move.
    # No count is the merge's own: every route measures what it measures on
    # the side that has it, to within those leaves.
    #
    # The code p90 bound moves to 95, ~5% over the measurement (90), the
    # headroom the moves above gave, for that reason and no other.
    #
    # Connect-failure lane (2026-09-27): the p90 moved for measured growth.
    # The same walk with the same route seeds over each tree's own
    # backend/api:
    #
    #   tree                               routes   code median / p90 / worst
    #   main 9a1dd9d                          365   21 / 69 / 326
    #   lane f25c084 (api code)               369   21 / 76 / 326
    #
    # The p90 is a rank statistic, the value at sorted position int(0.9 * n),
    # and it moved while no route near that position did: 37 of 369 routes
    # sit above 75 on the lane (33 of 365 on main), which puts position 332
    # on GET /api/v1/admin/quarantine/triage/{mode}/{group_id}, 76 on both
    # trees. The four that crossed are the lane's three new assembly routes
    # (POST /api/v1/ffa/lobby/{lobby_id}/connect 268, .../assembly 266 and
    # .../release 93) and POST /api/v1/ffa/queue/leave, 53 -> 234: the leave
    # now runs the assembly leave plan (the gone test and its witness census,
    # the dissolve with the closers' record, and the re-form, which locks the
    # next roster through the start's own _ffa_lock_roster, with its region
    # pick, wager binding and titles). Every one is a binding its route
    # really runs, and the median has not moved.
    #
    # The bound moves to 80, ~5% over the measurement; the median and worst
    # bounds stay.
    #
    # Connect-failure LAND, merge main d889294 into the lane (2026-09-29):
    # the same walk with the same route seeds over each tree's own
    # backend/api:
    #
    #   tree                               routes   code median / p90 / worst
    #   fork 9a1dd9d                          365   21 / 69 / 326
    #   main d889294                          377   21 / 82 / 326
    #   lane be70f04                          369   21 / 76 / 326
    #   merge a234c91 (measured at 8652bdf)   381   22 / 83 / 326
    #
    # Neither side passes 83; the composition does, by rank alone. At
    # n = 381 the p90 is the 39th route from the top and 38 routes sit above
    # 83 on the merged tree: main's nine trade and collection routes (117 to
    # 280) and the lane's four (POST /api/v1/ffa/lobby/{lobby_id}/connect
    # 268, .../assembly 266, .../release 93, and POST
    # /api/v1/ffa/queue/leave, 53 on main and 234 on the lane) are above it
    # together for the first time. The route at the rank is GET
    # /api/v1/spectate/games, 83 on both sides too. No count is the merge's
    # own: checked route by route, every count at the merge is main's plus
    # the lane's minus the fork's (or the one side's, for a route only one
    # side has); the median moves 21 -> 22 the same way, by rank, under its
    # bound of 24.
    #
    # The bound moves to 88 -- ~6% over the measurement, the headroom the
    # moves above gave -- for that reason and no other; the median and
    # worst bounds stay.
    #
    # Connect-failure LAND, sitting 2, merge claude/janitor-selftest 17ca44d
    # (main cd8d846, the dance cards) into the lane (2026-09-30): the same
    # walk with the same route seeds over each tree's own backend/api:
    #
    #   tree                               routes   code median / p90 / worst
    #   base 82c0da6                          377   21 / 82 / 326
    #   lane e966ed7                          381   22 / 83 / 326
    #   trunk 17ca44d                         382   22 / 83 / 326
    #   merge c8ffa2f                         386   22 / 90 / 326
    #
    # Again the rank alone: at n = 386 the p90 is the 39th route from the
    # top. The trunk's five dance motion routes (the motion PNG 285, the
    # motion preview GIF 282, GET /api/v1/pc-face/motion 125, POST
    # /api/v1/pc/portrait/motion 118, POST /api/v1/pc/dance 32) now sit in
    # the ranking beside the lane's four (connect 268, assembly 266, release
    # 93, POST /api/v1/admin/ffa-g3-seats 14): four of the trunk's five are
    # above the lane's rank and three of the lane's four above the trunk's,
    # and the route at the rank is now GET /api/v1/ovt/queue/poll/{steam_id}
    # at 90 (90 on both sides), with the lane's release at 93 just above it.
    # Checked route by route, every count at the merge is the trunk's plus
    # the lane's minus the base's (or the one side's, for a route only one
    # side has): the merge adds no binding of its own. The bound moves to 95,
    # ~6% over the measurement, for that reason and no other; the median and
    # worst bounds stay (22 against 24, 326 against 335).
    #
    # Discord fix round 4 LAND (2026-09-30): measured 22 / 88 / 328 of 2940
    # indexed bindings over 383 routes at the lane tip after its merges of
    # main 82c0da6 and cd8d846, against 22 / 85 / 328 over the lane before
    # them (ceddd3d, 377 routes) and 22 / 83 / 326 over main cd8d846 (382
    # routes), the same walk with the same route seeds over each tree's own
    # backend/api. Neither side passes 86; the composition does. The p90 is
    # the value at sorted position int(0.9 * n), the 39th route from the top
    # at n = 383. The lane's tournament routes keep their lane counts, above
    # main's (signup 95 / 88, unsignup 90 / 82, time-vote 85 / 82, play-now
    # 83 / 79, spectate/games 87 / 83: the row-32 start rule and round 4's
    # one eligibility predicate), and main's dance cards add five routes and
    # take POST /api/v1/pc/portrait from 86 to 88 (its motion writer); the
    # 39th from the top is that route, at 88, 88 on main. Every count is the
    # one its side measures; the only composed count, GET /api/v1/health (83:
    # both sides' health words), sits below the rank.
    #
    # The bound moves to 92 -- ~5% over the measurement, the headroom the
    # moves above gave -- for that reason and no other; the median (22) and
    # worst bounds stay.
    #
    # Connect-failure LAND, sitting 3, merge main 0e751993 (the Discord fix)
    # into the lane (2026-09-30): the same walk with the same route seeds over
    # each tree's own backend/api:
    #
    #   tree                               routes   code median / p90 / worst
    #   base 69a3599b                         382   22 / 83 / 326
    #   lane a7e3d385                         386   22 / 90 / 326
    #   trunk 0e751993                        383   22 / 88 / 328
    #   merge                                 387   22 / 95 / 328
    #
    # At n = 387 the p90 is sorted position 348, and it holds POST
    # /api/v1/tournaments/{tournament_id}/signup at 95, the trunk's own count
    # (88 on the lane and the base); the lane's release (93) and the trunk's
    # unsignup (90) sit just below it. Route by route, every count at the
    # merge is the trunk's plus the lane's minus the base's (or the one side's,
    # for a route only one side has) except four lane routes, each +4 over
    # the lane: POST /api/v1/ffa/queue/leave, .../connect, .../assembly and
    # GET /api/v1/ffa/queue/poll/{steam_id}. Those four reach
    # tournaments._build_current_response, which the trunk changed to reach
    # _eligible_slot_tallies, _ELIGIBLE_SLOT_TALLY_SQL, _ELIGIBLE_ENTRANT_SQL
    # and MIN_SLOT_NOTICE_HOURS; the trunk's copies of those routes do not
    # reach it, so the four bindings appear only when both sides are present.
    # None of the four routes is at the rank. The bound moves to 100, ~5% over
    # the measurement, for that reason and no other; the median and worst
    # bounds stay (22 against 24, 328 against 335).
    # v1.41.0 merge pass 4 (2026-10-01), main 0e751993 into the beta: the
    # paragraph above is main's own record and its 92 is main's bound. The
    # merged tree measures 22 / 94 / 328 (code) and 93 / 197 / 484 (all) over
    # 391 routes and 3123 indexed bindings, the same walk with the same route
    # seeds; the beta's 95 holds it, so the bound stays at 95.
    #
    # v1.41.0 merge pass 4, second merge (2026-10-01), claude/session-report
    # b070e71d into the beta at 06565058: measured, the same walk with the
    # same route seeds over each tree's own backend/api,
    #
    #   tree                         routes   code median / p90 / worst   all median / p90 / worst
    #   beta 06565058                   391   22 / 94 / 328               93 / 197 / 484
    #   session-report b070e71d         372   21 / 75 / 326               89 / 163 / 480
    #   the merge                       391   22 / 97 / 328               93 / 199 / 484
    #
    # The population did not move (391 routes on both beta trees). Three
    # routes' code counts did, each the union of what the two sides reach:
    # GET /api/v1/health 89 -> 188 (the lane's session_report probe, 135 on
    # the lane, beside the beta's and main's health words; 4 bindings neither
    # side reaches alone, the beta's frozen FFA settings helpers the probe's
    # report path now runs), GET /api/v1/report 83 -> 97 (93 on the lane: its
    # set report plus the beta's 4 FFA settings bindings), POST
    # /api/v1/spectate/validate 23 -> 32 (32 on the lane). Health and report
    # rise past the p90 rank (sorted position 351 of 391, the 40th from the
    # top), and the route at the rank becomes GET /api/v1/report at 97. The
    # median (22) and worst (328) did not move, which is where a walk gone
    # wrong shows first.
    #
    # The bound moves to 102, ~5% over the measurement, the headroom the
    # moves above gave, for that reason and no other.
    #
    # v1.41.0 merge pass 4, third merge (2026-10-01), main 5062f4c4 (the
    # connect-failure LAND whose paragraph is above, bound 100 on main's
    # side) into the beta at 86d82031: the same walk, the same route seeds,
    #
    #   tree                         routes   code median / p90 / worst   all median / p90 / worst
    #   main 5062f4c4                   387   22 / 95 / 328               76 / 178 / 461
    #   beta 86d82031                   391   22 / 97 / 328               93 / 199 / 484
    #   the merge                       395   22 / 99 / 328               94 / 204 / 484
    #
    # Main's four new assembly routes join the ranking; the median and worst
    # did not move. 99 is inside both sides' bounds (main's 100, the beta's
    # 102), and the beta's 102 stays, the bound the merged tree carries.
    #
    # Discord card render parity LAND, merge main 5062f4c4 (the
    # connect-failure landing) into the lane (2026-10-01): the same walk with
    # the same route seeds over each tree's own backend/api:
    #
    #   tree                               routes   code median / p90 / worst
    #   base 0e751993                         383   22 / 88 / 328
    #   lane fb9081c2                         383   22 / 90 / 370
    #   trunk 5062f4c4                        387   22 / 95 / 328
    #   merge                                 387   22 / 105 / 370
    #
    # Route by route, every count at the merge is the trunk's plus the lane's
    # minus the base's (the trunk's, for its four new routes); no binding
    # appears only when both sides are present. A rank effect: two routes
    # that sat below the trunk's p90 crossed it with the lane's card art
    # layer -- GET /api/v1/health 89 -> 265 (the pc_card_art self-test draws a
    # face) and POST /api/v1/pc/portrait 88 -> 126 (the lane's card art
    # bindings it reaches) -- so position 348 moves two ranks up the trunk's own ordering,
    # from POST /api/v1/tournaments/{tournament_id}/signup (95, unmoved) to
    # POST /api/v1/spectate/grant (105, unmoved on every tree). 39 routes sit
    # above 100 on the merge, 35 on the trunk. The bound moves to 111, ~6%
    # over the measurement, for that reason and no other; the median and
    # worst bounds stay (22 against 24, 370 against 380).
    #
    # v1.41.0 merge pass 5 (2026-10-02), main 14127702 (the card render and
    # Discord fix landings, whose paragraph is above, bound 111) into the
    # beta at 6c88948d (bound 102): the same walk, the same route seeds,
    #
    #   tree                         routes   code median / p90 / worst   all median / p90 / worst
    #   base 5062f4c4                   387   22 / 95 / 328               76 / 178 / 461
    #   beta 6c88948d                   395   22 / 102 / 328              94 / 204 / 484
    #   main 14127702                   387   22 / 105 / 370              76 / 197 / 503
    #   the merge                       395   22 / 111 / 370              94 / 210 / 526
    #
    # Route by route, every code count at the merge is the beta's plus
    # main's minus the base's, except GET /api/v1/pc/face/preview (a beta
    # route main does not have): 282 on the beta, 324 at the merge, the 42
    # card art bindings main's face module adds, reached through the beta's
    # route. The rank effect: GET /api/v1/health (190 on the beta, 265 on
    # main, 366 at the merge) and the face preview routes sit above the rank,
    # and position 355 of 395 is POST /api/v1/spectate/grant at 111 (unmoved
    # on main). 111 is main's bound, which the merged tree carries; the
    # median and worst bounds stay (22 against 24, 370 against 380).
    #
    # v1.41.0 merge pass 6 (2026-10-04), main e9a3f1e1 (the five-tier title
    # ladders server half and the card art geometry) into the beta at
    # b5664f9f: the same walk, the same route seeds (this file's, copied into
    # each tree beside its own backend/api),
    #
    #   tree                         routes   code median / p90 / worst   all median / p90 / worst
    #   base 14127702                   387   22 / 105 / 370              76 / 197 / 503
    #   beta b5664f9f                   395   22 / 111 / 370              94 / 210 / 526
    #   main e9a3f1e1                   387   22 / 109 / 377              76 / 199 / 510
    #   the merge c9bc5b87              395   22 / 115 / 387              94 / 210 / 533
    #
    # Route by route, every code count at the merge is the beta's plus
    # main's minus the base's (the beta's, for its eight routes main does
    # not have) except three: GET /api/v1/health (+13 over that sum: main's
    # five-tier catalogue builders in title_ladders, reached on the merged
    # tree only), GET /api/v1/pc/face/preview (a beta route; +9 of main's
    # card art geometry and catalogue bindings, -2 for the two CARD_ART_W/H
    # constants main removed) and POST /api/v1/matches (+1, the merge's own
    # _ladder_add_late_gold, which carries main's late Gold Rush gold through
    # the beta's one slayer/streak commit). Position 356 of 395 is POST
    # /api/v1/spectate/grant at 115 (105 base, 111 beta, 109 main: additive).
    # The bound moves to 122, ~6% over the measurement, for that reason and
    # no other; the median bound stays (22 against 24).
    # The lane's bound was 122 at that point. main's side before the fold:
    # Auto-log fix pass 9 (R8-M1, 2026-10-07): retention's one-pass gate, its
    # advisory lock and its two refusals are twelve new auto_logs bindings
    # (`_one_retention_pass_at_a_time`, `_PrunePass`, `_prune_pass_take`,
    # `_PRUNE_PASS`, `_PRUNE_GATE_LOCK`, `_take_prune_lock`,
    # `AUTO_LOG_PRUNE_LOCK_CLASS`, `AUTO_LOG_PRUNE_LOCK_KEY`,
    # `_start_unlink_pass`, `_gated_unlink_due_blobs`, `RetentionPassBusy`,
    # `RetentionPassTimedOut`). Three routes really run them, each +12 and
    # nothing else moved: POST /api/v1/logs/auto (its opportunistic prune),
    # POST /api/v1/internal/logs/auto/prune, and GET /api/v1/health (the
    # retention loop it reaches). Measured at the tip: code median / p90 /
    # worst 22 / 115 / 384, all-bindings p90 212; the same walk with the
    # twelve left out reads 22 / 110 / 377 and 207. The upload route (103 ->
    # 115) is the route at the p90 rank. This bound moves to 121, the code
    # worst bound to 400 and the all-bindings p90 bound to 222, each ~5% over
    # the measurement, for that reason and no other.
    # Verified reads (2026-10-01): 124 measured; moves to 130 (see the median).
    #
    # Verified reads LAND merge pass, merge main e9a3f1e1 into the lane
    # (2026-10-05): the same walk with the same route seeds over each tree's
    # own backend/api:
    #
    #   tree                               routes   code median / p90 / worst
    #   base 0e751993                         383   22 / 88 / 328
    #   lane 7c1d803b                         389   75 / 125 / 372
    #   trunk e9a3f1e1                        387   22 / 109 / 377
    #   merge                                 393   75 / 140 / 421
    #
    # Route by route, 385 of the 393 counts at the merge are the trunk's
    # plus the lane's minus the base's (the one side's, for a route only one
    # side has). The other eight are within 3 of that sum, none at a rank.
    # Five gain read_gate._mono, folded in by name from a bare `_mono` in the
    # trunk's new code (POST /api/v1/ffa/lobby/{lobby_id}/connect, .../assembly,
    # .../release, POST /api/v1/ffa/lobby/start and POST
    # /api/v1/spectate/participant-attest); the trunk's four new routes also
    # gain read_gate's import lines and, release and POST
    # /api/v1/admin/ffa-g3-seats, the two router data bindings: what every
    # route reaching main.app gains on the lane (the lane's table above).
    # Two (GET /api/v1/ffa/queue/poll/{steam_id} and POST
    # /api/v1/ffa/queue/leave) sit 2 under the sum: title_ladders.router and
    # tournaments.router are new on BOTH sides and count once. The p90
    # (position 353) is GET
    # /api/v1/h2h/{steam_id}/{opponent_steam_id} at 140: 67 at the base, 71
    # on the trunk, 136 on the lane (the read gate's closure, which every GET
    # carries). 39 routes sit above it. The bound moves to 147, ~5% over the
    # measurement, for that reason and no other; the median bound stays (75
    # against 77).
    # Auto-log LAND merge pass (2026-10-08): 141 measured, the same route
    # (GET /api/v1/h2h/{steam_id}/{opponent_steam_id}: 71 at the base and on
    # the lane, 140 on the trunk, + auto_logs.router), 39 routes above it;
    # inside 147, so the bound stays. The table is at the code worst bound.
    # Trunk fold (2026-10-15), main 9267b1fe into the merged client lane at
    # 92f46014, the same walk with the same route seeds over each tree's own
    # backend/api:
    #
    #   tree                       routes   code median / p90 / worst   all median / p90 / worst
    #   base e9a3f1e1                 387   22 / 109 / 377              76 / 199 / 510
    #   lane 92f46014                 395   23 / 119 / 387              94 / 213 / 537
    #   trunk 9267b1fe                395   76 / 141 / 422              146 / 244 / 579
    #   the fold                      401   77 / 144 / 459              154 / 264 / 603
    #
    # (routes counts /api/v1 routes, the population this test takes.) The p90
    # (position 361 of 401) is POST /api/v1/team/matches at 144: 136 at the
    # base, 140 on the lane, 139 on the trunk. Inside 147, so the bound stays.
    # RJ server staging (2026-10-19; the table is at the code median bound):
    # 152 measured at the fold tip, moved at c27cb1c2 (NX4, V3 S5). The two
    # report routes now settle through the report window and reach both
    # settle bodies: POST /api/v1/team/matches 140 -> 206 and POST
    # /api/v1/ovt/matches 77 -> 206 (whole 285 -> 361, 201 -> 361); both
    # rise past the rank, and the p90 becomes the next route up, GET
    # /api/v1/tournaments/current at 152, unchanged itself. 40 routes sit
    # above it. The bound moves to 160, ~5% over the measurement, for that
    # reason and no other.
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # 157 measured at GET /api/v1/tournaments/current, the lane's rank route
    # (152 there; 144 on main at POST /api/v1/team/matches, whose settle body
    # the lane's hold readers lift past the rank, 144 -> 242). The rank route
    # gains the match_hold router and MODES on main's side, 155 -> 157.
    # Inside 160, so the bound stays.
    # card draw evidence re-land (2026-10-29), claude/card-draw-server refit
    # onto main 15da9a83: 170 measured at POST /api/v1/pc/portrait/motion (169
    # on main; +1, card_measures.dumps by the shared name). The population
    # grows 420 -> 423 /api/v1 routes: the admin card view (192) enters above
    # the rank, the record route (122) and the census (47) below, so the rank
    # position moves 378 -> 380, past GET /api/v1/tournaments/current (157,
    # unchanged) and POST /api/v1/ffa/lobby/start (145 -> 161: card_measures'
    # wire and need constants and the W and IC_WIRE bindings, reached by
    # shared names and not executed). 331 routes measure the same as on main
    # and 64 gain the one shared name dumps. The bound moves to 178, ~5% over
    # the measurement, for that reason and no other.
    # combat evidence re-land (2026-10-29), claude/combat-evidence-server refit
    # onto main 3f4c9fc9: 177 measured at POST /api/v1/matches/seat-evidence
    # (122 on main; +55 by shared names, none executed by the seat route:
    # combat_evidence's parse_envelope, parse_record, record_canonical,
    # record_sign, setting, store_record and verify_sig with its seven
    # contract constants, combat_measures' 13 helpers and 27 layout tables
    # they lead to, and build_manifest.encode). The population grows
    # 423 -> 425 /api/v1 routes: the admin combat view (334) enters above
    # the rank and the combat record route (177) at it, so the rank position
    # moves 380 -> 382, past main's rank route POST /api/v1/pc/portrait/motion
    # (170 -> 172). Inside 178, so the bound stays.
    # admin evidence report re-land (2026-10-29), claude/admin-evidence-server
    # refit onto main 3fc331e2: 214 measured at GET /api/v1/broadcast/target
    # (212 on main; main's rank route POST /api/v1/matches/combat-evidence
    # 177 -> 179, the same two data bindings as at the median). The population
    # grows 425 -> 429: the four report routes measure 218 each and enter
    # above the rank, so the rank position moves 382 -> 386, four routes up a
    # steep stretch (177, 184, 203, 203 and 212 at positions 382 to 386 on
    # main). The bound moves to 225, ~5% over the measurement, for that
    # reason and no other.
    # The stack of QAPPLY-1, the ban sweep and the bot text lane
    # (claude/stack-1120, 2026-11-20): 228 measured at POST
    # /api/v1/pc/trades/accept, rank 396 of 440 routes (216 on main 234ea0f8;
    # 224 at QAPPLY-1's tip and at the ban sweep's, 216 at the bot text
    # lane's, each the same walk over that tree). Neither lane alone moves the
    # rank past 224: QAPPLY-1 adds one route (the credit route, 440 routes)
    # and the ban sweep raises closures below the rank above it (on main the
    # two moderator log reads measure 213 and 216 and GET
    # /api/v1/broadcast/target 219; at the ban sweep's tip 221, 224 and 227;
    # here 221, 224 and 230), so with both the rank position lands on the
    # trades routes at 228. The bound moves to 239, ~5% over the measurement,
    # for that reason and no other.
    # The mod's Cheats tab (CHEAT-TAB, 2026-12-20, on main): 253 of 7064 indexed bindings (median 89). The
    # population grows by the tab's six GET /api/v1/admin/cheat-tab/ reads, each reaching main._require_admin and
    # one build function of admin_cheat_page.py. The bound moves to 253, the measured value, for that reason.
    # The report intake batch (sample ceiling, points total, game identity) on the Cheats tab, 2026-12-22, by this walk
    # over both trees: 262 of 7322 indexed bindings (253 of 7162 at the tab; median 89 on both), at GET
    # /api/v1/internal/pc/packs, position 413 of 459, itself 262 on both. The four evidence report reads stood at the
    # rank at 253 and pass it at 264: +11 code bindings by name, the sample rule they now read a stored stream with
    # (eight of sample_rule, two of schemas) and, by the shared name, game_identity._clock. The
    # bound moves to 262, the measured value, for that reason.
    # Set 5 on the landed main (25 Dec 2026), measured at the join: 268 at GET /api/v1/internal/pc/packs.
    # The two joined: the higher of the two bounds stands until the join's own measurement.
    # The report batch behind the pack (26 Dec 2026), measured at the join: 274 at GET /api/v1/internal/pc/binder.
    # The binder reads what a picture answers while it cannot be read (pc_face), and the copies of a deleted name.
    # The tournament part (measured): 276, from 273 on the reversals: the same three names in every GET route.
    assert code_p90 <= 276, f"p90 code closure {code_p90} of {total}"
    # Player Cards v4.13 (2026-09-15): measured 20 / 64 / 278 on e894c45 and
    # 20 / 64 / 282 on the v4.13 fold, the worst both times POST
    # /api/v1/pc/packs/open. What it gained are bindings that route runs: the
    # shared SteamID64 check (is_individual_id and its three constants, +4, in
    # place of the two id regexes, -2) and the pool membership word with its
    # Steam id clause (+2). That moved the worst bound to 300.
    #
    # Sept 14 batch merge (2026-09-15): measured 21 / 64 / 315 of 2319 indexed
    # bindings, the worst still POST /api/v1/pc/packs/open. The same walk with
    # the same route seeds over MAIN's backend/api gives 21 / 64 / 282, so the
    # merge's own delta is +33 on the worst route and 0 on the median and p90.
    #
    # All 33 are bindings that DID NOT EXIST on main, and nothing main reached
    # stopped being reached: 18 in pc_face (the autograph layout -- _autograph_box,
    # _hex_rgb, _sign_case/_fill/_ink_height/_layout/_mask/_pieces/_style/_width
    # and the eight _SIGN_* constants) and 15 in the new pc_signature module
    # (signature_style, _hex and the style tables it decides from). That is the
    # signed-print face work, which this route runs when an opened pack mints a
    # signed print.
    #
    # It is NOT the pool predicate, and the pool predicate cannot move this
    # number: the clause the merge added to _PC_POOL_MEMBER_SQL
    # (`p.mod_seen_at IS NOT NULL`) is literal SQL inside a data binding and
    # names nothing the walk can follow. The +2 the v4.13 note above counts is
    # the two data bindings themselves, and there are still exactly two.
    #
    # The bound moves to 335 -- the same ~6% headroom over the measurement that
    # 300 gave over 282 -- so it goes on failing a walk that has gone wrong (the
    # data-into-data hub case measured worst 279 at MEDIAN 179, i.e. a runaway
    # shows up in the median long before it shows up here) rather than on a
    # feature module a route genuinely runs. The median and p90 bounds stay.
    #
    # Discord card render parity (2026-10-01): the same walk with the same
    # route seeds measured 22 / 88 / 328 of 2949 over main 0e75199's
    # backend/api and 22 / 90 / 357 of 2988 over the lane tip, the worst still
    # POST /api/v1/pc/packs/open. Its +29 are all bindings that did not exist
    # on main, all in pc_face -- the card art layer (_draw_badge_art,
    # card_art_bundle/_patch/_names/_check_entry/_index_bytes, the bundle
    # reader's _card_art_* helpers, the CardArtBundle record, top_card_name,
    # _kit_pngs and the CARD_ART_* / _CARD_ART_* constants) -- and nothing
    # main reached stopped being reached. 26 routes moved, none shrank: the
    # face, strip, grid, motion and pack routes by 25 to 41 each, and GET
    # /api/v1/health by 163 (87 -> 250), because the pc_card_art health word
    # runs card_art_selftest, which draws a face to prove the layer. The
    # bound moves to 380, ~6% over the measurement, for that reason and no
    # other; the median and p90 bounds stay.
    #
    # v1.41.0 merge pass 6 (2026-10-04, the table at the p90 bound above):
    # the worst is GET /api/v1/health at 387 on the merge (366 on the beta,
    # 273 on main e9a3f1e1, whose own worst is 377): the beta's 366 plus
    # main's +8 over the base, plus the 13 five-tier catalogue bindings in
    # title_ladders that only the merged tree's /health reaches. The bound
    # moves to 410, ~6% over the measurement, for that reason and no other.
    # The lane's bound was 410 at that point. main's side before the fold:
    # Auto-log fix pass 9: 380 -> 400, measured 384 (GET /api/v1/health, 372 without the twelve); see the note at the code p90
    # bound for the twelve bindings and the three routes that run them.
    # Verified reads (2026-10-01): 370 measured on GET /api/v1/pc/packs/result
    # (305 without the gate seed, 303 at base plus the two router data
    # bindings; the gate adds 65, three of its 68 already reached); moves to
    # 389 (see the median).
    # Verified reads LAND merge pass (2026-10-05): 421 measured on GET
    # /api/v1/pc/packs/result, 303 at the base + 49 on the trunk (the card art
    # layer the pack outcome read draws, 352) + 69 on the lane (the read gate,
    # 372): the sum exactly. POST /api/v1/pc/packs/open, the trunk's worst
    # (377), measures 379. The bound moves to 442, ~5% over the measurement,
    # for that reason and no other.
    # Auto-log LAND merge pass, merge main 6bb8208f into the auto-log lane
    # (2026-10-08): the same walk with the same route seeds over each tree's
    # own backend/api:
    #
    #   tree                       routes   code median / p90 / worst   all median / p90 / worst
    #   base e9a3f1e1                 387   22 / 109 / 377              76 / 199 / 510
    #   lane a335da16                 389   22 / 115 / 384              87 / 212 / 526
    #   trunk 6bb8208f                393   75 / 140 / 421              132 / 228 / 562
    #   merge                         395   76 / 141 / 454              146 / 244 / 611
    #
    # Code tier: route by route the merge's reached set is the union of the
    # lane's and the trunk's, plus one binding on 365 routes, auto_logs.router:
    # on the trunk every route reaches the bare name `router` (main.app's
    # `app.router.route_class = ...`; title_ladders.router and
    # tournaments.router on 393 of 393 routes, 28 at the base), and the walk
    # folds in every module that binds that name, which auto_logs now does.
    # Nothing either side reached is missing on any route. The worst is GET
    # /api/v1/health at 454: 273 at the base, + 111 on the lane (the auto_log
    # word and the retention loop it reaches, 384) + 70 on the trunk (343), the
    # union exactly. The bound moves to 477, ~5% over the measurement, for that
    # reason and no other.
    # Trunk fold (2026-10-15, the table at the code p90 bound): the worst is
    # GET /api/v1/health at 459: 273 at the base, 387 on the lane, 346 on the
    # trunk. Inside 477, so the bound stays.
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # the worst is GET /api/v1/health at 481: 476 on main, 351 on the lane,
    # the union by name (+5 on main: the three health words the lane adds,
    # _FFA_READMIT, _FFA_READMIT_SITES and _MATCH_HOLD, and the match_hold
    # router and MODES). The bound moves to 505, ~5% over the measurement,
    # for that reason and no other.
    # combat evidence re-land (2026-10-29), claude/combat-evidence-server refit
    # onto main 3f4c9fc9: the worst is GET /api/v1/health at 568 (493 on
    # main; +75 by name: main's _COMBAT_EVIDENCE_ROUTES and
    # _combat_evidence_health_word (2); build_manifest's health_word and the
    # manifest and lock readers it calls, 11 helpers and 11 constants, with
    # apt_lock's Refused (23), the one part the health route executes; and,
    # through the two route functions the route list holds, combat_measures'
    # 13 helpers and 26 layout tables (39) and the bindings the shared
    # names re, _HEX, W, icm and HERE lead to in card_evidence,
    # card_measures, identity_clock_evidence, identity_clock_measures,
    # review_boot and review_rules (11), none executed by the health route).
    # The bound moves to 596, ~5% over the measurement, for that reason and
    # no other.
    # admin evidence report re-land (2026-10-29), claude/admin-evidence-server
    # refit onto main 3fc331e2: 572 measured at GET /api/v1/health (568 on
    # main): +2 by name, neither executed by the health route (admin_evidence's
    # router and EVIDENCE_ROOT), and +2 the route does run, the admin_evidence
    # health word and its route tuple (the four report endpoints held as
    # values, not walked). Inside 596, so the bound stays.
    # QAPPLY-1 (2026-11-18), on the base a82771f8: the worst is GET
    # /api/v1/health at 597 (596 at the base), +1 by name, main's
    # _QAPPLY_BUILD (the health word the route runs); no other code binding
    # of that closure is new. The bound moves to 627, ~5% over the
    # measurement, for that reason and no other. The other five bounds hold
    # (code 86 / 219, whole 239 / 423 / 860 over 440 routes).
    # voided-streak lane on the moderator log stack (2026-11-18), the merge
    # of e3c8b2a2: 597 measured at GET /api/v1/health (596 at e3c8b2a2, the
    # same walk over that tree): +1 by name, main._VOIDED_STREAK_BUILD, the
    # lane's build marker, which the health route reads in both arms. The
    # bound moves to 597, the measured value, for that reason and no other.
    # ban sweep (bans part 2a), merged onto main 234ea0f8: 598 measured at
    # GET /api/v1/health (597 on main 234ea0f8): +1 by name,
    # main._BAN_SWEEP_BUILD, the lane's build marker, which the health route
    # reads in both arms. The bound moves to 598, the measured value, for that
    # reason and no other.
    # The stack of QAPPLY-1 and the ban sweep (claude/stack-1120), at its
    # merge of the ban sweep: the two lanes' bounds were set on two trees
    # (627 over QAPPLY-1's base, 598 over main 234ea0f8); the merge keeps
    # QAPPLY-1's 627, which holds both lanes' measurements, until the stack's
    # closing item measures its own tip and records the value here.
    # bot text lane (2026-11-20), its build marker: 598 measured at GET
    # /api/v1/health (597 at 0a3faa13, the same walk over that tree): +1 by
    # name, main._BOT_TEXT_BUILD, which the health route reads in both arms;
    # the two trees' reached sets are otherwise equal by name. The bound
    # moves to 598, the measured value, for that reason and no other.
    # The stack, at its merge of the bot text lane: the 627 above stays (it
    # holds all three lanes' measurements) until the closing item.
    # The stack of QAPPLY-1, the ban sweep and the bot text lane
    # (claude/stack-1120, 2026-11-20), its closing item: 600 measured at GET
    # /api/v1/health (597 on main 234ea0f8, the same walk over that tree):
    # +3 by name, main._QAPPLY_BUILD, main._BAN_SWEEP_BUILD and
    # main._BOT_TEXT_BUILD, the three lanes' build markers, which the health
    # route reads in both arms; no other code binding of that closure is new.
    # The bound moves to 600, the measured value, for that reason and no
    # other.
    # account deletion lock lane (2026-11-20), claude/mdpl-1116 at its merge of
    # the bot text lane f5de122a (33aa143d): 601 measured at GET
    # /api/v1/health, of 5776 indexed bindings (598 at f5de122a, of 5737, the
    # same walk over that tree): +3 by name, none leaves.
    # main._ACCOUNT_DELETION_LOCK_BUILD, the lane's build marker, which the
    # health route reads in both arms; and main's _DeletionRowHeld and
    # _DeletionPastDeadline, the two signal classes of an account deletion's
    # bound: _pc_trade_schema, which the connected arm of /health runs through
    # _pc_trading_word, names them in the except clause that hands them back to
    # that bound, and they arise only inside a deletion attempt. The bound
    # moves to 601, the measured value, for that reason and no other. The
    # median (86 against 87) and p90 (216 against 225) bounds stay, and so do
    # the three bounds of the whole closure (240 against 245, 402 against 425,
    # and 865 against 897 at the health route, +3 by the same three names).
    # The account deletion lock lane on the stack (claude/mdpl-stack-1120),
    # at its merge of the stack: the two bounds above were set on two trees
    # (600 on the stack, 601 on the lane); the merge keeps the lane's 601,
    # the larger, until the closing item measures the merged tree and
    # records the value here.
    # Its closing item (2026-11-20): 603 measured at GET /api/v1/health on
    # the merged tree (600 on the stack's tip 77969323 and 601 on the lane's
    # tip 4dfe6527, the same walk over each tree): +3 by name against the
    # stack, main._ACCOUNT_DELETION_LOCK_BUILD, _DeletionRowHeld and
    # _DeletionPastDeadline (the lane's three, read above), and +2 against
    # the lane, main._QAPPLY_BUILD and main._BAN_SWEEP_BUILD (the stack's
    # build markers the lane did not hold); no other code binding of that
    # closure is new. The bound moves to 603, the measured value, for that
    # reason and no other. The median (87 against 87) and p90 (230 against
    # 239) bounds stay, and so do the three bounds of the whole closure (244
    # against 245, 425 against 425, 867 against 897 at the health route).
    # LFP-CASUAL-1 (2026-11-22), its build marker on top of a755b6a4: 601
    # measured at GET /api/v1/health (600 at a755b6a4, the same walk over that
    # tree): +1 by name, main._LFP_CASUAL_BUILD, which the health route reads
    # in both arms; the two trees' reached sets are otherwise equal by name.
    # The bound moves to 601, the measured value, for that reason and no
    # other.
    # The account deletion lock lane on the stack (claude/mdpl-stack-1120),
    # at its merge of main e36c1dcb (the freeze, e6ffe45b): 604 measured at
    # GET /api/v1/health on the merged tree, of 5896 indexed bindings (603 on
    # the lane's tip 3f189be5 and 601 on main e36c1dcb, the same walk over
    # each tree; 600 on the stack's tip 77969323 and on the merge base
    # a213c771): +1 by name against the lane, main._LFP_CASUAL_BUILD (main's
    # build marker, read above), and +3 against main,
    # main._ACCOUNT_DELETION_LOCK_BUILD, _DeletionRowHeld and
    # _DeletionPastDeadline (the lane's three, read above); no other code
    # binding of that closure is new. The bound moves to 604, the measured
    # value, for that reason and no other. The median (87 against 87) and p90
    # (230 against 239) bounds stay, and so do the three bounds of the whole
    # closure (244 against 245, 425 against 425, 868 against 897 at the
    # health route).
    # The review counting program (review_calibrate.py) on main e36c1dcb
    # (2026-11-23): 602 measured at GET /api/v1/health (601 on main, the same
    # walk over that tree): +1 by name, main._REVIEW_CALIBRATE_BUILD, the
    # lane's build marker, which the health route reads in both arms; no code
    # binding of the program is in any closure. The bound moves to 602, the
    # measured value, for that reason and no other.
    # The account deletion lock lane on the stack (claude/mdpl-stack-1120),
    # at its merge of the counting tool's tip 07268bd8 (2026-11-23): 605
    # measured at GET /api/v1/health on the merged tree, of 6031 indexed
    # bindings (604 on the lane's tip f3224b27, the same walk over each
    # tree): 604 + 1 by name, main._REVIEW_CALIBRATE_BUILD (the counting
    # tool's build marker, read above), which the health route reads in both
    # arms; no other code binding of that closure is new. The bound moves to
    # 605, the measured value, for that reason and no other. The median (87
    # against 87) and p90 (230 against 239) bounds stay, and so do the three
    # bounds of the whole closure (250 against 261, 433 against 453, 882
    # against 897 at the health route).
    # The ban answers (BAN-FIRST-1) on the stack's tip b8b8301d (2026-11-24):
    # 606 measured at GET /api/v1/health of 6034 indexed bindings (605 of 6033
    # at b8b8301d): +1 by name, main._BAN_ANSWERS_BUILD, the build marker,
    # which the health route reads in both arms; that closure is otherwise
    # equal by name. The bound moves to 606, the measured value, for that
    # reason and no other.
    # The ban record (BAN-RECORD-1) on main f1460a11 (2026-11-24): 607
    # measured at GET /api/v1/health of 6051 indexed bindings (606 of 6034 at
    # f1460a11): +1 by name, main._BAN_RECORD_BUILD, the build marker, which
    # the health route reads in both arms; that closure is otherwise equal by
    # name. The bound moves to 607, the measured value, for that reason and no
    # other.
    # CHEAT-ALT-1 (2026-11-22), the sign-in records' health keys, on the base
    # edfbc7f5: 603 measured at GET /api/v1/health (600 at edfbc7f5, the
    # same walk over that tree): +3 by name, main._ALT_SIGNALS_BUILD, the
    # lane's build marker, and alt_signals.key_word with the _INSTALLED state
    # it reads, the key word; both arms read them. No other code binding of
    # that closure is new, and no route reaches the lane's module by name:
    # alt_signals.py binds no name another api module spells, which
    # test_alt_signals_pure.py holds. The bound moves to 603, the measured
    # value, for that reason and no other. The other five bounds hold (code
    # 86 / 228, whole 242 / 423 / 868 over 438 routes).
    # CHEAT-ALT-1 merged onto main f1460a11 (2026-11-24): 609 measured at
    # GET /api/v1/health on the merged tree, of 6108 indexed bindings (606 of
    # 6034 at f1460a11, the same walk over each tree): +3 by name, the lane's
    # three above (main._ALT_SIGNALS_BUILD, alt_signals.key_word and the
    # _INSTALLED state it reads); that closure is otherwise equal by name. The
    # bound moves to 609, the measured value, for that reason and no other.
    # The median (87 against 87) and p90 (230 against 239) bounds stay, and so
    # do the three bounds of the whole closure (250 against 261, 433 against
    # 453, 887 against 897 at the health route).
    # ALT-BAN-1 with main e2b485d9 (BAN-RECORD-1) merged in, at the item's
    # tip (turn 2, step 8, 2026-11-26): 645 measured at GET /api/v1/health,
    # of 6234 indexed bindings (637 of 6193 at the merged tree aecaccd2, 607
    # of 6055 at e2b485d9, the same walk over each tree): +38 by name against
    # main, the stack's own: the three of CHEAT-ALT-1 above, main._ALT_BAN_BUILD
    # (the lane's build marker), geo_region.file_word with the 25 names of the
    # region reader it reaches, which the health route reads in both arms, and
    # the eight of turn 2's bounded reads the word now goes through
    # (main._ban_region_word, _alt_ban_read_start, _alt_ban_read_wait,
    # _AltBanReadBusy, _ALT_BAN_READS, _alt_ban_reading, _ALT_BAN_WORD_WAIT_S
    # and _BAN_REGION_WORD_PENDING); +1 against the lane, main._BAN_RECORD_BUILD
    # (main's, above). No other code binding of that closure is new. The bound
    # moves to 645, the measured value, for that reason and no other. The
    # median (87 against 87) and p90 (230 against 239) bounds stay, and so do
    # the whole closure's median and p90 (250 against 261, 433 against 453).
    # Its worst is stated at its own bound below.
    # ALT-BAN-1 fix 3, F3-D (2026-11-26): 647 measured at GET /api/v1/health,
    # of 6238 indexed bindings (645 at bf9779b9): +2 by name, the region
    # reader's settle margin, geo_region._rgn_SETTLE_NS, and the clock it is
    # measured on, geo_region._rgn_now_ns, which _rgn_metadata reads and the
    # health route reaches through file_word. No other code binding of that
    # closure is new. The bound moves to 647, the measured value, for that
    # reason and no other; the whole closure's worst (939) stays under 984.
    # BAN-MAIL-1 (2026-11-27): 650 measured at GET /api/v1/health, of 6266
    # indexed bindings: 649 at step 2's read gate (of 6241; +2 by name,
    # read_gate.C_BAN and read_gate.BAN, which route_class reads) and +1 at
    # step 3, main._BAN_MAIL_BUILD, the health word both arms carry. The
    # bound moves to 650, the measured value, for those reasons and no other;
    # the whole closure's worst (942) stays under 984, and the code p90 (230)
    # under 239.
    # STACK-2 (2026-11-27), the stack of BAN-MAIL-1, OVT-LEAVE-S1 and the
    # motion size lane over main a07b60b5, measured by this walk on the
    # stack's tree: 444 routes, 6290 indexed bindings (main's 6238 plus the
    # three lanes' 29, 4 and 19); code median / p90 / worst 89 / 230 / 650 at
    # GET /api/v1/health, whole worst 942. The motion size lane's health word
    # is the literal 1 and adds no binding, and the held-seat helper is in no
    # /health closure, so every bound above (median 93, worst 650) and the
    # route counts (445 rows, 440 static) stand as BAN-MAIL-1 measured them.
    # Trading with gold (TRADE-GOLD-1) on base 7e9dee00 (2026-11-25): 620
    # measured at GET /api/v1/health of 6106 indexed bindings (607 of 6055 at
    # 7e9dee00): +13 by name, all reached through the health route's two new
    # fields: main._PC_TRADE_GOLD_BUILD (the build marker, both arms) and
    # main._pc_trade_gold_word with what it reads (_pc_trade_gold_state,
    # _pc_trade_gold_note, _PC_TRADE_GOLD_REASON_LAST,
    # _pc_trade_review_params; player_cards.PC_TRADE_GEN2_MIN_CLIENT,
    # review_params_problem and the five REVIEW_* tables it validates
    # against). That closure is otherwise equal by name. The bound moves to
    # 620, the measured value, for that reason and no other.
    # TRADE-GOLD-1 with main a07b60b5 merged in (2026-11-27): 660 measured at
    # GET /api/v1/health of 6289 indexed bindings (647 of 6238 at a07b60b5,
    # the same walk over each tree): +13 by name against main, exactly the
    # thirteen of the lane's step above, and none of main's is missing. No
    # other code binding of that closure is new. The bound moves to 660, the
    # measured value, for that reason and no other; the median (87) and p90
    # (232 against 239) bounds stay, and the whole closure's worst (952)
    # stays under 984.
    # TRADE-GOLD-1 fix 1 (2026-11-27): 662 measured at GET /api/v1/health at
    # ab2aa81e (660 at 8519d017, the same walk over each tree): +2 by name,
    # both reached through _pc_trade_gold_state, M6's change: the class
    # main._PcTradeParamsUnparsed (a document that does not parse reads
    # params_invalid) and main._attach_error_is_database (only a database
    # error reads params_unreadable). None removed, no other code binding of
    # that closure is new. The bound moves to 662, the measured value, for
    # that reason and no other.
    # TRADE-GOLD-1 with main 68c0ef63 merged in (2026-11-29): 665 measured at
    # GET /api/v1/health of 6344 indexed bindings (650 of 6290 at 68c0ef63,
    # the same walk over each tree): +15 by name against main, exactly the
    # lane's thirteen of turn 2 and fix 1's two above, and none of main's is
    # missing. No other code binding of that closure is new. The bound moves
    # to 665, the measured value, for that reason and no other; the code p90
    # (234) stays under 239 and the whole closure's worst (959) under 984.
    # Item 43 (claude/delete-held-reports-1122, 2026-11-22), merged onto the
    # batch tip 17b3c04c: 603 measured at GET /api/v1/health (601 on that
    # tip): +2 by name, main._qscrub_health and the state it reads,
    # main._QSCRUB_HEALTH (the held-report walk's three /health words),
    # beside the batch's main._LFP_CASUAL_BUILD; no other code binding of
    # that closure is new. The bound moves to 603, the measured value, for
    # that reason and no other.
    # SESSION-STATS-1 (claude/session-stats-1122, 2026-11-22), its last
    # re-pin at the lane's final tip: 660 measured at GET /api/v1/health, of
    # 5888 indexed bindings (600 at the base 5921072, of 5843, the same walk
    # over that tree's backend): +60 by name, all reached through the health
    # probe's statement, which reaches main.get_set_report and so the "Your
    # play" part's tail: combat_player_events 23 (the one reader's whole
    # module), session_stats 15 (the part's whole module), main 3
    # (_REPORT_COMBAT_RECORDS_SQL, _pstats_reader, _report_pstats_fit),
    # combat_measures 16 (rebuild_cycle, stat_at, wrap, contacts, A1_SETS,
    # END, FL, GUN, HDR, KEYS, REGEN, SEATS, SHOT, WHY, _ambiguous, _marker),
    # and 3 by the name rule alone (admin_evidence.SOURCES,
    # review_measures.SEATS, seat_evidence.SEATS: names the reader shares;
    # nothing imports those modules). No binding of the base's closure
    # leaves. The bound moves to 660, the measured value, for that reason
    # and no other.
    # SESSION-STATS-1, RULING-17's fix sitting (2026-11-23): 661 measured at
    # GET /api/v1/health, of 5889 indexed bindings (660 of 5888 at 12080189,
    # the same walk over that tree's backend): +1 by name,
    # session_stats._pstats_hits (FIX 4: a total under the contacts its record
    # kept is not sent), reached through the same part's whole module. No
    # binding of that closure leaves. The bound moves to 661, the measured
    # value, for that reason and no other.
    # ADMIN-OVERVIEW-1 (migration 432) on its merge of main 68c0ef63
    # (2026-11-29), measured by this walk on the merged tree and on main
    # 68c0ef63 as the control: 447 routes and 6375 indexed bindings against
    # main's 444 and 6290; code median / p90 / worst 89 / 230 / 651 at GET
    # /api/v1/health against 89 / 230 / 650, whole 256 / 437 / 949 against
    # 252 / 433 / 942. The health route's closure differs from main's by name
    # in seven bindings: +1 code, main._ADMIN_OVERVIEW_BUILD, the lane's build
    # marker, which the health route reads in both arms; +6 import-tier,
    # admin_overview's asyncio, datetime, text, time, timedelta and timezone,
    # folded in by name. The bound moves to 651, the measured value, for that
    # reason and no other; the other five bounds stand (93, 239, 261, 453,
    # 984), and the route counts are 448 rows and 443 static.
    # Client fold 2 (2026-11-18), eight client lanes and main 07087fe3: 597
    # measured at GET /api/v1/health of 5771 indexed bindings over 440 routes,
    # against 593 of 5644 over 435 on main. +4, all ask 9's session report
    # helpers the route's walk reaches by name where it reached main's report
    # helpers (_REPORT_OVT_TELE_SQL, _report_1v1_kills, _report_death_events,
    # _report_sides); nothing main reached is missing. The bound moves to 627,
    # ~5% over the measurement, for that reason and no other.
    # The trial join of the client fold and the stack's tip ff3766cd
    # (claude/b11-trial-1201, 1 Dec 2026), measured by this walk on the
    # joined tree: 454 routes and 6703 indexed bindings; code median / p90 /
    # worst 89 / 239 / 764, whole 257 / 465 / 1073, the worst at GET
    # /api/v1/health in both tiers. Against the stack's 760 the health
    # route's code closure is +4 by name, the fold's four session report
    # helpers above (main._REPORT_OVT_TELE_SQL, _report_1v1_kills,
    # _report_death_events, _report_sides); nothing the stack reached is
    # missing. The bound moves to 764, the measured value, for that reason
    # and no other; the median and p90 bounds stand.
    # BAN-LEFT-CLOCK-1 at f28ec1c5 (2026-12-01), measured by this file's
    # rows: main f6f351f1 reads 760 of 6559 indexed bindings by row mctl1,
    # run on a scratch commit over main that sets only this bound to 0, so
    # that the node prints main's value (that commit reaches no branch);
    # main's 760 is the stack claude/stack-1129's, in its paragraph above.
    # The lane reads 761 of 6561 at f28ec1c5 by row blcs1. The difference
    # is one, the lane's build marker main._BAN_LEFT_CLOCK_BUILD, which the
    # health route reads in both arms. The bound moves to 761, the measured
    # value, for that reason and no other.
    # QCLOSE-1 at e7e940c6 (2026-12-01), measured by this file's rows: main
    # f6f351f1 reads 760 of 6559 indexed bindings by row mctl1, run on a
    # scratch commit over main that sets only this bound to 0, so that the
    # node prints main's value (that commit reaches no branch); main's 760
    # is the stack claude/stack-1129's, in its paragraph above. The lane
    # reads 761 of 6572 at e7e940c6 by row qcd1. The difference is one, the
    # lane's build marker main._QCLOSE_BUILD, which the health route reads
    # in both arms; health_check's only change against main is that keyword
    # in its two HealthResponse calls. The bound moves to 761, the measured
    # value, for that reason and no other.
    # LEAVE-FREE-1 at 6b8ca01d (2026-12-01), measured by this file's rows:
    # the lane reads 761 of 6578 indexed bindings by row lfcw1, against the
    # base's 760. The difference is one, the lane's build marker
    # main._LEAVE_FREE_BUILD, which the health route reads in both arms. The
    # bound moves to 761, the measured value, for that reason and no other.
    # PRICE-ATTEST-1 (a) and ZERO-BYTE-1 together (claude/server-fix-1215,
    # both lanes merged over main 0cac9300, 2026-12-15), measured by this
    # test's own expressions over the gate's own functions (_binding_index,
    # _route_seeds and _reached) on the merged tree, and on main 0cac9300 as
    # the control: the merged tree reads 766 of 6689 indexed bindings at
    # GET /api/v1/health against main's 764 of 6686, the same route. The
    # difference at the route is two, the lanes' build markers
    # main._PRICE_ATTEST_BUILD and main._QUERY_TEXT_BUILD, which the health
    # route reads in both arms; health_check's only change against main is
    # those two keywords in its two HealthResponse calls. The index's third
    # new binding, the helper main._query_text_or_422, is not reached from
    # the health route. The bound moves to 766, the measured value, for that
    # reason and no other.
    # Main with these two lanes, merged into the desktop lane (15 Dec 2026),
    # measured in the same way on the merged tree, and on the lane's tip
    # b94f0759 as the control: the merged tree reads 770 of 6837 indexed
    # bindings at GET /api/v1/health against the lane's 768 of 6834, the same
    # route. The difference is main's two build markers, named above. The bound
    # moves to 770, the measured value, for that reason and no other.
    # ZERO-BYTE-2 (claude/zero-byte-2 over main 3a3d04ca, 2026-12-15),
    # measured as in the paragraph above, on the lane's tree: 767 of 6729
    # indexed bindings at GET /api/v1/health against main's 766, the same
    # route. The difference at the route is one, the lane's build marker
    # main._STORABLE_TEXT_BUILD, which the health route reads in both arms;
    # health_check's only change against main is that keyword in its two
    # HealthResponse calls. The index's other new bindings (those of the
    # module storable_text and those that its callers added to use it) are
    # not reached from the health route. The bound moves to 767, the measured
    # value, for that reason and no other.
    # Main with ZERO-BYTE-2 and TEST-ONLY-1216, merged into the joined client
    # (16 Dec 2026), measured in the same way on the merged tree, and on the
    # client's tip 02695a9b as the control: the merged tree reads 771 of 6891
    # indexed bindings at GET /api/v1/health against the client's 770 of 6837,
    # the same route. The difference is main's one build marker, named above. The
    # bound moves to 771, the measured value, for that reason and no other.
    # The mod's Cheats tab (CHEAT-TAB, 2026-12-20, on main): 768 of 7064 indexed bindings at GET /api/v1/health,
    # one more: main._CHEAT_TAB_BUILD, its build marker, read by health_check's two HealthResponse calls. The bound
    # moves to 768, the measured value, for that reason.
    # Landing 2 on main with its own build marker (22 Dec 2026), computed at the join, not measured: over
    # 98926126's 767 the client's four session report helpers, main's _CHEAT_TAB_BUILD and landing 2's marker
    # main._PLAYER_REPORTS_BUILD, one code binding each, at GET /api/v1/health: 773.
    # The report intake batch (sample ceiling, points total, game identity) on the Cheats tab, 2026-12-22, by this walk
    # over both trees: 776 at GET /api/v1/health (768 at the tab): +8 by name, every one a function of the
    # sample rule in the session report (main._report_block_era, _report_block_legacy, _report_fit_counted,
    # _report_fit_last, _report_note_era, _report_point_event, _report_points_over, _report_stream_unread). No binding
    # of the tab's closure leaves. The bound moves to 776, the measured value, for that reason.
    # Its build marker, main._REPORT_INTAKE_BUILD, read by health_check's two HealthResponse calls, is one more: 777.
    # Small batch 1's build marker, main._SMALL_SERVER_BUILD, is one code binding more at GET /api/v1/health: 774.
    # Server batch 2's build marker, main._SERVER_BATCH2_BUILD, is one code binding more at GET /api/v1/health: 775.
    # R-009 (22 Dec 2026), computed, not measured: main._SEEN_PLAY_BUILD and the eight names of seen_play.py.
    # over the base's 773: 782.
    # The team evidence store (A1), computed at the join, not measured: main._TEAM_EVIDENCE_BUILD, read by
    # health_check's two HealthResponse calls, one more: 783.
    # At the join both sides' growth over the base gives at least 792, computed, not measured: the bound stays the
    # ground's until a run prints the worst.
    # Set 5 on the landed main (25 Dec 2026), measured at the join: 1063 at GET /api/v1/admin/cheat-tab/game.
    # The report intake batch with main of 27 December, measured by a row on both trees: 1063 on main alone, 1074
    # here, at GET /api/v1/admin/cheat-tab/game: the batch's eleven are the one rule for stored streams (sample_rule's
    # sample_part, sample_rows, sample_tokens and sample_values, _sample_out in main, flag_evidence and
    # admin_cheat_game) and game_identity's room reader.
    # Server batch 3 (28 Dec 2026), measured by one walk over two trees: 1074 before "Join the server part of the next
    # client", 1082 here, at GET /api/v1/admin/cheat-tab/game. Eight names came and none left:
    #   own_builds.py: ob_file_words (called by ob_blocks), its three sentences OB_FILE_CHANGED, OB_FILE_ELSEWHERE and
    #   OB_FILE_STATED, and what it calls, _ob_who with OB_NAME_MAX, and _ob_length_words;
    #   seat_evidence.py: DLL_ID, the form of one key in RECORD_SPEC.
    # The bound moves to 1082, the measured value, for that reason and no other.
    # The report batch behind the pack (26 Dec 2026), measured at the join: 1094 at GET /api/v1/admin/cheat-tab/game.
    # The reversals (measured on 27 Dec 2026): 1094 and 1, by name modlog._reversal_tail.
    # The tournament part (measured): 1095 and 4, by name modlog.bracket_text and the median's three.
    # Small batch 3 (measured on 27 Dec 2026): 1099 and 2, by name apt_lock._LINE and apt_lock.read_lock.
    assert code_worst <= 1101, f"worst code closure {code_worst} of {total}"

    # Imports are counted separately rather than folded in or waved through.
    # They roughly triple the closure -- measured 69 / 119 / 308 -- and that is
    # honest, because a route really does reference ~40 imported names. What
    # they do not triple is the DRIFT: an import line changes far more rarely
    # than the code around it. A walk that has gone wrong still has to fail
    # here, so the bound is real and not merely raised to fit.
    # Merge pass 3 (2026-09-30): measured 93, the population move the code
    # p90's note above sets out (over the routes the three trees share it is
    # 91, the beta's 90). The bound moves to 98, ~5% over the measurement; the
    # runaway it exists to catch (the data-into-data hub) measured 179.
    # The lane's bound was 98 at that point. main's side before the fold:
    # Verified reads (2026-10-01): 130 measured; moves to 137 (see the code
    # median above for the table and the reason).
    # Auto-log LAND merge pass (2026-10-08): 146 measured (POST
    # /api/v1/ovt/lobby/create: 120 at the base, 133 on the lane, 132 on the
    # trunk). Route by route the whole closure is the union of the two sides
    # plus import-tier names of auto_logs (and, on four routes, of read_gate)
    # folded in by name: Request on 142 routes, os 149, time 130, hashlib
    # 124, timezone 63, datetime 62, HTTPException 68, and auto_logs.router
    # on 365 (see the code worst bound); nothing either side reached is
    # missing. The bound moves to 153, ~5% over the measurement, for that
    # reason and no other.
    # Seat evidence LAND merge pass (2026-10-19), the lane 520d5d31 with
    # main ca00e375: 159 measured (POST /api/v1/tournaments/{tournament_id}/
    # matches/{match_id}/forfeit: 124 at the base 14127702, 135 on the lane,
    # 148 on the trunk; 191 routes above it). Nothing on the route is new to
    # both sides; the merge adds 11 names over the trunk, every one an
    # IMPORT-tier binding of the lane's new modules folded in by name
    # (seat_evidence, review_rules, review_boot and build_no_bytecode binding
    # os, time, hashlib, datetime, timezone, text); the code median stays 76
    # (76 on the trunk). The bound moves to 167, ~5%
    # over the measurement, for that reason and no other.
    # RJ server staging (2026-10-19): 160 measured (146 at the base and on
    # the FFA lane, 160 on the Stage 2 lane; the table is at the code median
    # bound). The same fold by name as the code median: the match_hold and
    # match_report_window import lines main reaches (AsyncSession, Depends,
    # HTTPException, Request, get_db, hashlib, hmac, text), +13 on GET
    # /api/v1/releases/recent. The bound moves to 168, ~5% over the
    # measurement, for that reason and no other.
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # 180 measured at GET /api/v1/internal/chat/mod-actions, main's rank
    # route (166 there; 161 on the lane at GET /api/v1/ovt/recent). The two
    # folds add: on main's side the rank route gains the match_hold and
    # match_report_window import lines main now reaches (AsyncSession,
    # Depends, HTTPException, Request, get_db, hashlib, hmac, text; datetime,
    # hashlib, hmac, text) and the match_hold router and MODES, +14; on the
    # lane's side it gains the mail_discord, seat_evidence, review_rules,
    # review_boot and build_no_bytecode import lines the lane never held,
    # +19. Every route moves by the same names; no route crossed into a hub.
    # The bound moves to 189, ~5% over the measurement, for that reason and
    # no other.
    # card draw evidence re-land (2026-10-29), claude/card-draw-server refit
    # onto main 15da9a83: 196 measured at GET /api/v1/artist/{steam_id}/sales
    # (190 on main; main's rank route GET /api/v1/queue/count 189 -> 195). The
    # same fold by name as before: the lane's new modules' import lines
    # (card_evidence's datetime, hashlib, hmac, text and timezone,
    # card_measures' hashlib), +6 on 204 of the 420 shared routes, +5 on 31
    # and +7 on 49; the code tier at the rank route is unchanged (86). The
    # rank position moves 210 -> 211 with the three new routes. No route
    # crossed into a hub. The bound moves to 205, ~5% over the measurement,
    # for that reason and no other.
    # combat evidence re-land (2026-10-29), claude/combat-evidence-server refit
    # onto main 3f4c9fc9: 220 measured at GET /api/v1/mail/blocks (196 on
    # main; main's rank route GET /api/v1/artist/{steam_id}/sales 196 -> 220).
    # The same fold by name as before, +24 on the route at the rank: the new
    # modules' import lines (combat_evidence's datetime, hashlib, hmac, json,
    # text and timezone; build_manifest's hashlib, json and os; apt_lock's
    # hashlib), the json binding of eleven more modules the two dumps lead to
    # (auto_logs, card_measures, combat_measures, identity_clock_evidence,
    # match_hold, pc_face, pc_portrait, pc_steam, review_rules, seat_evidence
    # and tournaments), 21 import lines in all, and the three helpers
    # build_manifest.encode, card_measures.dumps
    # and combat_measures.dumps. Over the 423 shared routes: +24 on 170, +23
    # on 53, +25 on 41. The rank position moves 211 -> 212 with the two new
    # routes. No route crossed into a hub. The bound moves to 231, ~5% over
    # the measurement, for that reason and no other.
    # admin evidence report re-land (2026-10-29), claude/admin-evidence-server
    # refit onto main 3fc331e2: 232 measured at GET
    # /api/v1/players/{steam_id}/ffa-history (220 on main; main's rank route
    # POST /api/v1/series/{series_id}/live-points 220 -> 232). +12 on the
    # route at the rank by name: the report router's two data bindings and
    # admin_evidence's import lines (AsyncSession, Depends, HTTPException,
    # Request, get_db, hashlib, hmac, json, os and time). Over the 425 shared
    # routes the same fold adds +12 on 163, +11 on 67, +13 on 38, +10 on 35,
    # +9 on 32, +7 on 20, +14 on 19 and +16 on 15: each route gains the
    # import line of every name its closure already reaches by name, hashlib,
    # json, time, math, Optional and the rest. The four report routes measure
    # 403 and enter above the rank; the rank position moves 212 -> 214. No
    # route crossed into a hub. The bound moves to 245, ~5% over the
    # measurement, for that reason and no other.
    # The review counting program (review_calibrate.py) on main e36c1dcb
    # (2026-11-23): 248 measured at POST /api/v1/shop/purchase, position 219
    # of 438 (242 there on main, the same route at the rank): +6 by name, the
    # program's import lines datetime, hashlib, os, text, time and timezone,
    # which the route's own names fold in by the walk's every-match rule;
    # none executed by the route, and no code binding of the program is in
    # any closure. The bound moves to 261, ~5% over the measurement, for that
    # reason and no other.
    # Small batch 1 and the speed batch at their join (2026-12-22): 262 measured
    # at POST /api/v1/admin/mail/broadcast, position 233 of 466 (260 at small
    # batch 1's join, POST /api/v1/team/queue/leave there). No route is new. 415
    # routes stand, 34 gain one name, 17 gain 3 to 16, all by name: the question
    # the 1v1 board asks first (_ANY_RANKED_GAME_WITHOUT_SERIES_SQL, 38 routes),
    # the release of a room its player has left with the session check in it
    # (_left_room_free, 12 routes) and the assembly's two shortest gaps (4). No
    # route crossed into a hub. The bound is the measurement itself, with no room
    # above it: the next name that moves this median is read before it passes.
    # Server batch 2 (24 Dec 2026), measured on the joined tree by this test's own expressions: all_median 265 of
    # 7545 indexed bindings at GET /api/v1/mail/sent. The value is a rank over all routes, so it moves with the routes that pass the rank.
    # The batch adds bindings that routes run: the kept answers of the card pages
    # and the record boards, and the janitor's podium step, which the start of the app and what reaches it hold. The bound
    # moves from 262 to 265, the measured value, for that reason and no other.
    # Set 5 (25 Dec 2026), the median: 277 measured on the joined tree. Set 5's new import lines (json, text, time,
    # hashlib) are folded in by name wherever a route uses such a name: half of all routes gain eleven or more.
    # With the five names of the code median that is the growth; the new routes do not raise it. The bound moves from
    # 265 to 277, the measured value, with no room above it, for that reason.
    # The report intake batch with main of 27 December, measured by a row on both trees: 277 on main alone, 280 here,
    # at POST /api/v1/admin/alerts: three names at 325 routes, game_identity's text, datetime and timezone, which come
    # with the module main.py imports.
    # The report batch behind the pack (26 Dec 2026), measured at the join: 288 at POST /api/v1/admin/alerts.
    # Read by name: evidence_forget's own import lines (json, text, time, datetime, timedelta, timezone and two more) are
    # folded in by name wherever a route uses such a name, as set 5's were; without them and pc_face's `time` the median is
    # 280, the bound before. No function of the batch is at more than 41 routes.
    # The tournament part (measured): 307, from 287: the three names and what the two new modules import.
    assert all_median <= 307, f"median closure {all_median} of {total}"
    # Card trading (2026-09-26): measured 73 / 151 / 457 of 2648 indexed
    # bindings over 372 routes, against 72 / 140 / 457 of 2567 over 365 for
    # the same walk with the same route seeds over main 7541261's backend/api.
    # The same walk over this tree WITHOUT the seven trade routes gives
    # 72 / 140 / 457 again, so the move is those seven routes and nothing
    # else. (The code tier: p90 69 -> 73, median 21 and worst 326 unmoved,
    # all under the bounds above, which stay.)
    #
    # The five player trade routes reach 229 to 257 bindings each, 83 of them
    # in the face modules, and they enter those modules through the bindings
    # GET /api/v1/pc/collection enters them through (_pc_print_dict,
    # _pc_face_inputs, _pc_labels, _pc_face_ctx, _pc_locale, _pc_renderer_fp;
    # the same 83 face-module bindings): a trade answers with the binder's
    # own print projection. The two admin trade routes reach 91 and 73. Seven
    # routes join a population of 365, five of them above the old p90, and
    # the 90th percentile moves from 140 to 151.
    #
    # The bound moves to 160 -- ~6% over the measurement, the headroom 335
    # gave over 315 and 300 over 282 at the code-worst moves -- for that
    # reason and no other. A walk that has gone wrong still fails at the
    # median bounds first (the data-into-data hub case measured median 179),
    # and those stay, as does the worst bound.
    #
    # Discord collection landing (2026-09-26): the same walk, whole closure:
    #
    #   tree                               routes   median / p90 / worst
    #   main 9a1dd9d                          365   72 / 140 / 457
    #   lane 5868131                          369   73 / 150 / 457
    #   LAND-1 74af3f6 (7541261 merged)       369   73 / 151 / 457
    #   LAND-2 852f4be through 9f52e03        369   73 / 151 / 457
    #
    # The same rank effect as the code p90 above, and it crossed at the first
    # landing: 37 of 369 routes sit above 150 on the landed tree (main: 33 of
    # 365; the lane: 36 of 369), which puts position 332 on POST
    # /api/v1/ovt/matches, 151 on every tree above. Four of the 37 are the
    # lane's new internal routes (216, 410, 222, 409); the one that crossed on
    # main is POST /api/v1/team/series/{series_id}/report-dc, 146 -> 153 on
    # the lead-forfeit hotfix -- seven code bindings, _team_game_crossed_two
    # with the four helpers and two constants beside it, the per-game
    # evidence that route now settles from. The bound moves to 160, 6% over
    # the measurement; the median and worst bounds stay.
    #
    # The two moves above were made independently, one on each side of the
    # merge of main 36e8493 into the card trading lane (2026-09-27), and both
    # chose 160.
    #
    # Card trading LAND, second merge (2026-09-27): measured 75 / 164 / 459
    # over the same 376 routes of the merge 9a5b081, against 75 / 153 / 459
    # over the lane tip a666517 and 73 / 151 / 457 over main 36e8493. The
    # same rank effect as the code p90: 38 routes sit above 160 on the
    # merged tree, nine of them the two sides' new routes, and the 38th from
    # the top is POST /api/v1/team/series/{series_id}/report-dc at 164 (162
    # on main; the +2 is models.deferred and models.text, the two import
    # bindings F63's Player mapping added, which every route reaching the
    # model reaches). The bound moves to 174, ~6% over the measurement; the
    # median and worst bounds stay (the worst route, POST
    # /api/v1/pc/packs/open, measures 459 against 460).
    #
    # Connect-failure lane (2026-09-27), the same walk, whole closure:
    #
    #   tree                               routes   median / p90 / worst
    #   main 9a1dd9d                          365   72 / 140 / 457
    #   lane f25c084 (api code)               369   73 / 151 / 457
    #
    # The same rank effect as the code p90 above: 37 of 369 routes sit above
    # 150 (33 of 365 on main), which puts position 332 on POST
    # /api/v1/ovt/matches, 151 on both trees. The four that crossed are the
    # same four: connect 377, assembly 375, release 152, and POST
    # /api/v1/ffa/queue/leave 118 -> 341. The bound moves to 160, ~6% over
    # the measurement; the median and worst bounds stay.
    #
    # Connect-failure LAND, merge main d889294 into the lane (2026-09-29),
    # the same walk, whole closure:
    #
    #   tree                               routes   median / p90 / worst
    #   fork 9a1dd9d                          365   72 / 140 / 457
    #   main d889294                          377   75 / 165 / 459
    #   lane be70f04                          369   73 / 151 / 457
    #   merge a234c91 (measured at 8652bdf)   381   76 / 167 / 459
    #
    # The same rank effect as the code p90 above: 37 routes sit above 167 on
    # the merged tree, and the 39th from the top is GET
    # /api/v1/spectate/games (with POST
    # /api/v1/tournaments/{tournament_id}/matches/{match_id}/play-now) at
    # 167, 167 on main too and 165 on the lane. Above it sit main's nine new
    # routes and the lane's connect (379), assembly (377) and POST
    # /api/v1/ffa/queue/leave (343; 120 on main), beside GET
    # /api/v1/ffa/queue/poll/{steam_id} (377 on the merge, 183 on main).
    # Every count on a route both sides have is main's plus the lane's minus
    # the fork's; the lane's four new routes each measure 1 or 2 above their
    # lane counts (connect 377 -> 379, assembly 375 -> 377, release
    # 152 -> 153, POST /api/v1/admin/ffa-g3-seats 54 -> 55): models.text on
    # all four and models.deferred on connect and assembly, the import
    # bindings main's Player mapping added, which every route reaching the
    # model reaches. The bound moves to 177, ~6% over the measurement; the
    # median and worst bounds stay (the worst route measures 459 against
    # 460).
    #
    # Connect-failure LAND, sitting 2, merge claude/janitor-selftest 17ca44d
    # (main cd8d846) into the lane (2026-09-30), the same walk, whole
    # closure:
    #
    #   tree                               routes   median / p90 / worst
    #   base 82c0da6                          377   75 / 165 / 459
    #   lane e966ed7                          381   76 / 167 / 459
    #   trunk 17ca44d                         382   76 / 167 / 459
    #   merge c8ffa2f                         386   76 / 175 / 459
    #
    # The same rank effect: the trunk's five motion routes (397, 394, 216,
    # 204, 100) and the lane's four (connect 379, assembly 377, release 153,
    # admin G3 seats 55) are in one ranking, and the 39th from the top is
    # POST /api/v1/admin/team/series/{series_id}/resolve at 175, 175 on both
    # sides. Every count on a route both sides have is the trunk's plus the
    # lane's minus the base's. The measurement is inside the old bound of
    # 177 by 2; the bound moves to 185, ~6% over it, the headroom
    # convention of every entry above; the median and worst bounds stay (76
    # against 90, 459 against 460).
    # v1.41.0 merge pass 3 (2026-09-30): measured 93 / 196 / 482 over 390
    # routes, the population move the code p90's note sets out: the beta's
    # 172 and main's 174 were each set over its own side (163 and 164), and
    # 48 routes of the merged tree sit above 174 -- thirteen of them main's
    # new routes, one the beta's Settings card preview -- which puts the 39th
    # from the top, POST /api/v1/team/series/{series_id}/report-dc, at the
    # rank at 196. The bound moves to 208, ~6% over the measurement; the
    # median and worst bounds keep failing a walk gone wrong first.
    # v1.41.0 merge pass 4 (c), main 5062f4c4 into the beta (2026-10-01):
    # measured 94 / 204 / 484 over 395 routes (main's side 76 / 178 / 461,
    # its bound 185; the beta's 93 / 199 / 484), the table at the code p90.
    # 204 is inside the beta's 208, which stays.
    #
    # Title ladders (board row 29), rebuilt on main 5062f4c4 (2026-10-01),
    # the same walk, whole closure:
    #
    #   tree                               routes   median / p90 / worst
    #   main 5062f4c4                         387   76 / 178 / 461
    #   lane (title ladders on 5062f4c4)      387   76 / 182 / 466
    #
    # The 39th route from the top is POST /api/v1/pc/portrait at 182 on both
    # trees; POST /api/v1/tournaments/{tournament_id}/unsignup moves 178 ->
    # 182 above it, gaining the catalogue bindings (LADDERS, LINES,
    # rungs_at_tier, threshold) the ladder module's per-tier helpers read.
    # The rated-game routes gain the per-game evaluator they run, and the
    # 2v2 settlement routes lose the hook (the settlement plays no game).
    # Inside the bound of 185 by 3, so the bound stays.
    #
    # Discord card render parity (2026-10-01): 76 / 171 / 461 over the 383
    # routes of main 0e75199, 76 / 177 / 490 over the lane tip. A rank
    # effect again: two routes that sat at or below main's p90 crossed it --
    # GET /api/v1/health 137 -> 332 (the pc_card_art self-test draws a face)
    # and GET /api/v1/internal/pc/face/back 157 -> 183 (the face module's art
    # layer) -- so position 344 moves from GET /api/v1/spectate/games (171,
    # unmoved) to POST /api/v1/ffa/lobby/start (177, unmoved). 40 routes sit
    # above 174 on the tip, 38 on main. The lane's bound was 188, ~6% over
    # that measurement; the median bound stayed.
    #
    # Discord card render parity LAND, merge main 5062f4c4 (the
    # connect-failure landing) into the lane (2026-10-01), the same walk,
    # whole closure:
    #
    #   tree                               routes   median / p90 / worst
    #   base 0e751993                         383   76 / 171 / 461
    #   lane fb9081c2                         383   76 / 177 / 503
    #   trunk 5062f4c4                        387   76 / 178 / 461
    #   merge                                 387   76 / 197 / 503
    #
    # Every count at the merge is the trunk's plus the lane's minus the
    # base's (the trunk's, for its four new routes). The same rank effect as
    # the code p90 above: GET /api/v1/health (139 on the trunk, 347 on the
    # merge) and GET /api/v1/internal/pc/face/back (157 -> 197) crossed the
    # trunk's p90, so position 348 is now the face back route itself at 197; POST /api/v1/spectate/grant (200,
    # unmoved on every tree) sits one rank above it. 39 routes sit above 185
    # on the merge, 36 on the trunk. The bound moves to 209, ~6% over the
    # measurement, for that reason and no other; the median and worst bounds
    # stay (76 against 90, 503 against 520).
    #
    # v1.41.0 merge pass 5 (2026-10-02), main 14127702 into the beta at
    # 6c88948d: measured 94 / 210 / 526 over 395 routes (base 5062f4c4
    # 76 / 178 / 461, the beta 94 / 204 / 484, main 76 / 197 / 503). 27 routes
    # sit above both sides, each the beta's plus main's minus the base's (the
    # card render's art bindings on the Player Cards routes, beside the beta's
    # own), with two exceptions reached only by the union: GET /api/v1/health
    # (283 + 347 - 139 = 491; 492 at the merge) and the beta's
    # GET /api/v1/pc/face/preview (432 on the beta, 474 at the merge). Position
    # 355 of 395 is POST /api/v1/team/lobby/start at 210 (unmoved). 40 routes
    # sit above 209 at the merge, 39 on the beta, 36 on main. The bound moves to
    # 220, ~5% over the measurement, for that reason and no other; the median
    # bound stays (94 against 98).
    # The lane's bound was 220 at that point. main's side before the fold:
    # Auto-log fix pass 9: 209 -> 222, measured 212 (207 without the twelve); see the note at the code p90
    # bound for the twelve bindings and the three routes that run them.
    # Verified reads (2026-10-01): 220 measured; moves to 231 (see the code
    # median above).
    #
    # Verified reads LAND merge pass, merge main e9a3f1e1 into the lane
    # (2026-10-05), the same walk, whole closure:
    #
    #   tree                               routes   median / p90 / worst
    #   base 0e751993                         383   76 / 171 / 461
    #   lane 7c1d803b                         389   132 / 220 / 513
    #   trunk e9a3f1e1                        387   76 / 199 / 510
    #   merge                                 393   132 / 228 / 562
    #
    # The p90 (position 353) is GET /api/v1/players/{steam_id} at 228: 133
    # at the base, 137 on the trunk, 224 on the lane; 39 routes sit above it.
    # Inside the lane's bound of 231 by 3, so the bound stays; the median
    # bound stays too (132 against 137).
    # Auto-log LAND merge pass (2026-10-08): 244 measured on GET
    # /api/v1/players/{steam_id} (137 at the base, 150 on the lane, 228 on
    # the trunk), 39 routes above it; the same by-name fold as the median
    # above. The bound moves to 256, ~5% over the measurement, for that
    # reason and no other.
    # Seat evidence LAND merge pass (2026-10-19): 259 measured on GET
    # /api/v1/ovt/queue/poll/{steam_id} (145 at the base, 160 on the lane,
    # 243 on the trunk), 39 routes above it; the merge adds 16 names to it
    # over the trunk, every one IMPORT-tier and one of them
    # (seat_evidence.hmac) on neither side, the same by-name fold as the
    # median above. The bound moves to 272,
    # ~5% over the measurement, for that reason and no other.
    # v1.41.0 release merge (2026-10-27), main 0f36f018 into the candidate f7ea51c4: 277 measured
    # of 4028 indexed bindings (the candidate's own bound was 277 at 264 measured; main's 272 at 259).
    # The bound moves to 291, ~5% over the measurement, for that reason and no other.
    # RJ server staging (2026-10-19): 276 measured at the fold tip (244 at
    # the base, 267 on the Stage 2 lane by the median's by-name fold, 276
    # from c27cb1c2, whose two report routes rise past the rank as at the
    # code p90; the route at the rank is POST /api/v1/pc/portrait). The
    # bound moved to 290 on the lane, ~5% over the measurement, for that
    # reason and no other.
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # 302 measured at POST /api/v1/pc/portrait, the lane's rank route (277
    # there; 277 on main at POST /api/v1/team/queue/join, which the merge
    # lifts to 296 by the same names, below the rank). The rank route gains
    # on main's side the match_hold router and the match_hold and
    # match_report_window import lines, +16; on the lane's side the
    # mail_discord router, the service-uuid cache constants and main's
    # module import lines, +25. The bound moves to 317, ~5% over the
    # measurement, for that reason and no other.
    # card draw evidence re-land (2026-10-29), claude/card-draw-server refit
    # onto main 15da9a83: 337 measured at POST /api/v1/ffa/lobby/start (303
    # on main; main's rank route POST /api/v1/pc/portrait 312 -> 322 by the
    # shared-name fold, nine import lines and card_measures.dumps, below the
    # new rank). The rank position moves 378 -> 380 with the three new
    # routes, and the route at the rank gains +34 by shared names: the
    # import lines of card_evidence, card_measures
    # and identity_clock_evidence and the json bindings they lead to (18),
    # card_measures' wire and need constants with the W and IC_WIRE
    # bindings (13), and card_measures' _gate, covered and dumps (3); none
    # of it executed by the route. The bound moves to 353, ~5% over the
    # measurement, for that reason and no other.
    # combat evidence re-land (2026-10-29), claude/combat-evidence-server refit
    # onto main 3f4c9fc9: 375 measured at GET /api/v1/queue/poll/{steam_id}
    # (360 on main; main's rank route POST /api/v1/ffa/lobby/start 337 -> 360).
    # +15 on the route at the rank by name, none of it executed by the route:
    # combat_evidence's seven import lines (datetime, hashlib, hmac, json,
    # text, timedelta and timezone), build_manifest's encode with its hashlib,
    # json and os, apt_lock's hashlib, and combat_measures' dumps with its
    # json and rm. The rank position moves 380 -> 382 with the two new
    # routes. The bound moves to 393, ~5% over the measurement, for that
    # reason and no other.
    # admin evidence report re-land (2026-10-29), claude/admin-evidence-server
    # refit onto main 3fc331e2: 403 measured at GET
    # /api/v1/internal/evidence-report/game/{code}, one of the four report
    # routes (403 whole and 218 code each), which enter at the rank: the
    # population grows 425 -> 429, the rank position moves 382 -> 386, and
    # main's rank route GET /api/v1/queue/poll/{steam_id} measures 375 -> 387
    # by the same fold as the median. The bound moves to 425, ~5% over the
    # measurement, for that reason and no other.
    # The review counting program (review_calibrate.py) on main e36c1dcb
    # (2026-11-23): 431 measured at POST /api/v1/pc/trades/cancel, position
    # 394 of 438 (423 there on main, the same route at the rank): +8 by
    # name, the program's import lines datetime, hashlib, math, stat, text,
    # time, timezone and warnings, folded in as at the median; none executed
    # by the route. The bound moves to 453, ~5% over the measurement, for
    # that reason and no other. The worst (879 at GET /api/v1/health: the
    # build marker and 13 import lines over main's 865) stays inside 897.
    # Item 43 (claude/delete-held-reports-1122, 2026-11-22): 435 measured at
    # GET /api/v1/ovt/queue/poll/{steam_id}, which this lane does not touch
    # (435 on the seam tree c5a5fb42 too). The population stays 438 and the
    # rank position 394; one route below the rank passes it by the item 43
    # names it executes (the view rows, the ledger reads, the rewrite form):
    # GET /api/v1/admin/quarantine 417 -> 458 (36 names). GET
    # /api/v1/internal/quarantine/digest was above the old rank already and
    # grows 428 -> 467 (35). So the rank moves from POST
    # /api/v1/pc/trades/cancel (423) to the next route. The bound
    # moves to 435, the measured value, for that reason and no other.
    # The mod's Cheats tab (CHEAT-TAB, 2026-12-20, on main): 466 of 7064 indexed bindings (median 257), the
    # population grown by the tab's six reads as at the code p90 above. The bound moves to 466, the measured value.
    # The round rx merge (2026-12-21): 469 of 7247 (median 260), at GET
    # /api/v1/internal/evidence-report/player/{steam_id}, position 413 of 459; 466 there before the merge. +3 by
    # name, all import lines, none executed by the route: rule_cheat's json and text (the declared cheats of a
    # rule set) and seat_evidence's os (the activation stamp). The bound moves to 469, the measured value.
    # The report intake batch (sample ceiling, points total, game identity) on the Cheats tab, 2026-12-22, by this walk
    # over both trees: 490 (468 at the tab; median 261 against 259, under its bound), at GET
    # /api/v1/internal/evidence-report/pair, position 413 of 459: the 11 code bindings at the code p90 above and 11
    # import lines (seven of schemas, two of game_identity, one each of flag_evidence and build_manifest). The bound moves to 490, the measured
    # value, for that reason.
    # At the merge of main 7fdbe8cf, measured: 491, same route, +1 by name: review_calibrate.rm, a function's import line
    # (main's 738fd7b93 imports two judging modules as such in review_calibrate). The bound moves to 491 for that reason.
    # The Cheats tab's second slice (22 Dec 2026), measured by this walk on the
    # joined tree and on its base 4a73f529's texts of the changed api modules:
    # 489 of 7463 indexed bindings over 466 routes, against 469 of 7321 over
    # 464. No route outside the tab moved, by name. The rank did: the tab's two
    # new routes (play, own-build) stand above the old p90, and its overview
    # (443 -> 530) and players (448 -> 512) reads crossed it, for they now take
    # out the findings about our own test builds (own_look and what it calls).
    # The route at the rank is GET /api/v1/internal/pc/collection, at 489 on
    # both trees. The bound moves to 489, the measured value, for that reason
    # and no other; the other five tiers measure at or under their bounds.
    # Set 5 on the landed main (25 Dec 2026), measured at the join: 511 at GET /api/v1/internal/evidence-report/pair.
    # The two joined: the higher of the two bounds stands until the join's own measurement.
    # The report intake batch with main of 27 December, measured by a row on both trees: 511 on main alone, 536 here,
    # at GET /api/v1/internal/evidence-report/game/{code}: the evidence reports' routes read stored streams by the one
    # rule: 25 names of sample_rule, schemas, flag_evidence, build_manifest and game_identity.
    # The report batch behind the pack (26 Dec 2026), measured at the join: 544 at GET /api/v1/internal/evidence-report/pair.
    # The tournament part (measured): 572, from 543: the same, and five more routes.
    # Small batch 3 (measured): 575, from 572: what its new modules import.
    assert all_p90 <= 575, f"p90 closure {all_p90} of {total}"
    # Steam pictures (2026-09-12): a pack open now primes the subjects'
    # Steam pictures, and that chain (claim, feed, download, the bound write
    # and its blob locks) is ~20 real bindings on top of the face path the
    # route already reached -- measured 383 on /api/v1/pc/packs/open. The
    # bound moves to 400 for that reason and no other; p90 and the median
    # stay where they were.
    # Player Cards v4.13 (2026-09-15): the same route measured 394 on e894c45
    # and 401 on the v4.13 fold -- the code bindings above plus the three
    # import lines they are reached through (steamid64 in main, pc_steam and
    # pc_portrait); p90 126 -> 129, median 64. That moved the bound to 420.
    # Sept 14 batch merge (2026-09-15): the same route measured 439, against 401
    # for the same walk over MAIN's backend/api -- +38, and median 65 / p90 129
    # both unmoved. Of the 38, 33 are the signed-print face code bindings
    # accounted for at the code bound above; 4 are the import lines they arrive
    # through (main._pcsig, pc_face.ImageFilter, pc_face._SIGN_RAINBOW,
    # pc_signature.Iterable); and 1 is main.case -- sqlalchemy's `case`, already
    # imported, newly reached because the new signature code writes the bare
    # name `case` and the walk folds in EVERY module that binds a shared name.
    # That last one widens the reviewed surface rather than narrowing it, which
    # is the only direction this gate may be wrong in. The bound moves to 460,
    # the same ~5% headroom 420 gave over 401 and 400 gave over 383.
    # v1.41.0 lane merge (2026-09-25): the same route measured 480, against 457
    # for the same walk over MAIN's backend/api. All 23 it gained are import
    # leaves and none is code: 22 are auto_logs and mail_discord import lines
    # reached through the shared-name fold described at the p90 bound above,
    # and 1 is models.FetchedValue, which the lane's Player model now names for
    # migration 330's mail_discord_relay column. The bound moves to 505, the
    # same ~5%.
    #
    # Discord fix (2026-09-28): the same route measured 459 at the lane base
    # 64885ef, 460 at the round-1 tip d4a284d and 461 at round 2's 12952d5 -
    # one code binding per round, each one the route really runs:
    # main._pc_open_for (round 1: the open path this route and the bot's
    # POST /api/v1/internal/pc/packs/open share, keyed by the purchase's
    # nonce) and main._pc_committed_answer (round 2: the recorded outcome a
    # replayed key, a pack voided at open and /pc/packs/result answer, so no
    # work after a purchase commits can fail its answer). Code tier 326 ->
    # 327 -> 328, under its bound; median 75 and p90 164 -> 166 under
    # theirs. The bound moves to 484, the same ~5% headroom 460 gave over
    # 439, for that reason and no other.
    #
    # v1.41.0 merge pass 4 (2026-10-01), main 0e751993 into the beta: the
    # paragraph above is main's record and its 484 is main's bound. The merged
    # tree measures 484 (pass 3's merged tree measured 482); the beta's 505
    # holds it, so the bound stays.
    #
    # Discord card render parity (2026-10-01): the same route measured 461 on
    # main 0e75199 and 490 on the lane tip -- +29, exactly the 29 card art
    # code bindings accounted for at the code bound above, with no import
    # line added. The bound moves to 520, ~6% over the measurement, for that
    # reason and no other.
    #
    # v1.41.0 merge pass 5 (2026-10-02), main 14127702 into the beta at
    # 6c88948d: the same route, POST /api/v1/pc/packs/open, measures 526,
    # exactly the beta's 484 plus main's 503 minus the base's 461 (the beta's
    # +23 and main's +42 bindings, none reached only by the union). The bound
    # moves to 552, ~5% over the measurement, for that reason and no other.
    # The lane's bound was 552 at that point. main's side before the fold:
    # Automatic log upload revival (2026-10-05): the same route measured 510 on
    # main e9a3f1e1 and 525 at the merge of main into the auto-log lane -- +15,
    # every one an IMPORT-tier binding of auto_logs (AsyncSession, Depends,
    # HTTPException, Query, Request, asyncio, datetime, get_db, hashlib, json,
    # os, text, time, timezone, uuid): the walk folds in every module that
    # binds a shared name, and auto_logs binds these. Code tier 377 on both
    # trees; all-binding median 76 -> 87 and p90 199 -> 206, under their
    # bounds (90, 209). The bound
    # moves to 552, ~5% over the measurement, for that reason and no other.
    # Verified reads (2026-10-01): 511 measured on GET /api/v1/pc/packs/result;
    # moves to 537 (see the code median above).
    # Verified reads LAND merge pass (2026-10-05): 562 measured on GET
    # /api/v1/pc/packs/result (432 at the base, 481 on the trunk, 513 on the
    # lane: the sum exactly). The bound moves to 590, ~5% over the
    # measurement, for that reason and no other.
    # Auto-log LAND merge pass (2026-10-08): 611 measured on GET
    # /api/v1/health (356 at the base, 526 on the lane, 453 on the trunk;
    # the union plus read_gate.uuid by name). GET /api/v1/pc/packs/result,
    # the trunk's worst (562), measures 579. The bound moves to 642, ~5%
    # over the measurement, for that reason and no other.
    # Seat evidence V2 (claude/seat-evidence-server-v2, 2026-10-02): the same
    # route measured 503 at the base 14127702 and 526 on the lane -- +23, and
    # all 23 are IMPORT leaves: the five new modules (seat_evidence and the
    # four review modules) each bind stdlib names every route already
    # references (json, os, hashlib, datetime, timezone, time, math, hmac,
    # uuid, secrets, stat, text), and the walk folds in every module that binds
    # a shared name. No code binding of the new modules reaches an existing
    # route: after the review modules' generic function names were made
    # distinctive, the code tier moves only on the four new routes and
    # /api/v1/health (median 22 / p90 97 / worst 370, all under their bounds).
    # Whole closure over 391 routes: median 76 -> 86, p90 197 -> 196. The
    # bound moves to 556, ~6% over the measurement, for that reason and no
    # other; the median and p90 bounds stay.
    # Seat evidence LAND merge pass (2026-10-19), the lane 520d5d31 with
    # main ca00e375: 596 measured on GET /api/v1/pc/packs/result (579 on the
    # trunk; on the lane and at the base the worst is POST
    # /api/v1/pc/packs/open, 521 and 503). Inside 642, so the bound stays;
    # the lane's 556 does not apply to the merged tree.
    # v1.41.0 release merge (2026-10-27), main 0f36f018 into the candidate f7ea51c4: 644 measured
    # of 4028 indexed bindings (642 was the bound both sides kept). The bound moves to 676, ~5%
    # over the measurement, for that reason and no other.
    # RJ server re-land (2026-10-28), the lane 0d61570f onto main a8551547:
    # 665 measured at GET /api/v1/health (644 on main, 492 on the lane; +21
    # on main by name: the three health words, the match_hold router and
    # MODES, and the match_hold and match_report_window import lines).
    # Inside 676, so the bound stays.
    # identity-clock evidence re-land (2026-10-29), claude/identity-clock-server
    # refit onto main a38a6b5a: 683 measured at GET /api/v1/health (665 on
    # main; +18 by name: main's _IDENTITY_CLOCK_ROUTES, _conn_ranges and
    # _identity_clock_health_word; conn_ranges' _CR_STATE and
    # ranges_health_word with its hashlib, os, stat and time imports;
    # identity_clock_evidence's asyncio, datetime, hashlib, hmac, json, rm,
    # text and timezone imports; and identity_clock_measures.rm). The bound
    # moves to 717, ~5% over the measurement, for that reason and no other.
    # card draw evidence re-land (2026-10-29), claude/card-draw-server refit
    # onto main 15da9a83: 702 measured at GET /api/v1/health (683 on main;
    # +19 by name: card_evidence's PARKED_UNKNOWN, _PARKED, parked and
    # parked_oldest_s with its asyncio, datetime, hashlib, hmac, text and
    # timezone imports; card_measures' covered, dumps, hashlib, json, math
    # and rm; and main's _CARD_EVIDENCE_ROUTES, _card_evidence_health_word
    # and _cev). Inside 717, so the bound stays.
    # combat evidence re-land (2026-10-29), claude/combat-evidence-server refit
    # onto main 3f4c9fc9: 812 measured at GET /api/v1/health (702 on main;
    # +110 by name: the 75 helpers and constants of the code tier above, and
    # 35 import lines: build_manifest's csv, hashlib, json, os, Path, re and
    # sys; apt_lock's Path, hashlib, re and sys; combat_evidence's datetime,
    # hashlib, hmac, json, text and timezone; combat_measures' json, math, rm
    # and struct; main's _build_manifest; and the re import the manifest
    # reader's source leads to in card_evidence, card_measures, conn_ranges,
    # identity_clock_evidence (with icm), mail_discord, pc_portrait, pc_steam,
    # read_gate, review_rules (with icm), seat_evidence and steamid64). The
    # bound moves to 852, ~5% over the measurement, for that reason and no
    # other.
    # admin evidence report re-land (2026-10-29), claude/admin-evidence-server
    # refit onto main 3fc331e2: 830 measured at GET /api/v1/health (812 on
    # main): +16 by name, none executed by the health route (admin_evidence's
    # two data bindings router and EVIDENCE_ROOT, and fourteen import lines:
    # asyncio, AsyncSession, dataclass, Depends, field, get_db, hashlib, hmac,
    # HTTPException, json, math, os, Request and time), and +2 the route does
    # run, the admin_evidence health word and its route tuple. Inside 852, so
    # the bound stays.
    # QDIG-1 on the ban cap lane (2026-11-16), claude/qdig-1116 ef3ffa87 on
    # the ban cap lane's landing tip ba64c28a: 854 measured at GET
    # /api/v1/health, of 5644 indexed bindings (851 at ba64c28a, of 5565,
    # the same route): +3 by name, all three run by the health route: main's
    # _qdig_needs_decision_word (the quarantine_needs_decision word), the
    # _qdig_state it reads, and _QDIG_BUILD (the qdig_build word); none
    # leaves. The bound moves to 897, the measurement times 1.05 rounded up,
    # for that reason and no other. The median (236 against 245) and p90
    # (398 against 425) bounds stay.
    # ALT-BAN-1 with main e2b485d9 (BAN-RECORD-1) merged in, at the item's
    # tip (turn 2, step 8, 2026-11-26): 937 measured at GET /api/v1/health,
    # of 6234 indexed bindings (929 of 6193 at the merged tree aecaccd2, 884
    # of 6055 at e2b485d9, the same route): +53 by name against main. 38 the
    # health route runs: main's two build words _ALT_SIGNALS_BUILD and
    # _ALT_BAN_BUILD; the key word alt_signals.key_word and the _INSTALLED it
    # reads; the eight of turn 2's bounded reads the region file's word goes
    # through (main._ban_region_word, _alt_ban_read_start, _alt_ban_read_wait,
    # _AltBanReadBusy, _ALT_BAN_READS, _alt_ban_reading, _ALT_BAN_WORD_WAIT_S
    # and _BAN_REGION_WORD_PENDING); and
    # geo_region.file_word with the 25 names of the region reader it
    # reaches (_rgn_Breach, _rgn_Meta, _rgn_Walk, _rgn_charge, _rgn_head,
    # _rgn_key, _rgn_metadata, _rgn_node, _rgn_open, _rgn_parse, _rgn_pass,
    # _rgn_read, _rgn_text and _rgn_value; _rgn_BYTES, _rgn_DEPTH, _rgn_DIR,
    # _rgn_EXACT, _rgn_MARKER, _rgn_META_MAX, _rgn_META_WANT, _rgn_MOST,
    # _rgn_NAME, _rgn_VALUES and _rgn_kept). 15 import lines: main's
    # _alt_signals and _geo_region; geo_region's _rgn_datetime, _rgn_os and
    # _rgn_stat; and the timedelta import the reader's source leads to in
    # auto_logs, card_evidence, combat_evidence, identity_clock_evidence,
    # main, match_hold, match_report_window, review_calibrate, seat_evidence
    # and tournaments. No name of the merged tree's closure left it. The bound
    # moves to 984, the measurement times 1.05 rounded up, for that reason and
    # no other. The median (250 against 261) and p90 (433 against 453) bounds
    # stay.
    # SESSION-STATS-1 (claude/session-stats-1122, 2026-11-22), its last
    # re-pin at the lane's final tip: 930 measured at GET /api/v1/health, of
    # 5888 indexed bindings (864 at the base 5921072, of 5843, the same walk
    # over that tree's backend): +66 by name, the 60 code bindings of the
    # code tier above and 6 import lines: main's _cpe and _session_stats,
    # combat_player_events' cm, and the cm import line the reader's name
    # leads to in card_evidence, combat_evidence and review_rules. No
    # binding of the base's closure leaves. The bound moves to 930, the
    # measured value, for that reason and no other. The median (242 against
    # 245) and p90 (423 against 425) bounds stay.
    # SESSION-STATS-1, RULING-17's fix sitting (2026-11-23): 931 measured at
    # GET /api/v1/health, of 5889 indexed bindings (930 of 5888 at 12080189,
    # the same walk over that tree's backend): +1 by name,
    # session_stats._pstats_hits (FIX 4), the code binding counted in the
    # code tier above; no import line is new and no binding leaves. The bound
    # moves to 931, the measured value, for that reason and no other.
    # The trial join of the client fold and the stack's tip ff3766cd
    # (claude/b11-trial-1201, 1 Dec 2026): 1073 measured at GET
    # /api/v1/health, of 6703 indexed bindings (the stack's 1068): +5 by
    # name, the fold's four code bindings counted in the code tier above
    # and one import line, schemas.functools. The bound moves to 1073, the
    # measured value, for that reason and no other.
    # BAN-LEFT-CLOCK-1 at 27dd4841 (2026-12-01), measured by this file's
    # rows: main f6f351f1 reads 1068 of 6559 indexed bindings by row mctl2,
    # run on a scratch commit over main that sets only this bound to 0, so
    # that the node prints main's value (that commit reaches no branch);
    # main's 1068 is the stack claude/stack-1129's, in its paragraph above.
    # The lane reads 1069 of 6561 at 27dd4841 by row blct1. The difference
    # is one, the lane's build marker main._BAN_LEFT_CLOCK_BUILD, which the
    # health route reads in both arms. The bound moves to 1069, the measured
    # value, for that reason and no other.
    # QCLOSE-1 at 491cf634 (2026-12-01), measured by this file's rows: main
    # f6f351f1 reads 1068 of 6559 indexed bindings by row mctl2, run on a
    # scratch commit over main that sets only this bound to 0, so that the
    # node prints main's value (that commit reaches no branch); main's 1068
    # is the stack claude/stack-1129's, in its paragraph above. The lane
    # reads 1069 of 6572 at 491cf634 by row qcd2. The difference is one, the
    # lane's build marker main._QCLOSE_BUILD, which the health route reads
    # in both arms, the code binding counted in the code tier above. The
    # marker is a literal and reaches no import; no import line is new and
    # no binding leaves. The bound moves to 1069, the measured value, for
    # that reason and no other.
    # LEAVE-FREE-1 at 6b8ca01d (2026-12-01), measured by this file's rows:
    # the lane reads 1069 of 6578 indexed bindings by row lfaw1, run on a
    # scratch commit over 6b8ca01d that sets this bound to 0 and the code
    # bound to 761, so that the node prints the lane's value (that commit
    # reaches no branch), against the base's 1068. The difference is one,
    # the lane's build marker main._LEAVE_FREE_BUILD, which the health route
    # reads in both arms, the code binding counted in the code tier above.
    # The bound moves to 1069, the measured value, for that reason and no
    # other.
    # PRICE-ATTEST-1 (a) and ZERO-BYTE-1 together (claude/server-fix-1215,
    # both lanes merged over main 0cac9300, 2026-12-15), measured as for the
    # code bound above: the merged tree reads 1074 of 6689 indexed bindings
    # at GET /api/v1/health against main's 1072 of 6686. The difference at
    # the route is two, the lanes' build markers main._PRICE_ATTEST_BUILD and
    # main._QUERY_TEXT_BUILD, the code bindings counted in the code tier
    # above; each marker is a literal and reaches no import. The bound moves
    # to 1074, the measured value, for that reason and no other.
    # Main with these two lanes, merged into the desktop lane (15 Dec 2026),
    # measured as for the code bound above: the merged tree reads 1079 of 6837
    # indexed bindings at GET /api/v1/health against the lane's 1077 of 6834.
    # The difference is main's two build markers, named above. The bound moves
    # to 1079, the measured value, for that reason and no other.
    # ZERO-BYTE-2 (claude/zero-byte-2 over main 3a3d04ca, 2026-12-15),
    # measured as for the code bound above: the lane reads 1075 of 6729
    # indexed bindings at GET /api/v1/health against main's 1074. The
    # difference at the route is one, the lane's build marker
    # main._STORABLE_TEXT_BUILD, the code binding counted in the code tier
    # above; the marker is a literal and reaches no import. The bound moves
    # to 1075, the measured value, for that reason and no other.
    # Main with ZERO-BYTE-2 and TEST-ONLY-1216, merged into the joined client
    # (16 Dec 2026), measured as for the code bound above: the merged tree reads
    # 1080 of 6891 indexed bindings at GET /api/v1/health against the client's
    # 1079 of 6837. The difference is main's one build marker, named above. The
    # bound moves to 1080, the measured value, for that reason and no other.
    # The mod's Cheats tab (CHEAT-TAB, 2026-12-20, on main): 1076 of 7064 indexed bindings at GET /api/v1/health,
    # the one code binding counted in the code tier above. The bound moves to 1076, the measured value.
    # The round rx merge (2026-12-21): 1080 of 7247 at GET /api/v1/health, +4 import lines by name: rule_cheat's
    # json, re and text, and seat_evidence's os; the code tier stands (768). The bound moves to 1080, the measured
    # value.
    # Landing 2 on main with its own build marker (22 Dec 2026), computed at the join, not measured: over
    # 98926126's 1075 the client's five (the four helpers and schemas.functools), main's five (its marker and
    # the four import lines above) and landing 2's marker main._PLAYER_REPORTS_BUILD: 1086.
    # The report intake batch (sample ceiling, points total, game identity) on the Cheats tab, 2026-12-22, by this walk
    # over both trees: 1102 at GET /api/v1/health (1078 at the tab): the 8 code bindings at the code bound above and 16
    # import lines (nine of main, three of game_identity, two of schemas, one each of flag_evidence and sample_rule).
    # The bound moves to 1102, the measured value, for that reason.
    # At the merge of main 7fdbe8cf, measured with the batch's build marker: 1105, +3 by name: main._REPORT_INTAKE_BUILD
    # (the code bound above) and review_calibrate's icm and rm (the import lines of main's 738fd7b93). The bound moves to
    # 1105, the measured value, for that reason.
    # Small batch 1's build marker, main._SMALL_SERVER_BUILD, is one code binding more at GET /api/v1/health: 1087.
    # Server batch 2's build marker, main._SERVER_BATCH2_BUILD, is one code binding more at GET /api/v1/health: 1088.
    # R-009 (22 Dec 2026), computed, not measured: main._SEEN_PLAY_BUILD and the eight names of seen_play.py and its import,
    # over the base's 1086: 1096.
    # The team evidence store (A1), computed at the join, not measured: main._TEAM_EVIDENCE_BUILD, read by
    # health_check's two HealthResponse calls, one more: 1097.
    # At the join both sides' growth over the base gives at least 1106, computed, not measured: the bound stays the
    # ground's until a run prints the worst.
    # Set 5 on the landed main (25 Dec 2026), measured at the join: 1352 at GET /api/v1/admin/cheat-tab/game.
    # The report intake batch with main of 27 December, measured by a row on both trees: 1352 on main alone, 1384
    # here, at GET /api/v1/admin/cheat-tab/game: the thirty-two are the names of the one rule for stored streams
    # (sample_rule, and the same names in schemas, flag_evidence and admin_cheat_game), of game_identity's room reader
    # and of that module's imports.
    # Server batch 3 (28 Dec 2026), by the same walk: 1384 before "Join the server part of the next client", 1392 here,
    # at GET /api/v1/admin/cheat-tab/game: the eight names counted in the code tier above (own_builds.py: ob_file_words,
    # _ob_who, _ob_length_words, OB_FILE_CHANGED, OB_FILE_ELSEWHERE, OB_FILE_STATED, OB_NAME_MAX; seat_evidence.py:
    # DLL_ID), and no import line. The bound moves to 1392, the measured value, for that reason and no other.
    # The report batch behind the pack (26 Dec 2026), measured at the join: 1415 at GET /api/v1/admin/cheat-tab/game.
    # The tournament part (measured): 1434, from 1415: the four names of the limit above and the imports they stand on.
    # Small batch 3 (measured): 1448, from 1434: the two names above and what its new modules import.
    assert all_worst <= 1448, f"worst closure {all_worst} of {total}"


def _route_covering(module, name):
    """The routes whose reviewed surface contains one binding."""
    return [r for r in main.app.routes
            if isinstance(r, APIRoute) and r.path.startswith("/api/v1/")
            and (module, name) in _reached(_route_seeds(r))]


def test_the_route_seed_recovery_still_sees_what_it_recovers():
    """A route is entered through more than its handler: FastAPI resolves the
    dependencies first and serialises through the response model, and neither
    is called from the handler body.

    MEASURED on this tree, both are REDUNDANT: every route names its response
    model in its own decorator and its dependencies in its own signature, both
    of which are inside the handler's segment, so the walk reaches them anyway
    -- 0 of 309 routes gain a single binding from these seeds. That is why this
    gate asserts the RECOVERY and not a fingerprint delta: deleting either seed
    source moves no fingerprint anywhere, so a drift assertion for them is a
    check that cannot fail, and both mutants proved exactly that.

    They stay because the redundancy is a property of how these routes happen
    to be written, not of the framework: a dependency declared on the router
    rather than in a signature, or a response model composed at import time, is
    named nowhere in the handler's own source."""
    routes = [r for r in main.app.routes
              if isinstance(r, APIRoute) and r.path.startswith("/api/v1/")]
    assert routes

    models, dependencies = set(), set()
    for route in routes:
        endpoint_key = _binding_key(route.endpoint)
        for key in _route_seeds(route):
            if key == endpoint_key:
                continue
            if _binding_kind(*key) == "def" and key[0] == "schemas":
                models.add(key)
            else:
                dependencies.add(key)

    assert len(models) >= 25, (
        f"only {len(models)} first-party response models were recovered from "
        "309 routes; measured 29 -- the recovery has stopped seeing them"
    )
    assert ("database", "get_db") in dependencies, sorted(dependencies)
    assert all(_binding_kind(*key) is not None for key in models | dependencies), (
        "a recovered seed is not an indexed binding, so its source is not in "
        "any fingerprint"
    )


def test_a_module_level_data_binding_moves_the_fingerprint_of_its_routes():
    """r14 M7, GATE A -- the defect that motivated the whole method change.

    `_PODIUM_QUERY` is a raw SQL string bound at module scope and executed by
    32 routes. Under object introspection it was in no fingerprint at all:
    resolving the name gave back a `str`, and a str has no source. Rewriting
    the query -- changing what every one of those routes returns -- moved
    nothing and this gate reported all-clear.

    THE MUTATION THIS MUST FAIL ON: restricting expansion to def/class
    bindings, i.e. the shape a fingerprint over objects can express. The sha
    then stops moving."""
    covering = _route_covering("main", "_PODIUM_QUERY")
    assert len(covering) >= 20, (
        f"only {len(covering)} routes reach _PODIUM_QUERY; measured 32 -- "
        "either the query moved or the walk narrowed"
    )
    assert _binding_kind("main", "_PODIUM_QUERY") == "data", (
        "the point of this gate is that it is NOT a def or a class"
    )
    route = covering[0]
    before = _route_fingerprint(route)
    assert before == _route_fingerprint(route), "negative control"
    with _mutated_segment("main", "_PODIUM_QUERY"):
        after = _route_fingerprint(route)
    assert after != before, (
        f"rewriting the SQL that {route.path} executes left it certified unchanged"
    )


def test_a_class_level_default_moves_the_fingerprint_of_the_route_that_persists_it():
    """r14 M7, GATE B. `MatchRow` carries the field defaults every persisted
    bracket row is built from. It survived the old rule only because it happens
    to be a CLASS, whose statement `inspect` can still recover -- an accident of
    what kind of value the name denotes, which is exactly what this method stops
    depending on.

    THE MUTATION THIS MUST FAIL ON: dropping ClassDef from the index. The
    covering assertion then finds no route at all."""
    covering = _route_covering("tournament_bracket", "MatchRow")
    assert covering, "no route covers tournament_bracket.MatchRow"
    assert _binding_kind("tournament_bracket", "MatchRow") == "def", (
        "classes are indexed under the def tier and expanded through"
    )
    route = covering[0]
    before = _route_fingerprint(route)
    with _mutated_segment("tournament_bracket", "MatchRow"):
        after = _route_fingerprint(route)
    assert after != before, (
        f"editing MatchRow left {route.path} certified unchanged"
    )


def _entry_point_sha(module, name):
    return sha1(_fingerprint_text([(module, name)]).encode("utf-8")).hexdigest()


def _load_entry_points():
    document = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    sections = document["entry_points"]
    assert set(sections) == {"middleware", "exception_handlers",
                             "background_entry_points"}, sorted(sections)
    return {name: [tuple(row) for row in rows] for name, rows in sections.items()}


def _entry_point_drift(manifest, sha_of=_entry_point_sha):
    """EVERY pinned entry point whose fingerprint has moved, not the first.

    This used to be an `assert` inside the loop, which stops at the first
    mismatch it meets. The sections are walked in a fixed order and middleware
    comes first, so a drift in the background entry point sat behind a
    middleware drift owned by another lane and was reported by nothing: the
    failure line named one function, and a reader had no way to tell whether
    it was the only one. A gate that reports a subset of what it found is a
    gate that certifies the rest by silence.

    `sha_of` is a seam, so a control can hand this a scripted oracle and check
    that a SECOND drifted entry is actually named.
    """
    drifted = []
    for section in sorted(manifest):
        for module, name, sha in manifest[section]:
            live = sha_of(module, name)
            if live != sha:
                drifted.append((section, module, name, sha, live))
    return drifted


def test_the_manifest_covers_every_non_route_entry_point():
    """r14 M7, GATE C. A route table is not the whole app.

    Middleware runs on every request, exception handlers decide what a failure
    returns, and the lifespan starts the background work -- and none of them
    appears in `app.routes`, so before this range every one of them sat outside
    every fingerprint. Editing the rate-limit gate moved nothing anywhere.

    Each recovered set is compared to the manifest by identity AND by
    fingerprint, so a reshaping of the app that stops the recovery seeing
    anything fails loudly instead of certifying an empty set.

    THE MUTATIONS THIS MUST FAIL ON: appending a comment to `rate_limit_gate`
    (its sha must move -- today nothing anywhere moves), and making the
    recovery return nothing (the non-empty assertions fire)."""
    manifest = _load_entry_points()
    live = _entry_point_sections()

    assert live["middleware"], "no first-party middleware dispatch was recovered"
    assert ("main", "rate_limit_gate") in live["middleware"], sorted(live["middleware"])
    assert live["background_entry_points"], "the lifespan was not recovered"
    assert live["background_entry_points"] == [("main", "lifespan")], (
        sorted(live["background_entry_points"])
    )

    # The raw recovery must be non-empty -- proof the mechanism still sees
    # handlers at all, so that a first-party one added later is picked up
    # rather than silently skipped. (FastAPI's own three are always there; the
    # recovery keeps only the first-party ones, which is why this is asserted
    # on the RAW set and not on the section.)
    raw_handlers = getattr(main.app, "exception_handlers", None) or {}
    assert raw_handlers, "the exception-handler recovery sees nothing at all"
    # ...and the first-party set is what the manifest says it is. The generic
    # loop below asserts that for every section; this names the two handlers
    # this app registers (the second since ZERO-BYTE-2), so DELETING one from
    # both the app and the manifest -- which the loop would call agreement --
    # still reddens here.
    assert live["exception_handlers"] == [("main", "_ffa_report_refusal_handler"),
                                          ("main", "_storable_text_refusal_handler")], (
        "the first-party exception-handler set changed. A handler is a "
        "request-path surface: adding, removing or renaming one is a review "
        "item, not a re-pin (repin_route_manifest.py refuses to do it)."
    )

    for section, entries in live.items():
        recorded = [(m, n) for (m, n, _sha) in manifest[section]]
        assert recorded == entries, f"{section}: manifest {recorded} vs live {entries}"

    # Reported TOGETHER. One drifted fingerprint used to hide every later one,
    # and the sections are walked in a fixed order, so whichever came first
    # decided what a reader was told (#342: a check whose report is a subset of
    # what it found).
    drifted = _entry_point_drift(manifest)
    assert not drifted, (
        "%d pinned entry point(s) have moved; every one of them needs "
        "re-reviewing and re-pinning:\n%s"
        % (len(drifted), "\n".join(
            "  %-24s %s.%s  %s -> %s" % (section, module, name, sha[:12], now[:12])
            for section, module, name, sha, now in drifted)))

    before = _entry_point_sha("main", "rate_limit_gate")
    with _mutated_segment("main", "rate_limit_gate"):
        after = _entry_point_sha("main", "rate_limit_gate")
    assert after != before, "editing the rate-limit gate moved no fingerprint"


def test_a_drifted_entry_point_does_not_hide_the_ones_behind_it():
    """The gate above reports EVERY moved fingerprint, not the first.

    Why it needs its own test: on this tree one middleware entry has already
    drifted, and the sections are walked in a fixed order with middleware
    first. A `main.lifespan` drift therefore sat behind it and was named by
    nothing -- so "one function is listed" carried no information about the
    others, and a background entry point could ship stale behind a failure
    somebody else was expected to clear.

    The oracle is scripted rather than taken from the live tree: a test that
    depends on which entry points happen to be drifting today stops testing
    this the moment somebody re-pins.
    """
    manifest = {
        "middleware": [("main", "rate_limit_gate", "aaaa")],
        "background_entry_points": [("main", "lifespan", "bbbb")],
    }
    both = _entry_point_drift(manifest, sha_of=lambda m, n: "cccc")
    named = {(module, name) for _section, module, name, _sha, _now in both}
    assert named == {("main", "rate_limit_gate"), ("main", "lifespan")}, (
        "two entry points drifted and the gate reported %r -- the ones it "
        "does not name are certified by its silence" % (sorted(named),))

    # ...and it still says nothing when nothing moved, or the assertion above
    # would be reporting drift that is not there.
    assert _entry_point_drift(
        manifest, sha_of=lambda m, n: "aaaa" if n == "rate_limit_gate" else "bbbb") == []


def test_the_admission_rule_is_computed_for_every_module_not_just_main():
    """r14 M7, GATE D -- the assertion the old GATE 8 should have been.

    The previous rule's coverage was decided by a hand-written notion of which
    modules mattered, and every version of that shape has failed the same way:
    it is right about the modules whoever wrote it was thinking of. This
    re-derives each module's module-scope bindings with an INDEPENDENT parse
    written here, and demands the index agree exactly -- so a carve-out added
    anywhere in the admission rule fails on the module it carves out.

    THE MUTATION THIS MUST FAIL ON: any name-conditional in the admission rule
    (`and stem != "models"`), or dropping a node kind from it."""
    files = {p.stem: p for p in sorted(API_DIR.glob("*.py"))}
    index = _binding_index()
    assert set(index) == set(files), (
        f"indexed {sorted(set(index) ^ set(files))} differs from backend/api"
    )
    assert len(files) >= 8, f"only {len(files)} modules found in {API_DIR}"

    for stem, path in files.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        expected = set()

        def collect(body):
            for node in body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    expected.add(node.name)
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        for sub in ast.walk(target):
                            if isinstance(sub, ast.Name):
                                expected.add(sub.id)
                elif isinstance(node, ast.AnnAssign):
                    if isinstance(node.target, ast.Name):
                        expected.add(node.target.id)
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    for alias in node.names:
                        expected.add(alias.asname or alias.name.split(".")[0])
                elif isinstance(node, (ast.If, ast.Try, ast.With)):
                    if _is_script_guard(node):
                        continue
                    collect(node.body)
                    collect(getattr(node, "orelse", []))
                    collect(getattr(node, "finalbody", []))
                    for handler in getattr(node, "handlers", []):
                        collect(handler.body)

        collect(tree.body)
        assert set(index[stem]) == expected, (
            f"{stem}: index and an independent parse disagree on "
            f"{sorted(set(index[stem]) ^ expected)[:8]}"
        )
        assert expected, f"{stem}: no module-scope bindings found at all"


def test_a_name_bound_twice_keeps_both_halves_of_its_source(tmp_path):
    """A conditional rebinding must not hide half its source.

    Every module in backend/api binds each module-scope name once, so this
    branch has no live case -- and an unexercised guard is one that is wrong on
    the day it is first needed. Driven on a synthetic module rather than
    asserted about. Also pins the two behaviours the index depends on that no
    production file demonstrates: bindings inside a module-level `try` and
    inside an `if` both count as module scope."""
    module = tmp_path / "synthetic.py"
    module.write_text(
        "LIMIT = 1  # first\n"
        "if True:\n"
        "    LIMIT = 2  # second\n"
        "try:\n"
        "    GUARDED = 3\n"
        "except Exception:\n"
        "    GUARDED = 4\n"
        "def only_here():\n"
        "    return LIMIT\n",
        encoding="utf-8",
    )
    bindings = _index_module(module)
    assert set(bindings) == {"LIMIT", "GUARDED", "only_here"}, sorted(bindings)

    kind, text, _refs = bindings["LIMIT"]
    assert kind == "data"
    assert "# first" in text and "# second" in text, (
        "a rebound name kept only one of its two statements: " + repr(text)
    )
    guarded_kind, guarded_text, _ = bindings["GUARDED"]
    assert "3" in guarded_text and "4" in guarded_text, guarded_text
    assert bindings["only_here"][0] == "def"


def test_the_indexed_segment_is_the_source_the_interpreter_would_show():
    """r14 M7, the fidelity control. The index is only sound if the text it
    hands back for a name is the text that name's statement really is.

    Checked against `inspect.getsource` for every def/class binding in the
    seven non-main modules, plus a fixed sample of main-defined classes. Only
    main's getsource is expensive (measured ~4.8 s for one class, because it
    re-tokenises a 25k-line file), which is why the sample there is fixed and
    small rather than exhaustive.

    NEGATIVE CONTROL: a segment sliced one line short must NOT compare equal --
    otherwise this assertion is satisfied by any two strings."""
    index = _binding_index()
    compared = 0
    for stem, bindings in sorted(index.items()):
        if stem == "main":
            continue
        module = sys.modules.get(stem)
        if module is None:
            continue
        for name, (kind, text, _refs) in sorted(bindings.items()):
            if kind != "def":
                continue
            obj = getattr(module, name, None)
            if obj is None or not _is_ours(obj):
                continue
            try:
                actual = inspect.getsource(obj)
            except (OSError, TypeError):
                continue
            assert text == actual, f"{stem}.{name}: indexed segment != real source"
            compared += 1
    assert compared >= 40, f"only {compared} bindings were actually compared"

    # main's own classes, sampled rather than swept: `inspect.getsource` costs
    # ~4.8 s per class there because it re-tokenises a 25k-line file, and three
    # is enough to prove the same parse behaves the same way in the big module.
    # The sample is COMPUTED, not listed -- the first attempt listed three
    # names of which two are imported into main rather than defined in it, so
    # it compared an empty segment against a real class and would have gone on
    # doing that for as long as the names existed anywhere.
    main_defined = sorted(
        name for name, (kind, _t, _r) in index["main"].items()
        if kind == "def" and _binding_key(getattr(main, name, None)) == ("main", name)
        and inspect.isclass(getattr(main, name, None))
    )
    assert len(main_defined) >= 3, f"main defines only {len(main_defined)} classes"
    for name in main_defined[:3]:
        assert _segment("main", name) == inspect.getsource(getattr(main, name)), name

    # The control that makes the equality above mean something.
    source = (API_DIR / "glicko2.py").read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    tree = ast.parse(source)
    node = next(n for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
    short = "".join(lines[node.lineno - 1:node.end_lineno - 1])
    assert short != _segment("glicko2", node.name), (
        "a one-line-short slice compared equal -- this control proves nothing"
    )


# str.splitlines() breaks on eleven separators. Python's tokenizer breaks on
# three. Everything in this file that turns a line number into source text
# indexes a splitlines() list with an ast line number, so one character from
# the difference anywhere in a file silently shifts every binding below it.
_SPLITLINES_ONLY = "\v\f\x1c\x1d\x1e\x85\u2028\u2029"


def test_no_api_source_contains_a_line_break_only_str_splitlines_sees():
    """The precondition every segment in this file rests on.

    Found in the field: pc_portrait.py wrote its control-character class with
    the characters themselves, so the two separators inside it put ast and
    splitlines() two lines apart and the index handed back the wrong source
    for every binding below. The fidelity control above caught it, but only
    for the bindings it compares -- the fingerprints went on covering shifted
    text either way. Write these as escapes (`\\u2028`), never as themselves.

    NEGATIVE CONTROL: a constructed source carrying one must be flagged, or
    this reads as "no file has one" when it may mean the scan never fires.
    """
    offenders = []
    for path in sorted(API_DIR.glob("*.py")):
        with path.open(encoding="utf-8", newline="") as handle:
            source = handle.read()
        for index, character in enumerate(source):
            if character in _SPLITLINES_ONLY:
                offenders.append("%s:%d U+%04X"
                                 % (path.name, source.count("\n", 0, index) + 1,
                                    ord(character)))
    assert not offenders, (
        "these characters are line breaks to str.splitlines() and not to the "
        "tokenizer, so every segment below them is indexed off by one: %s"
        % ", ".join(offenders[:10]))

    planted = "x = 1\u2028y = 2\n"
    assert any(c in _SPLITLINES_ONLY for c in planted), "the detector is inert"
    assert len(planted.splitlines()) != len(planted.split("\n")) - 1, (
        "the constructed counterexample does not actually shift the count, so "
        "an always-empty scan would pass this test")


def test_request_key_counterexample_is_rejected():
    fake_response = {"local_net_writes": 0}
    with pytest.raises(AssertionError, match="local_net_writes"):
        assert_no_net_seat_sentinels(fake_response)


class _ScriptedResult:
    def __init__(self, *, row=None, rows=()):
        self.row = row
        self.rows = list(rows)

    def mappings(self):
        return self

    def first(self):
        return self.row

    def all(self):
        return self.rows


class _ScriptedSession:
    def __init__(self, results):
        self.results = list(results)
        self.executions = []

    async def execute(self, statement, params=None):
        self.executions.append((statement, params))
        assert self.results, "unexpected database execute"
        return self.results.pop(0)


def _match_by_code_row(sentinels):
    p1_id = UUID("11111111-1111-1111-1111-111111111111")
    p2_id = UUID("22222222-2222-2222-2222-222222222222")
    row = defaultdict(lambda: None)
    row.update(
        {
            "id": UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
            "ended_at": datetime(2026, 9, 2, 12, tzinfo=timezone.utc),
            "is_ranked": True,
            "invalidated_at": None,
            "invalidation_reason": None,
            "p1_rounds_won": 5,
            "p2_rounds_won": 3,
            "p1_points_total": 12,
            "p2_points_total": 8,
            "duration_seconds": 240,
            "player1_id": p1_id,
            "player2_id": p2_id,
            "winner_id": p1_id,
            "p1_sid": "76561193000000001",
            "p2_sid": "76561193000000002",
            "p1_name": "Player One",
            "p2_name": "Player Two",
            "s_p1_id": None,
            "series_status": None,
        }
    )
    row.update(sentinels)
    return row


def test_sentinel_exercised_match_lookup_never_serializes_private_columns():
    sentinels = storage_sentinels()
    session = _ScriptedSession(
        [
            _ScriptedResult(row=_match_by_code_row(sentinels)),
            _ScriptedResult(rows=[]),
            _ScriptedResult(rows=[]),
        ]
    )
    payload = asyncio.run(main.get_match_by_code("aaaaaaaaaaaa", db=session))

    assert payload["mode"] == "1v1"
    assert len(session.executions) == 3
    assert_no_net_seat_sentinels(payload, sentinels)
    source = inspect.getsource(main.get_match_by_code)
    assert all(name not in source for name in STORAGE_FIELDS)


class _DiscordContext:
    def __init__(self):
        self.deferred = False
        self.sent = []

    async def defer(self):
        self.deferred = True

    async def send(self, *args, **kwargs):
        self.sent.append((args, kwargs))


def _discord_game(sentinels):
    game = {
        "mode": "1v1",
        "code": "AAAAAAAAAAAA",
        "match_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        "ended_at": "2026-09-02T12:00:00Z",
        "is_ranked": True,
        "invalidated": False,
        "invalidation_reason": None,
        "duration_seconds": 240,
        "series_status": "completed",
        "players": [
            {
                "steam_id": "76561193000000001",
                "name": "Player One",
                "rounds_won": 5,
                "points_total": 12,
                "won": True,
                "cards": ["Grow"],
            },
            {
                "steam_id": "76561193000000002",
                "name": "Player Two",
                "rounds_won": 3,
                "points_total": 8,
                "won": False,
                "cards": ["Quick Reload"],
            },
        ],
    }
    # Deliberately hand the formatter private fields at multiple depths. It
    # must still render from its explicit allowlist rather than stringifying.
    game.update(sentinels)
    game["players"][0].update(sentinels)
    return game


def test_discord_game_formatter_does_not_consume_net_seat_columns(monkeypatch):
    import discord_bot

    sentinels = storage_sentinels()
    game = _discord_game(sentinels)

    async def fake_api_read(_path):
        return "found", game

    monkeypatch.setattr(discord_bot, "_api_read", fake_api_read)
    monkeypatch.setattr(discord_bot, "_MPL_AVAILABLE", False)
    context = _DiscordContext()
    callback = getattr(discord_bot.cmd_game, "callback", discord_bot.cmd_game)
    asyncio.run(callback(context, "aaaaaaaaaaaa"))

    assert context.deferred
    assert len(context.sent) == 1
    embed = context.sent[0][1]["embed"]
    assert_no_net_seat_sentinels(embed.to_dict(), sentinels)
    source = inspect.getsource(callback)
    assert all(name not in source for name in STORAGE_FIELDS)


def _flag_row(sentinels, reviewed: bool):
    row = defaultdict(lambda: None)
    row.update(
        {
            "id": UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
            "discord_evidence_revision": 1,
            "match_id": UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
            "context_series_id": None,
            "flag_reason": "inactive_player",
            "flag_details": {
                "reporter_steam": "76561193000000001",
                "shots": 0,
                "blocks": 0,
                "cards_picked": 0,
            },
            "auto_invalidated": False,
            "invalidated_at": None,
            "invalidation_reason": None,
            "restoration_required": False,
            "p1_steam_id": "76561193000000001",
            "p2_steam_id": "76561193000000002",
            "p1_name": "Player One",
            "p2_name": "Player Two",
            "is_ranked": True,
            "duration": 240,
            "p1_rounds_won": 5,
            "p2_rounds_won": 3,
            "p1_points_total": 12,
            "p2_points_total": 8,
            "p1_card_count": 1,
            "p2_card_count": 1,
            "p1_cards": "Grow",
            "p2_cards": "Quick Reload",
            "point_timeline": None,
            "point_times": None,
            "reporter_name": "Player One",
            "reporter_steam_id": "76561193000000001",
            "reporter_mod_version": "1.40.0",
            "game_version": "1.40.0",
            "region": "us",
            "photon_room_id": "ranked_fixture",
            "reviewed_at": (
                datetime(2026, 9, 2, 13, tzinfo=timezone.utc) if reviewed else None
            ),
            "review_action": "confirmed" if reviewed else None,
            "created_at": datetime(2026, 9, 2, 12, tzinfo=timezone.utc),
        }
    )
    row.update(sentinels)
    return row


def test_flag_and_review_formatters_do_not_consume_net_seat_columns():
    sentinels = storage_sentinels()
    for reviewed in (False, True):
        payload = flag_evidence.flag_payload(_flag_row(sentinels, reviewed))
        if reviewed:
            assert payload["reviewed_at"] is not None
        else:
            assert payload["reviewed_at"] is None
        assert_no_net_seat_sentinels(payload, sentinels)

    source = inspect.getsource(flag_evidence.flag_payload)
    query_source = inspect.getsource(flag_evidence.fetch_flag_context_rows)
    assert all(name not in source for name in STORAGE_FIELDS)
    assert all(name not in query_source for name in STORAGE_FIELDS)


def test_an_imported_helper_moves_the_fingerprint_of_the_route_that_calls_it():
    """r13 MEDIUM, mutation-proven on the case the finding names: a binding
    DEFINED in tournament_bracket and IMPORTED into tournaments, reached from a
    route. Editing it must move that route's fingerprint; the negative control
    is the same route with nothing edited."""
    target = None
    for route in main.app.routes:
        if not isinstance(route, APIRoute):
            continue
        outside = [i for i in _helper_closure(route.endpoint)
                   if i[0] == "tournament_bracket"]
        if outside:
            target = (route, sorted(outside)[0])
            break
    assert target, "no route reaches a binding defined in tournament_bracket"
    route, (module, name) = target

    before = _route_fingerprint(route)
    assert before == _route_fingerprint(route), (
        "negative control: unedited source must not move"
    )
    with _mutated_segment(module, name):
        after = _route_fingerprint(route)
    assert after != before, (
        f"editing {module}.{name} left {route.path} certified unchanged"
    )


def test_an_import_is_part_of_the_surface_a_route_was_reviewed_with():
    """r15: which object a name denotes decides what the handler does.

    A rollback-and-retry around a database deadlock names `DBAPIError`. Drop
    that import and the retry becomes a NameError on the one path nothing
    routinely exercises -- while every route SHA in this manifest is unchanged,
    because imports were not part of the fingerprint at all."""
    index = _binding_index()
    assert index["main"]["DBAPIError"][0] == "import", (
        "imports must be indexed, and as their own kind"
    )
    covering = _route_covering("main", "DBAPIError")
    assert covering, "no route's fingerprint covers an import it depends on"

    before = _route_fingerprint(covering[0])
    with _mutated_segment("main", "DBAPIError"):
        assert _route_fingerprint(covering[0]) != before, (
            "editing an import moved no route fingerprint"
        )
    assert _route_fingerprint(covering[0]) == before


def test_a_data_binding_composed_from_another_moves_the_fingerprint():
    """r15: the raw-SQL hole, one level of indirection further down.

    `_DC_ELIGIBLE_TERMS` is a SQL fragment built by concatenating
    `_DC_EVIDENCE_TERM` -- the predicate deciding whether a disconnect report is
    accepted. Because data bindings were included but never expanded, the
    composed binding showed only the NAME of what it composed, and rewriting
    that predicate moved nothing. Measured at the time: 0 of 309 routes."""
    index = _binding_index()
    assert index["main"]["_DC_EVIDENCE_TERM"][0] == "data"

    covering = _route_covering("main", "_DC_EVIDENCE_TERM")
    assert covering, (
        "no route covers the disconnect evidence predicate -- the composed "
        "binding is showing the name and not the text again"
    )
    before = _route_fingerprint(covering[0])
    with _mutated_segment("main", "_DC_EVIDENCE_TERM"):
        assert _route_fingerprint(covering[0]) != before
    assert _route_fingerprint(covering[0]) == before


def test_a_data_binding_does_not_drag_in_the_whole_app():
    """The other half of the same rule, and the reason it is worth a test.

    Data-into-data is safe only because it stops at data. `app = FastAPI(...)`
    is a data binding that every route decorator references; letting it follow
    the def it names would put most of the app inside every route's
    fingerprint, which is the failure mode the affordability bound exists to
    catch."""
    index = _binding_index()
    assert index["main"]["app"][0] == "data"
    reached = _reached({("main", "app")})
    assert all(kind == "data" for kind in reached.values()), sorted(
        key for key, kind in reached.items() if kind != "data"
    )[:5]


def test_the_manifest_records_the_order_requests_are_matched_in():
    """r15: sorting the manifest discards which handler actually answers.

    Starlette matches in REGISTRATION order, first match wins. Every identity
    and every fingerprint in this file survives a reordering intact, so without
    this the manifest certifies that a route exists and stays silent about
    whether it is reachable."""
    document = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    recorded = document["route_order"]
    live = _route_registration_order()

    assert live == recorded, (
        "route registration order changed; first match wins, so confirm the "
        "moved route is still the one that answers before rebaselining"
    )
    assert sorted(recorded) != recorded or len(recorded) < 2, (
        "the recorded order is sorted, which is the one order that proves "
        "nothing -- it would survive any reordering of the real routes"
    )
    assert len(recorded) == len(_load_manifest()), (
        "the order section and the identity groups disagree on route count"
    )


def test_no_dynamic_route_is_registered_ahead_of_a_literal_it_swallows():
    """The concrete harm the order section exists to catch.

    `/players/{steam_id}` ahead of `/players/search` makes the literal route
    dead: it returns whatever the dynamic handler does with `steam_id="search"`,
    with no error anywhere. Asserted as a real emptiness, and the detector is
    checked against a constructed pair so an always-empty result cannot pass."""
    live = _route_registration_order()
    assert not _shadowing_pairs(live), _shadowing_pairs(live)[:3]

    # Negative control. Without it this reads as "no shadowing" when what it
    # may mean is that the detector never fires (#342/#441).
    planted = ["GET /api/v1/players/{steam_id} -> main.a",
               "GET /api/v1/players/search -> main.b"]
    assert _shadowing_pairs(planted) == [(planted[0], planted[1])]
    assert not _shadowing_pairs(list(reversed(planted))), (
        "the literal registered FIRST is correct and must not be flagged"
    )


def test_a_module_level_guards_condition_is_part_of_what_it_guards():
    """r15: the block's header was in nobody's segment.

    main binds `_PIL_AVAILABLE` and `_PILImage` inside a try/except, and four
    routes cover them. Without the header the except clause that decides
    whether Pillow is importable could be rewritten with no route fingerprint
    moving -- the condition under which a binding exists is part of what was
    reviewed, not scaffolding around it."""
    index = _binding_index()
    assert "_PIL_AVAILABLE" in index["main"], (
        "the try-guarded binding left the index entirely"
    )
    text = index["main"]["_PIL_AVAILABLE"][1]
    assert text.lstrip().startswith("try:"), (
        "the controlling header is not part of the binding's source: " + text[:80]
    )

    covering = _route_covering("main", "_PIL_AVAILABLE")
    assert covering, "no route covers the Pillow availability flag"
    before = _route_fingerprint(covering[0])
    with _mutated_segment("main", "_PIL_AVAILABLE"):
        assert _route_fingerprint(covering[0]) != before
    assert _route_fingerprint(covering[0]) == before


def test_a_script_only_block_is_in_no_routes_reviewed_surface():
    """r15: `if __name__ == "__main__":` was indexed like any other guard.

    tournament_bracket's self-test binds ordinary names — rows, ids, real,
    extras, s1, s2, sus — and a handler's own locals reference names like those,
    so the cross-module walk resolved routes into a block that never executes
    under the api. Measured before the exclusion: 1008 occurrences over 10
    names, `sus` in 194 route fingerprints. Editing a bracket self-test moved
    two hundred routes."""
    source = (API_DIR / "tournament_bracket.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    script_only = set()
    for node in tree.body:
        if not _is_script_guard(node):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Store):
                script_only.add(inner.id)
    # A positive control on the SAMPLE, not just on the absence: if the block
    # stops being found, an empty set makes every assertion below vacuous.
    assert len(script_only) >= 10, sorted(script_only)
    assert {"rows", "ids", "extras"} <= script_only, sorted(script_only)

    index = _binding_index()
    top_level = {node.name for node in tree.body
                 if isinstance(node, _DEF_NODES)}
    leaked = sorted((script_only - top_level) & set(index["tournament_bracket"]))
    assert not leaked, (
        "script-only bindings are in the index and can be reached by a route: "
        + ", ".join(leaked)
    )


def test_a_later_part_of_a_block_carries_its_own_header(tmp_path):
    """r16: `guard_header` reused the `try:` line for every handler, so
    `except Exception` could become `except ImportError` -- a different set of
    failures reaching a different binding -- with no fingerprint moving, and
    `else`/`finally` bodies had no header at all. Each later part now carries
    its own header on top of the block's."""
    module = tmp_path / "m.py"
    module.write_text(
        "try:\n"
        "    import nothing_here\n"
        "    FLAG = True\n"
        "except Exception:\n"
        "    FLAG = False\n"
        "else:\n"
        "    MODE = 'have'\n"
        "finally:\n"
        "    DONE = 1\n",
        encoding="utf-8")
    before = _index_module(module)
    assert "except Exception:" in before["FLAG"][1], before["FLAG"][1]
    assert "else:" in before["MODE"][1], before["MODE"][1]
    assert "finally:" in before["DONE"][1], before["DONE"][1]
    # The block's own header is still on every part.
    for name in ("FLAG", "MODE", "DONE"):
        assert before[name][1].lstrip().startswith("try:"), before[name][1]

    module.write_text(module.read_text(encoding="utf-8").replace(
        "except Exception:", "except ImportError:"), encoding="utf-8")
    after = _index_module(module)
    assert after["FLAG"][1] != before["FLAG"][1]
    # A header change in one part moves only that part's bindings.
    assert after["MODE"][1] == before["MODE"][1]
    assert after["DONE"][1] == before["DONE"][1]


def test_only_the_canonical_script_guard_is_exempt():
    """r16: `_is_script_guard` accepted any comparison whose left side was
    `__name__`, so `if __name__ != "__main__":` -- a block that RUNS at import
    -- was excluded from every fingerprint while its work still happened."""
    canonical = ast.parse('if __name__ == "__main__":\n    pass\n').body[0]
    assert _is_script_guard(canonical)
    for text in ('if __name__ != "__main__":\n    pass\n',
                 'if __name__ in ("__main__", "x"):\n    pass\n',
                 'if __name__ == "not_main":\n    pass\n',
                 'if "__main__" == __name__:\n    pass\n'):
        assert not _is_script_guard(ast.parse(text).body[0]), text


def test_a_name_referenced_only_by_a_block_header_is_in_the_closure(tmp_path):
    """r2 (Sept 6): a header's TEXT was fingerprinted (r16), but a name it
    references was not in the binding's closure. `except ERRORS:` with
    `ERRORS = (ImportError,)` -- changing the tuple changes which failures
    reach the handler's binding with no fingerprint moving; the same for a
    feature flag in an `if`. The header's names join the closure; the text
    seam is unchanged."""
    module = tmp_path / "m.py"
    module.write_text(
        "ERRORS = (ImportError,)\n"
        "FEATURE = True\n"
        "LOCK = object()\n"
        "try:\n"
        "    import nothing_here\n"
        "    FLAG = True\n"
        "except ERRORS:\n"
        "    FLAG = False\n"
        "else:\n"
        "    MODE_TRY = 'have'\n"
        "if FEATURE:\n"
        "    MODE = 'on'\n"
        "with LOCK:\n"
        "    HELD = 1\n",
        encoding="utf-8")
    index = _index_module(module)
    assert "ERRORS" in index["FLAG"][2], sorted(index["FLAG"][2])
    assert "FEATURE" in index["MODE"][2], sorted(index["MODE"][2])
    assert "LOCK" in index["HELD"][2], sorted(index["HELD"][2])
    # The handler's type belongs to the handler's bindings only: the `else`
    # part of the same try did not run under `except ERRORS`.
    assert "ERRORS" not in index["MODE_TRY"][2], sorted(index["MODE_TRY"][2])
    # The text seam is what it was: the header is still on the binding.
    assert "except ERRORS:" in index["FLAG"][1], index["FLAG"][1]


def test_a_guarded_import_follows_its_guard(tmp_path):
    """Group 2 review (Sept 6): the closure walk treated every import as a leaf
    BEFORE following its refs, and an import's refs are exactly the names of
    the block headers that select it (r2). `if FEATURE: import fast as engine`
    / `else: import slow as engine` -- FEATURE decides which implementation a
    route runs, so it belongs in the route's closure; an unguarded import stays
    a leaf."""
    module = tmp_path / "m.py"
    module.write_text(
        "FEATURE = True\n"
        "if FEATURE:\n"
        "    import json as engine\n"
        "else:\n"
        "    import re as engine\n"
        "import os\n",
        encoding="utf-8")
    index = {"m": _index_module(module)}
    reached = _walk_bindings([("m", "engine")], index=index)
    assert ("m", "FEATURE") in reached, sorted(reached)
    assert reached[("m", "engine")] == "import"
    assert _walk_bindings([("m", "os")], index=index) == {("m", "os"): "import"}
