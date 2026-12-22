"""The cheat reads called directly, for tests: the steps a read takes after its caller has verified
the admin (admin_cheat_page.page_read and page_read_audited take that admin's steam id as the actor),
then the read's build function, as the tab's door (admin_cheat_tab.py) calls them. No route, no app.

call() answers (status, body) as the tests read an answer: 200 and the body after FastAPI's encoder
and a JSON round trip; an HTTPException as its status and {"detail": detail}; a statement cut by the
reads' limits (admin_cheat_page.cp_query_cancelled) as 503 cheat_page_slow. Any other exception is raised.
"""
import json
from urllib.parse import urlencode

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from starlette.requests import Request

import admin_cheat_game as gm
import admin_cheat_page as cp
import admin_cheat_play as pl


def request(params=None):
    """A GET request whose query string holds `params` (None is sent empty, as httpx sends it)."""
    pairs = [(k, "" if v is None else v) for k, v in (params or {}).items()]
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": urlencode(pairs).encode(),
                    "headers": []})


async def answer_req(db, read, actor, req):
    """The body of `read` of the request `req` for `actor`, by the build function, after the read's own
    steps: the audit row of a read of one target (page_read_audited, from the parsed arguments it hands
    its builder), or the snapshot of a read of no target (page_read)."""
    if read in cp.CP_TARGETS:
        parsed = cp.cp_args(req, read)
        await cp.page_read_audited(req, db, read, actor, parsed)
        if read == "findings":
            return await cp.build_findings(db, req, args=parsed[0])
        if read == "game":
            body = await cp.build_game(db, req, actor, args=parsed[0])
            return body if "team_game" in body else await gm.cgp_with_play(db, body)
        if read == "play":
            return await pl.build_play(db, parsed[0])
        return await cp.build_player(db, req, actor, args=parsed[0])
    await cp.page_read(req, db, read, actor)
    if read == "overview":
        return await cp.build_overview(db)
    if read == "cheats":
        return await cp.build_cheats(db, cp._days(req, 30))
    if read == "players":
        return await cp.build_players(db, req)
    raise ValueError("unknown read %r" % (read,))


async def answer(db, read, actor, params=None):
    """answer_req for a request whose query string holds `params`."""
    return await answer_req(db, read, actor, request(params))


async def call(sm, read, actor, **params):
    """(status, body) of `read` for `actor` in a fresh session of the sessionmaker `sm`."""
    async with sm() as db:
        try:
            body = await answer(db, read, actor, params)
        except HTTPException as exc:
            return exc.status_code, {"detail": exc.detail}
        except Exception as exc:
            if cp.cp_query_cancelled(exc):
                return 503, {"detail": cp.CP_SLOW}
            raise
    return 200, json.loads(json.dumps(jsonable_encoder(body)))
