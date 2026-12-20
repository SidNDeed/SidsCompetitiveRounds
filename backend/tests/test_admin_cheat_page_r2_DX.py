"""Lane DX (codex round `rd` on lane D, items of RD-JUDGED.md): the cheat page's
audit row, its time limits, the operator command's refusals, the page shell's
failures, and two points of the counting tool (review_calibrate.py).

  * D1, D2, D7 (finding 16's class): the audit row holds every argument the
    read USES, as the handler parsed it (defaults included), before any other
    query name; a value the handler refused is held as its text and is never
    a target column. The row is compared with the read's own answer and with
    the arguments the handler hands its (real, unstubbed) builder;
  * D12: a NUL in the row's text is stored in a form jsonb can hold, so the
    audited 400 stands;
  * D13: the login's and the operator command's first statement run under the
    reads' limits;
  * D4, D5: the operator command refuses with a stated cause, never a
    traceback;
  * D3: the page shell is answered through the same wrapper as the reads;
  * D6: the counting tool's bounded matches subquery names only the columns
    the statement reads;
  * D9, D10, D11: past the deadline every cohort cut says `complete no`, and
    a check classifies its members once.

No database here: the session is test_admin_cheat_page_fix_b's recorder
(FakeDB). PostgreSQL cases: test_admin_cheat_page_r2_DX_db.py. Ids are made up
apart from Sid's own test accounts (imported from fix_b).
"""
import asyncio
import json
import os
import re
import sys

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import review_calibrate as rc  # noqa: E402
import test_admin_cheat_page_fix_b as fb  # noqa: E402
import test_admin_cheat_page_r2_D as rd  # noqa: E402

ROOT = fb.ROOT
STEAM, STEAM2, MATCH = fb.STEAM, fb.STEAM2, fb.MATCH
PID2 = "00000000-0000-4000-8000-0000000000c2"          # made up
JUNK = "&".join("x%02d=1" % i for i in range(20))
BEFORE_DEFAULT = None                    # the findings read's cursor default: none, no bound (R2 44)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", fb.SECRET)
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", "https://page.example.invalid")
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("absent", None, None))


class _WorldDB(fb.FakeDB):
    """fb.FakeDB that answers only the door's statements and the player
    lookup of the reads (one made-up player, STEAM2); every data statement
    is empty. With jsonb=True an INSERT whose details hold the escape of a
    NUL is refused as PostgreSQL refuses it (22P05)."""

    def __init__(self, jsonb=False, **kw):
        kw.setdefault("players", [{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD}])
        kw.setdefault("admins", {STEAM})
        super().__init__(**kw)
        self.jsonb = jsonb

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        if sql.startswith("SELECT id, steam_id, display_name FROM players"):
            self.log.append(("sql", sql, dict(params or {})))
            rows = [{"id": PID2, "steam_id": STEAM2, "display_name": "Made-up two"}]
            return fb._Res([r for r in rows if r["steam_id"] == (params or {}).get("s")], sql)
        if self.jsonb and sql.startswith("INSERT INTO admin_actions") and "\\u0000" in (params or {}).get("details", ""):
            self.log.append(("sql", sql, dict(params or {})))
            raise rd._db_error("22P05")
        if sql.startswith("INSERT INTO admin_actions") or "FROM admin_users" in sql \
                or sql.startswith(("SET ", "SELECT steam_id FROM players", "SELECT id FROM players",
                                   "SELECT id, discord_id FROM players")):
            return await super().execute(stmt, params)
        self.log.append(("sql", sql, dict(params or {})))
        return fb._Res([], sql)


def _row(db):
    assert len(db.audit_rows) == 1, db.audit_rows
    r = db.audit_rows[0]
    return r, json.loads(r["details"])


def _call(name, query, db):
    return fb._handle(name, fb._req(ROOT + name, query=query.encode(), token=fb._token()), db)


# -- D1: the row holds the values the read used, defaults included ------------------------------------

@pytest.mark.parametrize("query", ["id=" + STEAM2, "days=&id=" + STEAM2], ids=["absent", "empty"])
def test_d1_a_player_read_records_the_days_it_read(query):
    db = _WorldDB()
    body = _call("player", query, db)
    r, d = _row(db)
    assert body["days"] == 90
    assert d["asked"].get("days") == body["days"], d["asked"]
    assert d["asked"].get("id") == STEAM2 and r["t_steam"] == STEAM2


def test_d1_a_player_filtered_findings_read_records_its_default_limit_and_cursor():
    db = _WorldDB()
    body = _call("findings", "player=" + STEAM2, db)
    r, d = _row(db)
    assert body["limit"] == 50
    want = {"days": 30, "limit": 50, "before": BEFORE_DEFAULT, "flags_only": 0, "cheat": None,
            "rule": None, "player": STEAM2}
    assert {k: d["asked"].get(k, "missing") for k in want} == want, d["asked"]
    assert d["asked"]["limit"] == body["limit"]
    assert r["t_steam"] == STEAM2


def test_d1_values_sent_are_recorded_as_the_read_parsed_them():
    db = _WorldDB()
    body = _call("findings", "limit=7&days=3&before=99&player=" + STEAM2, db)
    _r, d = _row(db)
    assert body["limit"] == 7
    assert (d["asked"]["limit"], d["asked"]["days"], d["asked"]["before"]) == (7, 3, 99), d["asked"]


# -- D2: every argument the read uses comes first, before other names ----------------------------------

def test_d2_full_after_many_other_names_is_in_the_row():
    db = _WorldDB()
    with pytest.raises(HTTPException) as e:
        _call("game", JUNK + "&match_id=" + MATCH + "&full=1", db)
    assert e.value.status_code == 404                     # the read ran: the game is unknown
    _r, d = _row(db)
    assert d["asked"].get("full") == 1, d["asked"]
    assert d["asked"].get("match_id") == MATCH.replace("-", "")
    assert len(d["asked"]) == 16                          # the bound (CP_ASKED_MAX) is kept


def test_d2_flags_only_after_many_other_names_is_in_the_row_as_used():
    db = _WorldDB()
    _call("findings", JUNK + "&player=" + STEAM2 + "&flags_only=1", db)
    _r, d = _row(db)
    assert d["asked"].get("flags_only") == 1, d["asked"]
    assert len(d["asked"]) == 16


@pytest.mark.parametrize("name,query", [
    ("game", JUNK + "&match_id=" + MATCH + "&full=1"),
    ("player", JUNK + "&id=" + STEAM2),
    ("findings", JUNK + "&before=99&player=" + STEAM2),
], ids=["game", "player", "findings"])
def test_d1_d2_the_row_holds_exactly_the_arguments_the_handler_hands_its_builder(monkeypatch, name, query):
    """The REAL builder runs (wrapped only to see its arguments): what it is
    handed is what the committed row holds."""
    real = getattr(cp, fb.BUILDERS[name])
    seen = []

    async def spy(*a, **kw):
        seen.append(kw.get("args"))
        return await real(*a, **kw)
    monkeypatch.setattr(cp, fb.BUILDERS[name], spy)
    db = _WorldDB()
    try:
        _call(name, query, db)
    except HTTPException as e:
        assert (name, e.status_code) == ("game", 404), e.detail
    _r, d = _row(db)
    assert len(seen) == 1 and isinstance(seen[0], dict), seen
    assert {k: d["asked"].get(k, "missing") for k in seen[0]} == seen[0], (seen[0], d["asked"])
    assert len(d["asked"]) == 16                          # every used argument held, though 20 others came first


# -- D7: a refused value is text, never a target ---------------------------------------------------------

@pytest.mark.parametrize("name,query,arg,detail", [
    ("player", "id=1", "id", "bad_argument (id)"),
    ("player", "id=12345678901234567890123", "id", "bad_argument (id)"),
    ("findings", "player=12", "player", "bad_argument (player)"),
], ids=["player-short", "player-long", "findings-short"])
def test_d7_a_steam_id_the_read_refuses_is_held_as_text_and_is_no_target(name, query, arg, detail):
    db = _WorldDB()
    with pytest.raises(HTTPException) as e:
        _call(name, query, db)
    assert (e.value.status_code, e.value.detail) == (400, detail)
    r, d = _row(db)
    assert r["t_steam"] is None, r
    assert d["asked"][arg] == query.split("=", 1)[1]
    assert d.get("refused") == detail, d
    assert db.index(lambda x: x[0] == "sql" and x[1].startswith("SELECT id, steam_id, display_name")) is None


def test_d7_another_refused_argument_leaves_the_parsed_target():
    db = _WorldDB()
    with pytest.raises(HTTPException) as e:
        _call("player", "days=0&id=" + STEAM2, db)
    assert (e.value.status_code, e.value.detail) == (400, "bad_argument (days)")
    r, d = _row(db)
    assert r["t_steam"] == STEAM2 and d["asked"]["days"] == "0" and d["refused"] == "bad_argument (days)"


def test_d7_a_refused_game_selector_is_no_target_control():
    db = _WorldDB()
    with pytest.raises(HTTPException) as e:
        _call("game", "match_id=zz", db)
    assert (e.value.status_code, e.value.detail) == (400, "bad_argument (match_id)")
    r, d = _row(db)
    assert r["t_match"] is None and d["asked"]["match_id"] == "zz"


# -- D12: text jsonb can hold ------------------------------------------------------------------------------

def test_d12_a_nul_in_a_refused_selector_keeps_the_audited_400():
    db = _WorldDB(jsonb=True)
    with pytest.raises(HTTPException) as e:
        _call("game", JUNK + "&match_id=ab%00cd", db)
    assert (e.value.status_code, e.value.detail) == (400, "bad_argument (match_id)")
    _r, d = _row(db)
    assert d["asked"]["match_id"] == "ab\ufffdcd" and d.get("nul_replaced") is True, d


def test_d12_a_nul_in_another_name_keeps_the_read():
    db = _WorldDB(jsonb=True)
    with pytest.raises(HTTPException) as e:
        _call("game", "match_id=" + MATCH + "&x%00y=v%00w", db)
    assert e.value.status_code == 404                     # the read ran: the game is unknown
    _r, d = _row(db)
    assert d["asked"].get("x\ufffdy") == "v\ufffdw" and d["nul_replaced"] is True, d


def test_d12_a_row_without_a_nul_is_unmarked_control():
    db = _WorldDB(jsonb=True)
    with pytest.raises(HTTPException):
        _call("game", "match_id=" + MATCH, db)
    _r, d = _row(db)
    assert "nul_replaced" not in d


# -- D13: the first statement of the login and of the operator command under the limits ----------------

def _first_statement_limited(db):
    i = next((n for n, e in enumerate(db.log) if e[0] == "sql" and not e[1].startswith("SET ")), None)
    assert i is not None, db.log
    seen = [e[1] for e in db.log[:i] if e[0] == "sql"]
    assert not any(e[0] in ("commit", "rollback") for e in db.log[:i]), db.log[:i + 1]
    assert sorted(seen) == sorted(rd.LIMITS), db.log[:i + 1]
    assert "FROM players" in db.log[i][1]


def test_d13_the_logins_first_statement_runs_under_both_limits():
    db = _WorldDB()
    r = asyncio.run(cp.cheat_page_session(fb._req(cp.SESSION_PATH, headers=(
        ("X-Internal-Key", fb.SECRET), ("X-Actor-Discord-Id", fb.DISCORD))), db=db))
    assert isinstance(r, dict) and "token" in r, r
    _first_statement_limited(db)


def test_d13_the_operator_commands_first_statement_runs_under_both_limits(monkeypatch, capsys):
    import database
    db = _WorldDB()
    monkeypatch.setattr(database, "async_session", fb._fake_session_factory(db))
    assert asyncio.run(cp._mint_cli(STEAM, 12)) == 0
    capsys.readouterr()
    _first_statement_limited(db)


# -- D4, D5: the operator command's refusals state their cause ---------------------------------------------

def _mint(monkeypatch, db):
    import database
    monkeypatch.setattr(database, "async_session", fb._fake_session_factory(db))
    try:
        return asyncio.run(cp._mint_cli(STEAM, 12))
    except BaseException as e:                            # noqa: BLE001 -- an escape is the red case
        return ("raised", type(e).__name__)


@pytest.mark.parametrize("on", ["players", "admin_users"])
def test_d4_an_account_check_cut_by_the_limits_is_one_plain_refusal(monkeypatch, capsys, on):
    class Locked(_WorldDB):
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if not sql.startswith("SET ") and ("FROM " + on) in sql:
                self.log.append(("sql", sql, dict(params or {})))
                raise rd._db_error("55P03")
            return await super().execute(stmt, params)
    db = Locked()
    code = _mint(monkeypatch, db)
    out = capsys.readouterr()
    assert code == 1, code
    assert out.out == "" and "Traceback" not in out.err
    assert out.err.splitlines() == ["refused: the account check was cut by the time limits "
                                    "(a lock held on its table, or a slow statement); no token is given"], out.err
    assert db.audit_rows == []


def test_d4_another_account_check_failure_is_one_plain_refusal_with_its_class(monkeypatch, capsys):
    db = rd._FailDB(RuntimeError("made-up connection failure"))
    code = _mint(monkeypatch, db)
    out = capsys.readouterr()
    assert code == 1, code
    assert out.out == "" and out.err.splitlines() == [
        "refused: the account check failed (RuntimeError); no token is given"], out.err


def test_d4_a_token_mint_token_refuses_is_one_plain_refusal(monkeypatch, capsys):
    # the class of D4 (an escaped exception of the operator command): no signing key at mint time
    db = _WorldDB()
    import database
    monkeypatch.setattr(database, "async_session", fb._fake_session_factory(db))
    monkeypatch.setattr(cp, "_derived_key", lambda: None)
    try:
        code = asyncio.run(cp._mint_cli(STEAM, 12))
    except BaseException as e:                            # noqa: BLE001 -- an escape is the red case
        code = ("raised", type(e).__name__)
    out = capsys.readouterr()
    assert code == 1, code
    assert out.out == "" and out.err.splitlines() == [
        "refused: a token could not be made (mint_token refused: no signing key, or the hours)"], out.err
    assert db.audit_rows == []


@pytest.mark.parametrize("state", ["55P03", "57014"], ids=["lock_timeout", "statement_timeout"])
def test_d5_an_audit_row_cut_by_the_limits_states_that_cause(monkeypatch, capsys, state):
    class SlowInsert(_WorldDB):
        async def execute(self, stmt, params=None):
            if " ".join(str(stmt).split()).startswith("INSERT INTO admin_actions"):
                raise rd._db_error(state)
            return await super().execute(stmt, params)
    code = _mint(monkeypatch, SlowInsert())
    out = capsys.readouterr()
    assert code == 1 and out.out == ""
    assert out.err.splitlines() == ["refused: the audit row could not be written, so no token is given "
                                    "(cut by the time limits: a lock held on its table, or a slow statement)"], out.err


# -- D3: the page shell through the wrapper ------------------------------------------------------------------

def test_d3_a_failure_of_the_page_shell_is_500_failed_with_the_private_headers(monkeypatch):
    monkeypatch.setitem(sys.modules, "admin_cheat_page_html", None)      # the shell's import fails
    r = rd._app_get(fb.FakeDB(), cp.PAGE_PATH)
    assert (r.status_code, r.headers.get("content-type", "")[:16]) == (500, "application/json"), r.text
    assert r.json() == {"detail": "cheat_page_failed"}
    fb._private(r)


@pytest.mark.parametrize("proto,status", [("https", 200), ("http", 307)])
def test_d3_the_page_shells_answers_carry_the_private_headers(proto, status):
    import httpx
    app = fb._app(fb.FakeDB())

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await c.get(cp.PAGE_PATH, headers={"X-Forwarded-Proto": proto})
    r = asyncio.run(go())
    assert r.status_code == status
    fb._private(r)


# -- D6: the bounded subquery names only the columns the statement reads -------------------------------------

_SUB = re.compile(r"\(SELECT (.*?) FROM matches WHERE created_at <= CAST\(:calib_anchor AS timestamptz\)\) m\b")
_M_COL = re.compile(r"\bm\.([a-z_][a-z0-9_]*)")


@pytest.fixture(scope="module")
def sitting_rs(tmp_path_factory):
    import test_review_calibrate_sitting as sit
    return sit.sitting_rs(tmp_path_factory.mktemp("r2dx_sitting"))


def test_d6_each_bounded_subquery_names_exactly_the_match_columns_its_statement_reads(sitting_rs):
    assert sitting_rs.sitting_rules
    for rule in sitting_rs.sitting_rules:
        raw, _binds = sitting_rs.sitting_statement(rule, "days_back")
        sent = rc.anchored_sitting_sql(raw)
        assert sent is not None, rule.id
        subs = _SUB.findall(" ".join(sent.split()))
        assert subs, (rule.id, sent[:300])
        want = sorted(set(_M_COL.findall(raw)))
        assert want, rule.id
        for cols in subs:
            assert "*" not in cols, (rule.id, cols)
            assert [c.strip() for c in cols.split(",")] == want, (rule.id, cols, want)


@pytest.mark.parametrize("planted", [
    "SELECT m.* FROM matches m WHERE m.ended_at <= now()",
    'SELECT m."ended_at" FROM matches m WHERE m.ended_at <= now()',
], ids=["star", "quoted"])
def test_d6_a_statement_whose_columns_cannot_be_named_is_not_sent(planted):
    assert rc.anchored_sitting_sql(planted) is None


def test_d6_a_planted_statement_names_its_two_columns_control():
    sent = rc.anchored_sitting_sql("SELECT count(*) FROM matches m WHERE m.photon_room_id = :r "
                                   "AND m.ended_at <= now()")
    assert sent == ("SELECT count(*) FROM (SELECT ended_at, photon_room_id FROM matches WHERE created_at <= "
                    "CAST(:calib_anchor AS timestamptz)) m WHERE m.photon_room_id = :r "
                    "AND m.ended_at <= CAST(:calib_anchor AS timestamptz)")


# -- D9, D10, D11: past the deadline, every cut says complete no; one classification -------------------------

def _run(monkeypatch, mode, bump=None, digest=None, cohort=True):
    """_calibrate_main over a planted cohort (rd._members41; its read faked)
    with the clock planted: 0 until `bump` has run, then far past the
    deadline. Returns (code, lines, calls of calibrate_classify)."""
    tick, calls = [0.0], [0]
    members = rd._members41()
    good = rc.cohort_digest(members)

    async def fake(days, deadline_at=None, at=None, rev=None):
        return (rd.AT41, members, {d: 0 for d in rc.COHORT_DOMAINS}) if cohort else None
    monkeypatch.setattr(rc, "_run_cohort", fake)
    monkeypatch.setattr(rc, "_calib_timer", lambda: tick[0])
    real_classify = rc.calibrate_classify

    def counted(*a, **k):
        calls[0] += 1
        return real_classify(*a, **k)
    monkeypatch.setattr(rc, "calibrate_classify", counted)
    if bump is not None:
        real = getattr(rc, bump)

        def bumped(*a, **k):
            out = real(*a, **k)
            tick[0] = 1e9
            return out
        monkeypatch.setattr(rc, bump, bumped)
    argv = (["--cohort-check", "--rev", rd.REV41, "--at", rd.AT41, "--digest", digest or good] if mode == "check"
            else ["--cohort"]) + ["--days", "5", "--deadline-s", "100"]
    code, lines = rc._calibrate_main(argv, 0.0)
    return code, lines, calls[0]


def test_d9_a_differing_digest_that_ends_past_the_deadline_says_complete_no(monkeypatch):
    code, lines, _n = _run(monkeypatch, "check", "cohort_digest", digest="f" * 64)
    assert (code, lines) == (rc.EXIT_REFUSED, ["refused (cohort differs); complete no"])


def test_d9_a_differing_digest_in_time_is_the_plain_refusal_control(monkeypatch):
    code, lines, _n = _run(monkeypatch, "check", None, digest="f" * 64)
    assert (code, lines) == (rc.EXIT_REFUSED, ["refused (cohort differs)"])


def test_d10_a_cohort_run_whose_digest_ends_past_the_deadline_says_complete_no(monkeypatch):
    code, lines, _n = _run(monkeypatch, "cohort", "cohort_digest")
    assert (code, lines) == (rc.EXIT_REFUSED, ["cohort cut (deadline): nothing counted; complete no"])


@pytest.mark.parametrize("mode", ["cohort", "check"])
def test_d10_a_cohort_read_cut_says_complete_no(monkeypatch, mode):
    code, lines, _n = _run(monkeypatch, mode, None, cohort=False)
    assert (code, lines) == (rc.EXIT_REFUSED, ["cohort cut (deadline): nothing counted; complete no"])


def test_d11_a_check_past_the_deadline_classifies_each_member_once(monkeypatch):
    code, lines, n = _run(monkeypatch, "check", "calibrate_classify")
    assert n == 1, n                                         # one member, classified once
    assert code == rc.EXIT_REFUSED and lines[0].endswith("; complete no") and lines[-1] == "report end"


def test_d11_a_check_in_time_classifies_once_and_is_whole_control(monkeypatch):
    code, lines, n = _run(monkeypatch, "check", None)
    assert n == 1 and code == 0 and lines[0].endswith("; complete yes"), (n, code, lines)
