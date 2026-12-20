"""GET /admin/cheats serves the page module's string with its headers, and
the login link puts the token in the fragment only (the edge logs paths;
nothing secret may stand in one). No database, no app import."""
import asyncio

from starlette.requests import Request

import admin_cheat_page as cp
import admin_cheat_page_html as html


def test_page_route_serves_the_page_module_with_its_headers():
    # A request with no X-Forwarded-Proto (the page path's redirect is tested in test_admin_cheat_page_https.py).
    req = Request({"type": "http", "method": "GET", "path": cp.PAGE_PATH, "headers": [], "query_string": b"",
                   "scheme": "http", "server": ("testserver", 80)})
    r = asyncio.run(cp.cheat_page_html(req))
    assert r.body == html.CHEAT_PAGE_HTML.encode("utf-8")
    for k, v in html.CHEAT_PAGE_HEADERS.items():
        assert r.headers.get(k) == v, k
    assert r.media_type == "text/html"


def test_page_link_carries_the_token_in_the_fragment_only(monkeypatch):
    monkeypatch.delenv(cp.BASE_URL_ENV, raising=False)
    url = cp.page_url("cp1.abc.def")
    assert url == "https://competitive-rounds.duckdns.org:8444/admin/cheats#t=cp1.abc.def"
    path_and_query = url.split("#", 1)[0]
    assert "cp1." not in path_and_query and "?" not in path_and_query
    monkeypatch.setenv(cp.BASE_URL_ENV, "https://example.invalid/")
    assert cp.page_url("cp1.x.y") == "https://example.invalid/admin/cheats#t=cp1.x.y"
