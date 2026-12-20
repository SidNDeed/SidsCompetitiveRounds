"""Lane D of ORDER-R2: who may read the cheat page, the audit row of a read,
the door's time limits, the private headers of a failure, and two points of
the counting tool (review_calibrate.py).

  * Z (builder Z4's stop): the door `page_actor` authorizes only; the audit
    write is reached only from the three reads that write a row (game,
    player, findings), proven with the read gate inventory's own walk;
  * 13: the Discord link and the roster membership are read by ONE
    statement, so a change committed between two reads cannot admit an
    account that was never linked and on the roster at once;
  * 16: the audit row records the arguments the read used first, then other
    query names up to the bound;
  * 17: the account statement and the audit write run under the reads'
    statement_timeout and lock_timeout; an audit row that cannot be written
    in time is 503 `cheat_page_slow` and nothing is read;
  * 42: an ordinary failure during authorization is answered with the
    private headers;
  * 40: the counting tool's anchored sitting statement reads only matches
    created by the anchor, as its four game selectors do;
  * 41: a cohort run or check whose digest or classification ends past the
    deadline is not reported whole.

No database here: the session is test_admin_cheat_page_fix_b's recorder
(FakeDB). The PostgreSQL cases are in test_admin_cheat_page_r2_D_db.py. Ids
are made up apart from Sid's own test accounts (imported from that file).
"""
import asyncio
import json
import os
import re
import sys

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import test_admin_cheat_page_fix_b as fb  # noqa: E402

ROOT = fb.ROOT
STEAM, STEAM2, MATCH = fb.STEAM, fb.STEAM2, fb.MATCH


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", fb.SECRET)
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", "https://page.example.invalid")


class _Sqlstate(Exception):
    def __init__(self, state, msg="made up"):
        super().__init__(msg)
        self.sqlstate = state


def _db_error(state):
    return DBAPIError("made-up statement", {}, _Sqlstate(state))


# -- Z: the door authorizes only ---------------------------------------------------------------

def _route(read):
    import main
    path = cp.API_ROOT + "/" + read
    return next(r for r in main.app.routes
                if getattr(r, "path", None) == path and "GET" in (getattr(r, "methods", None) or ()))


def _writers(read):
    import test_read_gate_inventory as inv
    return inv.writers_reached([inv.M._binding_key(_route(read).endpoint)])


@pytest.mark.parametrize("read", ["overview", "cheats", "players"])
def test_z_a_read_that_names_no_target_reaches_no_audit_write(read):
    w = _writers(read)
    assert "audit_write" not in w and "CP_AUDIT_SQL" not in w, (read, sorted(w))


@pytest.mark.parametrize("read", ["game", "player", "findings"])
def test_z_a_read_of_one_target_still_reaches_the_audit_write_control(read):
    w = _writers(read)
    assert "audit_write" in w and "CP_AUDIT_SQL" in w, (read, sorted(w))


def test_z_the_door_itself_reaches_no_writer():
    import test_read_gate_inventory as inv
    assert inv.writers_reached([("admin_cheat_page", "page_actor")]) == {}


@pytest.mark.parametrize("name,query", [("game", "match_id=" + MATCH), ("player", "id=" + STEAM2),
                                        ("findings", "player=" + STEAM2)])
def test_z_a_read_of_one_target_commits_its_row_before_the_snapshot_and_the_read(monkeypatch, name, query):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    assert fb._handle(name, fb._req(ROOT + name, query=query.encode(), token=fb._token()), db) == {"read": name}
    ins = db.index(fb._is_sql("INSERT INTO admin_actions"))
    com = db.index(lambda e: e[0] == "commit")
    snap = db.index(fb._is_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    read = db.index(lambda e: e == ("read", name))
    assert None not in (ins, com, snap, read) and ins < com < snap < read, db.log
    assert len(db.audit_rows) == 1


@pytest.mark.parametrize("name", ["overview", "cheats", "players"])
def test_z_a_read_that_names_no_target_writes_no_row_whatever_it_is_sent(monkeypatch, name):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    q = ("match_id=%s&id=%s&player=%s" % (MATCH, STEAM2, STEAM2)).encode()
    assert fb._handle(name, fb._req(ROOT + name, query=q, token=fb._token()), db) == {"read": name}
    assert db.audit_rows == [] and db.index(fb._is_sql("INSERT INTO admin_actions")) is None
    assert db.index(fb._is_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")) is not None


def test_z_each_entry_takes_only_its_own_reads():
    for read in ("game", "player", "findings"):
        with pytest.raises(ValueError):
            asyncio.run(cp.page_read(fb._req(ROOT + read, token=fb._token()), fb._admin_db(), read))
    for read in ("overview", "cheats", "players"):
        with pytest.raises(ValueError):
            asyncio.run(cp.page_read_audited(fb._req(ROOT + read, token=fb._token()), fb._admin_db(), read))


# -- 13: the link and the roster in one statement ----------------------------------------------

class _FlipDB(fb.FakeDB):
    """After the first statement that reads `players`, one change is
    committed: the account loses its Discord link and joins the roster (the
    administrative transaction of finding 13)."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.flipped = False

    async def execute(self, stmt, params=None):
        res = await super().execute(stmt, params)
        if "FROM players" in " ".join(str(stmt).split()) and not self.flipped:
            self.flipped = True
            for p in self.players:
                p["discord_id"] = None
            self.admins.add(STEAM)
        return res


def _account_statements(db):
    return [e for e in db.log if e[0] == "sql" and not e[1].startswith("SET ")]


def test_13_a_change_committed_between_two_reads_never_admits():
    db = _FlipDB(players=[{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD}], admins=set())
    got = asyncio.run(cp.account_admits(db, fb.ACCOUNT, STEAM, fb.DISCORD))
    # linked and off the roster before the change, unlinked and on it after: never both at once
    assert got is not None, ("admitted", db.log)
    assert got == "not_admin"


def test_13_the_account_check_is_one_statement_reading_the_link_and_the_roster():
    db = fb._admin_db()
    assert asyncio.run(cp.account_admits(db, fb.ACCOUNT, STEAM, fb.DISCORD)) is None
    stmts = _account_statements(db)
    assert len(stmts) == 1, stmts
    assert "FROM players" in stmts[0][1] and "FROM admin_users" in stmts[0][1]


@pytest.mark.parametrize("players,admins,want", [
    ([{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD}], {STEAM}, None),
    ([{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD}], set(), "not_admin"),
    ([{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.OTHER_DISCORD}], {STEAM}, "not_live_or_unlinked"),
    ([{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD, "deleted": True}], {STEAM},
     "not_live_or_unlinked"),
    ([], {STEAM}, "not_live_or_unlinked"),
], ids=["admitted", "off-roster", "other-link", "deleted", "no-account"])
def test_13_each_failed_part_keeps_its_word_control(players, admins, want):
    db = fb.FakeDB(players=players, admins=admins)
    assert asyncio.run(cp.account_admits(db, fb.ACCOUNT, STEAM, fb.DISCORD)) == want


def test_13_with_no_change_between_reads_a_linked_admin_is_admitted_control():
    db = _FlipDB(players=[{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD}], admins={STEAM})
    db.flipped = True                    # nothing changes
    assert asyncio.run(cp.account_admits(db, fb.ACCOUNT, STEAM, fb.DISCORD)) is None


# -- 16: the row records what the read used ------------------------------------------------------

JUNK = "&".join("x%02d=1" % i for i in range(20))


@pytest.mark.parametrize("name,sent,used,t_steam,t_match", [
    ("game", {"match_id": "abcdefabcdef"}, {"match_id": "abcdefabcdef", "full": 0}, None, None),
    ("game", {"match_id": MATCH.replace("-", "")}, {"match_id": MATCH.replace("-", ""), "full": 0}, None, MATCH),
    ("player", {"id": STEAM2, "days": "7"}, {"id": STEAM2, "days": 7}, STEAM2, None),
    ("findings", {"player": STEAM2, "days": "7", "limit": "5", "before": "99"},
     {"player": STEAM2, "days": 7, "limit": 5, "before": 99}, STEAM2, None),
], ids=["game-code", "game-id", "player", "findings"])
def test_16_the_used_arguments_are_in_the_row_past_sixteen_other_names(monkeypatch, name, sent, used, t_steam,
                                                                       t_match):
    # lane DX, D1: the row holds the values as the read parsed them (numbers as numbers)
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    q = JUNK + "&" + "&".join("%s=%s" % kv for kv in sent.items())
    fb._handle(name, fb._req(ROOT + name, query=q.encode(), token=fb._token()), db)
    assert len(db.audit_rows) == 1
    row = db.audit_rows[0]
    asked = json.loads(row["details"])["asked"]
    for k, v in used.items():
        assert asked.get(k) == v, (k, asked)
    assert len(asked) == 16                                   # the bound (CP_ASKED_MAX) is kept
    assert row["t_steam"] == t_steam and row["t_match"] == t_match


def test_16_a_game_id_with_dashes_anywhere_is_the_rows_match_as_the_read_parses_it(monkeypatch):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    raw = " " + MATCH.replace("-", "")[:20].upper() + "-" + MATCH.replace("-", "")[20:] + " "
    fb._handle("game", fb._req(ROOT + "game", query=("match_id=" + raw.replace(" ", "%20")).encode(),
                               token=fb._token()), db)
    row = db.audit_rows[0]
    assert row["t_match"] == MATCH
    assert json.loads(row["details"])["asked"]["match_id"] == MATCH.replace("-", "")


def test_16_without_other_names_the_row_holds_exactly_what_was_sent_control(monkeypatch):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    fb._handle("findings", fb._req(ROOT + "findings", query=("days=30&player=" + STEAM2).encode(),
                                   token=fb._token()), db)
    assert json.loads(db.audit_rows[0]["details"])["asked"] == {
        "days": 30, "limit": 50, "before": 4611686018427387904, "flags_only": 0, "cheat": None, "rule": None,
        "player": STEAM2}


# -- 17: the door's statements under the reads' limits ---------------------------------------------

LIMITS = ["SET LOCAL statement_timeout = 5000", "SET LOCAL lock_timeout = 5000"]


def _limits_before(db, pred):
    """The index of the first statement matching `pred`, after asserting the
    two limits are set in its transaction (no commit or rollback between)."""
    i = db.index(pred)
    assert i is not None, db.log
    j = i - 1
    seen = []
    while j >= 0 and db.log[j][0] == "sql" and db.log[j][1].startswith("SET LOCAL"):
        seen.append(db.log[j][1])
        j -= 1
    assert sorted(seen) == sorted(LIMITS), (db.log[max(0, i - 4):i + 1])
    return i


@pytest.mark.parametrize("name,query", [("game", "match_id=" + MATCH), ("overview", "")])
def test_17_the_account_statement_and_the_audit_write_run_under_both_limits(monkeypatch, name, query):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    fb._handle(name, fb._req(ROOT + name, query=query.encode(), token=fb._token()), db)
    _limits_before(db, lambda e: e[0] == "sql" and "FROM players" in e[1])
    if name == "game":
        _limits_before(db, fb._is_sql("INSERT INTO admin_actions"))


@pytest.mark.parametrize("state", ["55P03", "57014"], ids=["lock_timeout", "statement_timeout"])
@pytest.mark.parametrize("name,query", [("game", "match_id=" + MATCH), ("player", "id=" + STEAM2),
                                        ("findings", "player=" + STEAM2)])
def test_17_an_audit_row_not_written_in_time_is_503_slow_and_nothing_is_read(monkeypatch, name, query, state):
    class SlowInsert(fb.FakeDB):
        async def execute(self, stmt, params=None):
            if " ".join(str(stmt).split()).startswith("INSERT INTO admin_actions"):
                self.log.append(("sql", "INSERT INTO admin_actions (cut)", {}))
                raise _db_error(state)
            return await super().execute(stmt, params)
    fb._stub_builders(monkeypatch)
    db = SlowInsert(players=[{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD}], admins={STEAM})
    with pytest.raises(HTTPException) as e:
        fb._handle(name, fb._req(ROOT + name, query=query.encode(), token=fb._token()), db)
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
    assert db.index(lambda e: e[0] == "read") is None
    assert db.index(fb._is_sql("SET TRANSACTION")) is None
    assert db.audit_rows == []


def test_17_another_audit_failure_is_still_audit_unavailable_control(monkeypatch):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db(fail_insert=True)
    with pytest.raises(HTTPException) as e:
        fb._handle("game", fb._req(ROOT + "game", query=("match_id=" + MATCH).encode(), token=fb._token()), db)
    assert (e.value.status_code, e.value.detail) == (503, "audit_unavailable")


class _FailDB(fb.FakeDB):
    """The account statement (or the login's link statement) fails."""

    def __init__(self, exc, **kw):
        super().__init__(players=[{"id": fb.ACCOUNT, "steam_id": STEAM, "discord_id": fb.DISCORD}],
                         admins={STEAM}, **kw)
        self.exc = exc

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        if "FROM players" in sql or "FROM admin_users" in sql:
            self.log.append(("sql", sql, dict(params or {})))
            raise self.exc
        return await super().execute(stmt, params)


def _app_get(db, path, method="GET", query=None, token=None, headers=None):
    import httpx
    app = fb._app(db)
    h = {"X-Forwarded-Proto": "https"}
    if token is not None:
        h[cp.TOKEN_HEADER] = token
    h.update(headers or {})

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                     base_url="http://t") as c:
            return await c.request(method, path, params=query or {}, headers=h)
    return asyncio.run(go())


def test_17_an_account_statement_cut_by_the_lock_limit_is_503_slow_with_the_private_headers(monkeypatch):
    fb._stub_builders(monkeypatch)
    db = _FailDB(_db_error("55P03"))
    r = _app_get(db, ROOT + "game", query={"match_id": MATCH}, token=fb._token())
    assert (r.status_code, r.json()) == (503, {"detail": "cheat_page_slow"}), r.text
    fb._private(r)
    assert db.index(lambda e: e[0] == "read") is None and db.audit_rows == []


# -- 42: a failure during authorization keeps the private headers --------------------------------

@pytest.mark.parametrize("name", sorted(fb.HANDLERS))
def test_42_an_ordinary_failure_during_authorization_is_answered_with_the_private_headers(monkeypatch, name):
    fb._stub_builders(monkeypatch)
    db = _FailDB(RuntimeError("made-up connection failure"))
    query = {"findings": {"player": STEAM2}, "game": {"match_id": MATCH}, "player": {"id": STEAM2}}.get(name)
    r = _app_get(db, ROOT + name, query=query, token=fb._token())
    assert r.status_code == 500, (r.status_code, r.text)
    fb._private(r)
    assert db.index(lambda e: e[0] == "read") is None


def test_42_an_ordinary_failure_in_the_login_is_answered_with_the_private_headers():
    db = _FailDB(RuntimeError("made-up connection failure"))
    r = _app_get(db, cp.SESSION_PATH, method="POST",
                 headers={"X-Internal-Key": fb.SECRET, "X-Actor-Discord-Id": fb.DISCORD})
    assert r.status_code == 500, (r.status_code, r.text)
    fb._private(r)


def test_42_the_failure_answer_says_failed_not_slow():
    db = _FailDB(RuntimeError("made-up connection failure"))
    r = _app_get(db, ROOT + "overview", token=fb._token())
    assert r.json() == {"detail": "cheat_page_failed"}, r.text


# -- 40: the anchored sitting statement reads matches created by the anchor ------------------------

import review_calibrate as rc  # noqa: E402

_MATCHES_M = re.compile(r"\b(?:FROM|JOIN)\s+matches\s+m\b", re.I)
# lane DX, D6: the subquery names the statement's own match columns (test_admin_cheat_page_r2_DX checks the list)
BOUNDED_RE = re.compile(r"\(SELECT [a-z0-9_, ]+ FROM matches WHERE created_at <= "
                        r"CAST\(:calib_anchor AS timestamptz\)\) m\b")


@pytest.fixture(scope="module")
def sitting_rs(tmp_path_factory):
    import test_review_calibrate_sitting as sit
    return sit.sitting_rs(tmp_path_factory.mktemp("r2d_sitting"))


def test_40_every_match_read_of_each_anchored_sitting_statement_is_bounded_by_creation(sitting_rs):
    assert sitting_rs.sitting_rules
    for rule in sitting_rs.sitting_rules:
        raw, _binds = sitting_rs.sitting_statement(rule, "days_back")
        n = len(_MATCHES_M.findall(raw))
        assert n >= 1, rule.id                                 # the revision's text reads matches m
        sent = rc.anchored_sitting_sql(raw)
        assert sent is not None, rule.id
        flat = " ".join(sent.split())
        assert len(BOUNDED_RE.findall(flat)) == n, (rule.id, flat[:300])
        assert len(_MATCHES_M.findall(BOUNDED_RE.sub("M_BOUNDED", flat))) == 0, rule.id


@pytest.mark.parametrize("planted", [
    "SELECT 1 AS steps FROM matches WHERE ended_at <= now()",
    "SELECT 1 AS steps FROM matches AS m WHERE m.ended_at <= now()",
    "SELECT 1 AS steps FROM public.matches m WHERE m.ended_at <= now()",
    "SELECT 1 AS steps FROM matches x WHERE x.ended_at <= now()",
], ids=["no-alias", "as-alias", "schema", "other-alias"])
def test_40_a_match_read_the_bound_cannot_reach_is_not_sent(planted):
    assert rc.anchored_sitting_sql(planted) is None


def test_40_a_text_that_reads_no_match_is_still_pinned_control():
    sent = rc.anchored_sitting_sql("SELECT 1 AS steps WHERE now() > now() - make_interval(days => 1)")
    assert sent == ("SELECT 1 AS steps WHERE CAST(:calib_anchor AS timestamptz) > "
                    "CAST(:calib_anchor AS timestamptz) - make_interval(days => 1)")


# -- 41: the deadline after the cohort's last work -------------------------------------------------

REV41 = "0123456789ab"
AT41 = "2026-12-01T00:00:00Z"


def _members41():
    row = ("r2dkey", "70000000-0000-0000-0000-0000000d0001", "70000000-0000-0000-0000-0000000d0002",
           False, REV41, False, False, False)
    return {d: [row] if d == "card" else [] for d in rc.COHORT_DOMAINS}


def _run41(monkeypatch, mode, bump):
    """_calibrate_main over a planted cohort (its read faked) with the clock
    planted: it reads 0 until `bump` (the digest or the classification) has
    run, then a time far past the deadline."""
    tick = [0.0]
    members = _members41()
    digest = rc.cohort_digest(members)                   # before any planting

    async def fake(days, deadline_at=None, at=None, rev=None):
        return AT41, members, {d: 0 for d in rc.COHORT_DOMAINS}
    monkeypatch.setattr(rc, "_run_cohort", fake)
    monkeypatch.setattr(rc, "_calib_timer", lambda: tick[0])
    if bump is not None:
        real = getattr(rc, bump)

        def bumped(*a, **k):
            out = real(*a, **k)
            tick[0] = 1e9
            return out
        monkeypatch.setattr(rc, bump, bumped)
    argv = (["--cohort-check", "--rev", REV41, "--at", AT41, "--digest", digest] if mode == "check"
            else ["--cohort"]) + ["--days", "5", "--deadline-s", "100"]
    return rc._calibrate_main(argv, 0.0)


@pytest.mark.parametrize("bump", ["calibrate_classify", "cohort_digest"])
def test_41_a_check_whose_last_work_ends_past_the_deadline_says_complete_no_and_fails(monkeypatch, bump):
    code, lines = _run41(monkeypatch, "check", bump)
    assert code != 0 and code == rc.EXIT_REFUSED, (code, lines)
    assert lines[0].endswith("; complete no"), lines
    assert lines[-1] == "report end"


def test_41_a_check_within_the_deadline_says_complete_yes_control(monkeypatch):
    code, lines = _run41(monkeypatch, "check", None)
    assert code == 0 and lines[0].endswith("; complete yes"), (code, lines)


def test_41_a_cohort_whose_digest_ends_past_the_deadline_is_cut(monkeypatch):
    code, lines = _run41(monkeypatch, "cohort", "cohort_digest")
    assert (code, lines) == (rc.EXIT_REFUSED, ["cohort cut (deadline): nothing counted; complete no"])  # lane DX, D10


def test_41_a_cohort_within_the_deadline_is_reported_control(monkeypatch):
    code, lines = _run41(monkeypatch, "cohort", None)
    assert code == 0 and lines[0].startswith("cohort at %s days 5: members 1" % AT41), lines
