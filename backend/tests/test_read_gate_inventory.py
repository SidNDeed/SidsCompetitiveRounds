"""Verified reads: the read gate's route inventory, counted from the live app.

Three questions, each answered from `main.app.routes` and the source the
route-manifest gate already indexes (test_route_manifest_net_seat's binding
index and closure walk, imported, not copied):

  1. Does every GET route carry `read_gate` exactly once? (requirement 4)
  2. Is every GET route in exactly one class, with no stale list entry, and
     does every route that reaches a player-session check sit in a class that
     says so? (requirement 5)
  3. Is every GET route whose handler can reach a write either WRITE_ON_GET,
     or reviewed with the exact writer bindings its reason explains?
     (requirement 3)

Each checker is a function that RETURNS what it found, so the negative
controls at the bottom can run the same function on a scratch app or a
scratch module and require it to report the planted defect.
"""
from __future__ import annotations

import ast
import asyncio
import re
import textwrap
from pathlib import Path

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute
from starlette.routing import Mount

import main
import read_gate
import test_route_manifest_net_seat as M

TRUNK_GET_FLOOR = 182          # GET routes on trunk 0e751993 before this lane

SESSION_PRIMITIVES = frozenset({("main", n) for n in (
    "_check_steam_session", "_strict_steam_session_ok", "_seat_attestation_verdict",
    "_session_seat")})
ADMIN_PRIMITIVES = frozenset({("main", n) for n in ("_require_admin", "_verify_admin_hmac",
                                                     "_is_admin")})
PORTAL_PRIMITIVES = frozenset({("main", "_portal_auth")})

# The session check's one-time arming stamp is the one write a session-reached
# route may reach and still not be WRITE_ON_GET: it is written only for a
# presented, verified session, which every class the gate acts on admits.
SESSION_STAMP = "_check_steam_session"


def _get_routes(routes, prefix=""):
    out = []
    for r in routes:
        if isinstance(r, Mount):
            out.extend(_get_routes(r.routes, M._joined_path(prefix, r.path)))
        elif isinstance(r, APIRoute) and "GET" in (r.methods or ()):
            out.append(r)
    return out


def _gate_occurrences(route) -> int:
    n = 0
    stack = list(route.dependant.dependencies)
    while stack:
        d = stack.pop()
        if d.call is read_gate.read_gate:
            n += 1
        stack.extend(d.dependencies)
    return n


def check_exactly_once(routes) -> dict:
    """{path: occurrences} for every GET route that does not carry the gate
    exactly once."""
    return {r.path: c for r in _get_routes(routes) if (c := _gate_occurrences(r)) != 1}


# -- requirement 4 ------------------------------------------------------------

def test_fastapi_is_the_pinned_version():
    import fastapi
    assert fastapi.__version__ == M.PINNED_FASTAPI


def test_read_gate_exactly_once():
    gets = _get_routes(main.app.routes)
    assert len(gets) >= TRUNK_GET_FLOOR
    tournaments = [r for r in gets if r.path.startswith("/api/v1/tournaments/")]
    ladders = [r for r in gets if r.path == "/api/v1/players/{steam_id}/title-ladders"]
    assert tournaments and ladders            # the included routers are in the walk
    assert check_exactly_once(main.app.routes) == {}


def test_exactly_once_controls():
    async def h():
        return {}

    # (a) a GET added with the plain APIRoute class carries no gate: reported
    plain = FastAPI()
    plain.router.add_api_route("/api/v1/zz/plain", h, methods=["GET"])
    assert check_exactly_once(plain.routes) == {"/api/v1/zz/plain": 0}

    # (b) a router built with the gate's route class and included twice: the
    # guard keeps one copy ...
    router = APIRouter(prefix="/api/v1/zz", route_class=read_gate.ReadGateRoute)
    router.add_api_route("/r", h, methods=["GET"])
    outer = APIRouter(route_class=read_gate.ReadGateRoute)
    outer.include_router(router)
    app = FastAPI()
    app.router.route_class = read_gate.ReadGateRoute
    app.include_router(outer)
    assert check_exactly_once(app.routes) == {}

    # ... and the same construction WITHOUT the guard doubles it: reported
    class Unguarded(APIRoute):
        def __init__(self, path, endpoint, **kw):
            if "GET" in {m.upper() for m in (kw.get("methods") or ["GET"])}:
                kw["dependencies"] = [Depends(read_gate.read_gate)] + list(kw.get("dependencies") or ())
            super().__init__(path, endpoint, **kw)
    router2 = APIRouter(prefix="/api/v1/zz", route_class=Unguarded)
    router2.add_api_route("/r", h, methods=["GET"])
    app2 = FastAPI()
    app2.include_router(router2)
    assert check_exactly_once(app2.routes) == {"/api/v1/zz/r": 2}


def test_write_routes_are_not_given_the_gate():
    posts = [r for r in main.app.routes if isinstance(r, APIRoute) and "GET" not in r.methods]
    assert posts and all(_gate_occurrences(r) == 0 for r in posts)


# -- requirement 5 ------------------------------------------------------------

NAMED = {
    "OPEN": set(read_gate.OPEN),
    "WRITE_ON_GET": set(read_gate.WRITE_ON_GET),
    "ADMIN_SIGNED": set(read_gate.ADMIN_SIGNED),
    "PORTAL": set(read_gate.PORTAL),
    "INTERNAL_NAMED": set(read_gate.INTERNAL_NAMED),
    "BOT_ONLY": set(read_gate.BOT_ONLY),
    "PLAYER": set(read_gate.PLAYER),
    "PROBE": set(read_gate.PROBE),
}


# Routes that reach a player-session check and keep a class that does not
# say so, each with the class it keeps and why. An entry clears its route
# only while the route has exactly that class and still reaches a session
# check; otherwise, or when no GET route has the path, it is a problem.
SESSION_REVIEWED: dict[str, tuple[str, str]] = {
    "/api/v1/health": (
        read_gate.C_OPEN,
        "the session report's readiness probe (_session_report_bound) compares the "
        "route table's endpoint to get_set_report by identity and never calls it; "
        "the closure walk expands every name inside a def, so the reference reads "
        "as a reach of get_set_report's session check"),
    # The tournaments ready-check route takes the player-session check (the
    # tournament fence re-author), and `ready` is also a name these two GETs
    # reach; the closure walk resolves a name to every binding of it.
    "/api/v1/spectate/games": (
        read_gate.C_PUBLIC,
        "`ready` is a local in spectate_games (the batched watchability verdict); the "
        "closure walk also resolves it to the tournaments ready-check route, so the "
        "route reads as reaching that route's session check; this GET never calls it"),
    "/api/v1/tournaments/current": (
        read_gate.C_PUBLIC,
        "`ready` is a field of TournamentSignupEntry, which this route serialises; the "
        "closure walk also resolves it to the tournaments ready-check route, so the "
        "route reads as reaching that route's session check; this GET never calls it"),
    "/api/v1/ffa/bettable": (
        read_gate.C_PUBLIC,
        "`_open` is a loop variable of ffa_bettable (whether a lobby's wagers are open); the "
        "closure walk also resolves it to tournament_noshow._open, from there `ready` to the "
        "tournaments ready-check route, so the route reads as reaching that route's session "
        "check; this GET calls neither"),
}
# The same for the writers a GET reads as reaching: beside read_gate.WRITE_REVIEWED,
# for a route whose reach is a taken name alone. Each entry holds only while the
# inventory finds exactly these writers there.
WRITE_REVIEWED_BY_NAME: dict[str, tuple[frozenset, str]] = {
    "/api/v1/ffa/bettable": (
        frozenset({"_open", "ready", "_check_steam_session"}),
        "`_open` is a loop variable of the route, see SESSION_REVIEWED; it writes nothing"),
}


def check_classes(routes, named=None, index=None, reviewed=None) -> list[str]:
    """Every problem with the classification of `routes`, as sentences."""
    named = NAMED if named is None else named
    reviewed = SESSION_REVIEWED if reviewed is None else reviewed
    problems = []
    names = list(named)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            both = named[a] & named[b]
            if both:
                problems.append(f"{sorted(both)} is in both {a} and {b}")
    for name, entries in named.items():
        if name == "INTERNAL_NAMED":
            continue
        prefixed = {e for e in entries if e.startswith(read_gate.INTERNAL_PREFIX)}
        if prefixed:
            problems.append(f"{sorted(prefixed)} in {name} is also INTERNAL by prefix")
    live = {r.path for r in _get_routes(routes)}
    for name, entries in named.items():
        stale = entries - live
        if stale:
            problems.append(f"stale {name} entries: {sorted(stale)}")
    if set(reviewed) - live:
        problems.append(f"stale session review entries: {sorted(set(reviewed) - live)}")
    for r in _get_routes(routes):
        reached = set(M._walk_bindings(M._route_seeds(r), index)) if index is not None else set(
            M._reached(M._route_seeds(r)))
        cls = read_gate.route_class(r.path)
        session = bool(reached & SESSION_PRIMITIVES)
        if session and cls not in (
                read_gate.C_PLAYER, read_gate.C_ADMIN_SIGNED, read_gate.C_PORTAL,
                read_gate.C_WRITE_ON_GET, read_gate.C_INTERNAL):
            if reviewed.get(r.path, ("",))[0] != cls:
                problems.append(f"{r.path} reaches a player-session check but is {cls}")
        elif r.path in reviewed:
            problems.append(f"{r.path} has a session review entry ({reviewed[r.path][0]}) "
                            f"but is {cls} and reaches {'a' if session else 'no'} session check")
        if cls == read_gate.C_PLAYER and not reached & SESSION_PRIMITIVES:
            problems.append(f"{r.path} is PLAYER but reaches no session check")
        if cls == read_gate.C_ADMIN_SIGNED and not reached & ADMIN_PRIMITIVES:
            problems.append(f"{r.path} is ADMIN_SIGNED but reaches no admin check")
        if cls == read_gate.C_PORTAL and not reached & PORTAL_PRIMITIVES:
            problems.append(f"{r.path} is PORTAL but reaches no portal check")
    return problems


def review_report(routes) -> list[str]:
    """Routes that reach an admin or portal check outside those classes:
    reported for review, not failed (they are gated by default, the
    conservative direction)."""
    out = []
    for r in _get_routes(routes):
        reached = set(M._reached(M._route_seeds(r)))
        cls = read_gate.route_class(r.path)
        if reached & ADMIN_PRIMITIVES and cls != read_gate.C_ADMIN_SIGNED:
            out.append(f"{r.path} reaches an admin check and is {cls}")
        if reached & PORTAL_PRIMITIVES and cls != read_gate.C_PORTAL:
            out.append(f"{r.path} reaches the portal check and is {cls}")
    return out


def test_read_gate_inventory(capsys):
    gets = _get_routes(main.app.routes)
    assert len(gets) >= TRUNK_GET_FLOOR, len(gets)
    assert check_classes(main.app.routes) == []
    counts = {}
    for r in gets:
        counts[read_gate.route_class(r.path)] = counts.get(read_gate.route_class(r.path), 0) + 1
    with capsys.disabled():
        print(f"\n[read-gate inventory] {len(gets)} GET routes: "
              + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        for line in review_report(main.app.routes):
            print("[read-gate review] " + line)
    assert sum(counts.values()) == len(gets)
    for t in read_gate.OPEN:
        assert read_gate.OPEN[t].strip()
    assert counts[read_gate.C_OPEN] == len(read_gate.OPEN) == 9


def test_session_review_controls():
    """The entries are what clear their routes, and only with the class they
    name: with an entry's class wrong, and again with the entry removed, its
    route is flagged; an entry for a path no GET route has is stale. Every
    entry carries a reason. Each entry is tried both ways, so the control
    holds with one entry as with several (2026-10-27: the face preview
    entry left when its route became WRITE_ON_GET)."""
    assert SESSION_REVIEWED, "no session review entry to control"
    stale = "/api/v1/zz-no-such-route"
    for path, (cls, why) in sorted(SESSION_REVIEWED.items()):
        assert cls and why.strip(), path
        wrong = dict(SESSION_REVIEWED)
        wrong[path] = (read_gate.C_PROBE, why)
        wrong[stale] = (cls, why)
        problems = check_classes(main.app.routes, reviewed=wrong)
        assert f"{path} reaches a player-session check but is {cls}" in problems, problems
        assert f"stale session review entries: ['{stale}']" in problems, problems
        removed = dict(SESSION_REVIEWED)
        del removed[path]
        problems = check_classes(main.app.routes, reviewed=removed)
        assert f"{path} reaches a player-session check but is {cls}" in problems, problems


def test_inventory_controls(tmp_path):
    """(a) a stale list entry and an overlap are reported; (b) a GET whose
    handler calls the session check, left in the default class, is reported."""
    named = {k: set(v) for k, v in NAMED.items()}
    named["PLAYER"].add("/api/v1/zz/no-such-route")
    named["OPEN"].add(next(iter(read_gate.PLAYER)))
    problems = check_classes(main.app.routes, named)
    assert any("stale PLAYER" in p for p in problems)
    assert any("in both OPEN and PLAYER" in p for p in problems)

    src = tmp_path / "zz_scratch_mod.py"
    src.write_text(textwrap.dedent('''
        async def zz_scratch_handler(request, db):
            await _check_steam_session(request, "0", db)
            return {}
    '''), encoding="utf-8")
    index = dict(M._binding_index())
    index["zz_scratch_mod"] = M._index_module(src)

    async def zz_scratch_handler():
        return {}
    app = FastAPI()
    app.router.add_api_route("/api/v1/zz/scratch-session", zz_scratch_handler, methods=["GET"])
    route = app.routes[-1]
    seeds = [("zz_scratch_mod", "zz_scratch_handler")]
    reached = set(M._walk_bindings(seeds, index))
    assert reached & SESSION_PRIMITIVES                      # the walk sees the session check
    assert read_gate.route_class(route.path) == read_gate.C_PUBLIC
    # the checker's own rule, applied to the scratch route's closure
    problems = []
    if reached & SESSION_PRIMITIVES and read_gate.route_class(route.path) not in (
            read_gate.C_PLAYER, read_gate.C_ADMIN_SIGNED, read_gate.C_PORTAL,
            read_gate.C_WRITE_ON_GET, read_gate.C_INTERNAL):
        problems.append(route.path)
    assert problems == ["/api/v1/zz/scratch-session"]


# -- requirement 3: WRITE_ON_GET ----------------------------------------------

# No TRUNCATE: the api runs none, and the word is common in its prose.
_SQL_WRITE = re.compile(r"\b(INSERT\s+INTO|UPDATE\s+[\w.\"]+\s+SET|DELETE\s+FROM|MERGE\s+INTO)\b",
                        re.I)
_TEXT_COMMIT = re.compile(r"\.commit\(")
_TEXT_ORM = re.compile(r"\b(\w*db|\w*session|\w*sess|conn|tx)\.(add|add_all|delete|merge)\(")
_EXEC_WRITE_HEAD = re.compile(r"^\s*(INSERT|UPDATE|DELETE|MERGE|TRUNCATE|CREATE|ALTER|DROP|CALL)\b",
                              re.I)
_SESSIONISH = re.compile(r"^(\w*db|\w*session|\w*sess|conn|s|tx)$")
_CORE_WRITERS = {"pg_insert", "insert", "update", "delete"}


def write_markers(source: str) -> set[str]:
    """The write shapes in one binding's source: a commit, an ORM add/delete
    on a session, a SQLAlchemy core insert/update/delete, an execute() of
    text that does not begin with a read, or SQL text that writes."""
    if not source.strip():
        return set()
    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        # A binding inside a module-level block carries its block's header
        # (the manifest index prepends it), which does not parse alone: scan
        # the text for the same shapes instead.
        out = set()
        if _TEXT_COMMIT.search(source):
            out.add("commit")
        if _TEXT_ORM.search(source):
            out.add("orm")
        if _SQL_WRITE.search(source):
            out.add("sql")
        return out
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute):
                if f.attr == "commit":
                    out.add("commit")
                elif f.attr in ("add", "add_all", "delete", "merge"):
                    recv = ast.unparse(f.value)
                    model_arg = any(isinstance(a, ast.Call) and isinstance(a.func, ast.Name)
                                    and a.func.id[:1].isupper() for a in node.args)
                    if _SESSIONISH.match(recv) or model_arg:
                        out.add("orm:" + f.attr)
                elif f.attr == "execute" and node.args:
                    a0 = node.args[0]
                    if (isinstance(a0, ast.Call) and isinstance(a0.func, ast.Name)
                            and a0.func.id == "text" and a0.args
                            and isinstance(a0.args[0], ast.Constant)
                            and isinstance(a0.args[0].value, str)
                            and _EXEC_WRITE_HEAD.match(a0.args[0].value)):
                        out.add("exec")
            elif isinstance(f, ast.Name) and f.id in _CORE_WRITERS:
                out.add("core:" + f.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _SQL_WRITE.search(node.value):
                out.add("sql")
    return out


_MARKER_MEMO: dict = {}


def writers_reached(seeds, index=None) -> dict:
    """{binding name: markers} for every binding the seeds reach that writes."""
    reached = M._walk_bindings(seeds, index) if index is not None else M._reached(seeds)
    out = {}
    for key in reached:
        if index is not None:
            binding = index.get(key[0], {}).get(key[1])
            text_ = binding[1] if binding else ""
        else:
            text_ = M._segment(*key)
        memo_key = (key, hash(text_))
        if memo_key not in _MARKER_MEMO:
            _MARKER_MEMO[memo_key] = write_markers(text_)
        if _MARKER_MEMO[memo_key]:
            out[key[1]] = _MARKER_MEMO[memo_key]
    return out


def check_write_on_get(routes, write_on_get=None, reviewed=None, index=None, seeds_of=None,
                       session_reviewed=None) -> list[str]:
    write_on_get = read_gate.WRITE_ON_GET if write_on_get is None else write_on_get
    reviewed = {**read_gate.WRITE_REVIEWED, **WRITE_REVIEWED_BY_NAME} if reviewed is None else reviewed
    session_reviewed = SESSION_REVIEWED if session_reviewed is None else session_reviewed
    seeds_of = seeds_of or (lambda r: [M._binding_key(r.endpoint)])
    problems = []
    flagged = {}
    by_path = {r.path: r for r in _get_routes(routes)}
    for path, r in by_path.items():
        w = writers_reached(seeds_of(r), index)
        if w:
            flagged[path] = w
    for path, w in sorted(flagged.items()):
        if path in write_on_get:
            continue
        if path not in reviewed:
            problems.append(f"{path} reaches writers {sorted(w)} and is neither WRITE_ON_GET "
                            f"nor reviewed")
            continue
        unexplained = set(w) - set(reviewed[path][0])
        if unexplained:
            problems.append(f"{path} reaches writers its review does not explain: "
                            f"{sorted(unexplained)}")
        seeds = seeds_of(by_path[path])
        reached = set(M._walk_bindings(seeds, index) if index is not None else M._reached(seeds))
        # Session-reached and a writer is WRITE_ON_GET. The two exceptions are
        # not writes BY this route: the session check's own arming stamp, and
        # the trade statements reached as data. A session reach that
        # SESSION_REVIEWED records under the route's own class is not a
        # session this route requires (the rule check_classes applies to the
        # same entry), so it does not make the route WRITE_ON_GET.
        session = bool(reached & SESSION_PRIMITIVES) and (
            session_reviewed.get(path, ("",))[0] != read_gate.route_class(path))
        if session and set(w) - {SESSION_STAMP, "_PC_TRADE_CLAIM_SQL", "_PC_TRADE_MOVE_SQL"}:
            problems.append(f"{path} is session-reached and a writer but not WRITE_ON_GET")
    for path in sorted(set(write_on_get) | set(reviewed)):
        if path in by_path and path not in flagged:
            problems.append(f"{path} is listed but the inventory finds no writer")
    return problems, flagged


def test_write_on_get_inventory(capsys):
    problems, flagged = check_write_on_get(main.app.routes)
    with capsys.disabled():
        print(f"\n[write-on-get inventory] {len(flagged)} GET routes reach a writer; "
              f"WRITE_ON_GET {len(read_gate.WRITE_ON_GET)}, reviewed {len(read_gate.WRITE_REVIEWED)}")
    assert problems == []
    # the required proof: the series-state GET that cancels and reconciles
    w = flagged["/api/v1/team/series/{series_id}/state"]
    assert "team_series_state" in w and "commit" in w["team_series_state"]
    assert read_gate.route_class("/api/v1/team/series/{series_id}/state") == read_gate.C_WRITE_ON_GET
    for t, reason in read_gate.WRITE_ON_GET.items():
        assert reason.strip(), t
    for t, (writers, reason) in read_gate.WRITE_REVIEWED.items():
        assert writers and reason.strip(), t
    assert not set(WRITE_REVIEWED_BY_NAME) & (set(read_gate.WRITE_REVIEWED) | set(read_gate.WRITE_ON_GET))
    for t, (writers, reason) in WRITE_REVIEWED_BY_NAME.items():
        assert set(flagged[t]) == writers and reason.strip(), (t, sorted(flagged[t]))


# What each GET that writes requires. "session": the walk over names reaches
# a player-session check from the handler; the walk can take a name for
# another function's (SESSION_REVIEWED), so this is no proof that the route
# refuses. "internal key": the handler itself calls _require_internal_key.
# "nothing": it answers anyone, for the reason given. None of them says that
# the check comes before the write.
_SESSION = ("session", "")
WRITE_ON_GET_REQUIRES: dict[str, tuple[str, str]] = {
    "/api/v1/team/series/{series_id}/state": (
        "nothing", "the four clients of an assembly poll it; what it cancels is decided by the "
                   "series' own row and clock, not by who asks"),
    "/api/v1/series/active": (
        "nothing", "the open bet list; what it prunes is decided by the series' age, not by who asks"),
    "/api/v1/queue/poll/{steam_id}": _SESSION,
    "/api/v1/team/queue/poll/{steam_id}": _SESSION,
    "/api/v1/ovt/queue/poll/{steam_id}": _SESSION,
    "/api/v1/ffa/queue/poll/{steam_id}": _SESSION,
    "/api/v1/ffa/readmit/offer": _SESSION,
    "/api/v1/match/hold/mine": _SESSION,
    "/api/v1/team/lobby/state": _SESSION,
    "/api/v1/team/lobby/resolve": _SESSION,
    "/api/v1/ovt/lobby/state": _SESSION,
    "/api/v1/ovt/lobby/resolve": _SESSION,
    "/api/v1/presence/ping": _SESSION,
    "/api/v1/pc/packs/result": _SESSION,
    "/api/v1/broadcast/target": _SESSION,
    "/api/v1/music/ratings/mine": _SESSION,
    "/api/v1/tournaments/players/{steam_id}/penalty": ("internal key", ""),
    "/api/v1/pc/face/preview": _SESSION,
}


def check_write_on_get_requires(routes, table=None) -> list[str]:
    """What is wrong with the table above: a route of the class it does not
    name, one it names that is not of the class, a requirement the handler
    does not show, and a "nothing" without a reason."""
    table = WRITE_ON_GET_REQUIRES if table is None else table
    by_path = {r.path: r for r in _get_routes(routes)}
    problems = [f"{p} does not say what it requires" for p in sorted(set(read_gate.WRITE_ON_GET) - set(table))]
    problems += [f"{p} is not WRITE_ON_GET" for p in sorted(set(table) - set(read_gate.WRITE_ON_GET))]
    for p in sorted(set(table) & set(by_path)):
        need, why = table[p]
        key = M._binding_key(by_path[p].endpoint)
        shown = {"session": lambda: bool(set(M._reached([key])) & SESSION_PRIMITIVES),
                 "internal key": lambda: "_require_internal_key(" in M._segment(*key),
                 "nothing": lambda: bool(why.strip())}[need]()
        if not shown:
            problems.append(f"{p} does not show: {need}")
    return problems


def test_each_get_that_writes_names_what_it_requires():
    assert check_write_on_get_requires(main.app.routes) == []
    # controls: a route left out, one that is not of the class, a requirement that is not there
    active, board = "/api/v1/series/active", "/api/v1/leaderboard"
    short = {p: v for p, v in WRITE_ON_GET_REQUIRES.items() if p != active}
    assert check_write_on_get_requires(main.app.routes, short) == [f"{active} does not say what it requires"]
    more = {**WRITE_ON_GET_REQUIRES, board: ("nothing", "control")}
    assert check_write_on_get_requires(main.app.routes, more) == [f"{board} is not WRITE_ON_GET"]
    for wrong in (("internal key", ""), ("nothing", " ")):
        assert check_write_on_get_requires(main.app.routes, {**WRITE_ON_GET_REQUIRES, active: wrong}) == [
            f"{active} does not show: {wrong[0]}"]


def test_write_on_get_controls(tmp_path):
    # removing the required route from the class is reported
    smaller = {k: v for k, v in read_gate.WRITE_ON_GET.items()
               if k != "/api/v1/team/series/{series_id}/state"}
    problems, _ = check_write_on_get(main.app.routes, write_on_get=smaller)
    assert any(p.startswith("/api/v1/team/series/{series_id}/state reaches writers") for p in problems)

    # a scratch GET whose handler calls a helper that commits, unclassified
    src = tmp_path / "zz_writer_mod.py"
    src.write_text(textwrap.dedent('''
        async def zz_writer_helper(db):
            await db.execute(text("SELECT 1"))
            await db.commit()

        async def zz_reader_handler(db):
            await zz_writer_helper(db)
            return {}
    '''), encoding="utf-8")
    index = dict(M._binding_index())
    index["zz_writer_mod"] = M._index_module(src)

    async def zz_reader_handler():
        return {}
    app = FastAPI()
    app.router.add_api_route("/api/v1/zz/reader", zz_reader_handler, methods=["GET"])
    problems, flagged = check_write_on_get(
        app.routes, index=index, seeds_of=lambda r: [("zz_writer_mod", "zz_reader_handler")])
    assert flagged == {"/api/v1/zz/reader": {"zz_writer_helper": {"commit"}}}
    assert problems == ["/api/v1/zz/reader reaches writers ['zz_writer_helper'] and is neither "
                        "WRITE_ON_GET nor reviewed"]

    # the same route classified WRITE_ON_GET is accepted
    problems, _ = check_write_on_get(
        app.routes, write_on_get={"/api/v1/zz/reader": "commits"}, index=index,
        seeds_of=lambda r: [("zz_writer_mod", "zz_reader_handler")])
    assert problems == []

    # A session reach SESSION_REVIEWED records under the route's own class is
    # what keeps a writer route out of WRITE_ON_GET, and only while it names
    # that class: every entry that clears such a route, removed or given a
    # wrong class, leaves the route flagged again.
    _, flagged = check_write_on_get(main.app.routes)
    exempt = {SESSION_STAMP, "_PC_TRADE_CLAIM_SQL", "_PC_TRADE_MOVE_SQL"}
    cleared = sorted(p for p in SESSION_REVIEWED if set(flagged.get(p, ())) - exempt)
    assert cleared, "no session review entry clears a writer route; nothing to control"
    for path in cleared:
        removed = {k: v for k, v in SESSION_REVIEWED.items() if k != path}
        wrong = dict(SESSION_REVIEWED)
        wrong[path] = (read_gate.C_PROBE, SESSION_REVIEWED[path][1])
        for table in (removed, wrong):
            problems, _ = check_write_on_get(main.app.routes, session_reviewed=table)
            assert f"{path} is session-reached and a writer but not WRITE_ON_GET" in problems, (
                path, problems)


@pytest.mark.parametrize("source,expected", [
    ("async def f(db):\n    await db.commit()\n", {"commit"}),
    ("def f(seen):\n    seen.add(1)\n", set()),
    ("def f(db):\n    db.add(Player(id=1))\n", {"orm:add"}),
    ("def f(db):\n    return db.execute(text('SELECT 1 FROM x FOR UPDATE'))\n", set()),
    ("X = 'UPDATE players SET a = 1'\n", {"sql"}),
    ("X = 'SELECT 1 FROM t FOR NO KEY UPDATE OF p SKIP LOCKED'\n", set()),
    ("def f(db):\n    return db.execute(pg_insert(T).values(a=1))\n", {"core:pg_insert"}),
])
def test_write_markers_shapes(source, expected):
    assert write_markers(source) == expected


# -- reads that never write ---------------------------------------------------
#
# The boards, the histories, the card tables, the comparisons and the
# achievement lists. An entry in WRITE_ON_GET or a new writer in WRITE_REVIEWED
# does not clear one of these: a write belongs in another route.
READS_ONLY = frozenset("/api/v1/" + t for t in (
    "leaderboard", "ffa/leaderboard", "ovt/leaderboard", "team/leaderboard",
    "records", "rank-tiers",
    "cards", "cards/top-pickers", "cards/pickers-summary", "cards/leaders-summary",
    "compare/nemesis", "compare/player-nemesis",
    "achievements/definitions", "achievements/{steam_id}", "achievements/{key}/earners",
    "players/{steam_id}/matches", "players/{steam_id}/matches/summary",
    "players/{steam_id}/rating-history", "players/{steam_id}/ffa-history",
    "players/{steam_id}/ovt-history", "players/{steam_id}/team-history",
    "players/{steam_id}/similar", "players/{steam_id}/vs/{opponent_steam_id}/top-cards",
    "team/players/{steam_id}/team-stats", "team/players/{steam_id}/team-matches",
    "series/recent", "series/recent-multimode", "ffa/recent", "ovt/recent",
    "team/all-series-paged", "team/series/recent",
    "players/{steam_id}", "presence/online", "chat/recent",
    "ffa/lobbies", "ovt/lobbies", "team/lobbies"))
# every GET under these is one of them
READS_ONLY_FAMILIES = ("/api/v1/cards/", "/api/v1/compare/", "/api/v1/achievements/")


def check_reads_only(routes, flagged, wanted=READS_ONLY):
    """What is wrong with the routes that may only read: gone, not listed, or
    reaching a writer."""
    paths = {r.path for r in _get_routes(routes)}
    problems = [f"{p} is no GET route" for p in sorted(wanted - paths)]
    problems += [f"{p} is not listed" for p in sorted(paths - wanted)
                 if p.startswith(READS_ONLY_FAMILIES)]
    for p in sorted(wanted & paths):
        writers = set(flagged.get(p, ()))
        if writers:
            problems.append(f"{p} reaches {sorted(writers)}")
    return problems


def test_reads_only():
    _, flagged = check_write_on_get(main.app.routes)
    assert check_reads_only(main.app.routes, flagged) == []
    # controls: a route that writes, one that is gone, one that nobody listed
    state = "/api/v1/team/series/{series_id}/state"
    found = check_reads_only(main.app.routes, flagged, READS_ONLY | {state, "/api/v1/zz"})
    assert found[0] == "/api/v1/zz is no GET route"
    assert len(found) == 2 and found[1].startswith(state + " reaches [")
    assert check_reads_only(main.app.routes, flagged, READS_ONLY - {"/api/v1/cards/top-pickers"}) == [
        "/api/v1/cards/top-pickers is not listed"]


@pytest.mark.parametrize("may_write", [False, True])
def test_the_podium_sync_writes_nothing_where_it_may_not(monkeypatch, may_write):
    import database
    opened = []

    class Stop(Exception):
        pass

    def session():
        opened.append(1)
        raise Stop()
    monkeypatch.setattr(database, "async_session", session)
    monkeypatch.setattr(main, "IS_REPLICA", not may_write)
    asyncio.run(main._sync_podium_holders("title_podium", ["00000000-0000-0000-0000-000000000001"]))
    assert opened == ([1] if may_write else [])


# -- requirement 5: the design's 30 PLAYER templates, reconciled --------------
#
# Design section 3.2 named 30 trunk GET templates PLAYER (every GET whose
# handler reaches a player-session primitive). Each is mapped here to the
# class it holds. 18 are PLAYER. The other 12 are WRITE_ON_GET: each is both
# session-reached and a writer, and requirement 3 classes such a route
# WRITE_ON_GET, where the gate takes no action in any stage and the handler's
# own session requirement stands exactly as on trunk (each one's write is
# named in read_gate.WRITE_ON_GET). No other superseding class is used.

C_PLAYER, C_WOG = read_gate.C_PLAYER, read_gate.C_WRITE_ON_GET
DESIGN_PLAYER_30 = {
    "/api/v1/h2h/{steam_id}/{opponent_steam_id}": C_PLAYER,
    "/api/v1/presence/ping": C_WOG,
    "/api/v1/queue/poll/{steam_id}": C_WOG,
    "/api/v1/pc/packs/result": C_WOG,
    "/api/v1/pc/packs": C_PLAYER,
    "/api/v1/pc/me": C_PLAYER,
    "/api/v1/pc/collection": C_PLAYER,
    "/api/v1/pc/card": C_PLAYER,
    "/api/v1/pc/trades": C_PLAYER,
    "/api/v1/music/ratings/mine": C_WOG,
    "/api/v1/artist/{steam_id}/items": C_PLAYER,
    "/api/v1/artist/{steam_id}/sales": C_PLAYER,
    "/api/v1/artist/my-submissions": C_PLAYER,
    "/api/v1/artist/cosmetic-preview": C_PLAYER,
    "/api/v1/team/queue/poll/{steam_id}": C_WOG,
    "/api/v1/ovt/queue/poll/{steam_id}": C_WOG,
    "/api/v1/team/lobby/state": C_WOG,
    "/api/v1/team/lobby/resolve": C_WOG,
    "/api/v1/ovt/lobby/state": C_WOG,
    "/api/v1/ovt/lobby/resolve": C_WOG,
    "/api/v1/ffa/queue/poll/{steam_id}": C_WOG,
    "/api/v1/broadcast/target": C_WOG,
    "/api/v1/broadcast/report-status": C_PLAYER,
    "/api/v1/report": C_PLAYER,
    "/api/v1/mail/inbox": C_PLAYER,
    "/api/v1/mail/sent": C_PLAYER,
    "/api/v1/mail/status": C_PLAYER,
    "/api/v1/mail/blocks": C_PLAYER,
    "/api/v1/mail/settings": C_PLAYER,
    "/api/v1/mail/{message_id}": C_PLAYER,
}

# The stage 2 match hold (the RJ server lane, 2026-10-28) added three GET
# routes after the design's 30, each read under the session the handler
# requires: by-room and {hold_id}/state answer the caller's own hold row and
# are PLAYER (their one writer, the session check's arming stamp, is reviewed
# in read_gate.WRITE_REVIEWED); mine records the offered attempt row and
# offered_at on the caller's live hold, committed before the answer, so it is
# WRITE_ON_GET like the design's 12. They are reconciled here beside the
# design's rows, so the live PLAYER set is still exactly the mapped PLAYER
# rows and nothing else.
STAGE2_HOLD_PLAYER = {
    "/api/v1/match/hold/by-room": C_PLAYER,
    "/api/v1/match/hold/mine": C_WOG,
    "/api/v1/match/hold/{hold_id}/state": C_PLAYER,
}
# Lobby invites (ask 6, migration 416's change, 2026-11-15) added one GET
# route after the hold's three: /api/v1/invites/pending answers the caller's
# own pending invites, read under the session the handler requires
# (_mail_caller), so it is PLAYER like mail/status. It is not in
# read_gate.WRITE_ON_GET or read_gate.WRITE_REVIEWED, so
# test_write_on_get_inventory passing says the inventory finds no writer for
# it. It is reconciled here beside the design's rows and the hold's, so the
# live PLAYER set is still exactly the mapped PLAYER rows.
ASK6_INVITES_PLAYER = {
    "/api/v1/invites/pending": C_PLAYER,
}
# Ask 14 (the player report form, 2026-11-09) added one GET route after
# those: /api/v1/player-reports/games answers the caller's own finished games
# of the last 14 days under the verified session its handler requires
# (player_reports._player_gate) and writes nothing, so it is PLAYER. It is
# reconciled here beside the design's rows and the stage 2 hold's, so the
# live PLAYER set is still exactly the mapped PLAYER rows and nothing else.
ASK14_REPORT_PLAYER = {
    "/api/v1/player-reports/games": C_PLAYER,
}
DESIGN_PLAYER = {**DESIGN_PLAYER_30, **STAGE2_HOLD_PLAYER, **ASK6_INVITES_PLAYER, **ASK14_REPORT_PLAYER}


def check_design_player_mapping(routes, mapping=None, player=None, write_on_get=None) -> list[str]:
    """Every problem with the template reconciliation: a count other than
    the design's 30 plus the stage 2 hold's 3, the lobby invites' 1 and ask 14's 1,
    a template that is not a live GET, a class other than the mapping
    says, a superseding class other than WRITE_ON_GET or one without its
    written reason, a superseded template that is not both session-reached
    and a writer, and a PLAYER class that differs from the mapping's PLAYER
    rows (a route gained or lost outside the design's list)."""
    mapping = DESIGN_PLAYER if mapping is None else mapping
    player = read_gate.PLAYER if player is None else player
    write_on_get = read_gate.WRITE_ON_GET if write_on_get is None else write_on_get
    problems = []
    if len(mapping) != 30 + len(STAGE2_HOLD_PLAYER) + len(ASK6_INVITES_PLAYER) + len(ASK14_REPORT_PLAYER):
        problems.append(f"the design named 30 templates, the stage 2 hold added "
                        f"{len(STAGE2_HOLD_PLAYER)}, the lobby invites added "
                        f"{len(ASK6_INVITES_PLAYER)} and ask 14 added {len(ASK14_REPORT_PLAYER)}; "
                        f"the mapping has {len(mapping)}")
    by_path = {r.path: r for r in _get_routes(routes)}

    def cls_of(t):
        if t in write_on_get:
            return C_WOG
        if t in player:
            return C_PLAYER
        c = read_gate.route_class(t)
        return read_gate.C_PUBLIC if c == C_PLAYER else c   # PLAYER only through `player`

    for t, want in mapping.items():
        if t not in by_path:
            problems.append(f"{t} is not a GET route of the app")
            continue
        got = cls_of(t)
        if got != want:
            problems.append(f"{t} is {got}; the mapping says {want}")
        if want not in (C_PLAYER, C_WOG):
            problems.append(f"{t} maps to {want}, which no requirement justifies")
        if want == C_WOG:
            if not str(write_on_get.get(t, "")).strip():
                problems.append(f"{t} is superseded by WRITE_ON_GET without a written reason")
            seeds = [M._binding_key(by_path[t].endpoint)]
            if not set(M._reached(seeds)) & SESSION_PRIMITIVES:
                problems.append(f"{t} is superseded but does not reach a session primitive")
            if not writers_reached(seeds):
                problems.append(f"{t} is superseded but reaches no writer")
    live_player = {p for p in by_path if cls_of(p) == C_PLAYER}
    mapped_player = {t for t, c in mapping.items() if c == C_PLAYER}
    for t in sorted(live_player - mapped_player):
        problems.append(f"{t} is PLAYER but not one of the mapped PLAYER rows "
                        f"(the design's 30, the stage 2 hold's 3, the lobby invites' 1 and ask 14's 1)")
    for t in sorted(mapped_player - live_player):
        problems.append(f"{t} is one of the mapped PLAYER rows but is not PLAYER")
    return problems


def test_design_player_30_mapping():
    assert check_design_player_mapping(main.app.routes) == []
    counts = {}
    for c in DESIGN_PLAYER_30.values():
        counts[c] = counts.get(c, 0) + 1
    assert counts == {C_PLAYER: 18, C_WOG: 12}, counts
    assert len(STAGE2_HOLD_PLAYER) == 3
    assert sorted(STAGE2_HOLD_PLAYER.values()) == sorted([C_PLAYER, C_PLAYER, C_WOG])
    assert not set(STAGE2_HOLD_PLAYER) & set(DESIGN_PLAYER_30)
    assert ASK6_INVITES_PLAYER == {"/api/v1/invites/pending": C_PLAYER}
    assert not set(ASK6_INVITES_PLAYER) & (set(DESIGN_PLAYER_30) | set(STAGE2_HOLD_PLAYER))
    assert ASK14_REPORT_PLAYER == {"/api/v1/player-reports/games": C_PLAYER}
    assert not set(ASK14_REPORT_PLAYER) & (set(DESIGN_PLAYER_30) | set(STAGE2_HOLD_PLAYER))
    assert set(read_gate.PLAYER) == {t for t, c in DESIGN_PLAYER.items() if c == C_PLAYER}


def test_design_player_30_controls():
    """The checker reports: a template mapped to the wrong class, a mapping
    one row short, a PLAYER class that gained a route, one that lost a route, and a
    superseding class no requirement justifies."""
    wrong = dict(DESIGN_PLAYER, **{"/api/v1/mail/sent": C_WOG})
    assert any("/api/v1/mail/sent is PLAYER; the mapping says WRITE_ON_GET" in p
               for p in check_design_player_mapping(main.app.routes, mapping=wrong))
    short = dict(DESIGN_PLAYER)
    short.pop("/api/v1/report")
    assert any("the mapping has %d" % (len(DESIGN_PLAYER) - 1) in p
               for p in check_design_player_mapping(main.app.routes, mapping=short))
    gained = set(read_gate.PLAYER) | {"/api/v1/leaderboard"}
    assert any("/api/v1/leaderboard is PLAYER but not one of the mapped PLAYER rows" in p
               for p in check_design_player_mapping(main.app.routes, player=gained))
    lost = set(read_gate.PLAYER) - {"/api/v1/mail/settings"}
    assert any("/api/v1/mail/settings is one of the mapped PLAYER rows but is not PLAYER" in p
               for p in check_design_player_mapping(main.app.routes, player=lost))
    odd = dict(DESIGN_PLAYER, **{"/api/v1/report": read_gate.C_PUBLIC})
    assert any("which no requirement justifies" in p
               for p in check_design_player_mapping(main.app.routes, mapping=odd))
