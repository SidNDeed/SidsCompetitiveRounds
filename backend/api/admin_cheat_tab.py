"""The server door of the mod's in-game Cheats tab (Admin group of the mod's
menu): seven admin GET reads under /api/v1/admin/cheat-tab/, each answering
the body the matching build function of admin_cheat_page.py (the play read's:
admin_cheat_play.py) builds, unchanged. The game read's body gets one key more
there, `play` (admin_cheat_game.py). Its `match_id` may also name a ranked 2v2
or FFA game; the body is then admin_cheat_team.tm_game's, without `play`.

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

One more route is an action: POST /api/v1/admin/cheat-tab/own-build puts the
build of one finding on the list of our own test builds, or takes it off
(own_builds.py). It requires steps 1 and 2, its signature's target being the
finding's number and `own` as sent, `{finding_id}:{own}`. A change and its one
row in the moderator log are one transaction; a call that changes nothing
writes nothing. The note is the reason in that row, and the row's details name
the build ids that the call put on the list or took off (`digests`); the answer
repeats neither (of a build id it has the first digits, own_builds.ob_id_words).

POST /api/v1/internal/beta-build is not the tab's: the drop tool's call ends in it.
It puts one build on the same list by its id, before anybody has played on it. It
requires the internal key and nothing else, takes nothing off, answers a status
word alone and writes no build that is registered as a release.
"""

from __future__ import annotations

# Every module-level name is this module's own (a _ct / Ct / CT alias), as in
# admin_cheat_page.py: the route gate folds each import line that binds a name
# a route reaches into that route's fingerprint, so a shared name here would
# move every route's fingerprint.
import re as _ct_re
from inspect import isawaitable as _ct_isawaitable
from urllib.parse import urlencode as _ct_urlencode

from fastapi import APIRouter as _CtAPIRouter, Depends as _CtDepends
from fastapi import Header as _CtHeader
from fastapi import HTTPException as _CtHTTPException, Query as _CtQuery, Request as _CtRequest
from fastapi.exception_handlers import request_validation_exception_handler as _ct_default_422
from fastapi.encoders import jsonable_encoder as _ct_jsonable
from fastapi.exceptions import RequestValidationError as _CtValidationError
from fastapi.responses import JSONResponse as _CtJSONResponse
from sqlalchemy.ext.asyncio import AsyncSession as _CtAsyncSession

import admin_cheat_game as _ct_gm
import admin_cheat_page as _ct_cp
import admin_cheat_play as _ct_pl
import own_builds as _ct_ob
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
# the one action of the tab: its route and the action word of its signature
CT_OWN_BUILD = CT_ROOT + "/own-build"
CT_OWN_BUILD_ACTION = "cheat_tab_own_build"
# the drop tool's route: in CT_PATHS, so that a statement cut by the time limits answers 503 there too
CT_BETA_BUILD = "/api/v1/internal/beta-build"
CT_BETA_ARG = _ct_re.compile(r"[0-9a-f]{64}:[0-9a-f]{40}")
CT_PATHS = frozenset([CT_ROOT + "/" + r for r in CT_ACTIONS] + [CT_OWN_BUILD, CT_BETA_BUILD])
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


def _ct_encoded(body):
    """`body` encoded as the framework encodes a returned body: its
    jsonable_encoder, then its JSON response."""
    return _CtJSONResponse(content=_ct_jsonable(body))


async def _ct_answer(db, body):
    """ru U33: the read's answer, encoded HERE (_ct_encoded, in a thread),
    and then held to the read's deadline once more
    (admin_cheat_page.cp_deadline_check): an answer whose encoding ends past
    it is the 503 cheat_page_slow every late read answers, never a 200."""
    response = await _ct_cp._cp_off_loop(_ct_encoded, body)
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
    view = _ct_page_view(request, "overview")
    _ct_cp._days(view, 7)
    await _ct_cp.page_read(request, db, "overview", actor)
    return await _ct_answer(db, await _ct_cp.build_overview(db, **_ct_cp.cp_clock(view)))


@cheat_tab_router.get(CT_ROOT + "/cheats", tags=["Admin"])
async def cheat_tab_cheats(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                           hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "cheats", admin_steam_id, hmac_signature)
    await _ct_cp.page_read(request, db, "cheats", actor)
    view = _ct_page_view(request, "cheats")
    return await _ct_answer(db, await _ct_cp.build_cheats(db, _ct_cp._days(view, 30), **_ct_cp.cp_clock(view)))


@cheat_tab_router.get(CT_ROOT + "/findings", tags=["Admin"])
async def cheat_tab_findings(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                             hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "findings", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "findings")
    args = await _ct_audited(view, db, "findings", actor)
    return await _ct_answer(db, await _ct_cp.build_findings(db, view, args=args, **_ct_cp.cp_clock(view)))


@cheat_tab_router.get(CT_ROOT + "/players", tags=["Admin"])
async def cheat_tab_players(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                            hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "players", admin_steam_id, hmac_signature)
    await _ct_cp.page_read(request, db, "players", actor)
    view = _ct_page_view(request, "players")
    return await _ct_answer(db, await _ct_cp.build_players(db, view, **_ct_cp.cp_clock(view)))


@cheat_tab_router.get(CT_ROOT + "/player", tags=["Admin"])
async def cheat_tab_player(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                           hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "player", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "player")
    args = await _ct_audited(view, db, "player", actor)
    return await _ct_answer(db, await _ct_cp.build_player(db, view, actor, args=args, **_ct_cp.cp_clock(view)))


@cheat_tab_router.get(CT_ROOT + "/game", tags=["Admin"])
async def cheat_tab_game(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                         hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "game", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "game")
    args = await _ct_audited(view, db, "game", actor)
    body = await _ct_cp.build_game(db, view, actor, args=args)
    if "team_game" not in body:              # the body about a 2v2 or FFA game goes out as it came, without `play`
        body = await _ct_gm.cgp_with_play(db, body)
    return await _ct_answer(db, body)


@cheat_tab_router.get(CT_ROOT + "/play", tags=["Admin"])
async def cheat_tab_play(request: _CtRequest, admin_steam_id: str = _CtQuery(...),
                         hmac_signature: str = _CtQuery(None), db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    actor = await _ct_door(request, db, "play", admin_steam_id, hmac_signature)
    view = _ct_page_view(request, "play")
    args = await _ct_audited(view, db, "play", actor)
    return await _ct_answer(db, await _ct_pl.build_play(db, args, **_ct_cp.cp_clock(view)))


def _ct_own_args(finding_id, own, note):
    """(finding id, True to add, note or None) of the own-build action, or
    the 400 that names the argument."""
    if not (finding_id.isascii() and finding_id.isdigit() and len(finding_id) <= 19
            and 1 <= int(finding_id) <= 2 ** 63 - 1):
        raise _CtHTTPException(400, "bad_argument (finding_id)")
    if own not in ("0", "1"):
        raise _CtHTTPException(400, "bad_argument (own)")
    note = (note or "").strip() or None
    if note is not None and not (len(note) <= _ct_ob.OB_NOTE_MAX and note.isprintable()):
        raise _CtHTTPException(400, "bad_argument (note)")
    return int(finding_id), own == "1", note


async def _ct_own_change(db, finding_id, add, note, actor):
    """(status, the ids of the builds changed, the finding's new block) of the own-build
    action on one finding of the loaded rule set, in the open transaction.
    The builds are read from the finding's own game (own_builds.ob_read), never
    taken from the request."""
    run = _ct_cp._own_run(db)
    _word, rs, _reason = _ct_cp.loaded_rules()
    rows = await run(_ct_ob.OB_FINDING_SQL, {"id": finding_id, "rev": rs.rev}) if rs is not None else []
    if not rows:
        raise _CtHTTPException(404, "not_found")
    rules_by_id = {r.id: r for r in rs.rules}
    if not _ct_cp.is_build_rule(rules_by_id.get(rows[0]["rule_id"])):
        raise _CtHTTPException(409, "not_a_build_check")
    if not await _ct_ob.ob_ready(run):
        raise _CtHTTPException(503, "own_builds_unavailable")
    wants = _ct_cp._build_wants(rows, rules_by_id)
    recs, listed = await _ct_ob.ob_read(run, wants, True) if wants else ([], set())
    if add:
        shas = _ct_ob.ob_markable(recs)
        if not shas:
            raise _CtHTTPException(409, "no_admin_build")
        moved = await _ct_ob.ob_add(run, shas, note, actor)
        listed, status = listed | set(shas), "listed" if moved else "already_listed"
    else:
        # every build of the game, so that the row of one registered as a release since then goes too
        shas = sorted({r["sha"] for r in recs if r.get("sha")})
        moved = await _ct_ob.ob_remove(run, shas) if shas else []
        listed, status = set(), "removed" if moved else "not_listed"
    return status, moved, _ct_ob.ob_blocks(recs, listed, True).get(finding_id, _ct_ob.ob_block(_ct_ob.OB_UNKNOWN))


@cheat_tab_router.post(CT_OWN_BUILD, tags=["Admin"])
async def cheat_tab_own_build(finding_id: str = _CtQuery(...), own: str = _CtQuery(...), note: str = _CtQuery(None),
                              admin_steam_id: str = _CtQuery(...), hmac_signature: str = _CtQuery(None),
                              db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    from main import _modlog_write, _require_admin       # late import: main mounts this module
    await _ct_cp.cp_limits(db)
    await _require_admin(db, admin_steam_id, CT_OWN_BUILD_ACTION, "%s:%s" % (finding_id, own), hmac_signature)
    fid, add, why = _ct_own_args(finding_id, own, note)
    status, changed, block = await _ct_own_change(db, fid, add, why, admin_steam_id)
    if changed:
        await _modlog_write(db, actor=admin_steam_id, action="own_test_build", reason=why,
                            details={"op": "add" if add else "remove", "finding": fid, "builds": len(changed),
                                     "digests": changed})
        await db.commit()
    else:
        await db.rollback()
    return {"status": status, "finding_id": fid, "own": 1 if add else 0, "build": block}


@cheat_tab_router.post(CT_BETA_BUILD, tags=["Internal"])
async def cheat_tab_beta_build(build: str = _CtQuery(...),
                               x_internal_key: str | None = _CtHeader(None, alias="X-Internal-Key"),
                               db: _CtAsyncSession = _CtDepends(_ct_get_db)):
    """`build` is "<sha256 of the dll>:<its commit>", both whole and in lower case. {"status": "marked"} when it was
    put on the list now, with its one row in the moderator log in the same transaction; "already_marked" when it stood
    there; "release" when a release is registered under this id: nothing is written then. A release registered between
    that look and the insert leaves a row that no read shows, so no lock is held for it."""
    from main import _modlog_write, _require_internal_key       # late import: main mounts this module
    _require_internal_key(x_internal_key)
    if not CT_BETA_ARG.fullmatch(build):
        raise _CtHTTPException(422, "beta_build_form")
    sha, commit = build.split(":")
    await _ct_cp.cp_limits(db)
    run = _ct_cp._own_run(db)
    if not await _ct_ob.ob_ready(run):                # migration 485
        raise _CtHTTPException(503, "own_builds_unavailable")
    if await _ct_ob.ob_released(run, sha):
        await db.rollback()
        return {"status": "release"}
    added = await _ct_ob.ob_add(run, [sha], _ct_ob.OB_COMMIT_NOTE + commit, _ct_ob.OB_DROP_TOOL)
    if added:
        # "internal_key" is modlog.ACTOR_INTERNAL_KEY
        await _modlog_write(db, actor="internal_key", action="own_test_build",
                            details={"op": "add", "by": "drop tool", "commit": commit, "builds": 1, "digests": added})
        await db.commit()
    else:
        await db.rollback()
    return {"status": "marked" if added else "already_marked"}
