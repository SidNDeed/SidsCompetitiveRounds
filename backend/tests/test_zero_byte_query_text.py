"""ZERO-BYTE-1: a caller-sent value no text bind can carry is refused before any statement binds it.

A NUL character (PostgreSQL text holds none) or a lone surrogate (no UTF-8 encoding) sent as one of these values
could reach a statement that bound it as text, and that bind fails. Now main._query_text_or_422 (the test of
main._pg_text_ok, as the admin-actions action filter uses) refuses it with 422 "<field> is not storable text". Where
one of these routes slices the value, the check reads it as sent, before the slice, so a NUL just past the slice point
is refused as well:
  * the admin bug list (status, severity, kind), the four evidence views (stable_game_key) and the quarantine
    triage cursor (after_mode). Each check stands AFTER the route's admin gate, so every non-admin or unsigned
    caller keeps today's 403, and BEFORE the first statement that binds the value. The triage cursor is the
    exception by its own form: its other 422s already come before the gate, and the new check joins them there;
  * Z8, the chat moderator scope: such a steam id is refused before any read, so the mutes list and
    /admin/check-status answer 422 where they answered 500. Every other id, numeric or not, is read for its grants
    as before the lane (a grant may name a photon_1 account);
  * Z9, the five chat moderation POSTs (delete, and mute, unmute, mute-by-message and bridge-unmute through
    _chat_mod_authn): such a caller id is refused before the ban lock binds it;
  * Z10, the bot's actor id (case-act, the Discord mute, the lockdown), as sent and before its 32-character slice,
    and the report id of its channel-posted ack;
  * Z11, the portal's language: as sent and before its 8-character slice on six routes (lang on the four reads,
    language_code on propose and revert), and as given at the role read. Refused before any read, an admin's too.

The routes are called directly with the database scripted (every statement recorded) and the gates stubbed, the
pattern of test_chat_mute_target.py. Each check has a negative control: a copy of its function with the check
removed, built from main.py's source, under which the same value reaches a statement (or the view, the writer, or
the route's next read) instead. Each slice case has a control: a storable value longer than the slice goes on as
its slice and gets the answer it got before the lane. The live half (A1_TEST_PG_DSN) proves the premise on PostgreSQL itself: a text bind
of each such value fails."""
import asyncio
import datetime
import inspect
import os
import types
import uuid

import pytest
from fastapi import HTTPException

import main

DSN = os.environ.get("A1_TEST_PG_DSN")
live = pytest.mark.skipif(not DSN, reason="A1_TEST_PG_DSN unset; live-Postgres check")

ADMIN, MOD = "76561198000000009", "76561198000000007"   # invented ids
# no text bind can carry these: a NUL, alone and inside a value, and lone surrogates
UNBINDABLE = ("\x00", "open\x00", "\ud800", "g\udfff")
CARRIED = ("open", "", "ALL", "photon_1", "ü", "￾")   # a text bind carries each of these


def _detail(field):
    return f"{field} is not storable text"


class _Res:
    rowcount = 0

    def __init__(self, rows=()):
        self._rows = list(rows)

    def mappings(self):
        return self

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _Db:
    """Records every statement with its binds; a statement holding a key of `rows` answers those rows."""

    def __init__(self, rows=None):
        self.log, self._rows = [], dict(rows or {})

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        self.log.append((sql, dict(params or {})))
        return _Res(next((v for k, v in self._rows.items() if k in sql), ()))

    async def commit(self):
        self.log.append(("COMMIT", {}))

    async def rollback(self):
        pass

    def binds(self):
        return [v for _sql, p in self.log for v in p.values()]


def _refused(coro):
    with pytest.raises(HTTPException) as ex:
        asyncio.run(coro)
    return ex.value.status_code, ex.value.detail


def _source(fn):
    src = inspect.getsource(fn)
    for head in ("async def %s(" % fn.__name__, "def %s(" % fn.__name__):
        if head in src:
            return src[src.index(head):]             # a route's decorator would register the copy as a route
    raise AssertionError(fn.__name__)


def _without(fn, cut):
    """A copy of fn, built from main.py's source, with the one occurrence of `cut` (a check and its separator on a
    joined line) removed. Built after the test's monkeypatches, so the copy reads the same stand-ins as the real
    function."""
    src = _source(fn)
    assert src.count(cut) == 1, (fn.__name__, cut, src.count(cut))
    ns = dict(vars(main))
    exec(compile(src.replace(cut, ""), "<%s without %r>" % (fn.__name__, cut), "exec"), ns)
    return ns[fn.__name__]


# ---------------------------------------------------------------- the helper

def test_the_helper_refuses_what_a_text_bind_cannot_carry_and_passes_the_rest():
    for bad in UNBINDABLE:
        assert main._pg_text_ok(bad) is False, repr(bad)
        with pytest.raises(HTTPException) as ex:
            main._query_text_or_422(bad, "status")
        assert (ex.value.status_code, ex.value.detail) == (422, _detail("status")), repr(bad)
    assert main._query_text_or_422(None, "status") is None
    for good in CARRIED:
        assert main._query_text_or_422(good, "kind") == good, repr(good)


# ---------------------------------------------------------------- Z2: the admin bug list

BUG_FIELDS = ("status", "severity", "kind")


def _bug_gate(monkeypatch, admin=True, signed=True):
    async def _is_admin(db, steam_id):
        return admin
    monkeypatch.setattr(main, "_is_admin", _is_admin)
    monkeypatch.setattr(main, "_verify_admin_hmac", lambda *a, **k: signed)


def _bug_list(route, db, field, value):
    args = {f: None for f in BUG_FIELDS}
    args[field] = value
    return route(admin_steam_id=ADMIN, hmac_signature="sig", limit=50, offset=0, db=db, **args)


@pytest.mark.parametrize("field", BUG_FIELDS)
def test_z2_the_bug_list_refuses_each_filter_no_text_bind_can_carry_before_any_statement(monkeypatch, field):
    _bug_gate(monkeypatch)
    for bad in UNBINDABLE:
        db = _Db()
        assert _refused(_bug_list(main.list_bug_reports, db, field, bad)) == (422, _detail(field)), repr(bad)
        assert db.log == [], (field, repr(bad), db.log)
    db = _Db()                                       # control: the same value without the NUL is bound, as today
    assert asyncio.run(_bug_list(main.list_bug_reports, db, field, "open")) == {"reports": []}
    assert len(db.log) == 1 and "open" in db.binds(), db.log


@pytest.mark.parametrize("admin,signed,detail", [(False, True, "Not an admin"),
                                                 (True, False, "Invalid admin signature")])
def test_z2_the_admin_gate_answers_first(monkeypatch, admin, signed, detail):
    _bug_gate(monkeypatch, admin=admin, signed=signed)
    for field in BUG_FIELDS:
        db = _Db()
        assert _refused(_bug_list(main.list_bug_reports, db, field, "open\x00")) == (403, detail), field


BUG_CUTS = {"status": '_query_text_or_422(status, "status"); ',
            "severity": '_query_text_or_422(severity, "severity"); ',
            "kind": '; _query_text_or_422(kind, "kind")'}


@pytest.mark.parametrize("field", BUG_FIELDS)
def test_z2_negative_control_without_its_check_the_value_reaches_the_statement(monkeypatch, field):
    _bug_gate(monkeypatch)
    route = _without(main.list_bug_reports, BUG_CUTS[field])
    db = _Db()
    assert asyncio.run(_bug_list(route, db, field, "open\x00")) == {"reports": []}
    assert "open\x00" in db.binds(), db.log          # bound as text: PostgreSQL refuses it, and the route said 500


# ---------------------------------------------------------------- Z3 to Z6: the four evidence views

VIEWS = [("admin_seat_evidence", "_sev", "admin_view"),
         ("admin_card_evidence", "_cev", "admin_view"),
         ("admin_combat_evidence", "_cbev", "admin_view"),
         ("admin_identity_clock_evidence", "_ice", "ice_admin_view")]
VIEW_IDS = [v[0] for v in VIEWS]


def _view_stubs(monkeypatch, module, attr, admin=True):
    seen = {"gate": [], "view": []}

    async def _require_admin(db, admin_steam_id, kind, target, sig):
        seen["gate"].append((kind, target))
        if not admin:
            raise HTTPException(403, "Invalid admin signature")

    async def _view(db, **kw):
        seen["view"].append(kw)
        return {"view": kw.get("stable_game_key")}
    monkeypatch.setattr(main, "_require_admin", _require_admin)
    monkeypatch.setattr(getattr(main, module), attr, _view)
    monkeypatch.setattr(main._review_rules, "current_rules", lambda: types.SimpleNamespace(ruleset="rs"))
    return seen


def _view_call(route, db, key):
    return route(admin_steam_id=ADMIN, hmac_signature="sig", match_id=None, stable_game_key=key, db=db)


@pytest.mark.parametrize("name,module,attr", VIEWS, ids=VIEW_IDS)
def test_z3_to_z6_each_view_refuses_a_key_no_text_bind_can_carry_after_the_gate(monkeypatch, name, module, attr):
    seen = _view_stubs(monkeypatch, module, attr)
    route = getattr(main, name)
    for bad in UNBINDABLE:
        seen["gate"].clear()
        db = _Db()
        assert _refused(_view_call(route, db, bad)) == (422, _detail("stable_game_key")), repr(bad)
        assert seen["gate"] == [(name.replace("admin_", ""), bad)] and seen["view"] == [] and db.log == [], seen
    db = _Db()                                       # control: a key a text bind carries reaches the view as sent
    assert asyncio.run(_view_call(route, db, "g1")) == {"view": "g1"}
    assert [kw["stable_game_key"] for kw in seen["view"]] == ["g1"], seen
    # today's other answers stand: neither or both of the ids (400), an unsigned caller (403) before either
    assert _refused(route(admin_steam_id=ADMIN, hmac_signature="sig", match_id=None, stable_game_key=None,
                          db=_Db())) == (400, "Give exactly one of match_id or stable_game_key")
    _view_stubs(monkeypatch, module, attr, admin=False)
    assert _refused(_view_call(route, _Db(), "g\x00")) == (403, "Invalid admin signature")


@pytest.mark.parametrize("name,module,attr", VIEWS, ids=VIEW_IDS)
def test_z3_to_z6_negative_control_without_its_check_the_key_reaches_the_view(monkeypatch, name, module, attr):
    seen = _view_stubs(monkeypatch, module, attr)
    route = _without(getattr(main, name), '_query_text_or_422(stable_game_key, "stable_game_key"); ')
    assert asyncio.run(_view_call(route, _Db(), "g\x00")) == {"view": "g\x00"}
    assert [kw["stable_game_key"] for kw in seen["view"]] == ["g\x00"], seen


# ---------------------------------------------------------------- Z7: the quarantine triage cursor

AT = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
GROUP = uuid.UUID("00000000-0000-4000-8000-000000000001")


def test_z7_the_cursor_refuses_a_mode_no_text_bind_can_carry_and_keeps_the_rest():
    for bad in UNBINDABLE:
        with pytest.raises(HTTPException) as ex:
            main._triage_v1_cursor(AT, bad, GROUP)
        assert (ex.value.status_code, ex.value.detail) == (422, _detail("after_mode")), repr(bad)
    assert main._triage_v1_cursor(AT, "ranked", GROUP) == (AT, "ranked", GROUP)
    assert main._triage_v1_cursor(None, None, None) is None
    with pytest.raises(HTTPException) as ex:          # the cursor's own order: a partial cursor is refused first
        main._triage_v1_cursor(AT, "\x00", None)
    assert ex.value.detail == "a cursor needs after_oldest, after_mode and after_group together"


def _triage(db, mode):
    return main.admin_quarantine_triage(admin_steam_id=ADMIN, hmac_signature="sig", after_oldest=AT,
                                        after_mode=mode, after_group=GROUP, db=db)


def test_z7_the_triage_route_refuses_before_its_gate_and_any_statement(monkeypatch):
    gate = []

    async def _require_admin(*a, **k):
        gate.append(a)
    monkeypatch.setattr(main, "_require_admin", _require_admin)
    db = _Db()
    assert _refused(_triage(db, "ra\x00")) == (422, _detail("after_mode"))
    assert db.log == [] and gate == [], (db.log, gate)


def test_z7_negative_control_without_its_check_the_cursor_carries_the_mode(monkeypatch):
    cursor = _without(main._triage_v1_cursor, '_query_text_or_422(after_mode, "after_mode"); ')
    assert cursor(AT, "ra\x00", GROUP) == (AT, "ra\x00", GROUP)   # the keyset would bind it as varchar


# ---------------------------------------------------------------- Z8: the chat moderator scope

# a text bind carries each of these, numeric or not: a grant may name a photon_1 account (the grant column allows it)
STORABLE_IDS = ("photon_1", "7" * 21, "76561198000000008\n", MOD)
UNBINDABLE_IDS = ("7656\x00", "\x00", "76561198000000008\udfff")
Z8_CUT = ' or not _query_text_or_422(steam_id, "steam_id")'


def test_z8_an_id_no_text_bind_can_carry_is_refused_422_before_any_read():
    for sid in UNBINDABLE_IDS:
        db = _Db({"FROM language_grants": ["ru"]})   # a grant row would answer, were the id bound
        assert _refused(main._chat_moderator_scope(db, sid)) == (422, _detail("steam_id")), repr(sid)
        assert db.log == [], (repr(sid), db.log)


def test_z8_a_storable_id_keeps_its_grants_whatever_its_form():
    for sid in STORABLE_IDS:
        db = _Db({"FROM language_grants": ["ru"]})
        assert asyncio.run(main._chat_moderator_scope(db, sid)) == ("moderator", {"ru"}), repr(sid)
        assert sid in db.binds() and any("FROM language_grants" in s for s, _p in db.log), (repr(sid), db.log)
    db = _Db({"FROM language_grants": ["ru"]})       # an empty id has no authority and binds nothing
    assert asyncio.run(main._chat_moderator_scope(db, "")) == (None, None) and db.log == []


def test_z8_the_mutes_list_answers_422_with_no_statement():
    for sid in UNBINDABLE_IDS:
        db = _Db({"FROM language_grants": ["ru"]})
        assert _refused(main.chat_moderate_list_mutes(steam_id=sid, hmac_signature=None, request=None,
                                                      db=db)) == (422, _detail("steam_id")), repr(sid)
        assert db.log == [], (repr(sid), db.log)


def test_z8_check_status_answers_422_where_it_answered_500():
    for sid in UNBINDABLE_IDS:
        db = _Db({"FROM language_grants": ["ru"]})
        assert _refused(main.admin_check_status(steam_id=sid, db=db)) == (422, _detail("steam_id")), repr(sid)
        assert db.log == [], (repr(sid), db.log)
    db = _Db({"FROM language_grants": ["ru"]})       # control: a storable id is answered as before
    assert asyncio.run(main.admin_check_status(steam_id="photon_1", db=db)) == {"is_admin": False,
                                                                               "chat_moderator": True}


def test_z8_negative_control_without_its_check_the_id_is_bound(monkeypatch):
    scope = _without(main._chat_moderator_scope, Z8_CUT)
    db = _Db({"FROM language_grants": ["ru"]})
    assert asyncio.run(scope(db, "7656\x00")) == ("moderator", {"ru"})
    assert "7656\x00" in db.binds(), db.log
    monkeypatch.setattr(main, "_chat_moderator_scope", scope)   # and check-status, through it, answers as for any id
    db = _Db({"FROM language_grants": ["ru"]})
    assert asyncio.run(main.admin_check_status(steam_id="7656\x00", db=db))["chat_moderator"] is True
    assert "7656\x00" in db.binds(), db.log


# ---------------------------------------------------------------- Z9: the five chat moderation POSTs

BAD_CALLER = "7656\x00"
_CALLER = dict(steam_id=BAD_CALLER, hmac_signature=None)
POSTS = [  # each route, with the request fields it reads before the caller's id is checked
    ("chat_moderate_delete", dict(_CALLER, message_id=1)),
    ("chat_moderate_mute", dict(_CALLER, target_steam_id=MOD, channel=None, duration_minutes=None, reason="")),
    ("chat_moderate_unmute", dict(_CALLER, target_steam_id=MOD, channel=None, duration_minutes=None, reason="")),
    ("chat_moderate_mute_by_message", dict(_CALLER, message_id=1, duration_minutes=None, reason="", purge=True)),
    ("chat_moderate_bridge_unmute", dict(_CALLER, mute_id=1)),
]
POST_IDS = [p[0] for p in POSTS]
Z9_CUT = '_query_text_or_422(req.steam_id, "steam_id"); '


def _run_on(coro):
    """Runs a route that goes on past the point a test reads; what it meets after that point is not the claim."""
    try:
        asyncio.run(coro)
    except Exception:
        pass


def _first_lock(db):
    sql, params = db.log[0]
    return "pg_advisory_xact_lock" in sql, params.get("sid")


@pytest.mark.parametrize("name,fields", POSTS, ids=POST_IDS)
def test_z9_each_post_refuses_a_caller_id_no_text_bind_can_carry_before_the_ban_lock(name, fields):
    for sid in UNBINDABLE_IDS:
        db = _Db()
        req = types.SimpleNamespace(**dict(fields, steam_id=sid))
        assert _refused(getattr(main, name)(req, None, db)) == (422, _detail("steam_id")), (name, repr(sid))
        assert db.log == [], (name, repr(sid), db.log)
    db = _Db()      # control: a storable caller id reaches the ban lock first, as before, and the route answers on
    assert _refused(getattr(main, name)(types.SimpleNamespace(**dict(fields, steam_id=MOD)), None, db)) == (
        403, "Not a chat moderator"), name                 # the scope's own refusal: no grant in the scripted database
    assert db.log and _first_lock(db) == (True, MOD), (name, db.log)


@pytest.mark.parametrize("name,fields", POSTS, ids=POST_IDS)
def test_z9_negative_control_without_its_check_the_ban_lock_binds_the_id_first(monkeypatch, name, fields):
    if name == "chat_moderate_delete":
        route = _without(main.chat_moderate_delete, Z9_CUT)
    else:
        monkeypatch.setattr(main, "_chat_mod_authn", _without(main._chat_mod_authn, Z9_CUT))
        route = getattr(main, name)
    db = _Db()
    _run_on(route(types.SimpleNamespace(**fields), None, db))
    assert db.log and _first_lock(db) == (True, BAD_CALLER), (name, db.log)


# ---------------------------------------------------------------- Z10: the bot's actor id and its report id

PAST_ACTOR, LONG_ACTOR = "1" * 32 + "\x00", "1" * 40   # a NUL just past the 32-character slice; a storable id longer
Z10_CUT = '_query_text_or_422(actor_raw, "actor_discord_id"); '


def _bot_key(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", "k")


def test_z10_case_act_refuses_an_actor_id_no_text_bind_can_carry_before_the_account_read(monkeypatch):
    _bot_key(monkeypatch)
    for bad in UNBINDABLE:
        db = _Db()
        assert _refused(main.internal_moderation_case_act(case_id="c1", payload={"actor_discord_id": bad},
                                                          x_internal_key="k", _slot=None, db=db)) == (
            422, _detail("actor_discord_id")), repr(bad)
        assert db.log == [], (repr(bad), db.log)
    db = _Db()      # control: a storable id is read for its account, as before
    assert _refused(main.internal_moderation_case_act(case_id="c1", payload={"actor_discord_id": "12"},
                                                      x_internal_key="k", _slot=None, db=db)) == (403, "not_linked")
    assert "12" in db.binds(), db.log


def test_z10_case_act_negative_control_without_its_check_the_account_read_binds_it(monkeypatch):
    _bot_key(monkeypatch)
    route = _without(main.internal_moderation_case_act, Z10_CUT)
    for sent, bound in (("12\x00", "12\x00"), (PAST_ACTOR, "1" * 32)):
        db = _Db()
        assert _refused(route(case_id="c1", payload={"actor_discord_id": sent}, x_internal_key="k", _slot=None,
                              db=db)) == (403, "not_linked"), repr(sent)
        assert bound in db.binds(), (repr(sent), db.log)


def test_z10_the_discord_mute_refuses_an_actor_id_no_text_bind_can_carry_before_any_statement(monkeypatch):
    _bot_key(monkeypatch)
    for bad in UNBINDABLE:
        db = _Db()
        assert _refused(main.internal_chat_discord_mute(payload={"message_id": "m1", "actor_discord_id": bad},
                                                        x_internal_key="k", db=db)) == (
            422, _detail("actor_discord_id")), repr(bad)
        assert db.log == [], (repr(bad), db.log)
    db = _Db()      # control: a storable id goes on to the message's read
    assert asyncio.run(main.internal_chat_discord_mute(payload={"message_id": "m1", "actor_discord_id": "12"},
                                                       x_internal_key="k", db=db)) == {"status": "unknown_message"}
    assert [p for _s, p in db.log] == [{"m": "m1"}], db.log


def test_z10_the_discord_mute_negative_control_without_its_check_it_reads_on(monkeypatch):
    _bot_key(monkeypatch)
    route = _without(main.internal_chat_discord_mute, Z10_CUT)
    for sent in ("12\x00", PAST_ACTOR):
        db = _Db()
        assert asyncio.run(route(payload={"message_id": "m1", "actor_discord_id": sent}, x_internal_key="k",
                                 db=db)) == {"status": "unknown_message"}, repr(sent)
        assert [p for _s, p in db.log] == [{"m": "m1"}], (repr(sent), db.log)


def _lockdown_stubs(monkeypatch):
    """The lockdown's writer, its process-wide flag and its broadcast stand in, so no test changes chat state."""
    seen = []

    async def _set(db, locked, actor):
        seen.append((locked, actor))

    async def _broadcast(*a, **k):
        pass
    monkeypatch.setattr(main, "_set_chat_lockdown", _set)
    monkeypatch.setattr(main, "_chat_lockdown_cache_set", lambda locked: None)
    monkeypatch.setattr(main.chat_manager, "broadcast", _broadcast)
    return seen


def test_z10_the_lockdown_refuses_an_actor_id_no_text_bind_can_carry_before_its_writer(monkeypatch):
    _bot_key(monkeypatch)
    seen = _lockdown_stubs(monkeypatch)
    for bad in UNBINDABLE:
        db = _Db()
        assert _refused(main.internal_chat_lockdown(payload={"locked": True, "actor_discord_id": bad},
                                                    x_internal_key="k", db=db)) == (
            422, _detail("actor_discord_id")), repr(bad)
        assert db.log == [] and seen == [], (repr(bad), db.log, seen)
    db = _Db()      # control: a storable id reaches the writer, which binds it in the moderation log
    assert asyncio.run(main.internal_chat_lockdown(payload={"locked": True, "actor_discord_id": "12"},
                                                   x_internal_key="k", db=db)) == {"status": "ok", "locked": True}
    assert seen == [(True, "discord:12")], seen


def test_z10_the_lockdown_negative_control_without_its_check_the_writer_gets_the_id(monkeypatch):
    _bot_key(monkeypatch)
    seen = _lockdown_stubs(monkeypatch)
    route = _without(main.internal_chat_lockdown, Z10_CUT)
    for sent in ("12\x00", PAST_ACTOR):
        asyncio.run(route(payload={"locked": True, "actor_discord_id": sent}, x_internal_key="k", db=_Db()))
    assert seen == [(True, "discord:12\x00"), (True, "discord:" + "1" * 32)], seen


def _case_act(db, actor):
    return main.internal_moderation_case_act(case_id="c1", payload={"actor_discord_id": actor}, x_internal_key="k",
                                             _slot=None, db=db)


def _discord_mute(db, actor):
    return main.internal_chat_discord_mute(payload={"message_id": "m1", "actor_discord_id": actor},
                                           x_internal_key="k", db=db)


def _lockdown(db, actor):
    return main.internal_chat_lockdown(payload={"locked": True, "actor_discord_id": actor}, x_internal_key="k", db=db)


BOT_ROUTES = {"case_act": _case_act, "discord_mute": _discord_mute, "lockdown": _lockdown}


@pytest.mark.parametrize("route", BOT_ROUTES)
def test_z10_slice_each_bot_route_refuses_a_nul_just_past_the_32_character_slice(monkeypatch, route):
    _bot_key(monkeypatch)
    seen = _lockdown_stubs(monkeypatch)
    db = _Db()
    assert _refused(BOT_ROUTES[route](db, PAST_ACTOR)) == (422, _detail("actor_discord_id")), route
    assert db.log == [] and seen == [], (route, db.log, seen)


def test_z10_slice_control_a_storable_actor_longer_than_the_slice_goes_on_as_its_slice(monkeypatch):
    _bot_key(monkeypatch)
    seen = _lockdown_stubs(monkeypatch)
    db = _Db()      # case-act reads the account by the slice, as on main
    assert _refused(_case_act(db, LONG_ACTOR)) == (403, "not_linked")
    assert "1" * 32 in db.binds() and LONG_ACTOR not in db.binds(), db.log
    db = _Db()      # the Discord mute reads the message, as on main
    assert asyncio.run(_discord_mute(db, LONG_ACTOR)) == {"status": "unknown_message"}
    assert [p for _s, p in db.log] == [{"m": "m1"}], db.log
    assert asyncio.run(_lockdown(_Db(), LONG_ACTOR)) == {"status": "ok", "locked": True}
    assert seen == [(True, "discord:" + "1" * 32)], seen     # the lockdown's writer gets the slice, as on main


def test_z10_the_report_ack_refuses_a_report_id_no_text_bind_can_carry_before_its_update(monkeypatch):
    _bot_key(monkeypatch)
    for bad in UNBINDABLE:
        db = _Db()
        assert _refused(main.ack_bug_report_posted(report_id=bad, x_internal_key="k", db=db)) == (
            422, _detail("report_id")), repr(bad)
        assert db.log == [], (repr(bad), db.log)
    db = _Db()      # control: a storable id is bound by the UPDATE, as before
    rid = "0a1b2c3d-0000-4000-8000-000000000001"     # the column's type is uuid: "r1" is no id and binds NULL
    assert asyncio.run(main.ack_bug_report_posted(report_id=rid, x_internal_key="k", db=db)) == {"acked": 0}
    assert rid in db.binds(), db.log


def test_z10_the_report_ack_negative_control_without_its_check_the_answer_is_no_refusal(monkeypatch):
    _bot_key(monkeypatch)
    route = _without(main.ack_bug_report_posted, '_query_text_or_422(report_id, "report_id"); ')
    db = _Db()
    assert asyncio.run(route(report_id="r\x00", x_internal_key="k", db=db)) == {"acked": 0}
    assert db.binds() == [None], db.log


# ---------------------------------------------------------------- Z11: the portal's language

def _admin_calls(monkeypatch, admin):
    calls = []

    async def _is_admin(db, steam_id):
        calls.append(steam_id)
        return admin
    monkeypatch.setattr(main, "_is_admin", _is_admin)
    return calls


@pytest.mark.parametrize("admin", [False, True], ids=["moderator", "admin"])
def test_z11_the_role_read_refuses_a_language_no_text_bind_can_carry_before_any_read(monkeypatch, admin):
    calls = _admin_calls(monkeypatch, admin)
    for bad in UNBINDABLE:
        db = _Db({"FROM language_grants": [1]})
        assert _refused(main._i18n_role(db, MOD, bad, "translate")) == (422, _detail("lang")), repr(bad)
        assert db.log == [] and calls == [], (repr(bad), db.log, calls)
    db = _Db({"FROM language_grants": [1]})       # control: a storable language is read as before
    assert asyncio.run(main._i18n_role(db, MOD, "ru", "translate")) == ("admin" if admin else "moderator")
    assert calls == [MOD] and (admin or "ru" in db.binds()), (calls, db.log)


def test_z11_an_admins_portal_read_is_refused_before_the_route_binds_the_language(monkeypatch):
    calls = _admin_calls(monkeypatch, True)

    async def _portal_auth(request, db):
        return ADMIN
    monkeypatch.setattr(main, "_portal_auth", _portal_auth)
    db = _Db()
    assert _refused(main.i18n_keys(request=None, lang="RU\x00", namespace=None, db=db)) == (422, _detail("lang"))
    assert db.log == [] and calls == [], (db.log, calls)


def test_z11_negative_control_without_its_check_the_grant_read_binds_the_language(monkeypatch):
    _admin_calls(monkeypatch, False)
    role = _without(main._i18n_role, '_query_text_or_422(language, "lang")')
    db = _Db({"FROM language_grants": [1]})
    assert asyncio.run(role(db, MOD, "r\x00", "translate")) == "moderator"
    assert "r\x00" in db.binds(), db.log


PAST_LANG, LONG_LANG = "abcdefgh\x00", "abcdefghij"   # a NUL just past the 8-character slice; a storable language longer
LANG_ROUTES = {   # the four portal reads that slice their lang query to 8 characters, each with its other arguments
    "i18n_keys": dict(namespace=None),
    "i18n_key_history": dict(key_id="k1"),
    "i18n_approved_list": dict(namespace=None, q=None, offset=0, limit=50),
    "i18n_proposal_queue": dict(status="pending", namespace=None, q=None, offset=0, limit=50),
}
NO_GRANT = (403, "no translate grant for this language")


def _portal_caller(monkeypatch, steam_id):
    async def _portal_auth(request, db):
        return steam_id
    monkeypatch.setattr(main, "_portal_auth", _portal_auth)


def _lang_call(fn, name, lang, db):
    if name in LANG_ROUTES:
        return fn(request=None, lang=lang, db=db, **LANG_ROUTES[name])
    return fn(payload={"key_id": "k1", "language_code": lang}, request=None, db=db)


@pytest.mark.parametrize("name", LANG_ROUTES)
def test_z11_slice_each_portal_read_refuses_a_nul_just_past_the_8_character_slice(monkeypatch, name):
    calls = _admin_calls(monkeypatch, True)
    _portal_caller(monkeypatch, ADMIN)
    db = _Db()
    assert _refused(_lang_call(getattr(main, name), name, PAST_LANG, db)) == (422, _detail("lang")), name
    assert db.log == [] and calls == [], (name, db.log, calls)


@pytest.mark.parametrize("name", ["i18n_propose", "i18n_revert"])
def test_z11_slice_propose_and_revert_refuse_a_nul_just_past_the_8_character_slice(monkeypatch, name):
    calls = _admin_calls(monkeypatch, True)
    _portal_caller(monkeypatch, ADMIN)
    db = _Db()
    assert _refused(_lang_call(getattr(main, name), name, PAST_LANG, db)) == (422, _detail("language_code")), name
    assert db.log == [] and calls == [], (name, db.log, calls)


@pytest.mark.parametrize("name", LANG_ROUTES)
def test_z11_slice_control_a_storable_language_longer_than_the_slice_is_read_as_its_slice(monkeypatch, name):
    calls = _admin_calls(monkeypatch, False)
    _portal_caller(monkeypatch, MOD)
    db = _Db()      # no grant scripted: the role read binds the slice, finds none, and the route refuses, as on main
    assert _refused(_lang_call(getattr(main, name), name, LONG_LANG, db)) == NO_GRANT, name
    assert calls == [MOD] and "abcdefgh" in db.binds() and LONG_LANG not in db.binds(), (name, calls, db.log)


def test_z11_slice_control_a_storable_language_code_longer_than_the_slice_keeps_its_answer(monkeypatch):
    calls = _admin_calls(monkeypatch, False)
    _portal_caller(monkeypatch, MOD)
    db = _Db()      # propose: the slice is no shipped language, refused 400 before any read, as on main
    status, detail = _refused(_lang_call(main.i18n_propose, "i18n_propose", LONG_LANG, db))
    assert status == 400 and detail.startswith("unsupported language"), (status, detail)
    assert db.log == [] and calls == [], (db.log, calls)
    db = _Db()      # revert: the role read binds the slice and finds no grant, as on main
    assert _refused(_lang_call(main.i18n_revert, "i18n_revert", LONG_LANG, db)) == NO_GRANT
    assert calls == [MOD] and "abcdefgh" in db.binds() and LONG_LANG not in db.binds(), (calls, db.log)


@pytest.mark.parametrize("name", list(LANG_ROUTES) + ["i18n_revert"])
def test_z11_slice_negative_control_without_the_routes_check_the_role_read_binds_the_slice(monkeypatch, name):
    calls = _admin_calls(monkeypatch, False)
    _portal_caller(monkeypatch, MOD)
    route = _without(getattr(main, name), '_query_text_or_422(lang, "%s"); ' % (
        "lang" if name in LANG_ROUTES else "language_code"))
    db = _Db()
    assert _refused(_lang_call(route, name, PAST_LANG, db)) == NO_GRANT, name
    assert calls == [MOD] and "abcdefgh" in db.binds(), (name, calls, db.log)


def test_z11_slice_negative_control_without_its_check_propose_refuses_the_slice_as_unsupported(monkeypatch):
    _admin_calls(monkeypatch, True)
    _portal_caller(monkeypatch, ADMIN)
    route = _without(main.i18n_propose, '_query_text_or_422(lang, "language_code"); ')
    status, detail = _refused(_lang_call(route, "i18n_propose", PAST_LANG, _Db()))
    assert status == 400 and detail.startswith("unsupported language"), (status, detail)


# ---------------------------------------------------------------- headers: the parser refuses a NUL

def _serve_once(http, raw):
    """One raw request to a uvicorn server on a free local port, the app a recorder. Answers the status line
    and the app's calls. The api runs uvicorn[standard] 0.30.6 (requirements.txt), whose automatic choice of
    HTTP implementation is httptools; h11 is its other one. The case skips where uvicorn or that implementation
    is not installed: the api image installs both, an environment built without the api's requirements may not."""
    import socket
    import threading
    import time
    uvicorn = pytest.importorskip("uvicorn")
    pytest.importorskip(http)

    calls = []

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return
        calls.append([k for k, _v in scope["headers"]])
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
        await send({"type": "http.response.body", "body": b"ok"})

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, http=http, lifespan="off", log_level="warning",
                                           access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(250):
            if server.started:
                break
            time.sleep(0.02)
        assert server.started, "the test server did not start"
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(raw)
            got = b""
            while b"\r\n" not in got:
                part = conn.recv(4096)
                if not part:
                    break
                got += part
        return got.split(b"\r\n", 1)[0], calls
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


@pytest.mark.parametrize("http", ["httptools", "h11"])
@pytest.mark.parametrize("header", ["X-Internal-Key", "X-Actor-Discord-Id"])
def test_a_header_holding_a_nul_never_reaches_the_app(http, header):
    """The internal routes read these two headers, and no route checks them for a NUL: a NUL in a header value is
    refused by the server's HTTP parser, before any app code runs. A header value is read as bytes and decoded
    one byte to one character, so it can carry no lone surrogate."""
    line, calls = _serve_once(http, b"GET /x HTTP/1.1\r\nHost: t\r\n" + header.encode()
                              + b": 12\x0034\r\nConnection: close\r\n\r\n")
    assert line.startswith(b"HTTP/1.1 400"), line
    assert calls == [], calls
    line, calls = _serve_once(http, b"GET /x HTTP/1.1\r\nHost: t\r\n" + header.encode()   # control
                              + b": 1234\r\nConnection: close\r\n\r\n")
    assert line == b"HTTP/1.1 200 OK" and calls == [[b"host", header.lower().encode(), b"connection"]], (line, calls)


# ---------------------------------------------------------------- live: the premise

@live
@pytest.mark.parametrize("value", UNBINDABLE, ids=["nul", "nul-inside", "surrogate", "surrogate-inside"])
def test_the_premise_a_text_bind_of_each_value_fails_on_postgresql(value):
    import asyncpg

    async def run():
        conn = await asyncpg.connect(DSN.replace("+asyncpg", ""))
        try:
            with pytest.raises(Exception):
                await conn.fetchval("SELECT CAST($1 AS text)", value)
            assert await conn.fetchval("SELECT CAST($1 AS text)", "open") == "open"   # control
        finally:
            await conn.close()
    asyncio.run(run())
