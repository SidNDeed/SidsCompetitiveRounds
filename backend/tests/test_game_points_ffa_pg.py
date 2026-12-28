"""POINTS-TOTAL-1, lx3 lines 20 and 22: the FFA journal on real rows, on a
local PostgreSQL through cf_pg (the readmission suite's case schema, 355
then 378 applied).

  line 20  the janitor's due-window batch (main._RDM_DUE_WINDOWS_SQL) leaves
           out a window none of whose journal rows is still held: fifty older
           windows holding only superseded reports never fill the batch, and
           a newer window with a held report is reached
  line 22  a report refused at settlement (a 4xx) marks ITS journal row of
           THAT game superseded, and only it: the predicate's effect on real
           rows, never the statement text

Each has its negative control on the same rows: the batch query without
its held-row clause, and the window's update with its predicate changed to
state = 'superseded'.
"""

import asyncio
import inspect
import json
import os
import sys
import textwrap

from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_asm  # noqa: E402
import cf_pg  # noqa: E402
import main  # noqa: E402

HELD_CLAUSE = ("   AND EXISTS (SELECT 1 FROM ffa_report_journal j WHERE j.lobby_id = w.lobby_id"
               "               AND j.game = w.game AND j.state = 'held' AND j.cls IN ('c', 'r', 'l', 'g'))")
# The lx3 clause (held rows of any class), for lx4 L15's control.
HELD_ANY_CLASS = HELD_CLAUSE.replace(" AND j.cls IN ('c', 'r', 'l', 'g')", "")


def _case(monkeypatch, body, prefix):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case(prefix) as (c, sm):
            env = cf_asm.Env(c, sm, monkeypatch)
            try:
                await body(env, sm)
            finally:
                env.close()
    asyncio.run(go())


async def _window(env, lob, g, age_min, rows, cls="c"):
    """An unsettled window of game g, expired age_min minutes ago, with one journal row per (slot, state), each of
    class `cls` (None stores NULL, which the chooser reads as u)."""
    await env.conn.execute(
        "INSERT INTO ffa_report_windows (lobby_id, game, opened_at, settle_after)"
        " VALUES ($1, $2, clock_timestamp() - make_interval(mins => $3 + 1),"
        "         clock_timestamp() - make_interval(mins => $3))", lob.lid, g, age_min)
    for slot, state in rows:
        body = {"lobby_id": str(lob.lid), "players": [{"steam_id": lob.sids[0]}, {"steam_id": lob.sids[1]}],
                "winner_steam_id": lob.sids[0], "reported_by_steam_id": lob.sids[slot]}
        await env.conn.execute(
            "INSERT INTO ffa_report_journal (lobby_id, game, reporter_id, cls, received_at, payload, state)"
            " VALUES ($1, $2, $3, $6, clock_timestamp(), $4::jsonb, $5)",
            lob.lid, g, lob.pids[slot], json.dumps(body), state, cls)


async def _due(env, sql):
    q = sql.replace("CAST(:now AS timestamptz)", "CAST($1 AS timestamptz)").replace("CAST(:lid AS uuid)", "CAST($2 AS uuid)")
    for name, kind in (("at", "timestamptz"), ("at_lid", "uuid"), ("at_game", "smallint")):   # no place: in front
        q = q.replace("CAST(:%s AS %s)" % (name, kind), "CAST(NULL AS %s)" % kind)
    assert ":now" not in q and ":lid" not in q and ":at" not in q, q
    return [(r["lobby_id"], r["game"]) for r in await env.conn.fetch(q, await env.conn.fetchval("SELECT now()"), None)]


def test_pt4_superseded_only_windows_never_fill_the_janitor_batch(monkeypatch):
    async def body(env, sm):
        lob = await env.lobby(4)
        for g in range(1, 56):                        # 55 older windows, every report superseded
            await _window(env, lob, g, 200 - g, [(0, "superseded"), (1, "superseded")])
        await _window(env, lob, 60, 5, [(0, "superseded"), (1, "held")])   # newer, one report still held
        got = await _due(env, main._RDM_DUE_WINDOWS_SQL)
        assert got == [(lob.lid, 60)], ("PT4 SWEEP the held window is reached", len(got), (lob.lid, 60) in got)
        # the control on the same rows: the batch without the clause is fifty superseded-only windows
        assert main._RDM_DUE_WINDOWS_SQL.count(HELD_CLAUSE) == 1, "the held-row clause moved"
        ctl = await _due(env, main._RDM_DUE_WINDOWS_SQL.replace(HELD_CLAUSE, ""))
        assert (len(ctl), (lob.lid, 60) in ctl) == (50, False), ("PT4 SWEEP control", len(ctl))
        # a new held report for an old game makes that window due again
        await env.conn.execute("UPDATE ffa_report_journal SET state = 'held'"
                               " WHERE lobby_id = $1 AND game = 3 AND reporter_id = $2", lob.lid, lob.pids[1])
        got = await _due(env, main._RDM_DUE_WINDOWS_SQL)
        assert got == [(lob.lid, 3), (lob.lid, 60)], ("PT4 SWEEP a held report re-arms its window", got)
    _case(monkeypatch, body, "pt4fs")


def test_pt5_class_u_only_windows_never_fill_the_janitor_batch(monkeypatch):
    """lx4 L15: fifty-five older windows holding only HELD class u reports (NULL and 'u'), which the chooser never
    settles, and one newer window with a held class g report: the batch is the class g window alone. Control on
    the same rows: the lx3 clause (held rows of any class) returns fifty class u windows, the g window absent."""
    async def body(env, sm):
        lob = await env.lobby(4)
        for g in range(1, 56):
            await _window(env, lob, g, 200 - g, [(0, "held"), (1, "held")], cls=(None if g % 2 else "u"))
        await _window(env, lob, 60, 5, [(0, "held"), (1, "superseded")], cls="g")
        got = await _due(env, main._RDM_DUE_WINDOWS_SQL)
        assert got == [(lob.lid, 60)], ("PT5 L15 the choosable window is reached", len(got), (lob.lid, 60) in got)
        assert main._RDM_DUE_WINDOWS_SQL.count(HELD_CLAUSE) == 1, "the clause moved"
        ctl = await _due(env, main._RDM_DUE_WINDOWS_SQL.replace(HELD_CLAUSE, HELD_ANY_CLASS))
        assert (len(ctl), (lob.lid, 60) in ctl) == (50, False), ("PT5 L15 control", len(ctl))
        # the clause's class list is the chooser's own order
        assert "('c', 'r', 'l', 'g')" in HELD_CLAUSE and main._RDM_CLASS_ORDER == ("c", "r", "l", "g")
    _case(monkeypatch, body, "pt5fu")


def test_pt5_two_agreeing_lagged_reports_settle_rated_in_either_order(monkeypatch):
    """lx4 L17 and lx5 Q8 (and L16 on the stored card): two agreeing lagged reports settle for real through the
    journal window, in BOTH arrival orders (each reporter arrives last once), with the over-top cards (pick orders
    1 and 40000, round 40000) on either report: rated (class g), gold paid, the lower id chosen. When the chosen
    report carries the cards, both card rows are stored, at 1 and 32767 (clamped, order kept). The mutant in the
    same body: a chooser that settles the agreed pair unrated (g1) ONLY when the lower id arrived first is caught
    in exactly that order."""
    import test_ffa_report_journal_pg as J
    from schemas import CardPick

    # The mutant: an order-dependent chooser. It sees the arrival order (each report as it reaches the FFA gate)
    # and settles the agreed pair unrated (g1) only when the lower id arrived first.
    arrivals = []
    real_gate, real_choose = main._ffa_report_gate, main._rdm_choose

    async def gate(*args, **kw):
        sid = kw["report"].reported_by_steam_id
        if sid not in arrivals:
            arrivals.append(sid)
        return await real_gate(*args, **kw)

    def choose(rows, classes):
        sid, cls = real_choose(rows, classes)
        if cls == "g" and arrivals and arrivals[0] == sid:
            return sid, "g1"
        return sid, cls
    LAG = {3: 0, 2: 1}            # slot 3's seat lags game 1; slot 2's report carries self_lag

    async def case(env, order, over_slot):
        lob = await J._lobby(env)
        assert main._ffa_sort_key(lob.sids[2]) < main._ffa_sort_key(lob.sids[3]), "slot 2 is the lower id"
        await env.set_seat(lob, 3, lag_games=[1])
        for slot in order:
            rep = await env.report_req(lob, 1, J._results(lob), reporter=lob.sids[slot])
            upd = {"self_lag": 1} if LAG[slot] else {}
            if slot == over_slot:
                cards = [CardPick(card_name="Buckshot", pick_order=1, round_number=1),
                         CardPick(card_name="Leach", pick_order=40000, round_number=40000)]
                upd["players"] = [p.model_copy(update={"cards": cards}) if p.steam_id == lob.sids[slot] else p
                                  for p in rep.players]
            a = await env.submit(rep.model_copy(update=upd))
            assert a.status == 202, ("PT5 L17 journaled", order, slot, a.status, a.body)
        await J._expire(env, lob, 91.0)
        m = await J._matches(env, lob)
        assert len(m) == 1, ("PT5 L17 one game", len(m))
        gold = await env.conn.fetchval(
            "SELECT COALESCE(SUM(gold_gained), 0) FROM ffa_match_players WHERE match_id = $1", m[0]["id"])
        cards = [tuple(r) for r in await env.conn.fetch(
            "SELECT pick_order, round_number FROM ffa_match_cards WHERE match_id = $1 AND player_id = $2"
            " ORDER BY pick_order", m[0]["id"], lob.pids[over_slot])]
        return m[0]["fallback_cls"], m[0]["is_ranked"], gold > 0, m[0]["rep_sid"] == lob.sids[2], cards

    async def body(env):
        orders = ((3, 2), (2, 3))  # the lower id (slot 2) last, then first
        for order in orders:
            for over_slot in (2, 3):
                cls, ranked, paid, chosen_low, cards = await case(env, order, over_slot)
                assert (cls, ranked, paid, chosen_low) == ("g", True, True, True), \
                    ("PT5 L17 rated and paid", order, over_slot, cls, ranked, paid, chosen_low)
                if over_slot == 2:
                    assert cards == [(1, 1), (32767, 32767)], ("PT5 L16 both cards kept, clamped in order", cards)
        got = {}
        with monkeypatch.context() as patch:
            patch.setattr(main, "_ffa_report_gate", gate)
            patch.setattr(main, "_rdm_choose", choose)
            for order in orders:
                arrivals.clear()
                got[order] = (await case(env, order, 2))[:3]
        assert got == {(3, 2): ("g", True, True), (2, 3): ("g1", False, False)}, \
            ("PT5 Q8 mutant: unrated only when the lower id arrives first, caught in that order", got)
    J.run_env(monkeypatch, body)


def _refusing_window(ns_put, sid):
    async def lock(db, lid):
        return {"id": lid}, None

    async def classes(db, lob, lid, g):
        return {}

    async def refuse(rep, db, journal):
        raise HTTPException(409, "refused at settlement")

    for k, v in dict(_ffa_lock_lobby_slot=lock, _rdm_report_classes=classes,
                     _rdm_choose=lambda rows, cls: (sid, "c"), _ffa_settle_report=refuse).items():
        ns_put(k, v)


async def _states(env, lob):
    return {(r["game"], r["reporter_id"]): r["state"] for r in await env.conn.fetch(
        "SELECT game, reporter_id, state FROM ffa_report_journal WHERE lobby_id = $1", lob.lid)}


def test_pt4_a_refused_report_supersedes_its_own_row_only(monkeypatch):
    async def body(env, sm):
        lob = await env.lobby(4)
        # control first, on game 80: the predicate changed to state = 'superseded' leaves the refused row held
        src = textwrap.dedent(inspect.getsource(main._ffa_settle_window))
        old = "\"   AND reporter_id = :pid AND state = 'held'\"\n"
        assert src.count(old) == 1, "the update's predicate moved"
        ns = dict(main.__dict__)
        exec(compile(src.replace(old, old.replace("'held'", "'superseded'")), "<mutant>", "exec"), ns)
        _refusing_window(ns.__setitem__, lob.sids[0])
        await _window(env, lob, 80, 5, [(0, "held"), (1, "held")])
        async with sm() as db:
            out = await ns["_ffa_settle_window"](db, lob.lid, 80)
        st = await _states(env, lob)
        assert (out, st[(80, lob.pids[0])]) == (False, "held"), ("PT4 line 22 control: the row stays held", out, st)

        _refusing_window(lambda k, v: monkeypatch.setattr(main, k, v), lob.sids[0])
        await _window(env, lob, 70, 5, [(0, "held"), (1, "held")])
        await _window(env, lob, 71, 5, [(0, "held")])
        async with sm() as db:
            out = await main._ffa_settle_window(db, lob.lid, 70)
        st = await _states(env, lob)
        assert out is False, ("PT4 line 22 not settled", out)
        assert (st[(70, lob.pids[0])], st[(70, lob.pids[1])], st[(71, lob.pids[0])]) == \
            ("superseded", "held", "held"), ("PT4 line 22 only the refused row of that game", st)
        w = await env.conn.fetchrow("SELECT settled_at FROM ffa_report_windows WHERE lobby_id = $1 AND game = 70",
                                    lob.lid)
        assert w["settled_at"] is None, ("PT4 line 22 the window stays open for the rest", dict(w))
    _case(monkeypatch, body, "pt4fp")


def test_pt7_an_ffa_second_account_is_never_called_journaled(monkeypatch):
    """lx6 line 10, the FFA sibling: a lagged seat's report is journaled; another payload of the same seat for the
    same game answers 503 while the window can still settle the first, and the first sent again answers journaled.
    Once the first is superseded (refused at settlement) it can settle nothing any more: the other payload takes its
    place and answers journaled, with the lobby's progress. The mutant in the same body: any row of the reporter
    counts as this payload."""
    import test_ffa_report_journal_pg as J

    async def body(env):
        lob = await J._lobby(env)
        await env.set_seat(lob, 3, lag_games=[1])
        other = dict(J._results(lob))
        other[lob.sids[1]] = (4, 8)

        async def points():
            pl = await env.conn.fetchval("SELECT payload::text FROM ffa_report_journal WHERE lobby_id = $1"
                                         " AND game = 1 AND reporter_id = $2", lob.lid, lob.pids[3])
            return {p["steam_id"]: p["rounds_won"] for p in json.loads(pl)["players"]}[lob.sids[1]]
        a = await J._file(env, lob, 3)
        assert (a.status, a["status"]) == (202, "journaled"), ("PT7 FFA first", a.status, a.body)
        with monkeypatch.context() as patch:
            patch.setattr(main, "_journal_holds_report", lambda stored, report: True, raising=False)
            a = await J._file(env, lob, 3, results=other)
            assert (a.status, a["status"]) == (202, "journaled"), ("PT7 FFA mutant", a.status, a.body)
        a = await J._file(env, lob, 3, results=other)
        assert a.status == 503, ("PT7 FFA waits", a.status, a.body)
        a = await J._file(env, lob, 3)
        assert (a.status, a["status"], await points()) == (202, "journaled", 3), ("PT7 FFA the first again", a.body)
        await env.conn.execute("UPDATE ffa_report_journal SET state = 'superseded' WHERE lobby_id = $1", lob.lid)
        a = await J._file(env, lob, 3, results=other)
        assert (a.status, a["status"], a["expected_game"], await points()) == (202, "journaled", 1, 4), \
            ("PT7 FFA decided", a.status, a.body)
        assert await J._matches(env, lob) == []
    J.run_env(monkeypatch, body)


def test_pt7_the_elected_seat_does_not_settle_over_its_own_waiting_report(monkeypatch):
    """Slot 3 is a continuous seat that is not elected: its report of game 1 waits in the journal for the window.
    Inside those 30 s the elected seat falls silent and slot 3 is elected. Another payload of slot 3 for the same
    game answers 503 and settles nothing; the first one sent again settles the game, as elected, with its own
    tally. Behind a first row that is decided (superseded) the elected seat's other payload settles."""
    import test_ffa_report_journal_pg as J

    async def body(env):
        for first in ("held", "superseded"):
            lob = await J._lobby(env)
            sid = lob.sids[1]
            other = dict(J._results(lob))
            other[sid] = (4, 8)

            async def rounds():
                return [r["rounds_won"] for s, r in (await J.A._mp(env, lob, 1)).items() if s == 1]
            await J._fresh(env, lob, 0)
            a = await J._file(env, lob, 3)
            assert (a.status, a["status"]) == (202, "journaled"), ("PT7 elected: first", first, a.status, a.body)
            assert (await J._journal(env, lob))[lob.sids[3]] == ("c", "held"), ("PT7 elected: row", first)
            await env.at(lob, 75.0)   # slot 0's census is 15 s old, the window is due at 90
            await J._fresh(env, lob, 3)
            if first == "held":
                a = await J._file(env, lob, 3, results=other)
                assert a.status == 503 and await rounds() == [], ("PT7 elected: waits", a.status, a.body)
                a = await J._file(env, lob, 3)
                assert a.status == 200 and await rounds() == [3], \
                    ("PT7 elected: the first again", a.status, a.body, await rounds())
            else:
                await env.conn.execute("UPDATE ffa_report_journal SET state = 'superseded' WHERE lobby_id = $1",
                                       lob.lid)
                a = await J._file(env, lob, 3, results=other)
                assert a.status == 200 and await rounds() == [4], \
                    ("PT7 elected: decided", a.status, a.body, await rounds())
    J.run_env(monkeypatch, body)
