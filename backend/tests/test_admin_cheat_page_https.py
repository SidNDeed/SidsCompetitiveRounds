"""The cheat page answers only over https (ORDER-4, K9).

- Each of the six reads answers 400 {"detail": "cheat_page_https"} unless the request is proven to have come over
  https (X-Forwarded-Proto "https" without regard to case, or the request's own scheme "https"), and decides it
  BEFORE the token: no statement about the token's account runs, no audit row is written, no read is reached.
- GET /admin/cheats redirects (307, no-store) to the CONFIGURED https base when X-Forwarded-Proto is present and is
  not "https"; otherwise it serves the page. It never answers a 4xx and never builds an address from the request.
- The page module's check agrees with main._require_https on every header state below.

No database and no app import: requests are real Starlette requests built from a scope; the account lookup, the
roster lookup, the audit insert and each read's builder are recorders. Expected values are written here."""
import asyncio
import os
import re

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import admin_cheat_page as cp
import admin_cheat_page_html as html

SECRET = "made-up-internal-key-for-tests"
ACCOUNT = "00000000-0000-4000-8000-0000000000aa"
STEAM = "76561198040410653"          # Sid's own test account
PAGE_BASE = "https://page.example.invalid"

# read name -> (handler, builder name the handler calls after page_actor)
READS = {
    "overview": ("cheat_page_overview", "build_overview"),
    "cheats": ("cheat_page_cheats", "build_cheats"),
    "findings": ("cheat_page_findings", "build_findings"),
    "game": ("cheat_page_game", "build_game"),
    "player": ("cheat_page_player", "build_player"),
    "players": ("cheat_page_players", "build_players"),
}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", SECRET)
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", PAGE_BASE)


def _req(path, proto=None, token=None, scheme="http", host=None, query=b""):
    headers = []
    if proto is not None:
        headers.append((b"x-forwarded-proto", proto.encode("latin-1")))
    if token is not None:
        headers.append((b"x-cheat-page-token", token.encode("latin-1")))
    if host is not None:
        headers.append((b"host", host.encode("latin-1")))
    return Request({"type": "http", "method": "GET", "path": path, "headers": headers, "query_string": query,
                    "scheme": scheme, "server": ("testserver", 80)})


# the query that names the one target of the game and player reads (page_actor writes their audit row)
TARGET_QUERY = {"game": b"match_id=1b2c3d4e000040008000000000000001", "player": b"id=" + STEAM.encode()}


def _token():
    return cp.mint_token(ACCOUNT, STEAM, "123456789", 1)[0]


def _recorders(monkeypatch):
    log = []

    async def account_live(db, a, s, d=None):
        log.append("account")
        return True

    async def roster(db, s):
        log.append("roster")
        return True

    async def audit(db, actor, action, details, t_steam=None, t_match=None):
        log.append("audit")

    async def snapshot(db):
        log.append("snapshot")

    monkeypatch.setattr(cp, "_account_live", account_live)
    monkeypatch.setattr(cp._ae, "admin_roster_has", roster)
    monkeypatch.setattr(cp, "audit", audit)
    monkeypatch.setattr(cp, "begin_snapshot", snapshot)
    for name, (_handler, builder) in READS.items():
        def make(name):
            async def build(db, *args, **kw):
                actor = args[1] if len(args) > 1 else None
                log.append(("read", name, actor))
                return {"read": name}
            return build
        monkeypatch.setattr(cp, builder, make(name))
    return log


def _call(name, req):
    handler = getattr(cp, READS[name][0])
    return asyncio.run(handler(req, db=None))


def _expect_https_refusal(name, req, log):
    with pytest.raises(HTTPException) as e:
        _call(name, req)
    assert e.value.status_code == 400 and e.value.detail == "cheat_page_https", (e.value.status_code, e.value.detail)
    assert log == [], log           # no account statement, no roster statement, no read, no audit


# -- the six reads ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(READS))
@pytest.mark.parametrize("proto", ["http", None])
def test_a_read_not_over_https_is_400_with_a_valid_token_and_writes_nothing(monkeypatch, name, proto):
    log = _recorders(monkeypatch)
    _expect_https_refusal(name, _req("/api/v1/admin/cheat-page/" + name, proto=proto, token=_token()), log)


@pytest.mark.parametrize("name", sorted(READS))
@pytest.mark.parametrize("proto", ["https", "HTTPS"])
def test_a_read_over_https_with_a_valid_token_answers_as_before_control(monkeypatch, name, proto):
    log = _recorders(monkeypatch)
    out = _call(name, _req("/api/v1/admin/cheat-page/" + name, proto=proto, token=_token(),
                           query=TARGET_QUERY.get(name, b"")))
    assert out == {"read": name}
    actor = STEAM if name in ("game", "player") else None
    # page_actor (ORDER-5 law 2): the audit row of a read of one game or one player comes BEFORE the read,
    # then the snapshot opens, then the read
    want = ["account", "roster"] + (["audit"] if actor else []) + ["snapshot", ("read", name, actor)]
    assert log == want, log


@pytest.mark.parametrize("name", sorted(READS))
@pytest.mark.parametrize("token", ["bad", None])
def test_a_bad_or_absent_token_over_http_is_400_not_401(monkeypatch, name, token):
    log = _recorders(monkeypatch)
    tok = "cp1.made.up" if token == "bad" else None
    _expect_https_refusal(name, _req("/api/v1/admin/cheat-page/" + name, proto="http", token=tok), log)


def test_the_same_bad_token_over_https_is_401_control(monkeypatch):
    log = _recorders(monkeypatch)
    with pytest.raises(HTTPException) as e:
        _call("overview", _req("/api/v1/admin/cheat-page/overview", proto="https", token="cp1.made.up"))
    assert e.value.status_code == 401 and e.value.detail == "cheat_page_token"
    assert log == []


def test_the_request_scheme_https_without_the_header_is_proven(monkeypatch):
    log = _recorders(monkeypatch)
    assert _call("overview", _req("/api/v1/admin/cheat-page/overview", token=_token(), scheme="https")) \
        == {"read": "overview"}
    assert log == ["account", "roster", "snapshot", ("read", "overview", None)]


# -- the page path ---------------------------------------------------------------------------------------------

def _page(proto=None, host=None):
    return asyncio.run(cp.cheat_page_html(_req("/admin/cheats", proto=proto, host=host)))


def _is_page(r):
    assert r.status_code == 200, r.status_code
    assert r.body == html.CHEAT_PAGE_HTML.encode("utf-8")
    assert "location" not in r.headers


def test_the_page_path_over_plain_http_redirects_to_the_configured_https_base():
    r = _page("http")
    assert r.status_code == 307
    assert r.headers["location"] == "https://page.example.invalid/admin/cheats"
    assert r.headers["cache-control"] == "no-store"
    assert r.body == b""


def test_the_redirect_is_never_built_from_the_request(monkeypatch):
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", "https://page.example.invalid/")
    r = _page("http", host="other.example.invalid:9999")
    assert r.status_code == 307
    assert r.headers["location"] == "https://page.example.invalid/admin/cheats"


@pytest.mark.parametrize("proto", ["https", "HTTPS", None])
def test_the_page_path_serves_the_page_over_https_or_without_the_header(proto):
    _is_page(_page(proto))


def test_the_page_path_with_a_base_that_is_not_https_serves_the_page(monkeypatch):
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", "http://plain.example.invalid")
    _is_page(_page("http"))


# -- the same rule as main._require_https -----------------------------------------------------------------------

def _main_require_https():
    """main._require_https, compiled from main.py's own text (main is not imported here: 94,000 lines and a
    database module). The function's lines are taken from its `def` line to the next line at column 0."""
    path = os.path.join(os.path.dirname(os.path.abspath(cp.__file__)), "main.py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    m = re.search(r"^def _require_https\(request: Request\) -> None:\n(?:[ \t]+[^\n]*\n|\n)+", src, re.M)
    assert m, "main._require_https not found"
    assert src.count("def _require_https(") == 1
    ns = {"Request": Request, "HTTPException": HTTPException}
    exec(compile(m.group(0), path, "exec"), ns)
    return ns["_require_https"]


def _main_accepts(fn, req):
    try:
        fn(req)
    except HTTPException as e:
        assert e.status_code == 400
        return False
    return True


def test_the_page_check_and_main_require_https_agree():
    fn = _main_require_https()
    states = [(None, "http"), ("http", "http"), ("https", "http"), ("HTTPS", "http"), ("https ", "http"),
              (None, "https")]
    want = [False, False, True, True, False, True]
    got_main = [_main_accepts(fn, _req("/x", proto=p, scheme=s)) for p, s in states]
    got_page = [cp.cp_over_https(_req("/x", proto=p, scheme=s)) for p, s in states]
    assert got_main == want, got_main
    assert got_page == want, got_page
