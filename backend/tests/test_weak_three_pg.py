"""Three edges of an account's deletion: a notice of a tournament that cannot be read
(main._DELETION_NAME_SQL), a restart before the second look for the Steam id
(evidence_forget.strays), and a judging that ends while a deletion runs
(seat_evidence.no_deletion_runs).

It wants LADDER_TEST_PG_DSN and SEAT_EVIDENCE_TEST_PG_DSN, and a database no other
file uses meanwhile: the key asked for in the third part is the whole database's. The
scene is deletion_scene.py's: G is deleted, L played G, C and D are the control.
"""
import asyncio
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import cheat_modes_kit as mk
import deletion_scene as ds
import evidence_forget as ef
import main
import mode_evidence as me
import seat_evidence as se
import team_attach as ta
import team_evidence_fixtures as tfx
import test_alt_signals_delete_pg as ad
import test_cheat_modes_sql_pg as cms
import test_closed_games_pg as cg
import test_team_attach_pg as tap
import test_team_pairs as ttp
import test_title_ladder_hooks_live as lh
from test_alt_signals_delete_pg import case, secret  # noqa: F401 -- fixtures
from test_cheat_modes_sql_pg import live, make_state, world  # noqa: F401 -- fixtures
from test_closed_games_pg import both, day_world, lanes, pairs, revs  # noqa: F401 -- fixtures
from test_team_attach_pg import live as pairs_live  # noqa: F401 -- fixture

KEY = text("SELECT pg_advisory_xact_lock(hashtext('pc_snapshot'))")     # as main.delete_player_data takes it


@pytest.fixture
def fresh(case, monkeypatch):  # noqa: F811
    """No deletion of an earlier test is owed or remembered, and the process is old enough to look."""
    _restart(monkeypatch)
    monkeypatch.setattr(ef, "IN_FORCE", datetime.now(timezone.utc) + timedelta(days=1))

    async def body(sm):
        for t in (*ds.OWN, "seat_evidence_findings", "flagged_matches", "player_bans", "deleted_steam_ids"):
            await ds.do(sm, "DELETE FROM " + t)
    ad._with(case, body)
    ef._LATER.clear()
    yield
    ef._LATER.clear()


async def _sweep(sm):
    out = await ef.sweep(sm, main._hash_steam_id, main._modlog_scrub_records)
    assert "done" in out, out
    return out


# -- a notice that cannot be read ----------------------------------------------------------------------

@pytest.mark.parametrize("kind, said", [
    ("deadline_checkin", "no json {"), ("deadline_checkin", '["opponent_name"]'), ("deadline_checkin", '"text"'),
    ("match_ready", 'broken "%s"')], ids=["no_json", "a_list", "a_text", "broken_with_the_id"])
def test_a_notice_that_is_no_json_object_ends_no_deletion(case, secret, kind, said):  # noqa: F811
    async def body(sm):
        s = {n: ad._sid() for n in "GL"}
        p = {n: await ad._player(sm, sid) for n, sid in s.items()}
        bad = said % s["G"] if "%s" in said else said
        good = json.dumps({"opponent_name": "ad-" + s["G"][-4:], "opponent_steam_id": s["G"], "n": 1})
        ids = []
        async with sm() as db:
            for what in (bad, good):
                tid, one, two = (uuid.uuid4() for _ in range(3))
                await lh._insert(db, "tournaments", {"id": tid, "kind": "async", "status": "completed"})
                for sig, who in ((one, "G"), (two, "L")):
                    await lh._insert(db, "tournament_signups", {"id": sig, "tournament_id": tid, "player_id": p[who]})
                await lh._insert(db, "tournament_matches", {
                    "id": uuid.uuid4(), "tournament_id": tid, "round": 1, "bracket_side": "W", "slot_idx": 0,
                    "p1_signup_id": one, "p2_signup_id": two, "status": "completed"})
                ids.append((await lh._insert(db, "tournament_notices", {
                    "tournament_id": tid, "player_id": p["L"], "notice_type": kind, "payload": what}))["id"])
            await db.commit()
        ans = await ad._delete(sm, s["G"])
        rows = [await ds.one(sm, "SELECT payload FROM tournament_notices WHERE id = :i", i=i) for i in ids]
        return ans["status"], bad, rows, await ds.one(sm, "SELECT count(*) FROM players WHERE steam_id = :s", s=s["G"])
    status, bad, (unread, told), left = ad._with(case, body)
    assert (status, left, unread) == ("anonymized", 0, bad)
    assert json.loads(told)["opponent_name"] == "[Deleted User]" and json.loads(told)["n"] == 1


# -- the second look, and a restart before it ------------------------------------------------------------

async def _beside(sm, s, p, at=None):
    """What another writer had read before the deletion of G and commits after it: two records of L, a line of the log."""
    async with sm() as db:
        rec = await ds.record(db, "seat", uuid.uuid4().hex[:20], "r", p["L"], p["G"],
                              {"other_build": s["G"], "build": [s["L"], "76561190999999999", "9" + s["G"]]})
        team = await ds.team(db, uuid.uuid4().hex[:20], "movement", p["L"], [None, p["G"], p["C"]],
                             dict(tfx.record_for("movement", "2v2", 3), planted=s["G"]))
        line = (await lh._insert(db, "admin_actions", {
            "reason": "about %s here" % s["G"], "affected_steam_ids": [s["G"], s["L"]],
            "created_at": at or datetime.now(timezone.utc)}))["id"]
        await db.commit()
    return rec, team, line


async def _said(sm, ids):
    rec, team, line = ids
    return (ds.jv(await ds.one(sm, "SELECT payload FROM seat_evidence WHERE id = :i", i=rec)),
            ds.jv(await ds.one(sm, "SELECT payload FROM team_evidence WHERE id = :i", i=team))["planted"],
            await ds.one(sm, "SELECT reason FROM admin_actions WHERE id = :i", i=line),
            list(await ds.one(sm, "SELECT affected_steam_ids FROM admin_actions WHERE id = :i", i=line)))


def _restart(monkeypatch, age=ef.STRAY_AFTER_S):
    """Another process, begun `age` seconds ago."""
    ef._LATER.clear()
    monkeypatch.setattr(ef, "_LOOKS", ef._looks(time.monotonic() - age))


def test_the_second_look_reads_the_logs_list_of_players_too(case, secret, fresh, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ef, "LATER_S", 0)

    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await _sweep(sm)                                      # the look after the start is behind it
        await ad._delete(sm, s["G"])
        ids = await _beside(sm, s, p)
        out = await _sweep(sm)
        return s, out["failed"], await _said(sm, ids), await ds.one(
            sm, "SELECT steam_id FROM players WHERE id = :p", p=p["G"])
    s, failed, (rec, team, reason, players), tomb = ad._with(case, body)
    assert failed == 0 and rec["other_build"] == team == tomb and reason == "about %s here" % tomb
    assert players == [tomb, s["L"]]


def test_after_a_restart_the_first_look_finds_the_steam_id_by_the_ledger(case, secret, fresh, monkeypatch):  # noqa: F811
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        ids = await _beside(sm, s, p)
        _restart(monkeypatch)
        out = await _sweep(sm)
        return s, out["failed"], await _said(sm, ids)
    s, failed, (rec, team, reason, players) = ad._with(case, body)
    assert failed == 0 and rec["other_build"] == team == "deleted" and reason == "about deleted here"
    # a living account's id, an id of no deleted account and a longer number stay
    assert rec["build"] == [s["L"], "76561190999999999", "9" + s["G"]] and players == ["deleted", s["L"]]


@pytest.mark.parametrize("how", ["a_later_line", "a_standing_ban"])
def test_a_line_with_a_reason_of_its_own_keeps_the_steam_id(case, secret, fresh, monkeypatch, how):  # noqa: F811
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        later = datetime.now(timezone.utc) + timedelta(seconds=10 * ef.LATER_S)
        ids = await _beside(sm, s, p, later if how == "a_later_line" else None)
        if how == "a_standing_ban":
            await ds.ban(sm, s["G"], hours=99)
        _restart(monkeypatch)
        await _sweep(sm)
        return s, await _said(sm, ids)
    s, (rec, team, reason, players) = ad._with(case, body)
    assert rec["other_build"] == team == "deleted"
    assert reason == "about %s here" % s["G"] and players == [s["G"], s["L"]]


def test_no_look_in_the_first_minutes_and_nothing_is_lost_by_it(case, secret, fresh, monkeypatch):  # noqa: F811
    """Two processes that end too soon, then one that gets old enough."""
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        ids, said = await _beside(sm, s, p), []
        for age in (90, ef.STRAY_AFTER_S - 60, ef.STRAY_AFTER_S):
            _restart(monkeypatch, age)
            out = await _sweep(sm)
            assert out["failed"] == 0 and out["unlooked"] == (0 if age == ef.STRAY_AFTER_S else 7)
            assert ef.health_word().endswith(" unlooked=%d" % out["unlooked"])
            said.append(await _said(sm, ids))
        return s, said
    s, (first, second, third) = ad._with(case, body)
    assert first == second and first[0]["other_build"] == first[1] == s["G"] and first[3] == [s["G"], s["L"]]
    assert third[0]["other_build"] == third[1] == "deleted" and third[3] == ["deleted", s["L"]]


def test_each_table_is_looked_at_once_and_one_that_failed_after_a_pause(case, secret, fresh, monkeypatch):  # noqa: F811
    real, calls = ef.strays, []

    async def strays(db, table, ms, *args):
        calls.append((table, ms))
        if table == "card_evidence" and ms == ef.STRAY_MS:
            raise RuntimeError("planted")
        return await real(db, table, ms, *args)
    monkeypatch.setattr(ef, "strays", strays)

    async def body(sm):
        out = [(await _sweep(sm))["failed"], len(calls), (await _sweep(sm))["failed"], len(calls)]
        assert 0 < ef._LOOKS["card_evidence"]["at"] - time.monotonic() <= ef.STRAY_PAUSE_S
        ef._LOOKS["card_evidence"]["at"] = 0                  # the pause is over
        return out + [(await _sweep(sm))["failed"], len(calls), (await _sweep(sm))["failed"], len(calls)]
    # the second pass asks for nothing, and still says that something is owed
    assert ad._with(case, body) == [1, 7, 1, 7, 0, 8, 0, 8]
    assert {t for t, _ms in calls[:7]} == {*ef.TEXTS, "admin_actions"} and calls[7] == ("card_evidence", 2 * ef.STRAY_MS)


def test_the_pause_and_the_time_of_a_statement_grow_to_an_end():
    assert [ef._stray_pause(n) for n in range(1, 11)] == [600, 1200, 2400, 4800, 9600, 19200, 38400, 76800, 86400, 86400]
    assert [ef._stray_ms(n) for n in range(6)] == [5000, 10000, 20000, 40000, 60000, 60000]


def test_a_look_that_takes_too_long_is_cut_and_costs_its_own_table_alone(case, secret, fresh, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ef, "STRAY_MS", 1000)
    monkeypatch.setitem(ef.STRAYS, "card_evidence", text("SELECT CAST(:days AS int), CAST(pg_sleep(30) AS text)"))

    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        ids = await _beside(sm, s, p)
        _restart(monkeypatch)
        begun = time.monotonic()
        out = await _sweep(sm)
        return s, out["failed"], time.monotonic() - begun, await _said(sm, ids)
    s, failed, took, (rec, team, _reason, players) = ad._with(case, body)
    assert failed == 1 and took < 25 and ef._LOOKS["card_evidence"]["failed"] == 1
    assert rec["other_build"] == team == "deleted" and players == ["deleted", s["L"]]


# -- a judging that ends while a deletion runs -------------------------------------------------------------

@lanes
def test_a_visit_is_rolled_back_while_a_deletion_runs(case, revs, lane, monkeypatch):  # noqa: F811
    """The deletion has taken its key and has not ended: nobody can see it by its mark."""
    mod, fn = cg.LANES[lane][:2]
    real, sql = getattr(mod, fn), "SELECT evaluated_rev FROM %s WHERE stable_game_key = :k" % cg.LANES[lane][3]

    async def body(sm):
        _s, p, one, _two = await ds.scene(sm)
        before = await ds.about(sm, p["L"], tables=ds.TOLD)
        async with sm() as deletion:
            async def visit(db, key, *args):
                got = await real(db, key, *args)
                if key == one.key:
                    await deletion.execute(KEY)               # a second time it is held already
                return got
            monkeypatch.setattr(mod, fn, visit)
            stats = await cg._judge(sm, lane, revs[0])
            meanwhile = await ds.about(sm, p["L"], tables=ds.TOLD), await ds.one(sm, sql, k=one.key)
            await deletion.rollback()
        monkeypatch.setattr(mod, fn, real)
        await cg._judge(sm, lane, revs[0])
        return stats, before, meanwhile, await ds.one(sm, sql, k=one.key)
    stats, before, (after, rev), judged = ad._with(case, body)
    assert stats.get("closed", 0) >= 1 and after == before and rev is None
    assert judged is not None, "the game is not judged without the deletion either: this proves nothing"


async def _kept(sm, pid, sid):
    """Table -> how many rows about the account stand there, for every table a judging writes to. The game's own row
    stays; it is counted while it has words about the account's record."""
    out = await ds.own(sm, pid)
    out["card_hand_outside, dealt"] = await ds.one(
        sm, "SELECT count(*) FROM card_hand_outside WHERE dealer_player_id = :p", p=pid)
    out["combat_games, record_faults"] = await ds.one(
        sm, "SELECT count(*) FROM combat_games WHERE jsonb_exists(record_faults, CAST(:p AS text))", p=str(pid))
    out["seat_evidence_findings"] = sum((await ds.said_of(sm, pid)).values())
    out["flagged_matches"] = await ds.one(
        sm, "SELECT count(*) FROM flagged_matches WHERE strpos(CAST(flagged_matches AS text), :s) > 0", s=sid)
    return {t: n for t, n in out.items() if n}


async def _sent(sm, p):
    """The records of the three who stay, per table."""
    return [{t: n for t, n in (await ds.own(sm, p[w])).items() if t.endswith("_evidence")} for w in "LCD"]


@lanes
def test_a_deletion_that_begins_at_the_last_question_waits_and_takes_the_judging_out(
        case, secret, fresh, revs, lane, monkeypatch):  # noqa: F811
    mod, fn = cg.LANES[lane][:2]
    real, asks, at, deletion = getattr(mod, fn), se.no_deletion_runs, {}, []

    async def body(sm):
        s, p, one, _two = await ds.scene(sm)
        sent = await _sent(sm, p)

        async def visit(db, key, *args):
            at["key"] = key
            return await real(db, key, *args)

        async def asked(db):
            got = await asks(db)
            if at.get("key") == one.key and not deletion:
                deletion.append((got, asyncio.create_task(ad._delete(sm, s["G"]))))
                for _n in range(100):                         # until it stands at the key
                    if await ds.one(sm, "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted "
                                        "   AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"):
                        at["waited"] = True
                        break
                    await asyncio.sleep(0.05)
            return got
        monkeypatch.setattr(mod, fn, visit)
        monkeypatch.setattr(se, "no_deletion_runs", asked)
        await cg._judge(sm, lane, revs[0])
        ((free, task),) = deletion
        ans = await task
        return (free, ans["status"], await _kept(sm, p["G"], s["G"]), sent, await _sent(sm, p),
                await ds.said_of(sm, p["L"]), await _kept(sm, p["L"], s["L"]))
    free, status, kept, before, after, living, stays = ad._with(case, body)
    assert free and at.get("waited"), "the deletion did not wait: this proves nothing"
    assert status == "anonymized" and kept == {}, "%s: something of the deleted player stands in %s" % (lane, kept)
    assert after == before and all(before[0].values())
    if lane == "seat":                                        # the one lane whose rules find something here
        assert "r0000b001" in living, "the judging left no finding of the one who stays: this proves nothing"
    if lane == "combat":
        assert "combat_games, record_faults" in stays, "the judging wrote no such words: this proves nothing"


def test_a_pairs_day_is_rolled_back_while_a_deletion_runs(case, monkeypatch):  # noqa: F811
    async def body(sm):
        p, state, _control = await cg._day_scene(sm, monkeypatch)
        before = await ds.about(sm, p["L"])
        async with sm() as deletion:
            await deletion.execute(KEY)
            stats = await se.sitting_pass(sm, state)
            await deletion.rollback()
        same = before == await ds.about(sm, p["L"])
        monkeypatch.setitem(se._SITTINGS_RAN, "at", None)
        return stats, same, await se.sitting_pass(sm, state)
    stats, same, again = ad._with(case, body)
    assert (stats["evaluated"], stats["rule_errors"], same) == (0, 1, True) and again["evaluated"] == 1


def _while_a_deletion_runs(w, run, what):
    async def held():
        async with w.sm() as deletion:
            await deletion.execute(KEY)
            out = await what()
            await deletion.rollback()
            return out
    return run(held())


@both
def test_a_players_day_is_rolled_back_while_a_deletion_runs(day_world, make_state, mode):  # noqa: F811
    st = make_state(mk.hit_rule(mode))
    cms._hit_days(day_world, mode, 60)
    out = _while_a_deletion_runs(day_world, day_world.live.run, lambda: me.mode_pass(day_world.sm, st))
    assert (out["evaluated"], out["rule_errors"]) == (0, 1) and day_world.findings() == []
    assert day_world.run_pass(st)["evaluated"] == 1 and len(day_world.findings()) == 1


def test_a_team_game_is_not_stored_while_a_deletion_runs(pairs):  # noqa: F811
    pairs.game("ffa", "ffa_x_r7")
    pairs.combat("ffa", "ffa_x_000007", tap.HIT)
    pairs.listed(ttp.AIM)
    pairs.attach()
    out = _while_a_deletion_runs(pairs, pairs.run, lambda: ta.judge_pass(pairs.sm, pairs.state, me._clock() + 60))
    assert (out["closed"], out["judged"], out["errors"]) == (1, 0, 0) and pairs.findings() == []
    assert pairs.judge()["judged"] == 1 and pairs.findings() != []


# -- a name in a row that another transaction holds, or in a step that fails -----------------------------

async def _named(sm, sid, did, name):
    """An account with its name in four other tables; answers its row and {table: the row's key column and key}."""
    pid = await ad._player(sm, sid)
    await ds.do(sm, "UPDATE players SET display_name = :n, discord_id = :d WHERE id = :p", n=name, d=did, p=pid)
    keys = {}
    async with sm() as db:
        for table, key, sql in (
                ("bug_reports", "id", "INSERT INTO bug_reports (player_id, steam_id, display_name, description)"
                                      " VALUES (:p, :s, :n, 'text') RETURNING id"),
                ("artist_users", "steam_id", "INSERT INTO artist_users (steam_id, display_name) VALUES (:s, :n)"
                                             " RETURNING steam_id"),
                ("admin_alerts", "id", "INSERT INTO admin_alerts (admin_steam_id, admin_name, category, message)"
                                       " VALUES (:s, :n, 'info', 'text') RETURNING id"),
                ("bridge_mutes", "id", "INSERT INTO bridge_mutes (platform, platform_user_id, display_name, muted_by,"
                                       " reason) VALUES ('discord', :d, :n, 'system', 'text') RETURNING id")):
            values = {n: v for n, v in (("p", pid), ("s", sid), ("d", did), ("n", name)) if ":" + n in sql}
            keys[table] = (key, (await db.execute(text(sql), values)).scalar())
        await db.commit()
    return pid, keys


NAME_OF = {"bug_reports": "display_name", "artist_users": "display_name", "admin_alerts": "admin_name",
           "bridge_mutes": "display_name"}


async def _names(sm, keys):
    return {t: await ds.one(sm, "SELECT %s FROM %s WHERE %s = :k" % (NAME_OF[t], t, key), k=k)
            for t, (key, k) in keys.items()}


async def _marks(sm):
    return await ds.one(sm, "SELECT count(*) FROM deleted_steam_ids WHERE starts_with(steam_id_hash, 'discord:')")


def _dids():
    return [str(uuid.uuid4().int)[:18] for _ in range(2)]


@pytest.mark.parametrize("held", ["bug_reports", "artist_users", "bridge_mutes"])
def test_a_held_row_ends_no_deletion_and_its_name_goes_later(case, secret, fresh, held):  # noqa: F811
    """Another transaction holds one of the rows for the whole deletion. RED BEFORE: 503 after fifteen seconds and
    nothing is deleted. The deletion ends, takes the other names, and the look of any later process takes the last
    one: it is handed nothing but the database. While the row is held that look waits for nothing either."""
    async def body(sm):
        (gone, stays), (d1, d2) = [ad._sid() for _ in range(2)], _dids()
        _pid, keys = await _named(sm, gone, d1, "goes away")
        _other, others = await _named(sm, stays, d2, "stays here")
        key, k = keys[held]
        async with sm() as holder:
            await holder.execute(text("SELECT 1 FROM %s WHERE %s = :k FOR UPDATE" % (held, key)), {"k": k})
            answer = (await ad._delete(sm, gone))["status"]
            first, marks = await _names(sm, keys), await _marks(sm)
            left = await main._deletion_names_pass(sm)
            still = await _names(sm, keys)
            kept = await _marks(sm)
            await holder.rollback()
        end = await main._deletion_names_pass(sm)
        return (answer, first, still, marks, kept, left, end, await _names(sm, keys), await _marks(sm),
                await _names(sm, others))
    answer, first, still, marks, kept, left, end, last, none, others = ad._with(case, body)
    assert answer == "anonymized"
    assert first == still == {t: "goes away" if t == held else "[Deleted User]" for t in NAME_OF}, (first, still)
    assert left >= 1, left
    assert marks == kept == (1 if held == "bridge_mutes" else 0), (marks, kept)
    assert end == 0 and set(last.values()) == {"[Deleted User]"}, (end, last)
    assert none == 0 and set(others.values()) == {"stays here"}, (none, others)


def test_a_name_step_that_fails_costs_itself_alone(case, secret, fresh, monkeypatch):  # noqa: F811
    """One statement is broken: the deletion goes through with every other step, and the look with the mended
    statement does the rest."""
    whole = main._DELETION_NAME_STEPS
    broken = tuple((*s[:2], frozenset(), text("SELECT no_such_column FROM players"), *s[4:])
                   if s[0] == "admin_alerts" else s for s in whole)
    assert [s[0] for s in whole].count("admin_alerts") == 1

    async def body(sm):
        gone, (did, _) = ad._sid(), _dids()
        _pid, keys = await _named(sm, gone, did, "goes away")
        monkeypatch.setattr(main, "_DELETION_NAME_STEPS", broken)
        answer = (await ad._delete(sm, gone))["status"]
        first = await _names(sm, keys)
        monkeypatch.setattr(main, "_DELETION_NAME_STEPS", whole)
        return answer, first, await main._deletion_names_pass(sm), await _names(sm, keys)
    answer, first, end, last = ad._with(case, body)
    assert answer == "anonymized"
    assert first == {t: "goes away" if t == "admin_alerts" else "[Deleted User]" for t in NAME_OF}, first
    assert end == 0 and set(last.values()) == {"[Deleted User]"}, (end, last)


@pytest.mark.parametrize("broken", ["bug_reports", "bridge_mutes"])
def test_a_question_that_fails_costs_itself_alone(case, secret, fresh, monkeypatch, broken):  # noqa: F811
    """RED BEFORE: the first question of the look that fails or finds no time ends it, there at every look, and
    nothing behind it is ever cleaned. A Discord question that was not read may stand for any mark, so none goes."""
    lists = {"bug_reports": "_NAMES_STEAM_IDS", "bridge_mutes": "_NAMES_DISCORD_IDS"}
    whole = {n: getattr(main, n) for n in lists.values()}

    async def body(sm):
        (gone, stays), (d1, d2) = [ad._sid() for _ in range(2)], _dids()
        _pid, keys = await _named(sm, gone, d1, "goes away")
        await _named(sm, stays, d2, "stays here")
        key, k = keys["bridge_mutes"]
        async with sm() as holder:
            await holder.execute(text("SELECT 1 FROM bridge_mutes WHERE %s = :k FOR UPDATE" % key), {"k": k})
            await ad._delete(sm, gone)
            await holder.rollback()
        # a name written behind the deletion, in a table whose question is asked behind the broken one
        await ds.do(sm, "UPDATE artist_users SET display_name = 'goes away' WHERE steam_id = :s", s=gone)
        name = lists[broken]
        monkeypatch.setattr(main, name, tuple(
            (t, text("SELECT no_such_column FROM players") if t == broken else q) for t, q in whole[name]))
        left, first, mark = await main._deletion_names_pass(sm), await _names(sm, keys), await _marks(sm)
        monkeypatch.setattr(main, name, whole[name])
        return left, first, mark, await main._deletion_names_pass(sm), await _names(sm, keys), await _marks(sm)
    left, first, mark, end, last, none = ad._with(case, body)
    assert left >= 1 and first["artist_users"] == "[Deleted User]", (left, first)
    if broken == "bridge_mutes":
        assert first["bridge_mutes"] == "goes away" and mark == 1, ("the mark went without the answer", first, mark)
    else:
        assert first["bridge_mutes"] == "[Deleted User]" and mark == 0, (first, mark)
    assert (end, none) == (0, 0) and set(last.values()) == {"[Deleted User]"}, (end, last, none)


def test_no_name_step_finds_what_it_has_changed(case, secret, fresh):  # noqa: F811
    """The look comes every ten minutes, for every deleted account: a row it changed once is written no second time. And a
    name that was written behind the deletion, by a writer that had read it before, is found as well."""
    async def body(sm):
        gone, (did, _) = ad._sid(), _dids()
        pid, keys = await _named(sm, gone, did, "goes away")
        await ad._delete(sm, gone)
        await ds.do(sm, "UPDATE bug_reports SET display_name = 'goes away' WHERE player_id = :p", p=pid)
        end = await main._deletion_names_pass(sm)
        key, k = keys["bug_reports"]
        rows = "SELECT CAST(xmin AS text) FROM bug_reports WHERE %s = :k" % key
        one = await ds.one(sm, rows, k=k)
        again = await main._deletion_names_pass(sm)
        return end, again, await _names(sm, keys), one == await ds.one(sm, rows, k=k)
    end, again, last, same = ad._with(case, body)
    assert (end, again, same) == (0, 0, True) and last["bug_reports"] == "[Deleted User]", (end, again, last, same)


@pytest.mark.parametrize("where", ["bug_reports", "admin_actions", "tournament_notices"])
def test_a_name_left_by_a_deletion_of_sixty_days_ago_is_taken(case, secret, fresh, where):  # noqa: F811
    """RED BEFORE: the look asked for the accounts deleted in the last thirty days alone, and a name that no Steam or
    Discord id stands beside was never found again. One row for each way there: the account's key, its new id, and its
    seat in the match that a notice is about."""
    async def body(sm):
        gone, stays = (ad._sid() for _ in range(2))
        pid, other = await ad._player(sm, gone), await ad._player(sm, stays)
        await ad._delete(sm, gone)
        await ds.do(sm, "UPDATE players SET deleted_at = now() - interval '60 days' WHERE id = :p", p=pid)
        tomb = await ds.one(sm, "SELECT steam_id FROM players WHERE id = :p", p=pid)
        async with sm() as db:
            if where == "bug_reports":
                name, row = "display_name", {"player_id": pid, "steam_id": "no id", "display_name": "goes away",
                                             "description": "text"}
            elif where == "admin_actions":
                name, row = "details ->> 'actor_name'", {"admin_steam_id": tomb, "action": "x",
                                                         "details": json.dumps({"actor_name": "goes away"})}
            else:
                tid, mid, one, two = (uuid.uuid4() for _ in range(4))
                await lh._insert(db, "tournaments", {"id": tid, "kind": "async", "status": "completed"})
                for sig, who in ((one, pid), (two, other)):
                    await lh._insert(db, "tournament_signups", {"id": sig, "tournament_id": tid, "player_id": who})
                await lh._insert(db, "tournament_matches", {
                    "id": mid, "tournament_id": tid, "round": 1, "bracket_side": "W", "slot_idx": 0,
                    "p1_signup_id": one, "p2_signup_id": two, "status": "completed"})
                name, row = "CAST(payload AS jsonb) ->> 'opponent_name'", {
                    "tournament_id": tid, "player_id": other, "notice_type": "deadline_checkin",
                    "payload": json.dumps({"match_id": str(mid), "opponent_name": "goes away"})}
            key = (await lh._insert(db, where, row))["id"]
            await db.commit()
        read = "SELECT %s FROM %s WHERE id = :k" % (name, where)
        first = await ds.one(sm, read, k=key)
        return first, await main._deletion_names_pass(sm), await ds.one(sm, read, k=key)
    assert ad._with(case, body) == ("goes away", 0, "[Deleted User]")


def test_a_look_runs_a_step_only_for_the_account_that_has_a_row_left(case, secret, fresh, monkeypatch):  # noqa: F811
    """What bounds a look now that no age does: three deleted accounts and nothing left, and no step runs for any of
    them. One of them has a name left: that one step runs, once, for that account."""
    async def body(sm):
        pids = []
        for _ in range(3):
            sid = ad._sid()
            pids.append(await ad._player(sm, sid))
            await ad._delete(sm, sid)
        await main._deletion_names_pass(sm)                     # what other cases left
        ran, take = [], main._names_take

        async def counted(factory, step, values):
            if "pid" in values:
                ran.append((step[0], values["pid"]))
            return await take(factory, step, values)
        monkeypatch.setattr(main, "_names_take", counted)
        ends = [await main._deletion_names_pass(sm)]
        none = list(ran)
        async with sm() as db:
            await lh._insert(db, "bug_reports", {"player_id": pids[1], "steam_id": "no id", "display_name": "goes away",
                                                 "description": "text"})
            await db.commit()
        ends.append(await main._deletion_names_pass(sm))
        return ends, none, ran, str(pids[1])
    ends, none, ran, pid = ad._with(case, body)
    assert ends == [0, 0] and none == [], (ends, none)
    assert ran == [("bug_reports", pid)], ran


def test_the_clean_up_loop_makes_the_look(monkeypatch):
    """At the first pass of a process, then every _NAMES_EVERY_S; on the standby never. An error ends no pass."""
    import inspect
    assert "await _deletion_names_arm()" in inspect.getsource(main.queue_cleanup_loop)
    looks, clock = [], [1000.0]

    async def look():
        looks.append(clock[0])
        if len(looks) == 2:
            raise RuntimeError("planted")
        return 0
    monkeypatch.setattr(main, "_deletion_names_pass", look)
    monkeypatch.setattr(main, "_names_next", 0.0)
    monkeypatch.setattr(main.time, "monotonic", lambda: clock[0])
    for clock[0] in (1000.0, 1001.0, 1000.0 + main._NAMES_EVERY_S, 1000.0 + 2 * main._NAMES_EVERY_S):
        asyncio.run(main._deletion_names_arm())
    assert looks == [1000.0, 1000.0 + main._NAMES_EVERY_S, 1000.0 + 2 * main._NAMES_EVERY_S], looks
    monkeypatch.setattr(main, "IS_REPLICA", True)
    clock[0] += 9 * main._NAMES_EVERY_S
    asyncio.run(main._deletion_names_arm())
    assert len(looks) == 3, looks
