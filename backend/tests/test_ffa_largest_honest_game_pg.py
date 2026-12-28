"""The largest honest FFA game is recorded.

A lobby of ten players to ten rounds lasts at most 91 rounds: nine rounds for
each of the ten seats and the winner's tenth. The client writes the number of
the round into every card it shows and every pick, so the report of such a game
carries round numbers up to 91, and a bound under that refuses the whole
report: the client drops a report that is answered 422, and the game with it.
The bounds themselves are asked in test_report_sample_ceiling.py; here the
whole game goes through them.

The game below is played round by round to that length and written as the
client's own writer writes it (plugin/ApiClient.cs ReportFfaMatch), with every
list and text at the size the client can reach. The first test reads those
limits out of the client's source, so a limit that is raised there turns it
red here. The route tests run over HTTP against a real PostgreSQL.

    LADDER_TEST_PG_DSN = the lane database
"""
import hashlib
import hmac
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
PLUGIN = os.path.normpath(os.path.join(HERE, "..", "..", "plugin"))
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
import test_length_not_known_pg as LN  # noqa: E402
from test_length_not_known_pg import own_podium  # noqa: E402,F401  (fixture)
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)

SEATS, TARGET = 10, 10
CANDIDATES = 5              # cards shown at one draw
OPENING_PICKS = 4           # main.ffa_lobby_settings: "initial_picks must be 1-4"
ROUNDS = SEATS * (TARGET - 1) + 1            # 91
POINTS_A_ROUND = SEATS + 1                   # each other seat one point, the winner two
POINTS = ROUNDS * POINTS_A_ROUND             # 1001
DRAWS = OPENING_PICKS + ROUNDS - TARGET      # 85: the opening, and every round this seat lost
TIMELINE_EVENTS = 400
KILLS = 2000
DAMAGE = POINTS * (SEATS - 1) * 10000        # the largest hit the client counts, on every other seat at every point
INT_MAX = 2147483647                         # the client sends its total as a C# int; the column is INTEGER
CARD = "Abyssal Countdown"                   # among the longest names of the game's own cards
FFA_PATH = "/api/v1/ffa/matches"


def _csv(value, room):
    """As many `value`s with commas between as go into `room` characters."""
    return ",".join([value] * ((room + 1) // (len(value) + 1)))


def _telemetry():
    return {"fps_timeline": _csv("240", 512), "ping_timeline": _csv("120", 512), "ping_avg": 30000,
            "hit_timeline": _csv("9999:9999", 1024), "block_timeline": "v2|" + _csv("9999:9999", 1021),
            "bullets_fired": 1000000, "bullets_hit": 1000000, "blocks_activated": 1000000,
            "blocks_successful": 1000000, "keys_pressed": 10000000, "deaths": POINTS,
            "death_times": _csv("7200", 512), "active_seconds": 86400.0}


def _play(steams):
    """Play the longest game: every seat wins nine rounds in turn, then the
    first seat its tenth, and in every round each seat that loses it wins one
    point first. Returns the report's entries and its timeline."""
    order = [s for _ in range(TARGET - 1) for s in range(SEATS)] + [0]
    rounds, points, events = [0] * SEATS, [0] * SEATS, []
    picks, offers = [[] for _ in range(SEATS)], []

    def draw(seat, round_number):
        picks[seat].append({"card_name": CARD, "card_rarity": "Uncommon",
                            "pick_order": len(picks[seat]) + 1, "round_number": round_number,
                            "rolled": True})
        if seat == 0:                        # a seat knows only the cards it was shown itself
            offers.extend({"card_name": CARD, "round_number": round_number, "was_picked": c == 0}
                          for c in range(CANDIDATES))

    for _ in range(OPENING_PICKS):
        for seat in range(SEATS):
            draw(seat, 1)
    for played, winner in enumerate(order, 1):
        for seat in [s for s in range(SEATS) if s != winner] + [winner, winner]:
            points[seat] += 1
            events.append(str(seat))
        rounds[winner] += 1
        over = rounds[winner] == TARGET
        events[-1] += "R" + ("G" if over else "")
        if not over:
            for seat in range(SEATS):
                if seat != winner:
                    draw(seat, played + 1)
    assert (len(order), sum(points)) == (ROUNDS, POINTS)
    assert {len(p) for p in picks} == {DRAWS} and len(offers) == DRAWS * CANDIDATES
    entries = [{"steam_id": s, "display_name": ("zz longest game " + s).ljust(60, "x"), "slot": i,
                "rounds_won": rounds[i], "points_total": points[i], "kills": KILLS,
                "left_early": False, "absent": False, "fps": 1000, "damage_dealt": DAMAGE,
                "kill_timeline": _csv("2000", 512), "damage_dealt_timeline": _csv(str(DAMAGE), 1024),
                "cards": picks[i], "telemetry": _telemetry(),
                "end_stats": "1" + "|-1234567.123" * 21}
               for i, s in enumerate(steams)]
    entries[0]["card_offers"] = offers
    return entries, ",".join(events[:TIMELINE_EVENTS])


def _body(steams, lobby, room):
    entries, timeline = _play(steams)
    return {"lobby_id": str(lobby), "players": entries, "winner_steam_id": steams[0],
            "photon_room_id": room, "game_version": "v1.1.2", "region": "us",
            "match_duration": 7200, "is_ranked": True, "reported_by_steam_id": steams[0],
            "timeline": timeline, "hmac_signature": "0" * 64}


def _any_body():
    return _body([L._sid() for _ in range(SEATS)], uuid.uuid4(), "ffa_longest_r1")


async def _send(sm, path, url=None, **how):
    """One POST over HTTP to what the api itself has registered at `path`: for
    the report routes that is the form that also writes the REPORT-OBS line."""
    (endpoint,) = [r.endpoint for r in main.app.routes
                   if getattr(r, "path", None) == path and "POST" in (r.methods or ())]
    app = FastAPI()
    app.post(path)(endpoint)

    async def db():
        async with sm() as s:
            yield s
    app.dependency_overrides[main.get_db] = db
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://longest.test") as client:
        return await client.post(url or path, **how)


# The client's lines the game above is built from.
CLIENT = {
    "FfaMode.cs": [
        "RoundsToWin = Mathf.Clamp(scoreTarget, 3, 10);",
        "CardCandidates = Mathf.Clamp(candidates, 1, 5);",
        "public const int PointsToWinRound = 2;",
        "public const int KillsCompareCap = 2000;",
        "int offerRound = Math.Max(1, RoundsTotalAll() + 1);",
        "RoundNumber = Math.Max(1, RoundsTotalAll() + 1),",
        "if (timelineEvents.Count < 400)",
    ],
    "ApiClient.cs": [
        '"round_number\\":{Math.Max(1, off.Round)}',
        "if (oc >= 512) break;",
        "ClampTimeline(p.killTimeline, 512)",
        "ClampTimeline(p.damageTimeline, 1024)",
        "private const int EndStatsMaxLen = 300;",
    ],
}


@pytest.mark.parametrize("name", list(CLIENT))
def test_the_client_has_the_limits_this_game_is_built_from(name):
    with open(os.path.join(PLUGIN, name), encoding="utf-8-sig") as f:
        source = f.read()
    missing = [line for line in CLIENT[name] if line not in source]
    assert missing == [], missing


def test_the_report_model_takes_the_longest_game_whole():
    """Every value arrives as it was sent, and the stored form of the report
    can still be read as a held one. No database."""
    body = _any_body()
    report = schemas.FfaMatchReport.model_validate(body)
    kept = report.model_dump(mode="json")
    for sent, held in zip(body["players"], kept["players"]):
        assert {k: held[k] for k in sent if k != "telemetry"} == {
            k: v for k, v in sent.items() if k != "telemetry"}
        assert {k: held["telemetry"][k] for k in sent["telemetry"]} == sent["telemetry"]
    assert max(o.round_number for o in report.players[0].card_offers) == ROUNDS
    assert max(c.round_number for c in report.players[0].cards) == ROUNDS
    assert kept["timeline"] == body["timeline"]
    assert schemas.not_recorded_fields(report, body) == []
    assert len(json.dumps(kept)) <= main.QDIG_BODY_MAX_BYTES


@pytest.mark.parametrize("n,taken", [(1, True), (ROUNDS, True), (201, True), (0, False), (202, False)])
def test_the_round_of_an_offered_card_is_1_to_201(n, taken):
    """Ten seats of at most twenty rounds, and one: over the longest game. No
    database."""
    offer = {"card_name": CARD, "round_number": n, "was_picked": False}
    if taken:
        assert schemas.CardOfferEntry.model_validate(offer).round_number == n
        return
    with pytest.raises(ValidationError) as refused:
        schemas.CardOfferEntry.model_validate(offer)
    assert [e["loc"] for e in refused.value.errors()] == [("round_number",)]


async def _filed(sm, change=None):
    """The longest game of ten new players, sent to the route; returns the
    answer, and what the tables hold of the game."""
    ids = await LN._players(sm, SEATS)
    steams = list(ids)
    lobby = await lh._ffa_lobby(sm, ids, steams, score_target=TARGET)
    room = "ffa_long%s_r1" % uuid.uuid4().hex[:8]
    body = _body(steams, lobby, room)
    if change is not None:
        change(body)
    ans = await _send(sm, FFA_PATH, json=body)

    async def rows(sql):
        async with sm() as db:
            return [tuple(r) for r in (await db.execute(text(sql), {"r": room})).all()]
    of_game = " t JOIN ffa_matches m ON m.id = t.match_id WHERE m.photon_room_id = :r"
    return ans, {
        "game": await rows("SELECT player_count, score_target_played, battles_total, length(timeline)"
                           "  FROM ffa_matches WHERE photon_room_id = :r"),
        "seats": await rows("SELECT t.rounds_won, t.points_total, t.kills, t.placement, t.damage_dealt"
                            "  FROM ffa_match_players" + of_game + " ORDER BY t.slot"),
        "picks": await rows("SELECT count(*), max(t.pick_order), max(t.round_number)"
                            "  FROM ffa_match_cards" + of_game),
        "offers": await rows("SELECT count(*), max(t.round_number) FROM ffa_card_offers" + of_game),
    }, body


def test_the_longest_game_is_recorded_through_the_route(case, opened, own_podium):
    ans, kept, body = L._with_sm(case, _filed)
    assert ans.status_code == 200, ans.text[:600]
    assert (ans.json()["placement"], ans.json()["player_count"]) == (1, SEATS)
    assert kept["game"] == [(SEATS, TARGET, POINTS, len(body["timeline"]))]
    assert kept["seats"] == [(TARGET, 101, KILLS, 1, DAMAGE)] + [
        (TARGET - 1, 100, KILLS, 2, DAMAGE)] * (SEATS - 1)
    assert kept["picks"] == [(SEATS * DRAWS, DRAWS, ROUNDS)]
    assert kept["offers"] == [(DRAWS * CANDIDATES, ROUNDS)]


def test_a_damage_total_over_its_bound_costs_the_value_and_not_the_game(case, opened, own_podium, capsys):
    """A total at the bound of its column is stored whole. One more is "not
    recorded": the game is recorded, every other value of the seat and every
    other seat's total stay, and the api says so in one line."""
    def over(body):
        body["players"][2]["damage_dealt"] = INT_MAX
        body["players"][3]["damage_dealt"] = INT_MAX + 1
    ans, kept, body = L._with_sm(case, lambda sm: _filed(sm, over))
    assert ans.status_code == 200, ans.text[:600]
    assert kept["seats"][2] == (TARGET - 1, 100, KILLS, 2, INT_MAX)
    assert kept["seats"][3] == (TARGET - 1, 100, KILLS, 2, None)
    assert {s[4] for i, s in enumerate(kept["seats"]) if i not in (2, 3)} == {DAMAGE}
    assert kept["picks"] == [(SEATS * DRAWS, DRAWS, ROUNDS)]
    report = schemas.FfaMatchReport.model_validate(body)
    assert schemas.not_recorded_fields(report, body) == ["players[3].damage_dealt"]
    assert report.players[3].damage_dealt_timeline == body["players"][3]["damage_dealt_timeline"]
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[REPORT-OBS]")]
    assert len(lines) == 1 and "players[3].damage_dealt" in lines[0], lines


@pytest.mark.parametrize("total,status", [(200, 200), (201, 200), (POINTS, 200), (1100, 200), (1101, 422)])
def test_the_points_of_the_whole_field_are_taken_to_the_end_of_the_longest_game(
        case, opened, monkeypatch, total, status):
    """The client posts the points of all seats together after every point."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "longest-game-key")
    path = "/api/v1/ffa/lobbies/{lobby_id}/live-points"

    async def body(sm):
        ids = await LN._players(sm, SEATS)
        steams = list(ids)
        lobby = await lh._ffa_lobby(sm, ids, steams, score_target=TARGET)
        said = "ffa-live-points:%s:%s:1:%d" % (lobby, steams[0], total)
        sig = hmac.new(b"longest-game-key", said.encode(), hashlib.sha256).hexdigest()
        ans = await _send(sm, path, url=path.format(lobby_id=lobby),
                          params={"game_number": 1, "total_points": total,
                                  "reporter_steam_id": steams[0], "sig": sig})
        async with sm() as db:
            return ans, (await db.execute(text(
                "SELECT live_total_points FROM ffa_lobbies WHERE id = :l"), {"l": lobby})).scalar()
    ans, kept = L._with_sm(case, body)
    assert ans.status_code == status, ans.text
    assert kept == (total if status == 200 else 0)
