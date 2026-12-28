"""POINTS-TOTAL-1, lx3 lines 15 (M12) and the L14 window: a report body a
report window stored with a points total over 32767 (t1_points_total=40000
or solo_points_total=40000, as a body journaled by an older API or a custom
round) is read back exactly as before the lane and SETTLES: the settle core
stores 0 for that total (not recorded) instead of aborting its insert. This
lane adds no refusal (lx3 ruling), so no window keeps such a body and no
reporter is answered for a report that was never journaled. Team and 1v2,
at the real main.app routes, on the hold suite's case schema
(test_match_hold_pg's Env and seeding), through cf_pg.

Each half has its negative control in the same body: with the write helper
put back to the values as sent (no fit at the write), the SMALLINT
insert aborts, so the janitor only retries the window and a receipt that
meets the body in its own settle records no game.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import test_match_hold_pg as hold_test  # noqa: E402
import test_match_hold_reports_pg as R  # noqa: E402
import main  # noqa: E402

TOTAL = {"team": "t1_points_total", "ovt": "solo_points_total"}
TABLE = {"team": "team_matches", "ovt": "ovt_matches"}


def _order(s, seats):
    return sorted(seats, key=lambda i: (len(s.steam(i)), s.steam(i)))


async def _filed(env, mode, seats):
    """A flagged series whose window of G journals a class C report from each
    seat in `seats`; the one the pick chooses (the lowest Steam id) then holds
    a points total over 32767 in its stored body. The window is expired.
    Returns (series, G, the over-top seat)."""
    s = await hold_test.seed_series(env.conn, mode)
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    for i in seats:
        r = await R.post_report(mode, s, i, g)
        assert r.status_code == 202 and r.json()["status"] == "journaled", \
            ("PT4 journal", mode, i, r.status_code, r.text[:300])
    over = _order(s, seats)[0]
    n = await env.conn.fetchval(
        "WITH u AS (UPDATE match_report_journal SET payload = jsonb_set(payload, $3::text[], '40000'::jsonb)"
        " WHERE room_name = $1 AND game_id = $2::uuid AND reporter_steam = $4 RETURNING 1)"
        " SELECT count(*) FROM u", s.room, str(g), [TOTAL[mode]], s.steam(over))
    assert n == 1, ("PT4 stored body", mode, n)
    await env.conn.execute(
        "UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 s'"
        " WHERE room_name = $1", s.room)
    return s, g, over


async def _states(env, s, g):
    w, j = await R.window_state(env, s, g)
    return w, {k: v[1] for k, v in j.items()}


async def _total(env, mode, s):
    return [r["t"] for r in await env.conn.fetch(
        "SELECT %s AS t FROM %s WHERE series_id = $1" % (TOTAL[mode], TABLE[mode]), s.sid)]


def _patch_as_sent(patch, mode):
    """The mode's write helper put back to the values as sent (no fit at the write)."""
    if mode == "team":
        patch.setattr(main, "_fit_team_match_write", lambda r: {
            "t1_points_total": r.t1_points_total, "t2_points_total": r.t2_points_total,
            "match_duration": r.match_duration})
    else:
        patch.setattr(main, "_fit_ovt_match_write", lambda r: {
            "solo_points_total": r.solo_points_total, "duo_points_total": r.duo_points_total,
            "match_duration": r.match_duration})


def test_pt4_a_stored_total_over_smallint_settles_the_window(monkeypatch):
    async def body(env):
        R._mount(env, monkeypatch)
        for mode in ("team", "ovt"):
            # -- the janitor: control first (stored as sent, the insert aborts: the window is only retried)
            s, g, over = await _filed(env, mode, (0, 1))
            with monkeypatch.context() as patch:
                _patch_as_sent(patch, mode)
                out = await main._report_window_janitor()
                w, j = await _states(env, s, g)
                assert (out.get("settled"), w["settled_at"], await _total(env, mode, s)) == (None, None, []), \
                    ("PT4 control: stored as sent, the janitor settles nothing", mode, out, j)
            out = await main._report_window_janitor()
            w, j = await _states(env, s, g)
            assert (out.get("settled"), out.get("refused"), w["settled_reporter_id"], j[s.steam(over)]) == \
                (1, None, s.pid(over), "settled"), ("PT4 janitor settles the chosen body", mode, out, j)
            assert await _total(env, mode, s) == [0], ("PT4 the over-top total is stored as 0", mode)
            out = await main._report_window_janitor()
            assert (out.get("retry"), out.get("refused")) == (None, None), ("PT4 nothing left", mode, out)

            # -- lx3 line 15 (M12): an expired window holding ONLY that body; the next valid reporter's receipt
            # settles it, and the answer is the settled game's, never "journaled" for a report not journaled.
            s, g, over = await _filed(env, mode, (0,))
            late = 1
            with monkeypatch.context() as patch:
                _patch_as_sent(patch, mode)
                try:                     # the insert's error reaches the test client as the server's exception
                    r = await R.post_report(mode, s, late, g)
                    answer = (r.status_code, r.text[:300])
                except Exception as exc:
                    answer = type(exc).__name__
                w, j = await _states(env, s, g)
                assert (w["settled_at"], await _total(env, mode, s)) == (None, []), \
                    ("PT4 control: stored as sent, the receipt records no game", mode, answer, j)
            r = await R.post_report(mode, s, late, g)
            w, j = await _states(env, s, g)
            print("PT4 M12 receipt", mode, r.status_code, r.text[:300], j)
            assert r.status_code < 300 and r.json().get("status") != "journaled", \
                ("PT4 M12 receipt answer", mode, r.status_code, r.text[:300])
            assert (w["settled_reporter_id"], j[s.steam(over)], s.steam(late) in j) == (s.pid(over), "settled", False), \
                ("PT4 M12 the window settles from the stored body", mode, j)
            assert await _total(env, mode, s) == [0], ("PT4 M12 one game, total stored as 0", mode)
            out = await main._report_window_janitor()
            assert (out.get("retry"), out.get("refused")) == (None, None), ("PT4 M12 nothing left", mode, out)
    hold_test.run_env(monkeypatch, body, prefix="pt4w")


# -- lx4 L14 and L23 ------------------------------------------------------------

_L14_NEW = '''        done, closed = await _settle_expired(
            db, window, room=room, game_id=game_id, now=now, settle=settle)
        if done is not None:
            return {"status": "duplicate"}
'''
_L14_OLD = '''        done, closed = await _settle_expired(
            db, window, room=room, game_id=game_id, now=now, settle=settle)
        return {"status": "duplicate"}
'''


async def _on_time(env, mode, s, g, seat):
    """Seat `seat`'s report of G with its times: G began 210 s ago and was over 3 s ago, after 200 s. Only such a report
    settles a window that ran out with none left to settle."""
    began = await env.conn.fetchval(
        "UPDATE match_games SET started_at = clock_timestamp() - interval '210 s' WHERE id = $1::uuid"
        " RETURNING to_char((started_at + interval '7 s') AT TIME ZONE 'UTC', 'HH24MISS')", str(g))
    body = (R.team_report if mode == "team" else R.ovt_report)(s, seat, g, token=began)
    return await R._call("POST", "/api/v1/%s/matches" % mode, s.steam(seat), dict(body, match_duration=200))


def _receive_before_l14():
    import inspect
    import textwrap
    mrw = main._mrw_mod()
    src = textwrap.dedent(inspect.getsource(mrw._receive))
    assert src.count(_L14_NEW) == 1, "the expired branch moved"
    ns = dict(mrw.__dict__)
    exec(compile(src.replace(_L14_NEW, _L14_OLD), "<mutant>", "exec"), ns)
    return ns["_receive"]


async def _kept_split(env):
    """A team window of G whose only report (seat 0) the janitor keeps: its stored body names an invalid team
    split (t1b and t2a swapped, as a body the settle core refuses with 400). The window is expired, unsettled."""
    mode = "team"
    s = await hold_test.seed_series(env.conn, mode)
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    r = await R.post_report(mode, s, 0, g)
    assert r.status_code == 202 and r.json()["status"] == "journaled", ("PT5 L14 journal", r.status_code, r.text[:300])
    n = await env.conn.fetchval(
        "WITH u AS (UPDATE match_report_journal SET payload = jsonb_set(jsonb_set(payload, '{t1b}', payload -> 't2a'),"
        " '{t2a}', payload -> 't1b') WHERE room_name = $1 AND game_id = $2::uuid AND reporter_steam = $3 RETURNING 1)"
        " SELECT count(*) FROM u", s.room, str(g), s.steam(0))
    assert n == 1, ("PT5 L14 stored split", n)
    await env.conn.execute(
        "UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 s' WHERE room_name = $1", s.room)
    out = await main._report_window_janitor()
    w, j = await _states(env, s, g)
    assert (j[s.steam(0)], w["settled_at"]) == ("kept", None), ("PT5 L14 the janitor kept the split body", out, j)
    return s, g


def test_pt5_an_expired_window_with_only_a_kept_report_takes_the_next_report(monkeypatch):
    """lx4 L14: never a 202 journaled answer for a report that was not journaled. The next valid reporter's receipt
    is journaled and settles the game. Then the mutant in the same body: the earlier expired branch answers the
    report as a duplicate of a game nobody recorded: no 200, no match and no journal row for that reporter."""
    async def body(env):
        R._mount(env, monkeypatch)
        mrw = main._mrw_mod()
        s, g = await _kept_split(env)
        r = await _on_time(env, "team", s, g, 1)
        w, j = await _states(env, s, g)
        rec = await R.recorded(env, "team", s)
        assert r.status_code == 200 and r.json().get("match_id"), ("PT5 L14 the receipt settles", r.status_code, r.text[:300])
        assert (j[s.steam(1)], len(rec), w["settled_reporter_id"]) == ("settled", 1, s.pid(1)), \
            ("PT5 L14 journaled and settled", j, rec)
        s, g = await _kept_split(env)
        with monkeypatch.context() as patch:
            patch.setattr(mrw, "_receive", _receive_before_l14())
            r = await _on_time(env, "team", s, g, 1)
        w, j = await _states(env, s, g)
        assert (r.status_code == 200, s.steam(1) in j, len(await R.recorded(env, "team", s))) == (False, False, 0), \
            ("PT5 L14 mutant: answered for a report never journaled", r.status_code, r.text[:200], j)
    hold_test.run_env(monkeypatch, body, prefix="pt5l14")


def _team_two_claim(s, i, g):
    """Team two won, with team one's two slots listed the other way round: the physical-report lookup (ordered
    slots) finds no recorded row, so the answer comes from the window's duplicate path (the L23 path)."""
    body = R.team_report(s, i, g)
    room = body["photon_room_id"]
    body["t1a"], body["t1b"] = body["t1b"], body["t1a"]
    body.update(t1_rounds_won=1, t2_rounds_won=5, winner_team=2)
    body["hmac_signature"] = R._sig("%s:%s:%s:%s:1:5:true:%s:%s:2:%s" % (
        s.steam(1), s.steam(0), s.steam(2), s.steam(3), s.steam(i), room, s.sid))
    return body


def test_pt5_the_duplicate_answer_names_the_settled_winner(monkeypatch):
    """lx4 L23: the window settled the first reporter's team-one win; a later reporter claiming team two won gets
    the duplicate answer naming team ONE (the recorded game's winner). Then the mutant: the answer built from the
    report names team two."""
    import inspect
    import textwrap

    async def body(env):
        R._mount(env, monkeypatch)
        def mutant():
            src = textwrap.dedent(inspect.getsource(main._stored_game_answer))
            old = "            winner_team=mine if won else theirs,\n"
            assert src.count(old) == 1, "the duplicate answer moved"
            ns = dict(main.__dict__)
            exec(compile(src.replace(old, "            winner_team=report.winner_team,\n"), "<mutant>", "exec"), ns)
            return ns["_stored_game_answer"]
        for control in (False, True):
            s, g, _over = await _filed(env, "team", (0,))
            await env.conn.execute(
                "UPDATE match_report_journal SET payload = jsonb_set(payload, '{t1_points_total}', '0'::jsonb)"
                " WHERE room_name = $1", s.room)
            out = await main._report_window_janitor()
            assert out.get("settled") == 1, ("PT5 L23 settled team one", out)
            with monkeypatch.context() as patch:
                if control:
                    patch.setattr(main, "_stored_game_answer", mutant())
                r = await R._call("POST", "/api/v1/team/matches", s.steam(1), _team_two_claim(s, 1, g))
            assert r.status_code == 200, ("PT5 L23 duplicate answer", control, r.status_code, r.text[:300])
            want = 2 if control else 1
            assert r.json().get("winner_team") == want, ("PT5 L23 winner named", control, r.text[:300])
    hold_test.run_env(monkeypatch, body, prefix="pt5l23")


# -- lx5 (B): the late and retried report's answer, by the game's identity ------

def _mutant(fn, old, new, ns_mod=None):
    import inspect
    import textwrap
    src = textwrap.dedent(inspect.getsource(fn))
    assert src.count(old) == 1, ("the mutated text moved", old[:60])
    ns = dict((ns_mod or main).__dict__)
    exec(compile(src.replace(old, new), "<mutant>", "exec"), ns)
    return ns[fn.__name__]


async def _stored_split(env):
    """Seat 0's team report of G journaled, its stored body an invalid team split (t1b and t2a swapped); the
    window expired and nothing run on it yet."""
    s = await hold_test.seed_series(env.conn, "team")
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    r = await R.post_report("team", s, 0, g)
    assert r.status_code == 202 and r.json()["status"] == "journaled", ("PT6 Q3 journal", r.status_code, r.text[:300])
    await env.conn.execute(
        "UPDATE match_report_journal SET payload = jsonb_set(jsonb_set(payload, '{t1b}', payload -> 't2a'),"
        " '{t2a}', payload -> 't1b') WHERE room_name = $1 AND game_id = $2::uuid AND reporter_steam = $3",
        s.room, str(g), s.steam(0))
    await env.conn.execute(
        "UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 s' WHERE room_name = $1", s.room)
    return s, g


def test_pt6_another_stored_reports_refusal_is_never_this_receipts_answer(monkeypatch):
    """lx5 Q3: after expiry, before the janitor runs, a valid reporter's receipt meets seat 0's stored invalid
    split. That report is kept (its refusal is its own) and this receipt is journaled and settles: 200, one match.
    Then the mutant: the expired branch settling the stored report outside its savepoint answers seat 0's 400."""
    async def body(env):
        R._mount(env, monkeypatch)
        mrw = main._mrw_mod()
        s, g = await _stored_split(env)
        r = await _on_time(env, "team", s, g, 1)
        w, j = await _states(env, s, g)
        assert r.status_code == 200 and r.json().get("match_id"), ("PT6 Q3 settles", r.status_code, r.text[:300])
        assert (j.get(s.steam(0)), j.get(s.steam(1)), w["settled_reporter_id"]) == ("kept", "settled", s.pid(1)), \
            ("PT6 Q3 kept and settled", j, w)
        s, g = await _stored_split(env)
        bad = _mutant(mrw._receive,
                      "        done, closed = await _settle_expired(\n"
                      "            db, window, room=room, game_id=game_id, now=now, settle=settle)\n",
                      "        done, closed = await _settle_locked(\n"
                      "            db, window, room=room, game_id=game_id, now=now, settle=settle), False\n",
                      mrw)
        with monkeypatch.context() as patch:
            patch.setattr(mrw, "_receive", bad)
            r = await _on_time(env, "team", s, g, 1)
        assert r.status_code == 400, ("PT6 Q3 mutant: seat 0's refusal answered", r.status_code, r.text[:200])
    hold_test.run_env(monkeypatch, body, prefix="pt6q3")


async def _settled_team_one(env):
    s, g, _over = await _filed(env, "team", (0,))
    await env.conn.execute(
        "UPDATE match_report_journal SET payload = jsonb_set(payload, '{t1_points_total}', '0'::jsonb)"
        " WHERE room_name = $1", s.room)
    out = await main._report_window_janitor()
    assert out.get("settled") == 1, ("PT6 settled team one", out)
    rec = await R.recorded(env, "team", s)
    assert len(rec) == 1
    return s, g, rec[0]["id"]


def test_pt6_a_later_room_suffix_finds_the_settled_game(monkeypatch):
    """lx5 Q9: the window settled seat 0's 5-1; seat 1 reports the same game (its signed G) as 5-0 from a later
    room suffix. The answer names the stored game (its id) and its winner, team one. Then the mutant: with the signed
    G not read, nothing shows that the two reports are of one game, and this one is ended with no match id."""
    async def body(env):
        R._mount(env, monkeypatch)

        def later(s, g):
            b = R.team_report(s, 1, g, token="654321")
            b.update(t2_rounds_won=0)
            b["hmac_signature"] = R._sig("%s:%s:%s:%s:5:0:true:%s:%s:1:%s" % (
                s.steam(0), s.steam(1), s.steam(2), s.steam(3), s.steam(1), b["photon_room_id"], s.sid))
            return b
        s, g, mid = await _settled_team_one(env)
        r = await R._call("POST", "/api/v1/team/matches", s.steam(1), later(s, g))
        assert r.status_code == 200, ("PT6 Q9 answered", r.status_code, r.text[:300])
        assert (r.json()["match_id"], r.json()["winner_team"]) == (str(mid), 1), ("PT6 Q9 the stored game", r.text[:300])
        s, g, mid = await _settled_team_one(env)
        bad = _mutant(main._named_game, "    return reported, (reported if own else None)", "    return reported, None")
        with monkeypatch.context() as patch:
            patch.setattr(main, "_named_game", bad)
            r = await R._call("POST", "/api/v1/team/matches", s.steam(1), later(s, g))
        assert (r.status_code, r.json().get("state"), r.json().get("match_id")) == (202, "not_stored", None), \
            ("PT6 Q9 mutant: no stored game found", r.status_code, r.text[:200])
    hold_test.run_env(monkeypatch, body, prefix="pt6q9")


def test_pt6_a_retry_with_the_teams_reversed_scores_from_its_own_side(monkeypatch):
    """lx5 Q10: team one (seats 0 and 1) won G; seat 0 retries listing the teams the other way round (its own
    team as team two, 1-5, winner_team 2). The answer: the stored game's id, series_score 1-0 from seat 0's side,
    and the winner in seat 0's own labels (2, its team). Then the mutant: the side taken from the report's labels
    scores 0-1."""
    async def body(env):
        R._mount(env, monkeypatch)

        def reversed_(s, g):
            b = R.team_report(s, 0, g)
            b["t1a"], b["t1b"], b["t2a"], b["t2b"] = b["t2a"], b["t2b"], b["t1a"], b["t1b"]
            b.update(t1_rounds_won=1, t2_rounds_won=5, winner_team=2)
            b["hmac_signature"] = R._sig("%s:%s:%s:%s:1:5:true:%s:%s:2:%s" % (
                s.steam(2), s.steam(3), s.steam(0), s.steam(1), s.steam(0), b["photon_room_id"], s.sid))
            return b
        s, g, mid = await _settled_team_one(env)
        r = await R._call("POST", "/api/v1/team/matches", s.steam(0), reversed_(s, g))
        assert r.status_code == 200, ("PT6 Q10 answered", r.status_code, r.text[:300])
        got = r.json()
        assert (got["match_id"], got["series_score"], got["winner_team"]) == (str(mid), "1-0", 2), \
            ("PT6 Q10 from seat 0's side", r.text[:300])
        s, g, mid = await _settled_team_one(env)
        bad = _mutant(main._stored_game_answer,
                      '        series_t1 = me in (str(s2["t1a_id"]), str(s2["t1b_id"]))\n',
                      "        series_t1 = label_t1\n")
        with monkeypatch.context() as patch:
            patch.setattr(main, "_stored_game_answer", bad)
            r = await R._call("POST", "/api/v1/team/matches", s.steam(0), reversed_(s, g))
        assert (r.status_code, r.json().get("series_score")) == (200, "0-1"), ("PT6 Q10 mutant", r.text[:300])
    hold_test.run_env(monkeypatch, body, prefix="pt6q10")


def test_pt6_an_unflagged_1v2_retry_names_the_stored_game(monkeypatch):
    """lx5 Q11: an unflagged 1v2 series; seat 0 (solo) wins 2-1. Seat 0 retries the same room as a duo win (seat 1
    listed solo, seat 0 a duo, 1-2, winner_side 2). The answer is the stored game's id and its result (side 1,
    the solo), scored from seat 0's stored side. Then the mutant: the answer with a new id and the retry's
    winner."""
    async def body(env):
        R._mount(env, monkeypatch)

        def retry(s):
            b = R.ovt_report(s, 0)
            b["solo"], b["duo_a"] = b["duo_a"], b["solo"]
            b.update(solo_rounds_won=1, duo_rounds_won=2, winner_side=2)
            b["hmac_signature"] = R._sig("%s:%s:%s:1:2:false:%s:%s:2:%s" % (
                s.steam(1), s.steam(0), s.steam(2), s.steam(0), b["photon_room_id"], s.sid))
            return b

        async def first():
            s = await hold_test.seed_series(env.conn, "ovt", flag=False)
            r = await R.post_report("ovt", s, 0)
            assert r.status_code == 200, ("PT6 Q11 first", r.status_code, r.text[:300])
            rec = await R.recorded(env, "ovt", s)
            assert len(rec) == 1
            return s, rec[0]["id"]
        s, mid = await first()
        r = await R._call("POST", "/api/v1/ovt/matches", s.steam(0), retry(s))
        assert r.status_code == 200, ("PT6 Q11 answered", r.status_code, r.text[:300])
        got = r.json()
        assert (got["match_id"], got["winner_side"], got["series_score"]) == (str(mid), 1, "1-0"), \
            ("PT6 Q11 the stored game", r.text[:300])
        assert len(await R.recorded(env, "ovt", s)) == 1
        s, mid = await first()
        bad = _mutant(main._settle_ovt_report,
                      '        return await _stored_game_answer(db, "ovt", report, stored)\n',
                      '        return await _stored_game_answer(db, "ovt", report,\n'
                      '                                         dict(stored, id=match_id, winner_side=report.winner_side))\n')
        with monkeypatch.context() as patch:
            patch.setattr(main, "_settle_ovt_report", bad)
            r = await R._call("POST", "/api/v1/ovt/matches", s.steam(0), retry(s))
        assert r.status_code == 200 and (r.json()["match_id"], r.json()["winner_side"]) != (str(mid), 1), \
            ("PT6 Q11 mutant caught", r.text[:300])
    hold_test.run_env(monkeypatch, body, prefix="pt6q11")


# -- lx6: one stored game's answer; a kept report's retry; "journaled" said only of a journaled payload ----------

async def _continuation(env, s):
    """A second series of the same sitting: the row of `s` copied (same room, same seats, same flag), active, 0-0.
    Returns it as a Series."""
    import uuid
    row = dict(await env.conn.fetchrow("SELECT * FROM ovt_series WHERE id = $1", s.sid))
    row.update(id=uuid.uuid4(), status="active", solo_series_wins=0, duo_series_wins=0)
    row = {k: v for k, v in row.items() if v is not None}
    cols = list(row)
    await env.conn.execute("INSERT INTO ovt_series (%s) VALUES (%s)" % (
        ", ".join(cols), ", ".join("$%d" % (i + 1) for i in range(len(cols)))), *[row[c] for c in cols])
    return hold_test.Series("ovt", row["id"], s.room, s.seats)


def test_pt7_a_retry_naming_a_continuation_answers_the_stored_games_series(monkeypatch):
    """lx6 line 8: a 1v2 game is on record under its series, which is then completed 2-0; the solo retries the same
    room naming the sitting's next series (active, 0-0). Unflagged and flagged: the answer is the stored game's id
    with that game's OWN series id, status and score. Then the mutant: the series the request names."""
    async def body(env):
        R._mount(env, monkeypatch)
        for flag in (False, True):
            s = await hold_test.seed_series(env.conn, "ovt", flag=flag)
            if flag:
                await hold_test.game_start(env, s, 0)
            r = await R.post_report("ovt", s, 0)
            if flag:
                assert r.status_code == 202, ("PT7 L8 journaled", r.status_code, r.text[:300])
                await env.conn.execute("UPDATE match_report_windows SET settle_after = clock_timestamp()"
                                       " - interval '1 s' WHERE room_name = $1", s.room)
                out = await main._report_window_janitor()
                assert out.get("settled") == 1, ("PT7 L8 settled", out)
            else:
                assert r.status_code == 200, ("PT7 L8 first", r.status_code, r.text[:300])
            rec = await R.recorded(env, "ovt", s)
            assert len(rec) == 1
            await env.conn.execute("UPDATE ovt_series SET status = 'completed', solo_series_wins = 2 WHERE id = $1",
                                   s.sid)
            nxt = await _continuation(env, s)
            want = (str(rec[0]["id"]), str(s.sid), "completed", "2-0", 1)

            def got(r):
                j = r.json()
                return tuple(j.get(k) for k in ("match_id", "series_id", "series_status", "series_score", "winner_side"))
            r = await R._call("POST", "/api/v1/ovt/matches", s.steam(0), R.ovt_report(nxt, 0))
            assert (r.status_code, got(r)) == (200, want), ("PT7 L8 one stored game", flag, r.status_code, r.text[:300])
            bad = _mutant(main._stored_game_answer, '    series_id = row["series_id"]',
                          "    series_id = UUID(report.series_id)")
            with monkeypatch.context() as patch:
                patch.setattr(main, "_stored_game_answer", bad)
                r = await R._call("POST", "/api/v1/ovt/matches", s.steam(0), R.ovt_report(nxt, 0))
            assert (r.status_code, got(r)) == (200, (want[0], str(nxt.sid), "active", "0-0", 1)), \
                ("PT7 L8 mutant: the named series", flag, r.text[:300])
            assert await R.recorded(env, "ovt", nxt) == []
    hold_test.run_env(monkeypatch, body, prefix="pt7l8")


def test_pt7_a_kept_reports_retry_gets_the_settled_final(monkeypatch):
    """lx6 line 9: a 2v2 final (1-0 before it). Seats 0 and 1 journal it under two room suffixes; one entry settles
    and completes the series, the other is kept. The kept reporter's retry gets the settled game's answer: 200, its
    id, completed, 2-0. The game id finds that game before any window is asked. The same final told without a game id,
    a start or a length: the kept row answers the retry, 202 and kept. Then the mutant: that row read as a refusal
    answers 400."""
    async def body(env):
        R._mount(env, monkeypatch)
        for named in (True, False):
            s = await hold_test.seed_series(env.conn, "team")
            await env.conn.execute("UPDATE team_series SET t1_series_wins = 1 WHERE id = $1", s.sid)
            g = (await hold_test.game_start(env, s, 0))["game_id"]
            own = g if named else None
            tokens = {0: "123456", 1: "654321"}
            for i, tok in tokens.items():
                r = await R._call("POST", "/api/v1/team/matches", s.steam(i), R.team_report(s, i, own, token=tok))
                assert r.status_code == 202, ("PT7 L9 journaled", named, i, r.status_code, r.text[:300])
            await env.conn.execute("UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 s'"
                                   " WHERE room_name = $1", s.room)
            out = await main._report_window_janitor()
            assert out.get("settled") == 1, ("PT7 L9 settled", named, out)
            w, j = await _states(env, s, g)
            kept = next(i for i in tokens if j[s.steam(i)] == "kept")
            rec = await R.recorded(env, "team", s)
            assert len(rec) == 1 and await env.conn.fetchval(
                "SELECT status FROM team_series WHERE id = $1", s.sid) == "completed", ("PT7 L9 the final", named, j, rec)
            retry = R.team_report(s, kept, own, token=tokens[kept])
            r = await R._call("POST", "/api/v1/team/matches", s.steam(kept), retry)
            if named:
                assert r.status_code == 200, ("PT7 L9 answered", r.status_code, r.text[:300])
                a = r.json()
                assert (a["match_id"], a["series_id"], a["series_status"], a["series_score"], a["winner_team"]) == \
                    (str(rec[0]["id"]), str(s.sid), "completed", "2-0", 1), ("PT7 L9 the settled game", r.text[:300])
                continue
            assert (r.status_code, r.json()) == (202, {"status": "journaled", "state": "kept"}), \
                ("PT7 L9 the kept row answers", r.status_code, r.text[:300])
            bad = _mutant(main._report_window_receive, " AND w.settled_at IS NULL", "")
            with monkeypatch.context() as patch:
                patch.setattr(main, "_report_window_receive", bad)
                r = await R._call("POST", "/api/v1/team/matches", s.steam(kept), retry)
            assert r.status_code == 400, ("PT7 L9 mutant: the kept row read as a refusal", r.status_code, r.text[:200])
            assert len(await R.recorded(env, "team", s)) == 1, "PT7 L9 the final stays one game"
    hold_test.run_env(monkeypatch, body, prefix="pt7l9")


async def _payload_room(env, s, g, i):
    return await env.conn.fetchrow(
        "SELECT state, payload ->> 'photon_room_id' AS room FROM match_report_journal"
        " WHERE room_name = $1 AND game_id = $2::uuid AND reporter_steam = $3", s.room, str(g), s.steam(i))


def test_pt7_a_first_report_after_the_lapse_is_journaled_before_it_is_called_so(monkeypatch):
    """lx6 line 10: a hold lapses with no report of G; a participant then reports for the first time. The answer
    202 journaled/superseded is true: the payload is on the journal, superseded, and settles nothing; the same
    report again answers the same. Then the mutant: with the journaling left out, the answer is 503 (kept and sent
    again by the client), never "journaled"."""
    async def body(env):
        R._mount(env, monkeypatch)
        mrw = main._mrw_mod()
        for mode in ("team", "ovt"):
            for control in (False, True):
                s, g, hid = await hold_test.held(env, mode)
                await hold_test.shift_hold(env, hid, 300)
                async with env.sm() as db:
                    await main._match_hold.hold_sweep(db)
                await main._report_window_janitor()
                w, j = await _states(env, s, g)
                assert w["superseded_at"] is not None and j == {}, ("PT7 L10 lapsed", mode, w and dict(w), j)
                with monkeypatch.context() as patch:
                    if control:
                        async def nothing(db, **kw):
                            return None
                        patch.setattr(mrw, "journal_closed", nothing, raising=False)
                    r = await R.post_report(mode, s, 0, g)
                row = await _payload_room(env, s, g, 0)
                if control:
                    assert (r.status_code, row) == (503, None), ("PT7 L10 mutant", mode, r.status_code, r.text[:200])
                    continue
                assert (r.status_code, r.json()) == (202, {"status": "journaled", "state": "superseded"}), \
                    ("PT7 L10 answer", mode, r.status_code, r.text[:300])
                assert row is not None and tuple(row) == ("superseded", R._report(mode, s, 0, g)["photon_room_id"]), \
                    ("PT7 L10 the payload is on the journal", mode, row and tuple(row))
                r = await R.post_report(mode, s, 0, g)
                assert (r.status_code, r.json().get("status")) == (202, "journaled"), ("PT7 L10 again", mode, r.text)
                await main._report_window_janitor()
                assert await R.recorded(env, mode, s) == [], ("PT7 L10 nothing settles", mode)
    hold_test.run_env(monkeypatch, body, prefix="pt7l10a")


def test_pt7_a_second_account_by_one_reporter_is_never_called_journaled(monkeypatch):
    """lx6 line 10, the sibling: the journal keeps one report per reporter and game. While the first waits for its
    decision, another payload of the same reporter answers 503 (the client keeps it); the first one sent again
    still answers journaled; once the window settled, the other payload gets the settled game's answer. After a
    lapse (the first account superseded) the other payload answers 202 not_journaled, which the client drops, and
    the journal still holds the first. Then the mutant: any row of the reporter counts as this payload."""
    async def body(env):
        R._mount(env, monkeypatch)

        def second(mode, s, g):
            # the same game (one token); a field outside the signed form differs
            return dict(R._report(mode, s, 0, g), match_duration=30)

        async def send(mode, s, b):
            r = await R._call("POST", "/api/v1/%s/matches" % mode, s.steam(0), b)
            return r.status_code, r.json()
        for mode in ("team", "ovt"):
            s = await hold_test.seed_series(env.conn, mode)
            g = (await hold_test.game_start(env, s, 0))["game_id"]
            first = R._report(mode, s, 0, g)
            assert (await send(mode, s, first))[0] == 202
            with monkeypatch.context() as patch:
                patch.setattr(main, "_journal_holds_report", lambda stored, report: True, raising=False)
                code, a = await send(mode, s, second(mode, s, g))
                assert (code, a.get("status")) == (202, "journaled"), ("PT7 L10b mutant", mode, code, a)
            code, a = await send(mode, s, second(mode, s, g))
            assert (code, a) == (503, {"detail": "report_window_retry"}), ("PT7 L10b waits", mode, code, a)
            code, a = await send(mode, s, first)
            assert (code, a.get("status")) == (202, "journaled"), ("PT7 L10b the first again", mode, code, a)
            row = await _payload_room(env, s, g, 0)
            assert tuple(row) == ("journaled", first["photon_room_id"]), ("PT7 L10b the first stays", mode, tuple(row))
            await env.conn.execute("UPDATE match_report_windows SET settle_after = clock_timestamp()"
                                   " - interval '1 s' WHERE room_name = $1", s.room)
            out = await main._report_window_janitor()
            assert out.get("settled") == 1, ("PT7 L10b settled", mode, out)
            rec = await R.recorded(env, mode, s)
            code, a = await send(mode, s, second(mode, s, g))
            assert (code, a.get("match_id")) == (200, str(rec[0]["id"])), ("PT7 L10b the settled game", mode, code, a)

            s, g, hid = await hold_test.held(env, mode)
            code, a = await send(mode, s, R._report(mode, s, 0, g))
            assert (code, a.get("state")) == (202, "held"), ("PT7 L10b held", mode, code, a)
            assert (await send(mode, s, second(mode, s, g)))[0] == 503, ("PT7 L10b held waits", mode)
            await hold_test.shift_hold(env, hid, 300)
            async with env.sm() as db:
                await main._match_hold.hold_sweep(db)
            await main._report_window_janitor()
            code, a = await send(mode, s, second(mode, s, g))
            assert (code, a.get("status")) == (202, "not_journaled"), ("PT7 L10b decided", mode, code, a)
            code, a = await send(mode, s, R._report(mode, s, 0, g))
            assert (code, a) == (202, {"status": "journaled", "state": "superseded"}), ("PT7 L10b first", mode, code, a)
            assert await R.recorded(env, mode, s) == []
    hold_test.run_env(monkeypatch, body, prefix="pt7l10b")


# -- an expired window with no report left to settle ------------------------------------------------------------------

async def _expired_and_empty(env, mode):
    """A running game G whose window is expired and holds no report, as a hold that was entered more than the
    window's 30 s ago leaves it."""
    s = await hold_test.seed_series(env.conn, mode)
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    await env.conn.execute(
        "INSERT INTO match_report_windows (room_name, game_id, mode, opened_at, settle_after)"
        " VALUES ($1, $2::uuid, $3, clock_timestamp() - interval '40 s', clock_timestamp() - interval '10 s')",
        s.room, str(g), mode)
    return s, g


async def _met(env, mode, s, g, seat, named, on_time=False):
    """Seat `seat` reports; the answer's code, its journal state, whether G is settled, the games on record. G began
    at midnight, hours from the 12:34:56 the report's digits name, and the report names no length; `on_time` it tells
    G's own times."""
    await env.conn.execute(
        "UPDATE match_games SET started_at = CAST('2026-01-01 00:00:00+00' AS timestamptz) WHERE id = $1::uuid", str(g))
    r = await (_on_time(env, mode, s, g, seat) if on_time else R.post_report(mode, s, seat, named))
    w, j = await _states(env, s, g)
    return r.status_code, j.get(s.steam(seat)), w["settled_at"] is not None, len(await R.recorded(env, mode, s))


def test_pt8_an_expired_empty_window_is_not_settled_by_a_report_that_names_no_game(monkeypatch):
    """The report of game one, come late and without a game id, start or length, is put to game two's window, and its
    digits are not game two's start. It settles nothing there and is not journaled: it is ended, for nothing shows whose
    it is. So is one that names game two and tells no times. The game's own report, on time, then settles the window.
    The same in a window whose only stored report is KEPT: that one is no word on the game either. Three mutants:
    without the condition the late report settles the running game, in both windows; asked only of a report that names
    no game, the id alone settles it; without its first half a report that names no game is turned away from a window
    that is still open."""
    async def body(env):
        R._mount(env, monkeypatch)
        mrw = main._mrw_mod()
        line, ended = "    if spent and (cls == CLASS_U or own_start is False):\n", (202, None, False, 0)
        for mode in ("team", "ovt"):
            s, g = await _expired_and_empty(env, mode)
            assert await _met(env, mode, s, g, 0, None) == ended, ("PT8 left alone", mode)
            assert await _met(env, mode, s, g, 1, g) == ended, ("PT8 its id alone", mode)
            assert await _met(env, mode, s, g, 1, g, on_time=True) == (200, "settled", True, 1), ("PT8 its own", mode)
            s = await hold_test.seed_series(env.conn, mode)
            g = (await hold_test.game_start(env, s, 0))["game_id"]
            assert await _met(env, mode, s, g, 0, None) == (202, "journaled", False, 0), ("PT8 an open window", mode)

            if mode == "team":
                s, g = await _kept_split(env)
                assert await _met(env, mode, s, g, 1, None) == ended, "PT8 only a kept report"
                assert await _met(env, mode, s, g, 1, g) == ended, "PT8 the id alone beside a kept one"
                assert await _met(env, mode, s, g, 1, g, on_time=True) == (200, "settled", True, 1), "PT8 its own there"

            with monkeypatch.context() as patch:
                patch.setattr(mrw, "_receive", _mutant(mrw._receive, line, "    if False:\n", mrw))
                if mode == "team":
                    s, g = await _kept_split(env)
                    assert await _met(env, mode, s, g, 1, None) == (200, "settled", True, 1), "PT8 mutant 1, a kept report"
                s, g = await _expired_and_empty(env, mode)
                assert await _met(env, mode, s, g, 0, None) == (200, "settled", True, 1), ("PT8 mutant 1", mode)
            with monkeypatch.context() as patch:
                patch.setattr(mrw, "_receive", _mutant(
                    mrw._receive, line, "    if spent and cls == CLASS_U:\n", mrw))
                s, g = await _expired_and_empty(env, mode)
                assert await _met(env, mode, s, g, 1, g) == (200, "settled", True, 1), ("PT8 mutant 2", mode)
            with monkeypatch.context() as patch:
                patch.setattr(mrw, "_receive", _mutant(mrw._receive, line, "    if cls == CLASS_U:\n", mrw))
                s = await hold_test.seed_series(env.conn, mode)
                g = (await hold_test.game_start(env, s, 0))["game_id"]
                assert await _met(env, mode, s, g, 0, None) == ended, ("PT8 mutant 3", mode)
    hold_test.run_env(monkeypatch, body, prefix="pt8")
