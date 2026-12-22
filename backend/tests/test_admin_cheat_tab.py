"""The mod's Cheats tab door (admin_cheat_tab.py), no database.

Every request goes through the api's own app (main.app, its whole middleware
chain) with the session dependency pointed at a recording stand-in. The real
gate (main._require_admin, main._verify_admin_hmac) runs under a test secret;
only the roster and ban reads are stood in for. The page's build functions are
stood in for by recorders that return a made-up body, so a test sees exactly
what the door hands them and what it answers.

  * an admin with the read's own signature gets the builder's body unchanged,
    and the builder gets the arguments the page read parses from the same query;
  * a missing signature, another action's signature, another target's
    signature: 403 "Bad admin signature", no builder called, no audit row;
  * a steam id off the roster with a valid signature: 403 "Not an admin", no
    builder called, no audit row;
  * the game and player reads write one admin_actions row, actor the verified
    admin, before the build; the row holds neither the signature nor the signer
    as an asked parameter.
The body the real builders answer, tab against page, is test_admin_cheat_tab_db.py.
"""

import asyncio
import hashlib
import hmac
import json

import pytest

import admin_cheat_game as gm
import admin_cheat_page as cp
import admin_cheat_play as pl
import admin_cheat_tab as tab
import database
import main
import read_gate

SECRET = "made-up-tab-secret"
ADMIN, OTHER = "1000000000009401", "1000000000009402"
STEAM_T = "1000000000009411"
GAME_T = "0123456789abcdef0123456789abcdef"

# path, action word, target param, query beside the signature (TAB-CONTRACT.md, written out here)
READS = {
    "overview": ("/api/v1/admin/cheat-tab/overview", "cheat_tab_overview", None, {"days": "7"}),
    "cheats": ("/api/v1/admin/cheat-tab/cheats", "cheat_tab_cheats", None, {"days": "30"}),
    "findings": ("/api/v1/admin/cheat-tab/findings", "cheat_tab_findings", None,
                 {"days": "7", "cheat": cp.CHEAT_KEYS[0], "before": "900", "limit": "25"}),
    "players": ("/api/v1/admin/cheat-tab/players", "cheat_tab_players", None, {"days": "1", "limit": "10"}),
    "player": ("/api/v1/admin/cheat-tab/player", "cheat_tab_player", "steam_id",
               {"steam_id": STEAM_T, "days": "30"}),
    "game": ("/api/v1/admin/cheat-tab/game", "cheat_tab_game", "match_id", {"match_id": GAME_T}),
    "play": ("/api/v1/admin/cheat-tab/play", "cheat_tab_play", "steam_id",
             {"steam_id": STEAM_T, "days": "30"}),
}
NAMES = list(READS)
REAL_PLAYERS = cp.build_players          # the one build function that parses its own query


def _sig(steam, action, target):
    return hmac.new(SECRET.encode(), f"admin:{steam}:{action}:{target}".encode(), hashlib.sha256).hexdigest()


def _own_sig(read, steam=ADMIN):
    _p, action, tp, q = READS[read]
    return _sig(steam, action, q[tp] if tp else "")


class _Db:
    """Records every statement with its parameters; answers nothing."""

    def __init__(self):
        self.seen = []
        self.info = {}

    async def execute(self, stmt, params=None):
        self.seen.append((str(stmt), params))

    async def rollback(self):
        self.seen.append(("ROLLBACK", None))

    async def commit(self):
        self.seen.append(("COMMIT", None))

    def inserts(self):
        return [p for s, p in self.seen if "INSERT INTO admin_actions" in s]


@pytest.fixture
def door(monkeypatch):
    db = _Db()
    built = []

    async def _get_db():
        yield db

    async def roster(d, sid):
        return sid == ADMIN

    async def banned(d, sid):
        return None

    def recorder(read):
        async def build(*a, **k):
            await db.execute("BUILD " + read)           # the builder's first statement
            built.append((read, a, k, len(db.inserts())))
            return {"made_up": read, "nested": {"n": [1, 2, 3]}}
        return build

    async def with_play(d, body):               # the made-up body names no game to add the play of
        return body

    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", SECRET)
    monkeypatch.setattr(main, "_is_admin_roster", roster)
    monkeypatch.setattr(main, "_is_banned", banned)
    monkeypatch.setitem(main.app.dependency_overrides, database.get_db, _get_db)
    for read in NAMES:
        monkeypatch.setattr(pl if read == "play" else cp, "build_" + read, recorder(read))
    monkeypatch.setattr(gm, "cgp_with_play", with_play)
    return db, built


def _call(read, steam=ADMIN, signature="own", **extra):
    import httpx
    path, action, tp, q = READS[read]
    params = dict(q, admin_steam_id=steam, **extra)
    if signature == "own":                      # signed over the target the request sends
        signature = _sig(steam, action, params[tp] if tp else "")
    if signature is not None:
        params["hmac_signature"] = signature

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
            return await c.get(path, params=params, headers={"X-Mod-Version": main.LATEST_MOD_VERSION})
    r = asyncio.run(go())
    return r.status_code, r.json(), r


@pytest.mark.parametrize("read", NAMES)
def test_an_admin_with_the_reads_own_signature_gets_the_builders_body_unchanged(door, read):
    db, built = door
    st, body, r = _call(read)
    assert st == 200, body
    assert body == {"made_up": read, "nested": {"n": [1, 2, 3]}}
    assert r.content == json.dumps(body, separators=(",", ":")).encode()
    assert [b[0] for b in built] == [read]
    assert r.headers.get("Cache-Control") == "no-store"


def test_the_body_about_a_2v2_or_ffa_game_goes_out_without_play(door, monkeypatch):
    """The play of a game is asked for a 1v1 body alone; a body with `team_game` goes out as it was built."""
    async def with_play(_db, body):
        return dict(body, play="made-up")
    monkeypatch.setattr(gm, "cgp_with_play", with_play)
    for made, want in (({"game": {"match_id": "g1"}}, {"game": {"match_id": "g1"}, "play": "made-up"}),
                       ({"game": {"match_id": None}, "team_game": {}}, {"game": {"match_id": None}, "team_game": {}})):
        async def build(*_a, _made=made, **_k):
            return _made
        monkeypatch.setattr(cp, "build_game", build)
        st, body, _r = _call("game")
        assert (st, body) == (200, want)


def _page_args(read, query):
    """What the page read's own parsing gives for the same query, the
    player named `id` as the page names it."""
    from starlette.requests import Request
    from urllib.parse import urlencode
    q = {("id" if k == "steam_id" else k): v for k, v in query.items()}
    return cp.cp_args(Request({"type": "http", "query_string": urlencode(q).encode()}), read)[0]


@pytest.mark.parametrize("read", ["findings", "player", "game"])
def test_the_builder_gets_the_arguments_the_page_read_parses_from_the_same_query(door, read):
    db, built = door
    st, body, _r = _call(read)
    assert st == 200, body
    (_n, a, k, _ins), = built
    assert k["args"] == _page_args(read, READS[read][3])
    expected = {"findings": {"days": 7, "limit": 25, "before": 900, "cheat": cp.CHEAT_KEYS[0]},
                "player": {"id": STEAM_T, "days": 30}, "game": {"match_id": GAME_T}}[read]
    assert {x: k["args"][x] for x in expected} == expected
    if read != "findings":
        assert a[2] == ADMIN                    # the actor handed to the builder: the verified admin


def test_the_play_builder_gets_the_arguments_the_player_read_parses(door):
    db, built = door
    st, body, _r = _call("play")
    assert st == 200, body
    (_n, a, _k, _ins), = built
    assert a[1] == _page_args("player", READS["play"][3]) == {"id": STEAM_T, "days": 30}


def test_the_window_reads_parse_their_query_as_the_page_does(door):
    db, built = door
    assert _call("cheats")[0] == 200 and built[-1][1][1] == 30
    st, _b, _r = _call("players")
    view = built[-1][1][1]
    assert st == 200 and (cp._days(view, 30), cp._int_arg(view, "limit", 0, 1, 100)) == (1, 10)
    assert "hmac_signature" not in view.query_params and "admin_steam_id" not in view.query_params
    st, body, _r = _call("overview", days="0")
    assert (st, body["detail"]) == (400, "bad_argument (days)")


@pytest.mark.parametrize("read", ["overview", "cheats", "findings", "players", "player", "play"])
def test_rt_1_a_window_is_1_7_or_30_days_on_every_read_that_takes_one(door, monkeypatch, read):
    db, built = door
    for days in ("1", "7", "30"):
        assert _call(read, days=days)[0] == 200, days
    del built[:]
    if read == "players":
        monkeypatch.setattr(cp, "build_players", REAL_PLAYERS)
    for days in ("0", "2", "14", "31", "90", "365", "x"):
        st, body, r = _call(read, days=days)
        assert (st, body) == (400, {"detail": "bad_argument (days)"}), (days, st, body)
        assert r.headers.get("Cache-Control") == "no-store" and built == []


@pytest.mark.parametrize("read", ["findings", "players"])
def test_rt_2_a_list_length_is_1_to_100_on_every_read_that_takes_one(door, monkeypatch, read):
    db, built = door
    for limit in ("1", "100"):
        assert _call(read, limit=limit)[0] == 200, limit
    del built[:]
    if read == "players":
        monkeypatch.setattr(cp, "build_players", REAL_PLAYERS)
    for limit in ("0", "101", "200", "x"):
        st, body, _r = _call(read, limit=limit)
        assert (st, body) == (400, {"detail": "bad_argument (limit)"}), (limit, st, body)
        assert built == []


DAY_READS = ["overview", "cheats", "findings", "players", "player", "play"]


@pytest.mark.parametrize("read", DAY_READS)
@pytest.mark.parametrize("minutes", ["-720", "-480", "0", "330", "840"])
def test_a_read_with_days_is_built_in_the_clock_its_reader_asks_for(door, read, minutes):
    db, built = door
    assert _call(read, utc_offset_min=minutes)[0] == 200
    now = built[-1][2]["now"]
    assert cp.cp_offset(now) == int(minutes) and abs((cp._cp_now() - now).total_seconds()) < 60


@pytest.mark.parametrize("read", DAY_READS)
def test_a_read_without_an_offset_is_built_as_before(door, read):
    db, built = door
    assert _call(read)[0] == _call(read, utc_offset_min="")[0] == 200
    assert [k for b in built for k in b[2] if k == "now"] == []


@pytest.mark.parametrize("read", DAY_READS)
@pytest.mark.parametrize("raw", ["-721", "841", "1000", "60.0", "+60", "--5", "-", "x"])
def test_an_offset_no_clock_has_is_400_and_builds_nothing(door, read, raw):
    db, built = door
    st, body, r = _call(read, utc_offset_min=raw)
    assert (st, body, built) == (400, {"detail": "bad_argument (utc_offset_min)"}, [])
    assert r.headers.get("Cache-Control") == "no-store"


def _unnamed(read):
    """The read asked without `admin_steam_id`, its one required parameter."""
    import httpx

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
            return await c.get(READS[read][0], params=READS[read][3],
                               headers={"X-Mod-Version": main.LATEST_MOD_VERSION})
    return asyncio.run(go())


@pytest.mark.parametrize("read", NAMES)
def test_rt_4_the_answer_to_a_missing_parameter_is_no_store_too(door, read):
    db, built = door
    r = _unnamed(read)
    assert r.status_code == 422 and r.headers.get("Cache-Control") == "no-store", (r.status_code, dict(r.headers))
    (d,) = r.json()["detail"]                     # the framework's own body, unchanged
    assert (d["type"], d["loc"], d["msg"]) == ("missing", ["query", "admin_steam_id"], "Field required")
    assert built == [] and db.inserts() == []


def test_rt_4_the_body_is_the_one_the_apps_own_handler_makes(door, monkeypatch):
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    async def own(request, exc):
        return JSONResponse({"made_up": len(exc.errors())}, status_code=422, headers={"X-Made-Up": "1"})
    monkeypatch.setitem(main.app.exception_handlers, RequestValidationError, own)
    r = _unnamed("game")
    assert (r.status_code, r.json(), r.headers.get("X-Made-Up")) == (422, {"made_up": 1}, "1")
    assert r.headers.get("Cache-Control") == "no-store"


def _refused(db, built, st, body, detail):
    problems = []
    if (st, body.get("detail")) != (403, detail):
        problems.append(f"answered {st} {body}")
    if built:
        problems.append(f"built {built}")
    if db.inserts():
        problems.append(f"audit rows {len(db.inserts())}")
    return problems


@pytest.mark.parametrize("read", NAMES)
def test_a_missing_or_wrong_signature_is_403_and_nothing_is_read_or_written(door, read):
    db, built = door
    _p, action, tp, q = READS[read]
    target = q[tp] if tp else ""
    cases = [None, "", _sig(ADMIN, "list_flagged", target), _sig(ADMIN, action, target + "1"),
             _sig(OTHER, action, target)]
    for sig in cases:
        st, body, _r = _call(read, signature=sig)
        assert _refused(db, built, st, body, "Bad admin signature") == [], sig


@pytest.mark.parametrize("read", NAMES)
def test_a_steam_id_off_the_roster_is_403_with_its_own_valid_signature(door, read):
    db, built = door
    st, body, _r = _call(read, steam=OTHER)
    assert _refused(db, built, st, body, "Not an admin") == []


@pytest.mark.parametrize("read", ["player", "game", "findings", "play"])
def test_a_target_read_writes_one_audit_row_by_the_admin_before_the_build(door, read):
    db, built = door
    st, body, _r = _call(read, **({"player": STEAM_T} if read == "findings" else {}))
    assert st == 200, body
    (row,) = db.inserts()
    assert row["admin"] == ADMIN and row["action"] == "cheat_tab_read"
    details = json.loads(row["details"])
    assert details["shape"] == read
    assert "hmac_signature" not in details["asked"] and "admin_steam_id" not in details["asked"]
    assert (row["t_steam"], row["t_match"]) == ((STEAM_T, None) if read != "game" else
                                                (None, "01234567-89ab-cdef-0123-456789abcdef"))
    # rt T8: the row is COMMITTED before the builder's first statement, and before the snapshot it reads in
    log = [s for s, _p in db.seen]
    at = [next(i for i, s in enumerate(log) if want in s) for want in (
        "INSERT INTO admin_actions", "COMMIT", "SET TRANSACTION ISOLATION LEVEL", "BUILD " + read)]
    assert at == sorted(at) and log.count("COMMIT") == 1, (at, log)
    assert built[0][3] == 1


def test_findings_without_a_player_filter_name_no_target_and_write_no_row_control(door):
    db, built = door
    assert _call("findings")[0] == 200 and db.inserts() == [] and len(built) == 1


@pytest.mark.parametrize("read", ["overview", "cheats", "players"])
def test_a_read_of_no_target_writes_no_row(door, read):
    db, built = door
    assert _call(read)[0] == 200 and db.inserts() == [] and len(built) == 1


def test_a_refused_player_argument_leaves_its_row_and_is_400_before_the_build(door):
    db, built = door
    st, body, _r = _call("player", steam_id="12x")
    assert (st, body["detail"]) == (400, "bad_argument (id)")
    assert built == [] and len(db.inserts()) == 1


@pytest.mark.parametrize("read", NAMES)
def test_each_route_declares_the_signature_and_is_in_the_admin_signed_class(read):
    path = READS[read][0]
    (route,) = [r for r in main.app.routes if getattr(r, "path", None) == path]
    names = {p.name for p in route.dependant.query_params}
    assert {"admin_steam_id", "hmac_signature"} <= names
    assert route.methods == {"GET"}
    assert read_gate.route_class(path) == read_gate.C_ADMIN_SIGNED
