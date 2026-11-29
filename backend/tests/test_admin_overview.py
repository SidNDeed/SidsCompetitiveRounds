"""ADMIN-OVERVIEW-1 without a database: the grouping of the moderator words,
the axes, the small shapes, the kept answer, the three routes' gates and
places, the 503, the activity loop, and the primary-only start of it. The
statements against a real PostgreSQL are test_admin_overview_pg.py's."""
import ast
import asyncio
import inspect
import os
import re
import textwrap
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError
from starlette.routing import Match

import admin_overview as ao
import main
import modlog
import read_gate

ROUTES = {
    "/api/v1/admin/overview": (main.admin_overview_read, "overview", {"admin_steam_id": "A"}, ""),
    "/api/v1/admin/bans/ended": (main.admin_bans_ended, "bans_ended",
                                 {"admin_steam_id": "A", "limit": 20, "offset": 0, "search": ""}, ""),
    "/api/v1/admin/player-file": (main.admin_player_file, "player_file",
                                  {"admin_steam_id": "A", "target_steam_id": "123"}, "123"),
}
PATHS = list(ROUTES)


def _run(coro):
    return asyncio.run(coro)


def _kept_in_the_process():
    return ((ao._kept, ("at", "body")), (ao._usual, ("at", "value")), (ao._builder, ("loop", "lock")),
            (ao._usual_guard, ("loop", "lock")))


@pytest.fixture(autouse=True)
def _nothing_kept():
    for d, keys in _kept_in_the_process():
        for k in keys:
            d[k] = None
    yield
    for d, keys in _kept_in_the_process():
        for k in keys:
            d[k] = None


# ── the moderator words ──────────────────────────────────────────────────────

GROUPS = ("m_bans", "m_mutes", "m_deleted", "m_results", "m_reversed", "m_other")


def _group_problems(groups) -> list:
    out = []
    if tuple(groups) != GROUPS:
        out.append(f"groups {list(groups)}")
    for word in modlog.ACTIONS:
        held = [g for g, words in groups.items() if word in words]
        if word in modlog.READ_ACTIONS:
            if held:
                out.append(f"the read {word} stands in {held}")
        elif len(held) != 1:
            out.append(f"{word} stands in {held}")
    for g, words in groups.items():
        for word in words:
            if word not in modlog.ACTIONS:
                out.append(f"{g} holds {word}, which modlog.ACTIONS does not")
    return out


def test_every_moderator_word_stands_in_exactly_one_group_and_no_read_in_any():
    assert len(modlog.ACTIONS) >= 40 and "evidence_report" in modlog.READ_ACTIONS
    assert _group_problems(ao.ACTION_GROUPS) == []


@pytest.mark.parametrize("group,change", [
    ("m_bans", lambda s: s - {"ban"}), ("m_mutes", lambda s: s - {"chat_mute"}),
    ("m_other", lambda s: s | {"ban"}), ("m_reversed", lambda s: s | {"evidence_report"}),
    ("m_results", lambda s: s | {"no_such_word"}), ("m_deleted", lambda s: s - {"chat_delete"})])
def test_mutant_a_word_in_no_group_or_in_two_turns_the_check_red(group, change):
    mutant = dict(ao.ACTION_GROUPS)
    mutant[group] = frozenset(change(mutant[group]))
    assert mutant[group] != ao.ACTION_GROUPS[group]
    problems = _group_problems(mutant)
    print("RED", problems)
    assert len(problems) == 1, problems
    assert _group_problems(ao.ACTION_GROUPS) == []


def test_group_of_counts_an_unknown_stored_word_as_other_and_a_read_in_none():
    assert ao.group_of("ban") == "m_bans" and ao.group_of("a_word_of_an_old_build") == "m_other"
    assert [ao.group_of(w) for w in sorted(modlog.READ_ACTIONS)] == [None] * len(modlog.READ_ACTIONS)


# ── the axes ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("now,last_day,first_day,last_hour,first_month,last_month", [
    (datetime(2026, 11, 23, 23, 59, 59, 999000, tzinfo=timezone.utc), "2026-11-23", "2026-10-25",
     "2026-11-23T23:00:00Z", "2025-12", "2026-11"),
    (datetime(2026, 11, 24, 0, 0, tzinfo=timezone.utc), "2026-11-24", "2026-10-26",
     "2026-11-24T00:00:00Z", "2025-12", "2026-11"),
    (datetime(2026, 1, 31, 20, 30, tzinfo=timezone(timedelta(hours=-5))), "2026-02-01", "2026-01-03",
     "2026-02-01T01:00:00Z", "2025-03", "2026-02"),
    (datetime(2026, 12, 31, 12, tzinfo=timezone.utc), "2026-12-31", "2026-12-02",
     "2026-12-31T12:00:00Z", "2026-01", "2026-12")])
def test_the_axes_are_utc_complete_and_oldest_first(now, last_day, first_day, last_hour, first_month, last_month):
    days, hours, months = ao.day_axis(now), ao.hour_axis(now), ao.month_axis(now)
    assert (len(days), len(hours), len(months)) == (30, 168, 12)
    assert (days[0].isoformat(), days[-1].isoformat()) == (first_day, last_day)
    assert all(b - a == timedelta(days=1) for a, b in zip(days, days[1:]))
    assert ao.iso(hours[-1]) == last_hour and all(b - a == timedelta(hours=1) for a, b in zip(hours, hours[1:]))
    assert (months[0], months[-1]) == (first_month, last_month) and len(set(months)) == 12 == len(sorted(months))
    assert months == sorted(months)


def test_iso_is_utc_with_a_z():
    assert ao.iso(None) is None
    assert ao.iso(datetime(2026, 11, 24, 1, 2, 3)) == "2026-11-24T01:02:03Z"
    assert ao.iso(datetime(2026, 11, 24, 1, 2, 3, tzinfo=timezone(timedelta(hours=2)))) == "2026-11-23T23:02:03Z"


def test_average7_is_the_seven_full_days_before_today():
    series = [1000] * 22 + [1, 2, 3, 4, 5, 6, 8] + [500]
    assert len(series) == 30 and ao.average7(series) == round(29 / 7, 1) == 4.1


@pytest.mark.parametrize("rows,words,players", [
    ([], [], []),
    ([("1.41.0", 5)], ["1.41.0"], [5]),
    ([("b", 2), ("a", 2), ("c", 9)], ["c", "a", "b"], [9, 2, 2]),
    ([("x" * 17, 50), ("y" * 16, 1)], ["y" * 16, "other"], [1, 50]),
    ([(f"v{i}", 20 - i) for i in range(8)], [f"v{i}" for i in range(8)], [20 - i for i in range(8)]),
    ([(f"v{i}", 20 - i) for i in range(9)], [f"v{i}" for i in range(7)] + ["other"],
     [20 - i for i in range(7)] + [13 + 12]),
    ([(f"v{i}", 20 - i) for i in range(8)] + [("z" * 40, 3)], [f"v{i}" for i in range(7)] + ["other"],
     [20 - i for i in range(7)] + [13 + 3]),
    ([("other", 4), ("1.0", 1)], ["1.0", "other"], [1, 4])])
def test_versions_at_most_eight_words_the_most_used_first_other_last(rows, words, players):
    assert ao.version_words(rows) == (words, players) and len(words) <= 8
    assert sum(players) == sum(n for _, n in rows)


@pytest.mark.parametrize("dcs,decided,share", [(0, 0, None), (0, 10, 0.0), (1, 2, 0.3333), (5, 0, 1.0)])
def test_the_share_is_a_fraction_of_decided_and_disconnects(dcs, decided, share):
    assert ao._share(dcs, decided) == share


# ── the kept answer ──────────────────────────────────────────────────────────

class _Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_one_answer_is_kept_twenty_seconds_and_shared():
    clock, built = _Clock(), []

    async def make():
        built.append(clock.t)
        return {"n": len(built)}

    async def go():
        assert (await ao.shared_overview(make, clock=clock)) == {"n": 1}
        clock.t += 19.9
        assert (await ao.shared_overview(make, clock=clock)) == {"n": 1}
        clock.t += 0.2
        assert (await ao.shared_overview(make, clock=clock)) == {"n": 2}
    _run(go())
    assert len(built) == 2 and ao.KEEP_S == 20.0


def test_the_age_counts_from_the_start_of_the_build():
    clock = _Clock()

    async def make():
        clock.t += 4.0
        return {"at": clock.t}

    async def go():
        first = await ao.shared_overview(make, clock=clock)
        clock.t += 17.0
        assert (await ao.shared_overview(make, clock=clock)) != first
    _run(go())


def test_one_builder_at_a_time_and_the_others_get_its_answer():
    running, most, built = [0], [0], [0]

    async def make():
        running[0] += 1
        most[0] = max(most[0], running[0])
        built[0] += 1
        await asyncio.sleep(0.05)
        running[0] -= 1
        return {"n": built[0]}

    async def go():
        return await asyncio.gather(*(ao.shared_overview(make) for _ in range(8)))
    assert _run(go()) == [{"n": 1}] * 8 and most == [1] and built == [1]


def test_a_waiter_gives_up_at_its_bound_and_the_builder_is_not_disturbed():
    clock, built = _Clock(), []
    clock.t = __import__("time").monotonic()

    async def make():
        built.append(1)
        await asyncio.sleep(0.3)
        return {"ok": 1}

    async def go():
        first = asyncio.ensure_future(ao.shared_overview(make, clock=clock))
        await asyncio.sleep(0.02)
        with pytest.raises(ao.Unavailable):
            await ao.shared_overview(make, wait_s=0.05, clock=clock)
        assert (await first) == {"ok": 1} and built == [1]
        assert (await ao.shared_overview(make, clock=clock)) == {"ok": 1} and built == [1]
        clock.t += ao.KEEP_S + 1                       # the kept answer is over: the next call asks the lock
        assert (await ao.shared_overview(make, wait_s=0.05, clock=clock)) == {"ok": 1}
        assert built == [1, 1]
    _run(go())


def test_a_failed_build_keeps_nothing_and_frees_the_builder():
    async def bad():
        raise OSError("gone")

    async def good():
        return {"ok": 1}

    async def go():
        with pytest.raises(OSError):
            await ao.shared_overview(bad)
        assert ao._kept["at"] is None and ao._kept["body"] is None
        assert (await ao.shared_overview(good)) == {"ok": 1}
    _run(go())


def _failed_refresh_problems(shared) -> list:
    """From a kept answer that has expired: a build that fails, then the next
    call. Every way the kept answer and its time are not cleared, or the next
    call does not build."""
    clock, built, problems = _Clock(), [], []

    async def make():
        built.append(clock.t)
        return {"n": len(built)}

    async def bad():
        raise OSError("gone")

    async def go():
        await shared(make, clock=clock)
        clock.t += ao.KEEP_S + 1
        with pytest.raises(OSError):
            await shared(bad, clock=clock)
        if (ao._kept["at"], ao._kept["body"]) != (None, None):
            problems.append(f"kept after the failure: {ao._kept}")
        if (await shared(make, clock=clock)) != {"n": 2} or len(built) != 2:
            problems.append(f"the next call did not build: {built}")
    _run(go())
    return problems


def test_a_failed_refresh_of_a_kept_expired_answer_clears_it_and_the_next_call_builds():
    assert _failed_refresh_problems(ao.shared_overview) == []


_CLEARING = '            _kept["at"], _kept["body"] = None, None\n            raise\n'


def test_mutant_the_clearing_out_is_red():
    """The failed build's clearing taken out: the expired answer and its time
    stay kept. The unchanged copy clears them."""
    problems = _failed_refresh_problems(_changed(ao.shared_overview, _CLEARING, "            raise\n"))
    print("RED", problems)
    assert len(problems) == 1 and problems[0].startswith("kept after the failure"), problems
    for k in ("at", "body"):
        ao._kept[k] = None
    assert _failed_refresh_problems(_changed(ao.shared_overview, _CLEARING, _CLEARING)) == []


def test_a_cancelled_builder_frees_the_place():
    async def slow():
        await asyncio.sleep(30)

    async def good():
        return {"ok": 1}

    async def go():
        t = asyncio.ensure_future(ao.shared_overview(slow))
        await asyncio.sleep(0.02)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert (await ao.shared_overview(good, wait_s=0.1)) == {"ok": 1}
    _run(go())


# ── the usual share ──────────────────────────────────────────────────────────

def _usual_reads(usual, callers=6):
    """The statements that `callers` calls of `usual` send when they arrive at
    once on a cold process, and what each call answers. The read takes a
    while, so the others arrive while the first one runs."""
    sent = []

    class _Row:
        def scalar(self):
            return 0.25

    class _UsualDb:
        async def execute(self, stmt, params=None):
            sent.append(str(stmt))
            await asyncio.sleep(0.05)
            return _Row()

    async def go():
        return await asyncio.gather(*(usual(_UsualDb()) for _ in range(callers)))
    return sent, _run(go())


def test_several_cold_calls_of_the_usual_share_at_once_send_its_statement_once():
    sent, got = _usual_reads(ao.dc_share_usual)
    assert sent == [ao.SQL_USUAL] and got == [0.25] * 6, (len(sent), got)


_SECOND_QUESTION = '    async with _usual_lock():\n        if _usual_fresh(clock):\n            return _usual["value"]\n'


def test_mutant_the_usual_shares_second_freshness_question_out_is_red():
    """The freshness not asked again once the lock is held: every caller that
    waited sends the statement itself. The unchanged copy sends it once."""
    sent, got = _usual_reads(_changed(ao.dc_share_usual, _SECOND_QUESTION, "    async with _usual_lock():\n"))
    print("RED", len(sent), "statements from six cold calls at once")
    assert len(sent) == 6 and got == [0.25] * 6, (len(sent), got)
    ao._usual["at"] = None
    sent, _ = _usual_reads(_changed(ao.dc_share_usual, _SECOND_QUESTION, _SECOND_QUESTION))
    assert len(sent) == 1, len(sent)


# ── the three routes ─────────────────────────────────────────────────────────

def _route(path):
    (r,) = [r for r in main.app.routes if getattr(r, "path", None) == path]
    return r


def _answers(path, method="GET"):
    scope = {"type": "http", "method": method, "path": path, "headers": []}
    return [r for r in main.app.routes if r.matches(scope)[0] is Match.FULL]


@pytest.mark.parametrize("path", PATHS)
def test_no_earlier_pattern_answers_the_path_first(path):
    """The one condition on the handlers' place: of the routes of the app, in
    order, the first that fully matches a GET of the path is the route's own."""
    first = _answers(path)[0]
    assert first is _route(path) and first.methods == {"GET"}, [r.path for r in _answers(path)]


def test_control_the_order_check_sees_a_pattern_that_stands_earlier():
    """A wildcard route of the app answers its own path, so the check above
    is able to see one."""
    assert _answers("/api/v1/players/123")[0].path == "/api/v1/players/{steam_id}"


def _class_problems(path, signed) -> list:
    names = {p.name for p in _route(path).dependant.query_params}
    out = [f"{n} is not declared" for n in ("admin_steam_id", "hmac_signature") if n not in names]
    if path not in signed:
        out.append("not in the read gate's class of admin-signed reads")
    return out


@pytest.mark.parametrize("path", PATHS)
def test_the_two_signature_parameters_are_declared_and_the_class_is_admin_signed(path):
    assert _class_problems(path, read_gate.ADMIN_SIGNED) == []


@pytest.mark.parametrize("path", PATHS)
def test_mutant_the_class_without_the_path_is_red(path):
    problems = _class_problems(path, read_gate.ADMIN_SIGNED - {path})
    print("RED", path, problems)
    assert problems == ["not in the read gate's class of admin-signed reads"]


class _Db:
    """Records each statement's text; every read past the first fails."""

    def __init__(self):
        self.seen = []

    async def execute(self, stmt, params=None):
        self.seen.append(str(stmt))
        return None


def _handler_call(handler, path, db, signature="sig"):
    _, _, kw, _ = ROUTES[path]
    return _run(handler(**kw, hmac_signature=signature, db=db))


def _gate_problems(handler, path, monkeypatch) -> list:
    """Every way a handler misses its gate: the signature check is called
    once, with the action word and the target of the contract, before any
    statement but the timeout, and its refusal is the answer."""
    _, action, kw, target = ROUTES[path]
    calls, db = [], _Db()

    async def refuse(d, admin, word, tgt, sig):
        calls.append((admin, word, tgt, sig, list(db.seen)))
        raise HTTPException(403, "Not an admin")
    ns = handler.__globals__
    monkeypatch.setitem(ns, "_require_admin", refuse)
    for d in (ao._kept, ao._usual):
        d["at"] = None
    problems = []
    try:
        _handler_call(handler, path, db)
        problems.append("answered")
    except HTTPException as e:
        if (e.status_code, e.detail) != (403, "Not an admin"):
            problems.append(f"answered {e.status_code} {e.detail}")
    except Exception as e:                      # the read ran on a stub
        problems.append(f"went on past the gate: {type(e).__name__}")
    if calls != [("A", action, target, "sig", ["SET LOCAL statement_timeout = '5s'"])]:
        problems.append(f"gate calls {calls}")
    if db.seen != ["SET LOCAL statement_timeout = '5s'"]:
        problems.append(f"statements {len(db.seen)}")
    return problems


def _changed(handler, old, new):
    """The function's own source with one change, defined in a copy of its
    module's namespace (the copy of the mutant; the module's file is not
    edited). The copy's names are the module's objects, so its kept state is
    the module's."""
    src = textwrap.dedent(inspect.getsource(handler))
    src = src[src.index("async def "):]
    assert src.count(old) == 1, (old, src.count(old))
    ns = dict(handler.__globals__)
    exec(compile(src.replace(old, new), "<mutant>", "exec"), ns)
    return ns[handler.__name__]


@pytest.mark.parametrize("path", PATHS)
def test_the_gate_stands_first_with_the_contracts_words(path, monkeypatch):
    assert _gate_problems(ROUTES[path][0], path, monkeypatch) == []


@pytest.mark.parametrize("path", PATHS)
def test_mutant_the_route_without_its_gate_is_red(path, monkeypatch):
    handler, action, _, target = ROUTES[path]
    tgt = "target_steam_id" if target else '""'
    line = f'await _require_admin(db, admin_steam_id, "{action}", {tgt}, hmac_signature)'
    for old, new in ((line, "pass"), (f'"{action}"', '"another_word"')):
        problems = _gate_problems(_changed(handler, old, new), path, monkeypatch)
        print("RED", path, new, problems)
        assert problems and any("gate calls" in p for p in problems), problems
    assert _gate_problems(_changed(handler, line, line), path, monkeypatch) == []


@pytest.mark.parametrize("path", PATHS)
def test_the_real_gate_refuses_everyone_but_an_admin_with_the_routes_own_signature(path, monkeypatch):
    """The real _require_admin: 403 without the roster (a chat moderator is
    not on it), 403 with another action's signature, and past the gate with
    its own."""
    handler, action, _, target = ROUTES[path]
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", "test-secret")

    def sig(word):
        import hashlib
        import hmac
        return hmac.new(b"test-secret", f"admin:A:{word}:{target}".encode(), hashlib.sha256).hexdigest()

    async def is_admin(d, sid):
        return sid == "A" and roster[0]
    monkeypatch.setattr(main, "_is_admin", is_admin)

    class Past(Exception):
        pass

    async def past(*a, **k):
        raise Past()
    monkeypatch.setattr(ao, "shared_overview", past)
    monkeypatch.setattr(ao, "ended_bans", past)
    monkeypatch.setattr(ao, "player_file", past)
    roster = [True]
    for word, on, detail in ((action, False, "Not an admin"), ("banned_users", True, "Bad admin signature")):
        roster[0] = on
        with pytest.raises(HTTPException) as e:
            _handler_call(handler, path, _Db(), sig(word))
        assert (e.value.status_code, e.value.detail) == (403, detail)
    roster[0] = True
    with pytest.raises(HTTPException) as e:
        _handler_call(handler, path, _Db(), None)
    assert (e.value.status_code, e.value.detail) == (403, "Bad admin signature")
    with pytest.raises(Past):
        _handler_call(handler, path, _Db(), sig(action))


@pytest.mark.parametrize("fault", [OperationalError("x", {}, Exception("x")), OSError("down"),
                                   TimeoutError(), ao.Unavailable("busy")])
def test_a_question_that_fails_is_503_and_keeps_nothing(fault, monkeypatch):
    async def ok(*a, **k):
        return None

    async def fail(*a, **k):
        raise fault
    monkeypatch.setattr(main, "_require_admin", ok)
    monkeypatch.setattr(ao, "build", fail)
    monkeypatch.setattr(main, "_presence_online_ids_shown", lambda db: _empty())
    with pytest.raises(HTTPException) as e:
        _handler_call(main.admin_overview_read, PATHS[0], _Db())
    assert (e.value.status_code, e.value.detail) == (503, "admin_overview_unavailable")
    assert ao._kept["at"] is None


async def _empty():
    return []


def test_the_gate_stands_before_the_kept_answer(monkeypatch):
    """A kept answer is handed to nobody the gate refuses."""
    ao._kept["at"], ao._kept["body"] = __import__("time").monotonic(), {"kept": 1}

    async def refuse(*a):
        raise HTTPException(403, "Not an admin")
    monkeypatch.setattr(main, "_require_admin", refuse)
    with pytest.raises(HTTPException) as e:
        _handler_call(main.admin_overview_read, PATHS[0], _Db())
    assert e.value.status_code == 403

    async def ok(*a):
        return None
    monkeypatch.setattr(main, "_require_admin", ok)
    assert _handler_call(main.admin_overview_read, PATHS[0], _Db()) == {"kept": 1}


def test_the_standby_holds_no_presence_map(monkeypatch):
    """`online` and the presence's online half are null on the standby, the
    map's on the primary."""
    async def ok(*a, **k):
        return None
    got = {}

    async def build(db, **kw):
        got["overview"] = kw["online"]
        return {}

    async def pfile(db, sid, **kw):
        got["file"] = kw["online"]
        return {}
    monkeypatch.setattr(main, "_require_admin", ok)
    monkeypatch.setattr(ao, "build", build)
    monkeypatch.setattr(ao, "player_file", pfile)
    monkeypatch.setattr(main, "_presence_online_ids_shown", lambda db: _ids())
    monkeypatch.setattr(main, "_presence_online_ids", lambda: ["123"])
    for replica, want in ((True, {"overview": None, "file": None}), (False, {"overview": 2, "file": True})):
        monkeypatch.setattr(main, "IS_REPLICA", replica)
        ao._kept["at"] = None
        _handler_call(main.admin_overview_read, PATHS[0], _Db())
        _handler_call(main.admin_player_file, PATHS[2], _Db())
        assert got == want


async def _ids():
    return ["1", "2"]


def test_an_unknown_player_is_404_and_a_value_no_read_can_match_is_answered_before_any_bind(monkeypatch):
    """Once the gate has passed (a stub here) and before any statement binds
    the value: the file's target outside the domain (main._mod_target_ok) is
    404 unknown_player; the ended list's search that no text bind can carry
    (main._search_holds_no_text) is the empty page, the contract's two keys, with the
    defaults and with limit 7 and offset 3. Each sends the timeout alone, and
    the gate ran before the answer."""
    gate = []

    async def ok(d, admin, word, target, sig):
        gate.append((word, list(d.seen)))

    async def none(*a, **k):
        return None

    async def unreached(*a, **k):
        raise AssertionError("the read was called")
    monkeypatch.setattr(main, "_require_admin", ok)
    monkeypatch.setattr(ao, "player_file", none)
    with pytest.raises(HTTPException) as e:
        _handler_call(main.admin_player_file, PATHS[2], _Db())
    assert (e.value.status_code, e.value.detail) == (404, "unknown_player")
    monkeypatch.setattr(ao, "player_file", unreached)
    monkeypatch.setattr(ao, "ended_bans", unreached)
    timeout = ["SET LOCAL statement_timeout = '5s'"]
    for bad in ("", "\x00", "12\x0034", "\ud800", "1" * 21, "12a", " 12", "١"):
        gate.clear()
        db = _Db()
        with pytest.raises(HTTPException) as e:
            _run(main.admin_player_file(admin_steam_id="A", target_steam_id=bad, hmac_signature="s", db=db))
        assert (e.value.status_code, e.value.detail, db.seen) == (404, "unknown_player", timeout), ascii(bad)
        assert gate == [("player_file", timeout)], ascii(bad)
    for bad in ("\x00", "a\x00b", "\ud800"):
        for page in ({"limit": 20, "offset": 0}, {"limit": 7, "offset": 3}):
            gate.clear()
            db = _Db()
            got = _run(main.admin_bans_ended(admin_steam_id="A", hmac_signature="s", search=bad, db=db, **page))
            assert (got, db.seen) == ({"bans": [], "total": 0}, timeout), (ascii(bad), page, got)
            assert gate == [("bans_ended", timeout)], ascii(bad)


def _ban_list_calls(monkeypatch, active=None):
    """Both ban lists with the gate a stub, for each search no text bind
    carries and two pages: (search, list, answer, statements sent, gate words).
    `active` stands in for the active list's handler (a mutant's copy)."""
    gate, out = [], []

    async def ok(d, admin, word, target, sig):
        gate.append(word)

    async def unreached(*a, **k):
        raise AssertionError("the read was called")
    monkeypatch.setattr(main, "_require_admin", ok)
    monkeypatch.setattr(ao, "ended_bans", unreached)
    for bad in ("\x00", "a\x00b", "\ud800", "x\udfffy"):
        for limit, offset in ((None, 0), (7, 3)):
            for name, call in (
                    ("active", lambda db: (active or main.admin_list_bans)(
                        admin_steam_id="A", hmac_signature="s", search=bad, limit=limit, offset=offset, db=db)),
                    ("ended", lambda db: main.admin_bans_ended(
                        admin_steam_id="A", hmac_signature="s", search=bad, limit=limit or 20, offset=offset, db=db))):
                gate.clear()
                db = _Db()
                try:
                    got = _run(call(db))
                except Exception as ex:   # a mutant's statement reaches the stand-in session, which answers nothing
                    got = type(ex).__name__
                out.append((ascii(bad), name, (limit, offset), got, list(db.seen), list(gate)))
    return out


def test_one_rule_answers_both_ban_lists_empty_page_for_a_search_no_text_bind_carries(monkeypatch):
    """Part A's owed item, in part B (the integrator's ruling of 2026-11-29T03:13:35Z, point 4): both ban
    lists ask ONE rule, main._search_holds_no_text. A search that holds a NUL or a lone surrogate is each
    list's own empty page (the active list's four keys, the ended list's two) once the admin check (a stub
    here) has passed, for both pages, and no statement is sent after the check: the active list sends none
    at all, the ended list its timeout alone, before the check. A search a text bind carries is no such
    search. Each handler asks the rule once and no other test of the search."""
    timeout = ["SET LOCAL statement_timeout = '5s'"]
    rows = _ban_list_calls(monkeypatch)
    assert len(rows) == 16, len(rows)
    for bad, name, (limit, offset), got, seen, gate in rows:
        if name == "active":
            want = ({"bans": [], "total": 0, "limit": limit, "offset": offset}, [], ["list_bans"])
        else:
            want = ({"bans": [], "total": 0}, timeout, ["bans_ended"])
        assert (got, seen, gate) == want, (bad, name, limit, offset, got, seen, gate)
    for good in ("", "ab", "50%", "١", "�"):
        assert not main._search_holds_no_text(good) and main._pg_text_ok(good), ascii(good)
    for bad in ("\x00", "a\x00b", "\ud800"):
        assert main._search_holds_no_text(bad) and not main._pg_text_ok(bad), ascii(bad)
    for handler in (main.admin_list_bans, main.admin_bans_ended):
        src = inspect.getsource(handler)
        assert src.count("_search_holds_no_text(search)") == 1, handler.__name__
        assert "_pg_text_ok(search)" not in src and '"\\x00" in search' not in src, handler.__name__


def test_mutant_the_active_lists_former_nul_rule_in_place_of_the_one_rule_is_red(monkeypatch):
    """MUTANT with its control: the active list's handler with its former test (a NUL alone) in place of the
    one rule, compiled from its own source in a copy of main's namespace (main.py is not edited). A search
    holding a lone surrogate then reaches the list's statement: the rows of that search are red (a
    statement sent, no empty page), and only those. The real handler, asked before and after, answers every
    row as the one rule says (the control)."""
    def red_rows(rows):
        want = {"active": lambda lim, off: ({"bans": [], "total": 0, "limit": lim, "offset": off}, []),
                "ended": lambda lim, off: ({"bans": [], "total": 0}, ["SET LOCAL statement_timeout = '5s'"])}
        return sorted({(bad, name) for bad, name, (lim, off), got, seen, _ in rows
                       if (got, seen) != want[name](lim, off)})
    assert red_rows(_ban_list_calls(monkeypatch)) == []                               # control before
    src = textwrap.dedent(inspect.getsource(main.admin_list_bans))
    src = src[src.index("async def "):]
    assert src.count("if _search_holds_no_text(search):") == 1
    ns = dict(main.__dict__)
    exec(compile(src.replace("if _search_holds_no_text(search):", 'if "\\x00" in search:'), "<mutant>", "exec"), ns)
    mutant = ns["admin_list_bans"]
    red = red_rows(_ban_list_calls(monkeypatch, active=mutant))
    print("RED", red)
    assert red == [("'\\ud800'", "active"), ("'x\\udfffy'", "active")], red
    assert red_rows(_ban_list_calls(monkeypatch)) == []                               # control after


def test_the_ended_bans_bounds_are_the_contracts():
    params = {p.name: p for p in _route("/api/v1/admin/bans/ended").dependant.query_params}
    meta = [type(m).__name__ + str(getattr(m, "ge", getattr(m, "le", "")))
            for m in params["limit"].field_info.metadata]
    assert meta == ["Ge1", "Le50"], meta


def test_the_modules_source_holds_two_writing_verbs_on_one_table_and_no_word_for_an_address():
    src = inspect.getsource(ao)
    verbs = re.findall(r"\b(INSERT INTO|UPDATE|DELETE FROM)\s+([a-z_]+)", src)
    assert verbs == [("INSERT INTO", "activity_hourly"), ("DELETE FROM", "activity_hourly")], verbs
    assert not re.search(r"ip_addr|client_ip|\bip\b|x-real-ip|forwarded", src, re.I)


# ── the loop ─────────────────────────────────────────────────────────────────

class _Stop(BaseException):
    pass


class _Session:
    def __init__(self, log, fail):
        self.log, self.fail = log, fail

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, stmt, params=None):
        s = " ".join(str(stmt).split())
        self.log.append(s)
        if self.fail(s):
            raise OSError("down")

        class R:
            rowcount = 0
        return R()

    async def commit(self):
        self.log.append("COMMIT")


def _loop(rounds, fail, step=60.0):
    """Run the loop for `rounds` sleeps; the statements it sent, the seconds
    it slept."""
    log, slept, clock = [], [], _Clock()

    async def sleep(s):
        slept.append(s)
        clock.t += step
        if len(slept) >= rounds:
            raise _Stop()

    async def ids(db):
        return ["1", "2", "3"]
    with pytest.raises(_Stop):
        _run(ao.activity_loop(ids, session=lambda: _Session(log, fail), sleep=sleep, clock=clock))
    return log, slept


def test_the_loop_starts_when_the_database_answers_and_reads_every_minute(capsys):
    tries = [0]

    def fail(s):
        if s == "SELECT 1":
            tries[0] += 1
            return tries[0] <= 2
        return False
    log, slept = _loop(5, fail)
    assert slept == [60.0] * 5
    kinds = [s.split()[0] + " " + s.split()[1] for s in log if s != "COMMIT"]
    assert kinds[:3] == ["SELECT 1"] * 3
    assert kinds.count("INSERT INTO") == 3 and kinds.count("DELETE FROM") == 1, kinds
    out = capsys.readouterr().out
    assert out.count("failed") == 1 and "first database answer failed: OSError" in out


def test_a_failure_is_logged_once_an_hour_and_stops_nothing(capsys):
    log, slept = _loop(125, lambda s: s.startswith("INSERT"))
    out = capsys.readouterr().out
    assert len(slept) == 125 and out.count("reading failed: OSError") == 3, out
    assert sum(1 for s in log if s.startswith("INSERT")) == 125


def _failure_lines(capsys, rounds, kinds):
    _loop(rounds, lambda s: any(s.startswith(k) for k in kinds))
    return [ln.split(" failed")[0] for ln in capsys.readouterr().out.splitlines() if "failed" in ln]


def test_each_kind_of_failure_is_logged_once_an_hour(capsys):
    """A reading failure and a prune failure in one hour give two lines; a
    second reading failure of that hour gives none."""
    assert _failure_lines(capsys, 50, ("INSERT", "DELETE")) == ["[ACTIVITY] reading", "[ACTIVITY] prune"]
    assert _failure_lines(capsys, 50, ("INSERT",)) == ["[ACTIVITY] reading"]


def test_mutant_one_hour_for_every_kind_is_red(capsys, monkeypatch):
    src = inspect.getsource(ao.activity_loop)
    changed = src.replace("if what not in failed_at or now - failed_at[what] >= FAIL_LOG_S:",
                          'if "x" not in failed_at or now - failed_at["x"] >= FAIL_LOG_S:'
                          ).replace("failed_at[what] = now", 'failed_at["x"] = now')
    assert changed.count('"x"') == 3
    ns = dict(ao.__dict__)
    exec(compile(changed, "<mutant>", "exec"), ns)
    monkeypatch.setattr(ao, "activity_loop", ns["activity_loop"])
    lines = _failure_lines(capsys, 50, ("INSERT", "DELETE"))
    print("RED", lines)
    assert lines == ["[ACTIVITY] reading"]
    monkeypatch.undo()
    assert len(_failure_lines(capsys, 50, ("INSERT", "DELETE"))) == 2


def test_the_prune_runs_once_a_day_and_again_after_a_failure():
    log, _ = _loop(1441, lambda s: False)
    assert sum(1 for s in log if s.startswith("DELETE")) == 2
    fails = [0]

    def fail(s):
        if s.startswith("DELETE"):
            fails[0] += 1
            return fails[0] == 1
        return False
    log, _ = _loop(5, fail)
    assert sum(1 for s in log if s.startswith("DELETE")) == 2


def _loop_start_problems(tree) -> list:
    """The loop is started once, inside the lifespan, in the branch that the
    primary alone takes (the else of `if IS_REPLICA:`), under _supervised."""
    (life,) = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan"]

    def starts(nodes):
        return sum(1 for root in nodes for n in ast.walk(root)
                   if isinstance(n, ast.Call) and ast.unparse(n) ==
                   "_supervised('activity_hourly', _activity_hourly_loop)")
    primary = [n for n in ast.walk(life) if isinstance(n, ast.If) and ast.unparse(n.test) == "IS_REPLICA"]
    out = []
    if starts([tree]) != 1:
        out.append(f"{starts([tree])} starts")
    if sum(starts(n.orelse) for n in primary) != 1:
        out.append("not in the primary's branch")
    if sum(starts(n.body) for n in primary):
        out.append("in the standby's branch")
    return out


def _main_source():
    with open(main.__file__, encoding="utf-8") as fh:
        return fh.read()


def test_the_loop_is_started_on_the_primary_alone():
    assert _loop_start_problems(ast.parse(_main_source())) == []


def test_mutant_the_loop_started_outside_the_primarys_branch_is_red():
    src = _main_source()
    start = '; tasks.append(asyncio.create_task(_supervised("activity_hourly", _activity_hourly_loop)))'
    assert src.count(start) == 1
    without = src.replace(start, "")
    problems = _loop_start_problems(ast.parse(without))
    print("RED", problems)
    assert problems == ["0 starts", "not in the primary's branch"]


def test_the_migration_and_the_statements_name_one_shape():
    sql = os.path.join(os.path.dirname(main.__file__), "..", "sql")
    with open(os.path.join(sql, "432_activity_hourly.sql"), encoding="utf-8") as fh:
        body = fh.read()
    for line in ("hour       TIMESTAMPTZ PRIMARY KEY", "online     INTEGER NOT NULL", "queue      INTEGER NOT NULL",
                 "updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"):
        assert line in body
    assert "ON CONFLICT (hour) DO UPDATE SET online = GREATEST(activity_hourly.online, EXCLUDED.online)," in \
        ao.SQL_READING
    assert ao.PRUNE_ROWS == 500 and "INTERVAL '9600 hours'" in ao.SQL_PRUNE
