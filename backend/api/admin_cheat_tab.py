"""The server door of the mod's in-game Cheats tab (Admin group of the mod's
menu): seven admin GET reads under /api/v1/admin/cheat-tab/, each answering
the body the matching build function of admin_cheat_page.py (the play read's:
admin_cheat_play.py) builds, unchanged.

What each read requires, in this order:
  1. admin_cheat_page's statement and lock time limits for the open
     transaction (admin_cheat_page.cp_limits). They cover this module's own
     session from here on, and nothing before it: the shared read gate of
     every GET route (read_gate.ReadGateRoute) reads its settings in a short
     session of its own before any handler runs, under its own rules;
  2. main._require_admin, the gate of GET /api/v1/admin/flagged-matches:
     `admin_steam_id` on the admin roster and under no active ban (403
     "Not an admin"), then `hmac_signature` equal to the admin HMAC over
     `admin:{admin_steam_id}:{action}:{target}` (403 "Bad admin signature").
     The action words and targets are CT_ACTIONS and CT_TARGET_PARAM below; a
     read of no target signs the empty target;
  3. admin_cheat_page's own entry steps: for the game read, the player read, the
     play read and the findings read with a player filter (page_read_audited, the reads of
     admin_cheat_page.CP_TARGETS) the admin_actions audit row (page_audit),
     committed before any row of the target is read, its actor the verified
     admin; the read's 400 when its parsing refused an argument; the read's
     snapshot (begin_snapshot; page_read for a read of no target); then the
     read's build function.
The caller is the mod, which signs as every admin GET of the mod does. The
tab's player read and play read name the player `steam_id`
where the page's reads name it `id` (_ct_page_view); every other argument has
the page's name, bounds and default.
"""

from __future__ import annotations

# Every module-level name is this module's own (a _ct / Ct / CT alias), as in
# admin_cheat_page.py: the route gate folds each import line that binds a name
# a route reaches into that route's fingerprint, so a shared name here would
# move every route's fingerprint.
from inspect import isawaitable as _ct_isawaitable
from urllib.parse import urlencode as _ct_urlencode

from fastapi import APIRouter as _CtAPIRouter, Depends as _CtDepends
from fastapi import HTTPException as _CtHTTPException, Query as _CtQuery, Request as _CtRequest
from fastapi.exception_handlers import request_validation_exception_handler as _ct_default_422
from fastapi.encoders import jsonable_encoder as _ct_jsonable
from fastapi.exceptions import RequestValidationError as _CtValidationError
from fastapi.responses import JSONResponse as _CtJSONResponse
from sqlalchemy.ext.asyncio import AsyncSession as _CtAsyncSession

import admin_cheat_page as _ct_cp
import admin_cheat_play as _ct_pl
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
    "play": "cheat_tab_play",
}
# read -> the query parameter whose text, as sent, is the signature's target;
# a read not listed signs the empty target
CT_TARGET_PARAM = {"player": "steam_id", "game": "match_id", "play": "steam_id"}
CT_PATHS = frozenset(CT_ROOT + "/" + r for r in CT_ACTIONS)
# never handed to the page's functions: the signature and the signer
# (page_audit keeps every query name it is shown in its row's "asked")
CT_SIGNING_PARAMS = ("admin_steam_id", "hmac_signature")
CT_NO_STORE = {"Cache-Control": "no-store"}


class _CtRoute(_CtReadGateRoute):
    """The tab's routes: Cache-Control no-store on every answer the route
    makes, and a statement cut by the time limits
    (admin_cheat_page.cp_query_cancelled) answered 503 cheat_page_slow, as
    the page's reads answer it. The 422 of a request that lacks a required
    parameter is the app's own answer for it (its handler of
    RequestValidationError), with the header added. Every other failure is
    left as the read gate's route answers it. ru U37: `stx_refusal_headers`
    is the header storable_text's 422 for one of these routes carries, as
    every other answer of the route does, whatever the shared gate's mode."""

    @property
    def stx_refusal_headers(self):
        return dict(CT_NO_STORE) if self.path in CT_PATHS else None

    def get_route_handler(self):
        inner = super().get_route_handler()
        if self.path not in CT_PATHS:
            return inner

        async def handler(request):
            try:
                response = await inner(request)
            except _CtValidationError as exc:
                own = request.app.exception_handlers.get(_CtValidationError, _ct_default_422)
                response = own(request, exc)
                if _ct_isawaitable(response):
                    response = await response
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


def _ct_answer(db, body):
    """ru U33: the read's answer, encoded HERE, as the framework encodes a
    returned body (jsonable_encoder, then its JSON response), and then held
    to the read's deadline once more (admin_cheat_page.cp_deadline_check):
    an answer whose encoding ends past it is the 503 cheat_page_slow every
    late read answers, never a 200."""
    response = _CtJSONResponse(content=_ct_jsonable(body))
    _ct_cp.cp_deadline_check(db)
    return response


def _ct_page_view(request: _CtRequest, read: str) -> _CtRequest:
    """The request as the page's functions read it: the query without the
    signing parameters and, for a read of one player, `steam_id` under the page's
    name `id` (an `id` the tab sent is not passed on)."""
    pairs = []
    for k, v in request.query_params.multi_items():
        if k in CT_SIGNING_PARAMS:
            continue
        if read in ("player", "play"):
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
    """Step 3 up to the build, for a read of CP_TARGETS (page_read_audited).
    Returns the parsed values."""
    parsed = _ct_cp.cp_args(view, read)
    await _ct_cp.page_read_audited(view, db, read, actor, parsed)
    return parsed[0]


@cheat_tab_router.get(CT_ROOT + "/overview", tags=["Admin"])
async def cheat_tab_overview(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                             hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "overview", admin_steam_id, hmac_signature)
    # the page's overview takes no window (its windows are fixed); `days` is
    # held to the page's bounds all the same, so a bad one is 400
    _ct_cp._days(_ct_page_view(request, "overview"), 7)
    await _ct_cp.page_read(request, db, "overview", actor)
    return _ct_answer(db, await _ct_cp.build_overview(db))


@cheat_tab_router.get(CT_ROOT + "/cheats", tags=["Admin"])
async def cheat_tab_cheats(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                           hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "cheats", admin_steam_id, hmac_signature)
    await _ct_cp.page_read(request, db, "cheats", actor)
    return _ct_answer(db, await _ct_cp.build_cheats(db, _ct_cp._days(_ct_page_view(request, "cheats"), 30)))


@cheat_tab_router.get(CT_ROOT + "/findings", tags=["Admin"])
async def cheat_tab_findings(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                             hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "findings", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "findings")
    args = await _ct_audited(view, db, "findings", actor)
    return _ct_answer(db, await _ct_cp.build_findings(db, view, args=args))


@cheat_tab_router.get(CT_ROOT + "/players", tags=["Admin"])
async def cheat_tab_players(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                            hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "players", admin_steam_id, hmac_signature)
    await _ct_cp.page_read(request, db, "players", actor)
    return _ct_answer(db, await _ct_cp.build_players(db, _ct_page_view(request, "players")))


@cheat_tab_router.get(CT_ROOT + "/player", tags=["Admin"])
async def cheat_tab_player(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                           hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "player", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "player")
    args = await _ct_audited(view, db, "player", actor)
    return _ct_answer(db, await _ct_cp.build_player(db, view, actor, args=args))


@cheat_tab_router.get(CT_ROOT + "/game", tags=["Admin"])
async def cheat_tab_game(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                         hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "game", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "game")
    args = await _ct_audited(view, db, "game", actor)
    return _ct_answer(db, await _ct_cp.build_game(db, view, actor, args=args))


@cheat_tab_router.get(CT_ROOT + "/play", tags=["Admin"])
async def cheat_tab_play(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                         hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "play", admin_steam_id, hmac_signature)
    args = await _ct_audited(_ct_page_view(request, "play"), db, "play", actor)
    return _ct_answer(db, await _ct_pl.build_play(db, args))
