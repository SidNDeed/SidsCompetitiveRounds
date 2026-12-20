"""The server door of the mod's in-game Cheats tab (Admin group of the mod's
menu): six admin GET reads under /api/v1/admin/cheat-tab/, each answering
the body the matching cheat page read (admin_cheat_page.py) builds, unchanged.

What each read requires, in this order:
  1. the cheat page reads' statement and lock time limits for the open
     transaction (admin_cheat_page.cp_limits);
  2. main._require_admin, the gate of GET /api/v1/admin/flagged-matches:
     `admin_steam_id` on the admin roster and under no active ban (403
     "Not an admin"), then `hmac_signature` equal to the admin HMAC over
     `admin:{admin_steam_id}:{action}:{target}` (403 "Bad admin signature").
     The action words and targets are CT_ACTIONS and CT_TARGET_PARAM below; a
     read of no target signs the empty target;
  3. the page read's own steps after its token door, by the page's own
     functions: for the game read, the player read and the findings read with
     a player filter (admin_cheat_page.CP_TARGETS) the admin_actions audit row
     (page_audit), committed before any row of the target is read, its actor
     the verified admin; the read's 400 when its parsing refused an argument;
     the read's snapshot (begin_snapshot); the read's build function.
No page token and no https rule: the caller is the mod, which signs as every
admin GET of the mod does. The tab's player read names the player `steam_id`
where the page's read names it `id` (_ct_page_view); every other argument has
the page's name, bounds and default.
"""

from __future__ import annotations

# Every module-level name is this module's own (a _ct / Ct / CT alias), as in
# admin_cheat_page.py: the route gate folds each import line that binds a name
# a route reaches into that route's fingerprint, so a shared name here would
# move every route's fingerprint.
from urllib.parse import urlencode as _ct_urlencode

from fastapi import APIRouter as _CtAPIRouter, Depends as _CtDepends
from fastapi import HTTPException as _CtHTTPException, Query as _CtQuery, Request as _CtRequest
from sqlalchemy.ext.asyncio import AsyncSession as _CtAsyncSession

import admin_cheat_page as _ct_cp
from database import get_db as _ct_get_db
from read_gate import ReadGateRoute as _CtReadGateRoute

CT_ROOT = "/api/v1/admin/cheat-tab"
# read -> the action word of its admin signature (TAB-CONTRACT.md)
CT_ACTIONS = {
    "overview": "cheat_tab_overview",
    "cheats": "cheat_tab_cheats",
    "findings": "cheat_tab_findings",
    "players": "cheat_tab_players",
    "player": "cheat_tab_player",
    "game": "cheat_tab_game",
}
# read -> the query parameter whose text, as sent, is the signature's target;
# a read not listed signs the empty target
CT_TARGET_PARAM = {"player": "steam_id", "game": "match_id"}
CT_PATHS = frozenset(CT_ROOT + "/" + r for r in CT_ACTIONS)
# never handed to the page's functions: the signature and the signer
# (page_audit keeps every query name it is shown in its row's "asked")
CT_SIGNING_PARAMS = ("admin_steam_id", "hmac_signature")
CT_NO_STORE = {"Cache-Control": "no-store"}


class _CtRoute(_CtReadGateRoute):
    """The tab's routes: Cache-Control no-store on every answer, and a
    statement cut by the time limits (admin_cheat_page.cp_query_cancelled)
    answered 503 cheat_page_slow, as the page's reads answer it. Every other
    failure is left as the read gate's route answers it."""

    def get_route_handler(self):
        inner = super().get_route_handler()
        if self.path not in CT_PATHS:
            return inner

        async def handler(request):
            try:
                response = await inner(request)
            except _CtHTTPException as exc:
                exc.headers = dict(exc.headers or {}, **CT_NO_STORE)
                raise
            except Exception as exc:
                if _ct_cp.cp_query_cancelled(exc):
                    raise _CtHTTPException(status_code=503, detail=_ct_cp.CP_SLOW, headers=dict(CT_NO_STORE))
                raise
            for k, v in CT_NO_STORE.items():
                response.headers[k] = v
            return response
        return handler


cheat_tab_router = _CtAPIRouter(route_class=_CtRoute)


def _ct_page_view(request: _CtRequest, read: str) -> _CtRequest:
    """The request as the page's functions read it: the query without the
    signing parameters and, for the player read, `steam_id` under the page's
    name `id` (an `id` the tab sent is not passed on)."""
    pairs = []
    for k, v in request.query_params.multi_items():
        if k in CT_SIGNING_PARAMS:
            continue
        if read == "player":
            if k == "id":
                continue
            if k == "steam_id":
                k = "id"
        pairs.append((k, v))
    return _CtRequest(dict(request.scope, query_string=_ct_urlencode(pairs).encode("latin-1")))


async def _ct_door(request: _CtRequest, db, read: str, admin_steam_id: str, signature):
    """Steps 1 and 2 of the module docstring. Returns the verified admin's
    steam id, the actor of an audit row."""
    from main import _require_admin       # late import: main mounts this module
    await _ct_cp.cp_limits(db)
    target = request.query_params.get(CT_TARGET_PARAM[read], "") if read in CT_TARGET_PARAM else ""
    await _require_admin(db, admin_steam_id, CT_ACTIONS[read], target, signature)
    return admin_steam_id


async def _ct_audited(view: _CtRequest, db, read: str, actor: str):
    """Step 3 up to the build, for a read of CP_TARGETS: page_audit, the
    read's 400, begin_snapshot. Returns the page's parsed values."""
    parsed = _ct_cp.cp_args(view, read)
    await _ct_cp.page_audit(view, db, read, actor, parsed)
    if parsed[1] is not None:
        raise parsed[1]
    await _ct_cp.begin_snapshot(db)
    return parsed[0]


@cheat_tab_router.get(CT_ROOT + "/overview", tags=["Admin"])
async def cheat_tab_overview(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                             hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    await _ct_door(request, db, "overview", admin_steam_id, hmac_signature)
    # the page's overview takes no window (its windows are fixed); `days` is
    # held to the page's bounds all the same, so a bad one is 400
    _ct_cp._days(_ct_page_view(request, "overview"), 7)
    await _ct_cp.begin_snapshot(db)
    return await _ct_cp.build_overview(db)


@cheat_tab_router.get(CT_ROOT + "/cheats", tags=["Admin"])
async def cheat_tab_cheats(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                           hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    await _ct_door(request, db, "cheats", admin_steam_id, hmac_signature)
    await _ct_cp.begin_snapshot(db)
    return await _ct_cp.build_cheats(db, _ct_cp._days(_ct_page_view(request, "cheats"), 30))


@cheat_tab_router.get(CT_ROOT + "/findings", tags=["Admin"])
async def cheat_tab_findings(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                             hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "findings", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "findings")
    args = await _ct_audited(view, db, "findings", actor)
    return await _ct_cp.build_findings(db, view, args=args)


@cheat_tab_router.get(CT_ROOT + "/players", tags=["Admin"])
async def cheat_tab_players(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                            hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    await _ct_door(request, db, "players", admin_steam_id, hmac_signature)
    await _ct_cp.begin_snapshot(db)
    return await _ct_cp.build_players(db, _ct_page_view(request, "players"))


@cheat_tab_router.get(CT_ROOT + "/player", tags=["Admin"])
async def cheat_tab_player(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                           hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "player", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "player")
    args = await _ct_audited(view, db, "player", actor)
    return await _ct_cp.build_player(db, view, actor, args=args)


@cheat_tab_router.get(CT_ROOT + "/game", tags=["Admin"])
async def cheat_tab_game(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                         hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "game", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "game")
    args = await _ct_audited(view, db, "game", actor)
    return await _ct_cp.build_game(db, view, actor, args=args)
