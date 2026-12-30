"""Lane D of ORDER-R2: the audit row of a cheat read, its time limits, and two
points of the counting tool (review_calibrate.py). The reads are called as the
tab's door calls them, for an admin it has already verified.

  * Z (builder Z4's stop): the audit write is reached only from the entry of
    the three reads that write a row (game, player, findings:
    page_read_audited), proven with the read gate inventory's own walk;
  * 16: the audit row records the arguments the read used first, then other
    query names up to the bound;
  * 17: the audit write runs under the reads' statement_timeout and
    lock_timeout; an audit row that cannot be written in time is 503
    `cheat_page_slow` and nothing is read;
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
import admin_cheat_game as gm  # noqa: E402
import test_admin_cheat_page_fix_b as fb  # noqa: E402

ROOT = fb.ROOT
STEAM, STEAM2, MATCH = fb.STEAM, fb.STEAM2, fb.MATCH


class _Sqlstate(Exception):
    def __init__(self, state, msg="made up"):
        super().__init__(msg)
        self.sqlstate = state


def _db_error(state):
    return DBAPIError("made-up statement", {}, _Sqlstate(state))


# -- Z: the audit write is reached only from the entry of a read of one target ----------------------

def _writers(*keys):
    import test_read_gate_inventory as inv
    return inv.writers_reached([("admin_cheat_page", k) for k in keys])


@pytest.mark.parametrize("read", ["overview", "cheats", "players"])
def test_z_a_read_that_names_no_target_reaches_no_audit_write(read):
    w = _writers("page_read", "build_" + read)
    assert "audit_write" not in w and "CP_AUDIT_SQL" not in w, (read, sorted(w))


@pytest.mark.parametrize("read", ["game", "player", "findings"])
def test_z_a_read_of_one_target_still_reaches_the_audit_write_control(read):
    w = _writers("page_read_audited", "build_" + read)
    assert "audit_write" in w and "CP_AUDIT_SQL" in w, (read, sorted(w))


@pytest.mark.parametrize("name,query", [("game", "match_id=" + MATCH), ("player", "id=" + STEAM2),
                                        ("findings", "player=" + STEAM2)])
def test_z_a_read_of_one_target_commits_its_row_before_the_snapshot_and_the_read(monkeypatch, name, query):
    fb._stub_builders(monkeypatch)

    async def with_play(d, body):                        # how the game was played: the game read's own second step
        d.log.append(("play", body["read"]))
        return dict(body, play="made up")
    monkeypatch.setattr(gm, "cgp_with_play", with_play)
    db = fb._admin_db()
    game = name == "game"
    assert fb._handle(name, fb._req(ROOT + name, query=query.encode()), db) == dict(
        {"read": name}, **({"play": "made up"} if game else {}))
    ins = db.index(fb._is_sql("INSERT INTO admin_actions"))
    com = db.index(lambda e: e[0] == "commit")
    snap = db.index(fb._is_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    read = db.index(lambda e: e == ("read", name))
    assert None not in (ins, com, snap, read) and ins < com < snap < read, db.log
    assert [i for i, e in enumerate(db.log) if e[0] == "play"] == ([read + 1] if game else []), db.log
    assert len(db.audit_rows) == 1


@pytest.mark.parametrize("name", ["overview", "cheats", "players"])
def test_z_a_read_that_names_no_target_writes_no_row_whatever_it_is_sent(monkeypatch, name):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    q = ("match_id=%s&id=%s&player=%s" % (MATCH, STEAM2, STEAM2)).encode()
    assert fb._handle(name, fb._req(ROOT + name, query=q), db) == {"read": name}
    assert db.audit_rows == [] and db.index(fb._is_sql("INSERT INTO admin_actions")) is None
    assert db.index(fb._is_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")) is not None


def test_z_each_entry_takes_only_its_own_reads():
    for read in ("game", "player", "findings"):
        with pytest.raises(ValueError):
            asyncio.run(cp.page_read(fb._req(ROOT + read), fb._admin_db(), read, STEAM))
    for read in ("overview", "cheats", "players"):
        with pytest.raises(ValueError):
            asyncio.run(cp.page_read_audited(fb._req(ROOT + read), fb._admin_db(), read, STEAM))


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
    fb._handle(name, fb._req(ROOT + name, query=q.encode()), db)
    assert len(db.audit_rows) == 1
    row = db.audit_rows[0]
    asked = json.loads(row["details"])["asked"]
    for k, v in used.items():
        assert asked.get(k) == v, (k, asked)
    # rv V5: every other name at its own key, in the query's order, after the read's own arguments;
    # the bound (CP_ASKED_MAX) counts parameters, own and other
    own = {"game": ["match_id", "full"], "player": ["id", "days"],
           "findings": ["days", "limit", "before", "flags_only", "own_builds", "by_day", "cheat", "rule",
                        "player"]}[name]
    other = ["x%02d" % i for i in range(16 - len(own))]          # the first ones of the query, in its order
    assert set(used) <= set(own) and set(asked) == set(own) | set(other), sorted(asked)
    assert all(asked[k] == "1" for k in other) and len(asked) == 16
    assert row["t_steam"] == t_steam and row["t_match"] == t_match


def test_16_a_game_id_with_dashes_anywhere_is_the_rows_match_as_the_read_parses_it(monkeypatch):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    raw = " " + MATCH.replace("-", "")[:20].upper() + "-" + MATCH.replace("-", "")[20:] + " "
    fb._handle("game", fb._req(ROOT + "game", query=("match_id=" + raw.replace(" ", "%20")).encode()), db)
    row = db.audit_rows[0]
    assert row["t_match"] == MATCH
    assert json.loads(row["details"])["asked"]["match_id"] == MATCH.replace("-", "")


def test_16_without_other_names_the_row_holds_exactly_what_was_sent_control(monkeypatch):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    fb._handle("findings", fb._req(ROOT + "findings", query=("days=30&player=" + STEAM2).encode()), db)
    assert json.loads(db.audit_rows[0]["details"])["asked"] == {
        "days": 30, "limit": 50, "before": None, "flags_only": 0, "own_builds": 0, "by_day": 0, "cheat": None,
        "rule": None, "player": STEAM2}


# -- 17: the audit write under the reads' limits -------------------------------------------------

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


@pytest.mark.parametrize("name,query", [("game", "match_id=" + MATCH), ("player", "id=" + STEAM2),
                                        ("findings", "player=" + STEAM2)])
def test_17_the_audit_write_runs_under_both_limits(monkeypatch, name, query):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db()
    fb._handle(name, fb._req(ROOT + name, query=query.encode()), db)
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
    db = SlowInsert(players=[{"id": fb.ACCOUNT, "steam_id": STEAM}], admins={STEAM})
    with pytest.raises(HTTPException) as e:
        fb._handle(name, fb._req(ROOT + name, query=query.encode()), db)
    assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
    assert db.index(lambda e: e[0] == "read") is None
    assert db.index(fb._is_sql("SET TRANSACTION")) is None
    assert db.audit_rows == []


def test_17_another_audit_failure_is_still_audit_unavailable_control(monkeypatch):
    fb._stub_builders(monkeypatch)
    db = fb._admin_db(fail_insert=True)
    with pytest.raises(HTTPException) as e:
        fb._handle("game", fb._req(ROOT + "game", query=("match_id=" + MATCH).encode()), db)
    assert (e.value.status_code, e.value.detail) == (503, "audit_unavailable")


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
