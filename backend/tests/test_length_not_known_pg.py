"""A game report whose length makes no sense is recorded with no length, on each
of the four report routes, over HTTP against a real PostgreSQL. A length that
is no number is refused, with no table changed.

    LADDER_TEST_PG_DSN = the lane database
"""
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
import schemas  # noqa: E402
from ban_sweep_pg_bounds import bounded_pg  # noqa: E402,F401  (autouse: every session bounded)
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case  # noqa: E402,F401  (fixture)
import test_qdig_reader as Q  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

# mode: (path, handler, the stored lengths of the game in one room)
ROUTES = {
    "1v1": ("/api/v1/matches", main.submit_match,
            "SELECT duration_seconds, match_duration FROM matches WHERE photon_room_id = :r"),
    "2v2": ("/api/v1/team/matches", main.submit_team_match,
            "SELECT duration_seconds FROM team_matches WHERE photon_room_id = :r"),
    "1v2": ("/api/v1/ovt/matches", main.submit_ovt_match,
            "SELECT duration_seconds FROM ovt_matches WHERE photon_room_id = :r"),
    "ffa": ("/api/v1/ffa/matches", main.submit_ffa_match,
            "SELECT duration_seconds FROM ffa_matches WHERE photon_room_id = :r"),
}


@pytest.fixture
def own_podium(monkeypatch):
    """No podium kept from another test's players."""
    monkeypatch.setattr(main, "_podium_cache",
                        {**main._podium_cache, "at": 0.0, "ok": False, "ids": [], "map": {}})


async def _players(sm, n):
    """n new players in ascending order: {steam id: player id}."""
    async with sm() as db:
        ids = {}
        for _ in range(n):
            sid = L._sid()
            ids[sid] = (await main.get_or_create_player(db, sid, "zz " + sid[-4:])).id
        await db.commit()
    return ids


async def _post(sm, mode, report, length):
    """The report as JSON with this length, over HTTP to the mode's handler."""
    path, handler, _ = ROUTES[mode]
    app = FastAPI()
    app.post(path)(handler)

    async def db():
        async with sm() as s:
            yield s
    app.dependency_overrides[main.get_db] = db
    body = report.model_dump(mode="json")
    body["match_duration"] = length
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://length.test") as client:
        return await client.post(path, json=body)


async def _report(sm, mode, tag):
    """One valid report of `mode` by players nobody has seen before."""
    if mode == "1v1":
        a, b = await _players(sm, 2)
        return lh._report_1v1("ranked_ln%s_000001_r1" % tag, a=a, b=b)
    if mode == "2v2":
        ids = await _players(sm, 4)
        sid = await lh._team_series(sm, ids, "team_ln" + tag, roster=list(ids))
        return lh._report_2v2(sid, "team_ln%s_000001_r1" % tag, roster=list(ids))
    if mode == "1v2":
        ids = await _players(sm, 3)
        solo, a, b = ids
        sid = uuid.uuid4()
        async with sm() as db:
            await lh._insert(db, "ovt_series", {"id": sid, "solo_id": ids[solo], "duo_a_id": ids[a],
                                                "duo_b_id": ids[b], "status": "active"})
            await db.commit()
        return schemas.OvtMatchReport(
            series_id=str(sid), solo=lh._pd(solo), duo_a=lh._pd(a), duo_b=lh._pd(b),
            solo_rounds_won=5, duo_rounds_won=1, winner_side=1,
            photon_room_id="ovt_ln%s_000001_r1" % tag, reported_by_steam_id=solo)
    ids = await _players(sm, 4)
    members = list(ids)
    lobby = await lh._ffa_lobby(sm, ids, members)
    return lh._report_ffa(lobby, "ffa_ln%s_r1" % tag, lh._ffa_game(members), members[0])


async def _stored(sm, mode, room):
    async with sm() as db:
        return [tuple(r) for r in (await db.execute(text(ROUTES[mode][2]), {"r": room})).all()]


@pytest.mark.parametrize("sent,kept", [
    (-3000, None),
    (0, 0),
    (59, 59),
    (86400, 86400),
    (86401, None),
    (900.0, 900),            # control: a whole number inside the bounds, written with a point
    (86401.0, None),         # red without the change: stored as 86401
    (-3000.0, None),         # red without the change: refused
    (2147483648.0, None),    # red without the change: too large for the column
])
@pytest.mark.parametrize("mode", list(ROUTES))
def test_a_report_is_recorded_whatever_length_the_clock_gave(
        case, opened, own_podium, capsys, mode, sent, kept):
    async def body(sm):
        report = await _report(sm, mode, uuid.uuid4().hex[:8])
        ans = await _post(sm, mode, report, sent)
        return report.photon_room_id, ans, await _stored(sm, mode, report.photon_room_id)
    room, ans, stored = L._with_sm(case, body)
    assert ans.status_code == 200, ans.text
    assert stored == [(kept, kept) if mode == "1v1" else (kept,)], stored
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[REPORT-LENGTH]")]
    if kept is not None:
        assert lines == []
    else:
        assert lines == [f"[REPORT-LENGTH] {mode} room='{room}' sent={int(sent)}: taken as not known"]


def test_the_log_line_does_not_repeat_a_long_number(capsys):
    """A number of eleven digits or more is no length and may be an account's
    id: the line says so without it. No database."""
    body = lh._report_1v1("ranked_lnlong_000001_r1", a="1", b="2").model_dump(mode="json")
    for sent, said in ((10 ** 10 - 1, str(10 ** 10 - 1)), (10 ** 10, "a longer number"), (-10 ** 16, "a longer number")):
        assert schemas.MatchReport.model_validate({**body, "match_duration": sent}).match_duration is None
        assert capsys.readouterr().out == (
            f"[REPORT-LENGTH] 1v1 room='ranked_lnlong_000001_r1' sent={said}: taken as not known\n")


def test_a_fraction_is_refused_by_the_report():
    """90000.5 is above one day and still refused, not "not known". No database.
    Control: green with and without the change."""
    body = lh._report_1v1("ranked_lnfrac_000001_r1", a="1", b="2").model_dump(mode="json")
    with pytest.raises(ValidationError) as refused:
        schemas.MatchReport.model_validate({**body, "match_duration": 90000.5})
    assert [(e["loc"], e["type"]) for e in refused.value.errors()] == [(("match_duration",), "int_from_float")]


def _plain(mode):
    """A valid report of `mode` by invented players. No database."""
    four, sid = [L._sid() for _ in range(4)], uuid.uuid4()
    if mode == "1v1":
        return lh._report_1v1("ranked_lntext_000001_r1", a=four[0], b=four[1])
    if mode == "2v2":
        return lh._report_2v2(sid, "team_lntext_000001_r1", roster=four)
    if mode == "1v2":
        return schemas.OvtMatchReport(
            series_id=str(sid), solo=lh._pd(four[0]), duo_a=lh._pd(four[1]), duo_b=lh._pd(four[2]),
            solo_rounds_won=5, duo_rounds_won=1, winner_side=1,
            photon_room_id="ovt_lntext_000001_r1", reported_by_steam_id=four[0])
    return lh._report_ffa(sid, "ffa_lntext_r1", lh._ffa_game(four), four[0])


@pytest.mark.parametrize("mode", list(ROUTES))
def test_a_length_sent_as_a_text_is_held_to_the_same_bound(capsys, mode):
    """The field reads the text as a number, and that number is asked too. The
    strict form, in which held reports are read, refuses any text. No database."""
    report = _plain(mode)
    model, body = type(report), report.model_dump(mode="json")

    def refused(sent, **how):
        with pytest.raises(ValidationError) as ex:
            model.model_validate_json(json.dumps({**body, "match_duration": sent}), **how)
        return [e["type"] for e in ex.value.errors() if e["loc"] == ("match_duration",)]
    capsys.readouterr()
    assert model.model_validate({**body, "match_duration": "86400"}).match_duration == 86400
    assert capsys.readouterr().out == ""
    # red before this change: 86401
    assert model.model_validate({**body, "match_duration": "86401"}).match_duration is None
    assert capsys.readouterr().out == (
        f"[REPORT-LENGTH] {mode} room={report.photon_room_id!r} sent=86401: taken as not known\n")
    assert refused("-5") == ["greater_than_equal"]
    assert refused("86401", strict=True) == refused("86400", strict=True) == ["int_type"]


def _held(mode, **over):
    """A held report of `mode` as the production reader takes it (its row)."""
    body = {**(Q.base() if mode == "ffa" else Q._team(mode)), **over}
    return Q._row("ffa" if mode == "ffa" else "team", json.dumps(body))


@pytest.mark.parametrize("mode", ["ffa", "2v2", "1v2"])
def test_the_held_report_reader_reads_a_length_as_the_report_does(capsys, mode):
    """Through _qdig_read_body, which picks the mode's own model. A whole number
    outside the bounds is taken as not known however it is written (86401.0 and
    -3000.0: red without the change); a fraction, and a whole number inside the
    bounds written with a point, are refused. No database."""
    for sent in (86401.0, -3000.0, 2147483648.0, 86401, 900, None):
        got = main._qdig_read_body(_held(mode, match_duration=sent))
        assert got["ok"] is True and got["shape"] == mode, (sent, got)
        if mode == "ffa":
            assert got["report"].match_duration == (900 if sent == 900 else None), sent
    lines = capsys.readouterr().out.splitlines()
    assert [ln.split(" sent=")[1] for ln in lines if ln.startswith(f"[REPORT-LENGTH] {mode} ")] == [
        f"{n}: taken as not known" for n in (86401, -3000, 2147483648, 86401)]
    for sent in (90000.5, 900.0, "900", "86401", True):
        got = main._qdig_read_body(_held(mode, match_duration=sent))
        assert (got["ok"], got["why"]) == (False, "schema"), (sent, got)


@pytest.mark.parametrize("mode", list(ROUTES))
def test_a_length_that_is_no_number_is_refused(case, opened, own_podium, mode):
    async def body(sm):
        report = await _report(sm, mode, uuid.uuid4().hex[:8])
        before = await L._digest(sm)
        ans = await _post(sm, mode, report, "long")
        return ans, before, await L._digest(sm)
    ans, before, after = L._with_sm(case, body)
    assert ans.status_code == 422, ans.text
    assert [(e["loc"], e["type"]) for e in ans.json()["detail"]] == [
        (["body", "match_duration"], "int_parsing")]
    assert before == after, sorted(t for t in before if before[t] != after.get(t))


def test_a_series_reported_with_no_usable_length_rates_as_one_with_a_length(case, opened, own_podium):
    """The same series of two games by two new pairs, one with the length -3000
    and one with 900: both complete, and the ratings are the same."""
    async def series(sm, length):
        ids = await _players(sm, 2)
        a, b = ids
        tag = uuid.uuid4().hex[:8]
        for g in (1, 2):
            ans = await _post(sm, "1v1", lh._report_1v1(
                "ranked_ln%s_00000%d_r%d" % (tag, g, g), a=a, b=b), length)
            assert ans.status_code == 200, ans.text
        async with sm() as db:
            status = (await db.execute(text(
                "SELECT status, invalidated_at IS NULL FROM ranked_series"
                " WHERE player1_id IN (:a, :b) AND player2_id IN (:a, :b)"),
                {"a": ids[a], "b": ids[b]})).all()
            rated = []
            for s in (a, b):
                rated.append(tuple(round(float(v), 6) for v in (await db.execute(text(
                    "SELECT rating, rating_deviation, volatility FROM glicko_ratings"
                    " WHERE player_id = :p"), {"p": ids[s]})).one()))
        return [tuple(r) for r in status], rated

    async def body(sm):
        return await series(sm, 900), await series(sm, -3000)
    with_length, without = L._with_sm(case, body)
    assert with_length[0] == [("completed", True)], with_length
    assert with_length[1][0][0] > 1500 > with_length[1][1][0], with_length   # the control: it was rated
    assert without == with_length
