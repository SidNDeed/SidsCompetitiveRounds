"""SR-CEIL: one rule for a sample of a telemetry stream.

The mod writes every sample as a C# int (int.ToString, or a peer's int
forwarded as text). The rule (schemas.sample_part), the same where a stream is
ACCEPTED (the four request models) and where a stored one is READ
(_report_samples, _report_points):

  - a leading "v2|" dialect marker is not part of the first sample;
  - a part that is ASCII digits with an optional "-" and an optional
    ".digits" fraction is a number, read exactly (no float); its exact value
    must lie in [-2147483648, 2147483647] or the whole stream is over the
    ceiling: stored as NULL ("not recorded"), read as absent;
  - any other part ("1e308", "inf", "²") is not a sample: it never becomes a
    value and the report skips its token.

Before the rule, int(float(token)) turned the five characters "1e308" into a
309-digit number, and one game of such samples serialised far past the
report's 512 KB bound. _report_fit refuses (HTTP 404 "report_oversize") when
the one game left is still over the bound. Every bound below is written as a
literal (BUILDER-RULES 17 a).
"""

import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import main
import schemas
import test_session_report as sr
from test_session_report import session_ok  # noqa: F401  (the fixture, by name)
from schemas import FfaPlayerEntry, MatchReport, OvtMatchReport, TeamPlayerTelemetry

BOUND = 524288                 # 512 * 1024, the report's documented bound
INT4_MAX = 2147483647          # the widest duration an integer column can store
I32_MIN, I32_MAX = -2147483648, 2147483647   # C# int, what the mod can send
WIDTH_PLAIN = 512              # fps / ping / kill columns
WIDTH_WIDE = 1024              # hit / block / damage columns


def _fill(tok, width):
    """As many copies of `tok` as fit in `width` characters, comma-joined."""
    n = (width + 1) // (len(tok) + 1)
    out = ",".join([tok] * n)
    assert len(out) <= width
    return out


def _streams_1e308():
    return {"fps": _fill("1e308", WIDTH_PLAIN), "ping": _fill("1e308", WIDTH_PLAIN),
            "kill": _fill("1e308", WIDTH_PLAIN), "hit": _fill("1e308:1e308", WIDTH_WIDE),
            "block": _fill("1e308:1e308", WIDTH_WIDE), "dmg": _fill("1e308", WIDTH_WIDE)}


# ── worlds: one game each ────────────────────────────────────────────────────

# The code points the body's JSON (ensure_ascii=False) writes widest: control
# characters with no short escape are "\u00XX", six bytes each (lx3 line 14),
# more than a four-byte UTF-8 character.
_SIX_BYTE = [chr(c) for c in range(1, 32) if chr(c) not in "\b\t\n\f\r"]


def _wide_name(k):
    """Pick k's name: 60 code points, EVERY one written as six bytes in the
    body, distinct per k through its first two code points; the report cuts
    names at 40 code points, so each name costs 240 bytes plus its quotes."""
    return (_SIX_BYTE[k // len(_SIX_BYTE)] + _SIX_BYTE[k % len(_SIX_BYTE)]
            + _SIX_BYTE[0] * 58)


def _cards(mid, pids, rolled=lambda k: False):
    """400 picks per player, each name _wide_name(k); the newest 32 per player
    are the ones a one-game report keeps."""
    return [{"match_id": mid, "player_id": pid, "card_name": _wide_name(k),
             "pick_order": k + 1, "round_number": k, "rolled": rolled(k)}
            for pid in pids for k in range(400)]


class _TeamCardsDb(sr.FakeDb):
    """sr.FakeDb serves no team_match_cards rows (lx line 10); this one serves
    the given 2v2 picks, under the same predicates the fake asserts."""

    def __init__(self, team_cards, **kw):
        super().__init__(**kw)
        self.team_cards = team_cards

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        if " c WHERE c.match_id = ANY(CAST(:mids AS uuid[]))" in sql and "FROM team_match_cards c" in sql:
            assert "FALSE AS rolled" in sql and "c.rolled" not in sql
            self.statements.append((sql, params or {}))
            mids = set(params["mids"])
            return sr._Res([c for c in self.team_cards if str(c["match_id"]) in mids])
        return await super().execute(stmt, params)


TEAM_PIDS = (sr.PID_A, sr.PID_B, sr.PID_C, sr.PID_X)


def _team_world(st, dur):
    series = "5e55a0e0-0000-4000-8000-00000000c311"
    mid = "5e55a0e0-0000-4000-8000-00000000c312"
    team_row = dict(sr.TEAM_SERIES_ROW, id=series, t1a_id=sr.PID_A, t1b_id=sr.PID_C,
                    t2a_id=sr.PID_B, t2b_id=sr.PID_X)
    match = {"id": mid, "series_id": series, "started_at": sr.T0, "ended_at": sr.T0,
             "duration_s": dur, "invalidated_at": None, "t1a_id": sr.PID_A, "t1b_id": sr.PID_C,
             "t2a_id": sr.PID_B, "t2b_id": sr.PID_X, "t1_rounds_won": 3, "t2_rounds_won": 2,
             "t1_points_total": 9, "t2_points_total": 8,
             "t1a_end_stats": sr.BIG_END_STATS, "t1b_end_stats": sr.BIG_END_STATS,
             "t2a_end_stats": sr.BIG_END_STATS, "t2b_end_stats": sr.BIG_END_STATS, **sr._room_cols()}
    tele = [{"match_id": mid, "player_id": pid, "fps_timeline": st["fps"], "ping_timeline": st["ping"],
             "hit_timeline": st["hit"], "block_timeline": st["block"], "damage_dealt_timeline": st["dmg"],
             "bullets_fired": 999999, "bullets_hit": 999999, "blocks_activated": 999999,
             "blocks_successful": 999999, "keys_pressed": 9999999, "active_seconds": 3599.9}
            for pid in TEAM_PIDS]
    players = [{"id": p, "steam_id": s, "display_name": sr.LONG_NAME}
               for p, s in ((sr.PID_A, sr.CALLER), (sr.PID_B, sr.OPP), (sr.PID_C, sr.OTHER),
                            (sr.PID_X, sr.XSTEAM))]
    db = _TeamCardsDb(_cards(mid, TEAM_PIDS), team_series_row=team_row, team_matches=[match],
                      team_tele=tele, players=players, gold=[])
    return db, series


def _ffa_world(st, dur, rolled=lambda k: False):
    pids = [sr.PID_A] + ["5e55a0e0-0000-4000-8000-0000000c%04d" % i for i in range(9)]
    steams = [sr.CALLER] + [sr.CALLER[:-2] + f"1{i}" for i in range(9)]
    rows = [sr.ffa_player(pid, slot, slot + 1, rounds_won=5 - min(slot, 5), points_total=5,
                          rating_before=1500.0, rating_after=1520.0, rating_change=20.0, gold_gained=30,
                          fps_timeline=st["fps"], ping_timeline=st["ping"], hit_timeline=st["hit"],
                          block_timeline=st["block"], damage_dealt_timeline=st["dmg"],
                          kill_timeline=st["kill"], damage_dealt=I32_MAX, end_stats=sr.BIG_END_STATS,
                          color_hex="#FF8800", bullets_fired=999999, bullets_hit=999999,
                          blocks_activated=999999, blocks_successful=999999, keys_pressed=9999999,
                          active_seconds=3599.9, kills=999)
            for slot, pid in enumerate(pids)]
    timeline = ",".join(f"{i % 10}{'R' if i % 3 == 0 else ''}" for i in range(400))   # 2000-char column
    match = dict(sr.FFA_MATCH, duration_s=dur, timeline=timeline[:2000])
    players = [{"id": p, "steam_id": s, "display_name": sr.LONG_NAME} for p, s in zip(pids, steams)]
    return sr.FakeDb(ffa_match=match, ffa_players=rows, ffa_cards=_cards(sr.FFA1, pids, rolled),
                     players=players, gold=[])


def _1v1_world(st, dur, point_times, point_timeline):
    mid = "5e55a0e0-0000-4000-8000-00000000c313"
    row = sr.match_row(mid, sr.PID_A, sr.PID_B, minute=0, ranked=False, dur=dur)
    for side in ("p1", "p2"):
        row[f"{side}_fps_timeline"] = st["fps"]
        row[f"{side}_ping_timeline"] = st["ping"]
        row[f"{side}_hit_timeline"] = st["hit"]
        row[f"{side}_block_timeline"] = st["block"]
        row[f"{side}_damage_timeline"] = st["dmg"]
        row[f"{side}_end_stats"] = sr.BIG_END_STATS
    row["point_times"] = point_times
    row["point_timeline"] = point_timeline
    players = [{"id": sr.PID_A, "steam_id": sr.CALLER, "display_name": sr.LONG_NAME},
               {"id": sr.PID_B, "steam_id": sr.OPP, "display_name": sr.LONG_NAME}]
    return sr.FakeDb(matches=[row], cards=_cards(mid, (sr.PID_A, sr.PID_B)), players=players, gold=[]), mid


def _strict_json(resp):
    """The body as FastAPI's JSONResponse serialises it (allow_nan=False)."""
    return json.dumps(resp, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


# ── one game of "1e308" samples ──────────────────────────────────────────────

def test_one_game_of_1e308_samples_answers_within_the_bound(session_ok):
    """On the base (98926126) these two worlds measured 816,586 B for the 2v2
    game and 2,419,627 B for the FFA game of ten, against 524,288. "1e308" is
    not a sample, so every such stream reads as absent."""
    st = _streams_1e308()
    db, series = _team_world(st, 3600)
    team = sr._call(db, sr.CALLER, series=series)
    ffa = sr._call(_ffa_world(st, 3600), sr.CALLER, match=sr.FFA1)
    size_team, size_ffa = sr._wire_bytes(team), sr._wire_bytes(ffa)
    print("1e308 2v2 game:", size_team, "B; FFA of ten:", size_ffa, "B")
    assert len(team["games"]) == 1 and len(ffa["games"]) == 1
    assert size_team <= BOUND, size_team
    assert size_ffa <= BOUND, size_ffa
    for resp in (team, ffa):
        for tls in resp["games"][0]["timelines"].values():
            assert not (set(tls) & {"damage", "shots", "hits", "blocks", "blocks_ok", "fps", "ping", "kills"}), tls.keys()


# ── lx lines 10, 11, 12: the worst game under the rule, measured ─────────────

def _t_slack(resp):
    """Bytes the sample streams' time stamps could still grow by: a stamp is at
    most 12 characters ("2147483647.5", duration at most INT4_MAX), and every
    value in the measured world is already the longest one, "-2147483648"."""
    slack = 0
    for tls in resp["games"][0]["timelines"].values():
        for key, series in tls.items():
            if key == "score":
                continue
            for t, v in series:
                assert v == I32_MIN, (key, v)
                slack += 12 - len(json.dumps(t))
    return slack


def test_the_worst_game_under_the_rule_fits(session_ok):
    """Every sample stream carries 128 samples (the report's per-stream cap),
    EVERY value the longest the rule admits ("-2147483648", eleven
    characters; pairs "-2147483648:-2147483648"), at the widest duration.
    That is more than any stored stream can hold (a 512 / 1,024-character
    column fits fewer such samples), so the measurement bounds every mix of
    signs and widths from above (lx line 12). Every player keeps all 32 picks
    it is allowed, none rolled, so all 32 names are in its end build (lx line
    11), and the 2v2 world serves its picks (lx line 10). The bound must hold
    for the measured body and for the body plus the time stamps' slack."""
    v, pv = "-2147483648", "-2147483648:-2147483648"
    st = {"fps": ",".join([v] * 128), "ping": ",".join([v] * 128), "kill": ",".join([v] * 128),
          "hit": ",".join([pv] * 128), "block": "v2|" + ",".join([pv] * 128),
          "dmg": ",".join([v] * 128)}
    ffa = sr._call(_ffa_world(st, INT4_MAX), sr.CALLER, match=sr.FFA1)
    db, series = _team_world(st, INT4_MAX)
    team = sr._call(db, sr.CALLER, series=series)
    db1, mid = _1v1_world(st, INT4_MAX, ",".join(["-2147483648"] * 128),
                          ",".join(["-2147483648:-2147483648"] * 128))
    one = sr._call(db1, sr.CALLER, match=mid)
    sizes = {"ffa": sr._wire_bytes(ffa), "2v2": sr._wire_bytes(team), "1v1": sr._wire_bytes(one)}
    upper = {"ffa": sizes["ffa"] + _t_slack(ffa), "2v2": sizes["2v2"] + _t_slack(team),
             "1v1": sizes["1v1"] + _t_slack(one)}
    print("worst single games under the rule:", sizes, "with stamp slack:", upper)
    for resp in (ffa, team, one):
        assert len(resp["games"]) == 1 and resp["truncated"] is False
        _strict_json(resp)
    # FFA: 10 players x (8 sample streams + score), each sample stream 128 long
    tls = ffa["games"][0]["timelines"]
    assert len(tls) == 10 and all(len(s) == 9 for s in tls.values()), [sorted(s) for s in tls.values()]
    assert all(len(series) == 128 for s in tls.values() for k, series in s.items() if k != "score")
    # picks: every player keeps 32, none rolled, all 32 in the end build
    for resp, players in ((ffa, 10), (team, 4), (one, 2)):
        g = resp["games"][0]
        assert len(g["picks"]) == 32 * players and not any(p.get("rolled") for p in g["picks"])
        assert len(g["end_build"]) == players and all(len(b) == 32 for b in g["end_build"].values())
        assert all(len(name) == 40 for b in g["end_build"].values() for name in b)   # cut at 40 code points
        # lx2 line 10: every name the body carries is 40 four-byte code points
        # lx3 line 14: every name is 40 code points of six wire bytes each
        wire = lambda s: len(json.dumps(s, ensure_ascii=False).encode("utf-8")) - 2
        assert all(wire(name) == 240 for b in g["end_build"].values() for name in b)
        assert all(wire(p["card"]) == 240 for p in g["picks"]), g["picks"][0]
    # 2v2: 4 players x 7 sample streams of 128
    ttl = team["games"][0]["timelines"]
    assert len(ttl) == 4 and all(len(s) == 7 and all(len(x) == 128 for x in s.values()) for s in ttl.values())
    for name in sizes:
        assert upper[name] <= BOUND, (name, sizes[name], upper[name])


# ── the rule on the read side ────────────────────────────────────────────────

def test_lx3_every_int32_sample_is_read():
    """lx line 3: 1,073,741,824 (16,384 hits of 65,536) is an honest
    cumulative count; so is every value of the C# int range."""
    assert main._report_samples("1073741824,2147483647,-2147483648", 30) == [
        [10.0, 1073741824], [20.0, 2147483647], [30.0, -2147483648]]
    assert main._report_samples("5,2147483648", 10) is None, "one past int.MaxValue: the stream is absent"
    assert main._report_samples("5,-2147483649", 10) is None, "one past int.MinValue: the stream is absent"
    assert main._report_samples("5:2147483648", 10, 1) is None, "either side of a pair over: absent"


def test_lx1_the_dialect_marker_hides_no_sample():
    """lx line 1: the first activation count sits right after "v2|"; before,
    "v2|1000000000" was not a number, so the stream's over-range sample was
    never seen."""
    assert main._report_samples("v2|2147483648:1,3:2", 10, 1) is None
    assert schemas.sample_stream_over_ceiling("v2|2147483648:1,3:2") is True
    body = MatchReport(**sr._min_report(local_block_timeline="v2|2147483648:1,3:2"))
    assert body.local_block_timeline is None
    # control: the same stream in range is kept and read whole
    assert MatchReport(**sr._min_report(local_block_timeline="v2|7:1,3:2")).local_block_timeline == "v2|7:1,3:2"


def test_lx2_a_one_sample_block_stream_keeps_both_counts():
    """lx line 2: the mod's one-sample block stream "v2|3:1" gives activations
    AND successes; before, the activations were lost behind the marker."""
    assert main._report_samples("v2|3:1", 10, 0) == [[10.0, 3]]
    assert main._report_samples("v2|3:1", 10, 1) == [[10.0, 1]]
    assert main._report_samples("v2|3:1,6:2", 10, 0) == [[5.0, 3], [10.0, 6]]
    assert main._report_samples("v2|3:1,6:2", 10, 1) == [[5.0, 1], [10.0, 2]]


def test_lx2_1_a_fraction_is_malformed():
    """lx2 line 1: the mod sends integers, so a fraction part is malformed:
    "999999999.00000001" was stored verbatim and shown as 999999999. Now the
    whole stream is NULL on intake and absent on read."""
    for s in ("999999999.00000001", "5,999999999.00000001", "2147483647.0", "5,1.5"):
        assert main._report_samples(s, 10) is None, s
        assert MatchReport(**sr._min_report(local_fps_timeline=s)).local_fps_timeline is None, s
    assert main._report_samples("5:1.0", 10, 0) is None, "a fraction in the OTHER part of a pair: absent"
    # control: the same values as integers are read and kept
    assert main._report_samples("999999999,5", 10) == [[5.0, 999999999], [10.0, 5]]
    assert MatchReport(**sr._min_report(local_fps_timeline="999999999,5")).local_fps_timeline == "999999999,5"


def test_lx2_2_one_bad_part_fails_the_whole_stream():
    """lx2 line 2: "60,1e308" was stored and its first sample reported. Any
    failing part makes the WHOLE stream NULL on intake and absent on read;
    the good prefix is never used."""
    for s in ("60,1e308", "5,inf", "5,nan", "5,\u00b2", "5,+7", "5, 8", "5,1_0", "5,\u0661", "abc,5",
              "5,", ",5", "5,,6", "00000000002147483647", "5:1,6"):
        assert main._report_samples(s, 10) is None, s
        assert main._report_samples(s, 10, 0) is None, s
        assert schemas.sample_stream_over_ceiling(s) is True, s
        assert MatchReport(**sr._min_report(local_fps_timeline=s)).local_fps_timeline is None, s
    # control: a stream whose every part passes is read whole
    assert main._report_samples("60,61", 10) == [[5.0, 60], [10.0, 61]]
    assert MatchReport(**sr._min_report(local_fps_timeline="60,61")).local_fps_timeline == "60,61"


def test_an_ordinary_stream_is_answered_without_the_token_walk(monkeypatch):
    """A page of match history asks the rule for thousands of streams. The
    whole-string form answers for an ordinary one, and its answer is the
    walk's for every stream."""
    cases = ["60,61", "0", "-1,5", "v2|60,61", "999999999", "1000000000", "2147483647,-2147483648", "2147483648",
             "-2147483649", "v2|v2|1", "", "v2|", "60,", ",60", "60,,61", "+6", " 6", "6\n", "\u0661", "1e3", "6.0",
             "1:2", "1:2,3", "1,2:3", "1:2,3:4", "v2|3:1,6:2", "5:2147483648", "1:2:3", "1:2:3,4:5:6", "v2|1:2:3",
             "1:2:3:4", None, 60, ["60"]]
    for arity in (1, 2, 3, None):
        for s in cases:
            rows = schemas.sample_rows(s)
            walk = not rows or (arity is not None and len(rows[0]) != arity)
            assert schemas.sample_stream_over_ceiling(s, arity) is walk, (arity, s)

    def walked(_csv):
        raise RuntimeError("walked token by token")
    monkeypatch.setattr(schemas, "sample_rows", walked)
    for s, arity in ((",".join(["60"] * 80), 1), ("v2|" + ",".join(["12:7"] * 160), 2), ("30:12:4,31:9:2", 3)):
        assert schemas.sample_stream_out(s, arity) == s
    # control: a part of ten digits is still judged by the walk
    with pytest.raises(RuntimeError):
        schemas.sample_stream_out("1000000000", 1)


def test_a_stored_row_over_the_ceiling_loses_only_that_stream(session_ok):
    """A row stored before the rule: its over-range stream reads as absent,
    every other stream of the game stands."""
    mid = "5e55a0e0-0000-4000-8000-00000000c314"
    row = sr.match_row(mid, sr.PID_A, sr.PID_B, minute=0, ranked=False)
    row["p1_damage_timeline"] = "0,2147483648,250"
    row["p2_fps_timeline"] = "30,-99999999999,29"
    resp = sr._call(sr.FakeDb(matches=[row], gold=[]), sr.CALLER, match=mid)
    tl = resp["games"][0]["timelines"]
    assert "damage" not in tl[sr.CALLER] and "fps" not in tl[sr.OPP]
    assert tl[sr.CALLER]["fps"] == [[40.0, 60], [80.0, 58], [120.0, 61]]
    assert tl[sr.OPP]["damage"] == [[40.0, 0], [80.0, 60], [120.0, 120]]


def test_lx7_a_stored_infinite_point_time_never_reaches_the_answer(session_ok):
    """lx line 7: point_times "inf" with point_timeline "1:0" put infinity
    into the score and death stamps, and the answer could not be serialised.
    Now "inf" fails the rule and both point columns read as absent."""
    assert main._report_points("inf", "1:0", "A", "B") == (None, None, [])
    assert main._report_points("12,inf", "1:0,2:0", "A", "B") == (None, None, []), "lx2: never the good prefix"
    assert main._report_points("12,2147483648", "1:0,2:0", "A", "B") == (None, None, []), "over: absent"
    assert main._report_points("12", "1:2147483648", "A", "B") == (None, None, []), "over: absent"
    assert main._report_points("12", "\u00b2:0", "A", "B") == (None, None, [])
    mid = "5e55a0e0-0000-4000-8000-00000000c315"
    row = sr.match_row(mid, sr.PID_A, sr.PID_B, minute=0, ranked=False)
    row["point_times"] = "inf"
    row["point_timeline"] = "1:0"
    resp = sr._call(sr.FakeDb(matches=[row], gold=[]), sr.CALLER, match=mid)
    _strict_json(resp)
    assert resp["games"][0]["deaths"] == [] and "score" not in resp["games"][0]["available"]
    # intake: the same rule on the two point columns
    assert MatchReport(**sr._min_report(point_times="12,2147483648")).point_times is None
    assert MatchReport(**sr._min_report(point_timeline="1:0,2147483648:0")).point_timeline is None
    assert MatchReport(**sr._min_report(point_times="12,47", point_timeline="1:0,1:1")).point_times == "12,47"


def test_lx2_4_a_marked_point_times_reads_as_it_was_accepted(session_ok):
    """lx2 line 4: intake strips "v2|" before it checks point_times; the
    report read "v2|12" unstripped and dropped the score and the death. Both
    sides now strip it the same way."""
    body = MatchReport(**sr._min_report(point_times="v2|12", point_timeline="1:0"))
    assert body.point_times == "v2|12" and body.point_timeline == "1:0"
    assert main._report_points("v2|12", "1:0", "A", "B") == ([[12.0, 1]], [[12.0, 0]], [{"t": 12.0, "id": "B"}])
    assert main._report_points("12", "v2|1:0", "A", "B") == ([[12.0, 1]], [[12.0, 0]], [{"t": 12.0, "id": "B"}])
    mid = "5e55a0e0-0000-4000-8000-00000000c316"
    row = sr.match_row(mid, sr.PID_A, sr.PID_B, minute=0, ranked=False)
    row["point_times"], row["point_timeline"] = "v2|12", "1:0"
    g = sr._call(sr.FakeDb(matches=[row], gold=[]), sr.CALLER, match=mid)["games"][0]
    assert "score" in g["available"] and len(g["deaths"]) == 1, (g["available"], g["deaths"])
    # controls: the wrong arity in either column is absent, both on read and on intake's own rule
    assert main._report_points("12:1", "1:0", "A", "B") == (None, None, [])
    assert main._report_points("12", "1", "A", "B") == (None, None, [])


def test_lx8_the_ffa_timeline_takes_whole_tokens_only():
    """lx line 8 / lx2 line 3: "²" passed isdigit() and int() refused it; then
    "0²R" awarded slot 0 a full point because the parser took the leading "0"
    and searched the rest for "R". A token must match "[0-9]{1,10}R?G?"
    WHOLE, and any failing token makes the whole timeline absent."""
    for bad in ("0\u00b2R", "\u00b2,0R", "\u0661R,0", "0R,0x", "0RG,0GR", "0R,", " 0R", "0R,99999999999",
                "0,2147483648"):
        assert main._report_ffa_scores(bad, [0, 1], 100) == {}, bad
        assert schemas.ffa_score_events(bad) is None, bad
    # controls: the grammar itself is unchanged
    assert main._report_ffa_scores("0,0R", [0], 100) == {0: [[50.0, 0.5], [100.0, 1.0]]}
    assert main._report_ffa_scores("0G,1RG", [0, 1], 100) == {0: [[50.0, 0.5], [100.0, 0]],
                                                             1: [[50.0, 0], [100.0, 1.0]]}
    # intake: the same rule on FfaMatchReport.timeline
    players = [{"steam_id": sr.CALLER}, {"steam_id": sr.OPP}]
    base = {"lobby_id": "L", "players": players, "winner_steam_id": sr.CALLER, "reported_by_steam_id": sr.CALLER}
    assert schemas.FfaMatchReport(**base, timeline="0\u00b2R").timeline is None
    assert schemas.FfaMatchReport(**base, timeline="0,0R,1G").timeline == "0,0R,1G"


# ── the rule where a stream is accepted ──────────────────────────────────────

MATCH_FIELDS = ("local_fps_timeline", "opp_fps_timeline", "local_ping_timeline", "opp_ping_timeline",
                "local_hit_timeline", "opp_hit_timeline", "local_block_timeline", "opp_block_timeline",
                "local_damage_timeline", "opp_damage_timeline", "point_times", "point_timeline",
                "local_macro_timeline", "opp_macro_timeline")
TEAM_FIELDS = ("fps_timeline", "ping_timeline", "hit_timeline", "block_timeline", "damage_dealt_timeline",
               "kill_timeline")
OVT_FIELDS = ("solo_damage_timeline", "duo_a_damage_timeline", "duo_b_damage_timeline")
FFA_FIELDS = ("kill_timeline", "damage_dealt_timeline")


def _ovt(**extra):
    body = {"series_id": "s", "solo": {"steam_id": sr.CALLER, "display_name": "A"},
            "duo_a": {"steam_id": sr.OPP, "display_name": "B"},
            "duo_b": {"steam_id": sr.OTHER, "display_name": "C"},
            "solo_rounds_won": 2, "duo_rounds_won": 0, "winner_side": 1,
            "reported_by_steam_id": sr.CALLER}
    body.update(extra)
    return OvtMatchReport(**body)


_BUILD = {
    "match": (MATCH_FIELDS, lambda f, v: MatchReport(**sr._min_report(**{f: v}))),
    "team": (TEAM_FIELDS, lambda f, v: TeamPlayerTelemetry(**{f: v})),
    "ovt": (OVT_FIELDS, lambda f, v: _ovt(**{f: v})),
    "ffa": (FFA_FIELDS, lambda f, v: FfaPlayerEntry(steam_id=sr.CALLER, **{f: v})),
}


@pytest.mark.parametrize("model", sorted(_BUILD))
def test_an_over_ceiling_stream_is_stored_as_not_recorded(model):
    """Each of the 25 sample-stream fields (the two macro timelines included,
    lx2 line 7): a stream that fails the rule is accepted as None, the report
    around it accepted. Controls: every int32 value (lx line 3's
    1,073,741,824 included) is kept byte for byte, as is the marker."""
    fields, build = _BUILD[model]
    assert len(fields) == {"match": 14, "team": 6, "ovt": 3, "ffa": 2}[model]
    for f in fields:
        pair = "hit" in f or "block" in f or f == "point_timeline"
        triple = "macro" in f
        if triple:
            over = ("1:2147483648:0", "1:\u00b2:3", "1:2:3,4:5", "1:2.0:3", "1:2,3:4")
            edge = "2147483647:-2147483648:0,30:12:4"
            marked = "v2|1:0:1,2:1:0"
        elif pair:
            over = ("5:2147483648", "-2147483649:5", "v2|2147483648:1", "5:1.5", "5:1,6", "1,2")
            edge = "2147483647:-2147483648,1073741824:1"
            marked = "v2|1:0,2:1"
        else:
            over = ("5,2147483648", "-2147483649", "5,1e308", "999999999.00000001", "5,1:2", "1:2,3:4")
            edge = "2147483647,-2147483648,1073741824"
            marked = "v2|1,2"
        for o in over:
            assert getattr(build(f, o), f) is None, (model, f, o)
        assert getattr(build(f, edge), f) == edge, (model, f, "control at the range's edge")
        assert getattr(build(f, marked), f) == marked, (model, f, "control: dialect marker")
        assert getattr(build(f, None), f) is None


def test_the_sample_fields_are_every_stream_the_report_reads():
    """The stream columns _report_samples reads (via _REPORT_SLOT_STREAMS) are
    fps, ping, hit, block, damage and kills, plus the two 1v1 point columns
    _report_points reads; every request field that feeds one of them is in the
    lists above, and the models' own lists are those lists."""
    assert sorted(col for _k, col, _p in main._REPORT_SLOT_STREAMS) == sorted(
        ["dmg", "hit", "hit", "block", "block", "fps", "ping", "killtl"])
    import re
    for model, fields, extra in ((MatchReport, MATCH_FIELDS, {"point_times", "point_timeline",
                                                              "local_macro_timeline", "opp_macro_timeline"}),
                                 (TeamPlayerTelemetry, TEAM_FIELDS, set()),
                                 (OvtMatchReport, OVT_FIELDS, set()), (FfaPlayerEntry, FFA_FIELDS, set())):
        found = {n for n in model.model_fields
                 if re.search(r"(fps|ping|hit|block|damage|damage_dealt|kill)_timeline$", n)} | extra
        assert found == set(fields), (model.__name__, sorted(found ^ set(fields)))
    assert set(schemas.MATCH_SAMPLE_FIELDS) == set(MATCH_FIELDS)
    assert set(schemas.TEAM_SAMPLE_FIELDS) == set(TEAM_FIELDS)
    assert set(schemas.OVT_SAMPLE_FIELDS) == set(OVT_FIELDS)
    assert set(schemas.FFA_SAMPLE_FIELDS) == set(FFA_FIELDS)


def test_lx4_damage_totals_take_the_int32_range():
    """lx line 4: a final peer damage count of 1,000,000,000 reaches both the
    stream and opp_damage_dealt; the total must not be refused where the
    stream is admitted. The mod sends (int) of its float total (1v1) and
    Math.Max(0, int) (FFA)."""
    for f in ("local_damage_dealt", "opp_damage_dealt"):
        for val in (1000000000, I32_MAX, -1, I32_MIN):
            assert getattr(MatchReport(**sr._min_report(**{f: val})), f) == val, (f, val)
        for val in (I32_MAX + 1, I32_MIN - 1):   # SR-CEIL3: over a bound is NULL, never a refusal
            assert getattr(MatchReport(**sr._min_report(**{f: val})), f) is None, (f, val)
    body = MatchReport(**sr._min_report(opp_damage_dealt=1000000000,
                                        opp_damage_timeline="0,500000000,1000000000"))
    assert body.opp_damage_dealt == 1000000000 and body.opp_damage_timeline == "0,500000000,1000000000"
    assert FfaPlayerEntry(steam_id=sr.CALLER, damage_dealt=I32_MAX).damage_dealt == I32_MAX
    assert FfaPlayerEntry(steam_id=sr.CALLER, damage_dealt=I32_MAX + 1).damage_dealt is None


# ── lx2 lines 5, 6: a report is never refused for a bounded scalar ───────────

def test_lx2_5_6_a_scalar_over_its_bound_is_stored_as_not_recorded():
    """lx2 line 5: one peer ping sample of 30,001 made the 1v1 sender report
    opp_ping_avg=30001 and the 422 cost the match. lx2 line 6: a 2v2 / FFA
    seat's 1,000,001 bullets did the same. Every optional bounded scalar of
    the four report models is now NULL over its bound; the report stands."""
    body = MatchReport(**sr._min_report(opp_ping_avg=30001, local_ping_max=40000, local_avg_fps=10001,
                                        local_deaths=1001, local_macro_peak_kps=32768,
                                        local_recv_gap_max_ms=3600001, local_active_seconds=86400.5))
    assert (body.opp_ping_avg, body.local_ping_max, body.local_avg_fps, body.local_deaths,
            body.local_macro_peak_kps, body.local_recv_gap_max_ms, body.local_active_seconds) == (None,) * 7
    t = TeamPlayerTelemetry(bullets_fired=1000001, bullets_hit=1000001, blocks_activated=1000001,
                            blocks_successful=1000001, keys_pressed=10000001, ping_avg=30001,
                            active_seconds=86401.0)
    assert all(getattr(t, f) is None for f in ("bullets_fired", "bullets_hit", "blocks_activated",
                                               "blocks_successful", "keys_pressed", "ping_avg",
                                               "active_seconds"))
    assert FfaPlayerEntry(steam_id=sr.CALLER, fps=10001).fps is None
    assert _ovt(solo_fps=10001).solo_fps is None
    assert MatchReport(**sr._min_report(local_bullets_fired=-1)).local_bullets_fired is None, "below ge: NULL"
    # controls: in range is kept; result figures and a leaver's game_points_at_leave still refuse
    assert MatchReport(**sr._min_report(opp_ping_avg=30000)).opp_ping_avg == 30000
    assert TeamPlayerTelemetry(bullets_fired=1000000).bullets_fired == 1000000
    with pytest.raises(ValidationError):
        MatchReport(**sr._min_report(p1_rounds_won=11))
    with pytest.raises(ValidationError):
        FfaPlayerEntry(steam_id=sr.CALLER, left_early=True, game_points_at_leave=32001)
    with pytest.raises(ValidationError):
        FfaPlayerEntry(steam_id=sr.CALLER, kills=2001)
    # SR-CEIL5 (lx4 line 2 sweep): a wrong type on an optional number is
    # stored NULL too, never a 422
    assert MatchReport(**sr._min_report(opp_ping_avg="fast")).opp_ping_avg is None


# ── lx2 line 7: the admin evidence report reads macro timelines by the rule ──

def test_lx2_7_a_malformed_macro_timeline_is_not_recorded_in_evidence():
    """A stored macro timeline with "²" in the key-rate field passed
    isdigit() and int() raised ValueError while the evidence report rendered.
    Under the rule the whole timeline is not recorded."""
    import admin_evidence as ae
    for bad in ("30:\u00b2:1", "30:5:1,60:\u00b2:1", "30:5:1,60:7", "30:5.0:1", "30:2147483648:1", "30:5"):
        assert ae._timeline_display(bad) is None, bad
    assert ae._timeline_display("30:5:1,60:9:2,90:7:0") == "60:9:2,90:7:0,30:5:1"   # control: key rate first

    class _E:
        kind, var, prov = "D", "macro.timeline", "FLAG"
        decl = type("D", (), {"flag_field": "timeline"})()
    assert ae.seat_value(_E(), {}, "p1", {"details": {"timeline": "30:\u00b2:1"}}) == (None, "not_recorded")
    assert ae.seat_value(_E(), {}, "p1", {"details": {"timeline": "30:5:1"}}) == ("30:5:1", "flag_only")


# ── lx2 line 8: every path that returns a stream uses the rule ───────────────

def test_lx2_8_match_history_returns_no_stream_the_report_refuses():
    """"60,61,2147483648" was absent from the session report and returned by
    match history, where the client plotted the first two samples."""
    import datetime as dt
    import uuid
    base = dict(match_id=uuid.uuid4(), opponent_steam_id=sr.OPP, opponent_name="B", player_rounds_won=3,
                opponent_rounds_won=1, won=True, ended_at=dt.datetime(2026, 1, 1))
    fields = ("point_timeline", "point_times", "player_fps_timeline", "opp_fps_timeline",
              "player_ping_timeline", "opp_ping_timeline", "player_hit_timeline", "opp_hit_timeline",
              "player_block_timeline", "opp_block_timeline", "player_damage_timeline", "opp_damage_timeline")
    for f in fields:
        assert getattr(schemas.MatchHistoryEntry(**base, **{f: "60,61,2147483648"}), f) is None, f
        good = "1:0,2:0" if f in ("point_timeline",) or "hit" in f or "block" in f else "60,61"
        assert getattr(schemas.MatchHistoryEntry(**base, **{f: good}), f) == good, f
    assert schemas.sample_stream_out("60,61,2147483648") is None
    assert schemas.ffa_timeline_out("0\u00b2R") is None and schemas.ffa_timeline_out("0R,1") == "0R,1"


# ── SR-CEIL4: the census of stream reads (lx3 lines 4-7, 10, 11, 13) ──────────
#
# A LINT over the source text: it catches the read forms listed here and no
# others. A green run says none of these forms is unwrapped, not that no
# unwrapped read exists.
#
# The OPERATION is a read of a stored stream: a subscript row["..."], a
# .get("..."), a getattr(x, "...", None) or an attribute x.<stream> whose key
# names a stream column (or one of its SELECT aliases), and any split of such
# a read. Every occurrence must be the first argument of the one wrapper,
# _sample_out(<read>, N), with N the field's own part count; the FFA scoring
# timeline goes through _ffa_timeline_out(<read>). Each occurrence is checked
# on its own (lx3 line 13: a line holding one wrapped read and one bare read
# fails). Attribute reads on a request model already validated by the same
# rule (VALIDATED) and SQL aliases inside query text (SQL_ALIASES) are the
# only exemptions.
import re as _re

CENSUS_FILES = ("main.py", "flag_evidence.py", "admin_evidence.py")
_STREAM_KEY = _re.compile(r"(?:^|[_}])(fps|ping|hit|block|damage|damage_dealt|kill|macro)_timeline$"
                          r"|^point_times$|^point_timeline$|^(pl|op)_(fps|ping|hit|block|dmg)_tl$")
_READ = _re.compile(r"(?P<expr>(?:getattr\(\s*[A-Za-z_]\w*\s*,\s*(?P<q3>[\"'])(?P<key3>[^\"']*)(?P=q3)\s*,\s*None\s*\))"
                    r"|(?:[A-Za-z_]\w*(?:\[\s*(?P<q>f?[\"'])(?P<key>[^\"'\]]*)[\"']\s*\]"
                    r"|\.get\(\s*(?P<q2>[\"'])(?P<key2>[^\"']*)(?P=q2)\s*\))))")
_ATTR = _re.compile(r"\b(?P<obj>[A-Za-z_]\w*)\.(?P<key>(?:[a-z0-9]+_)*(?:fps|ping|hit|block|damage|damage_dealt|kill|macro)"
                    r"_timeline|point_times|point_timeline)\b")
_SPLIT = _re.compile(r"(?:timeline|point_times|_tl)\b[^\n]{0,40}\.split\(\s*[\"'][,:][\"']")
VALIDATED = {"report", "tele", "tel", "rep"}
SQL_ALIASES = {"m", "fm", "fp", "fmp", "tt", "om", "me", "mc", "tm", "ot"}
# Dotted evidence-registry VARIABLE names inside string literals ("conn.fps_timeline"),
# not reads; admin_evidence reads those columns through _display_value (tested).
REGISTRY_NAMES = {"conn"}


def _arity_of(key):
    if "macro" in key:
        return 3
    if _re.search(r"(hit|block)_(timeline|tl)$", key) or key == "point_timeline":
        return 2
    return 1


def _census(src):
    """(sites, violations) of one source text under the rule above."""
    sites, bad = [], []
    for n, line in enumerate(src.splitlines(), 1):
        cut = line.find("#")
        if cut >= 0 and line[:cut].count('"') % 2 == 0 and line[:cut].count("'") % 2 == 0:
            line = line[:cut]   # a comment names columns; it reads nothing
        for m in _READ.finditer(line):
            key = m.group("key") or m.group("key2") or m.group("key3")
            if key is None:
                continue
            ffa = key == "timeline" and "[" in m.group("expr")
            if not ffa and not _STREAM_KEY.search(key):
                continue
            s, e = m.start("expr"), m.end("expr")
            if _re.match(r"\s*=(?!=)", line[e:]):
                continue   # a store
            sites.append((n, key))
            if ffa:
                if not line[:s].endswith("_ffa_timeline_out("):
                    bad.append((n, key, "ffa timeline read without _ffa_timeline_out"))
            elif (_arity_of(key) == 3 and line[:s].endswith("_macro_windows(") and line[e:e + 1] == ")"
                  and "_sample_out(raw, 3)" in src):
                pass   # SR-CEIL7: flag_evidence._macro_windows applies _sample_out itself and marks a refusal
            elif not (line[:s].endswith("_sample_out(") and _re.match(rf",\s*{_arity_of(key)}\)", line[e:])):
                bad.append((n, key, f"read not wrapped as _sample_out(<read>, {_arity_of(key)})"))
        for m in _ATTR.finditer(line):
            obj, key = m.group("obj"), m.group("key")
            if obj in VALIDATED or obj in SQL_ALIASES or obj in REGISTRY_NAMES:
                continue
            sites.append((n, key))
            if not (line[:m.start()].endswith("_sample_out(")
                    and _re.match(rf",\s*{_arity_of(key)}\)", line[m.end():])):
                bad.append((n, key, f"attribute read not wrapped as _sample_out(<read>, {_arity_of(key)})"))
        if _SPLIT.search(line):
            bad.append((n, "split", "a raw split of a stream"))
    return sites, bad


def test_lx3_census_every_stream_read_goes_through_the_one_wrapper():
    import os
    api = os.path.dirname(main.__file__)
    total = 0
    for name in CENSUS_FILES:
        src = open(os.path.join(api, name), encoding="utf-8").read()
        sites, bad = _census(src)
        print(f"census {name}: {len(sites)} stream read site(s)")
        total += len(sites)
        assert bad == [], (name, bad)
    print("census total server sites:", total)
    assert total >= 77, total   # the census measured 77 read sites (main 72, flag_evidence 5); fewer means sites went unseen


def test_lx3_census_negative_controls_are_seen():
    """Each planted form is reported, one per check (lx3 line 13)."""
    planted = {
        'x = row["p1_fps_timeline"]': "bare subscript",
        'x = t.get("ping_timeline")': "bare get",
        'x = getattr(p, "kill_timeline", None)': "bare getattr",
        'x = match.p1_fps_timeline': "bare attribute",
        'x = _sample_out(r["hit_timeline"], 1)': "wrong part count",
        'x = _sample_out(row["fps_timeline"], 1), row["ping_timeline"]': "second read on a wrapped line",
        'x = _ffa_timeline_out(row["timeline"]), r["timeline"]': "second ffa read",
        'for p in raw_timeline.split(","): pass': "raw split",
        'x = _sample_out(row["pl_hit_tl"], 1)': "alias wrong part count",
    }
    for src, why in planted.items():
        _sites, bad = _census(src)
        assert len(bad) == 1, (why, src, bad)
    # controls: the wrapped forms pass
    for ok in ('x = _sample_out(row["p1_fps_timeline"], 1)', 'x = _sample_out(t.get("hit_timeline"), 2)',
               'x = _ffa_timeline_out(row["timeline"])', 'x = report.local_fps_timeline',
               'x = _sample_out(getattr(p, "kill_timeline", None), 1)', 'row["fps_timeline"] = None'):
        assert _census(ok)[1] == [], ok


def test_lx3_4_a_three_part_hit_stream_is_not_read():
    """lx3 line 4: "3:1:9" plotted three shots and one hit; intake stores it
    NULL. The report wants exactly the pair."""
    assert main._report_samples("3:1:9", 10, 0) is None and main._report_samples("3:1:9", 10, 1) is None
    assert main._report_samples("3:1", 10, 0) == [[10.0, 3]]


def test_lx3_5_6_7_returned_streams_take_the_rule():
    """Line 5: a two-part fps stream; line 6: the 2v2 match-code telemetry;
    line 7: player two's history flip of "v2|1:0"."""
    assert schemas.sample_stream_out("60:1", 1) is None and schemas.sample_stream_out("60,61", 1) == "60,61"
    row = {"player_id": 1, "fps_timeline": "60,61,2147483648", "hit_timeline": "3:1:9",
           "block_timeline": "v2|3:1", "ping_avg": 40, "bullets_fired": 2}
    out = schemas.streams_out(row)
    assert out["fps_timeline"] is None and out["hit_timeline"] is None
    assert out["block_timeline"] == "v2|3:1" and out["ping_avg"] == 40 and out["bullets_fired"] == 2
    import inspect
    assert "tele[sid] = _streams_out(t)" in inspect.getsource(main.get_match_by_code)
    assert main._viewer_timeline("v2|1:0", False) == "v2|0:1"
    assert main._viewer_timeline("1:0,2:3", False) == "0:1,3:2"
    assert main._viewer_timeline("1:0", True) == "1:0"
    assert main._viewer_timeline("1:0,\u00b2:1", False) is None
    assert main._viewer_timeline("1:0:2", True) is None


def test_lx3_2_the_clutch_reader_strips_the_marker(monkeypatch):
    """A player-one winner with point_timeline "v2|0:6,10:6" is owed Clutch;
    the reader stopped at "v2|0"."""
    import asyncio
    from types import SimpleNamespace
    granted = []

    async def grant(db, pid, key):
        granted.append(key)
        return True
    monkeypatch.setattr(main, "_grant_achievement_inline", grant)
    asyncio.run(main._check_match_achievements(None, SimpleNamespace(point_timeline="v2|0:6,10:6"),
                                               "W", [], 10, 6, True))
    assert granted == ["clutch"], granted
    granted.clear()
    asyncio.run(main._check_match_achievements(None, SimpleNamespace(point_timeline="v2|6:0,6:10"),
                                               "W", [], 10, 6, False))
    assert granted == ["clutch"], granted
    granted.clear()   # control: never down 0-6
    asyncio.run(main._check_match_achievements(None, SimpleNamespace(point_timeline="v2|1:0,10:6"),
                                               "W", [], 10, 6, True))
    assert granted == [], granted


def test_lx3_10_11_evidence_reports_take_the_rule():
    import admin_evidence as ae
    import flag_evidence as fe

    class _E:
        kind, var = "D", "conn.fps_timeline"
    assert ae._display_value(_E(), "60,2147483648") is None
    assert ae._display_value(_E(), "60,61") == "60,61"
    assert fe._macro_windows("30:5:1,60:\u00b2:1") == "Per-second KPS/CPS windows were malformed."
    assert fe._macro_windows("30:5:1") == "30s: 5 KPS + 1 CPS = 6/s"
    assert fe._point_progress("v2|2:0,2:2", "v2|12,20") == "12s 1-0 -> 20s 1-1"
    assert fe._point_progress("2:0,\u00b2:2", "12,20").startswith("Point-by-point progression not recorded")


def test_lx3_12_a_long_invalid_stream_is_stored_null_not_refused():
    """A 513-digit opp_fps_timeline was refused by max_length before the rule
    could discard it. The rule now runs first; over the length is NULL too."""
    body = MatchReport(**sr._min_report(opp_fps_timeline="1" * 513))
    assert body.opp_fps_timeline is None
    assert MatchReport(**sr._min_report(opp_fps_timeline=",".join(["1"] * 300))).opp_fps_timeline is None, "valid but too long"
    assert MatchReport(**sr._min_report(opp_fps_timeline="60,61")).opp_fps_timeline == "60,61"
    players = [{"steam_id": sr.CALLER}, {"steam_id": sr.OPP}]
    base = {"lobby_id": "L", "players": players, "winner_steam_id": sr.CALLER, "reported_by_steam_id": sr.CALLER}
    assert schemas.FfaMatchReport(**base, timeline=",".join(["0"] * 1001)).timeline is None, "valid but too long"
    assert TeamPlayerTelemetry(fps_timeline=",".join(["9"] * 300)).fps_timeline is None, "valid but too long"


def test_lx3_9_a_legacy_block_stream_is_never_read_as_block_counts(session_ok):
    """A legacy block stream (no "v2|": damage taken on the left) passed the
    client's totals-based era check and plotted a 40% block rate. Only the v2
    dialect is activated:successful, so only it is read."""
    assert main._report_block_era("2:1,5:2") is None
    assert main._report_block_era("v2|2:1,5:2") == "v2|2:1,5:2"
    mid = "5e55a0e0-0000-4000-8000-00000000c317"
    row = sr.match_row(mid, sr.PID_A, sr.PID_B, minute=0, ranked=False)
    row["p1_block_timeline"], row["p2_block_timeline"] = "2:1,5:2", "v2|2:1,5:2"
    tl = sr._call(sr.FakeDb(matches=[row], gold=[]), sr.CALLER, match=mid)["games"][0]["timelines"]
    assert "blocks" not in tl[sr.CALLER] and "blocks_ok" not in tl[sr.CALLER], tl[sr.CALLER].keys()
    assert tl[sr.OPP]["blocks"][-1][1] == 5 and tl[sr.OPP]["blocks_ok"][-1][1] == 2


def test_lx3_1_an_offer_round_takes_the_games_real_maximum():
    """A ten-seat first-to-ten FFA numbered an offer 51 and the fixed cap of
    50 refused the match. The cap is the real maximum: every seat's rounds won
    plus one (FfaMode numbers an offer RoundsTotalAll() + 1)."""
    seats = schemas.FfaMatchReport.model_fields["players"].metadata
    max_players = next(m.max_length for m in seats if getattr(m, "max_length", None))
    max_rounds = next(m.le for m in schemas.FfaPlayerEntry.model_fields["rounds_won"].metadata
                      if getattr(m, "le", None) is not None)
    assert schemas.CARD_OFFER_ROUND_MAX == max_players * max_rounds + 1 == 201
    for rn in (51, 191, 201):
        assert schemas.CardOfferEntry(card_name="X", round_number=rn).round_number == rn
    body = FfaPlayerEntry(steam_id=sr.CALLER, card_offers=[{"card_name": "X", "round_number": 51}])
    assert body.card_offers[0].round_number == 51
    with pytest.raises(ValidationError):   # control: past the real maximum
        schemas.CardOfferEntry(card_name="X", round_number=202)


# ── lx line 9: a held report's retry compares like with like ─────────────────

def test_lx9_a_held_report_retried_unchanged_is_the_same_payload():
    """A report held before the rule stored its stream as sent; the same
    report retried now is accepted with that stream as None. The comparison
    reads both under the rule, so the retry is the payload on file, not a
    variant that takes a second quarantine slot."""
    retry = MatchReport(**sr._min_report(local_fps_timeline="5,2147483648", opp_hit_timeline="3:1"))
    assert retry.local_fps_timeline is None
    held = retry.model_dump()
    held["local_fps_timeline"] = "5,2147483648"     # as a capture before the rule kept it
    incoming = json.dumps(retry.model_dump(), default=str)
    assert main._quarantine_same_payload(json.dumps(held, default=str), incoming) is True
    # nested (an FFA entry list) is read the same way
    held_ffa = {"entries": [{"steam_id": sr.CALLER, "damage_dealt_timeline": "1,99999999999", "kills": 0}]}
    retry_ffa = {"entries": [{"steam_id": sr.CALLER, "damage_dealt_timeline": None, "kills": 0}]}
    assert main._quarantine_same_payload(json.dumps(held_ffa), json.dumps(retry_ffa)) is True
    # controls: a payload that differs in range, or elsewhere, is still a different payload
    other = dict(held, local_fps_timeline="5,6")
    assert main._quarantine_same_payload(json.dumps(other, default=str), incoming) is False
    other2 = dict(held, opp_hit_timeline="3:2")
    assert main._quarantine_same_payload(json.dumps(other2, default=str), incoming) is False
    held_ffa2 = {"entries": [{"steam_id": sr.CALLER, "damage_dealt_timeline": "1,99999999999", "kills": 1}]}
    assert main._quarantine_same_payload(json.dumps(held_ffa2), json.dumps(retry_ffa)) is False


# ── lx line 6: _report_fit ───────────────────────────────────────────────────

def test_the_fit_refuses_with_404_when_the_one_game_left_is_over_the_bound():
    big = {"games": [{"blob": "x" * (BOUND + 10)}], "games_omitted": 0, "truncated": False}
    with pytest.raises(HTTPException) as e:
        main._report_fit(big)
    assert e.value.status_code == 404 and e.value.detail == "report_oversize"
    # two games: the oldest goes, the newest fits, nothing is refused
    two = {"games": [{"blob": "x" * (BOUND + 10)}, {"blob": "y"}], "games_omitted": 0, "truncated": False}
    out = main._report_fit(two)
    assert out["games"] == [{"blob": "y"}] and out["games_omitted"] == 1 and out["truncated"] is True
    # control: one game under the bound passes untouched
    small = {"games": [{"blob": "z" * 100}], "games_omitted": 0, "truncated": False}
    assert main._report_fit(small) == {"games": [{"blob": "z" * 100}], "games_omitted": 0, "truncated": False}


def test_lx6_the_fit_drops_another_game_when_the_count_gains_a_digit():
    """After one drop the body measured with the OLD count of 9 is exactly
    524,288 B; sent with the count it carries (10), it is one byte over. The
    fit must drop the next game, not refuse (on the tip it answered 500)."""
    a, b = {"b": "x"}, {"b": "x"}
    probe = {"games": [b, {"b": ""}], "games_omitted": 9, "truncated": True}
    pad = BOUND - sr._wire_bytes(probe)
    c = {"b": "y" * pad}
    assert sr._wire_bytes({"games": [b, c], "games_omitted": 9, "truncated": True}) == BOUND
    assert sr._wire_bytes({"games": [b, c], "games_omitted": 10, "truncated": True}) == BOUND + 1
    env = {"games": [a, b, c], "games_omitted": 9, "truncated": True}
    out = main._report_fit(env)
    assert out["games"] == [c] and out["games_omitted"] == 11 and out["truncated"] is True
    assert sr._wire_bytes(out) <= BOUND


# ── SR-CEIL5 (round lx4): the census by NAME, one marker strip, one era ─────
import ast as _ast
import os as _os

import stream_census as _sc


def _bot_ns(*names):
    """The named discord_bot functions, executed alone (the module imports
    discord.py at load)."""
    src = open(_os.path.join(_sc.BACKEND, "discord_bot.py"), encoding="utf-8").read()
    tree = _ast.parse(src)
    picked = [n for n in tree.body if isinstance(n, _ast.FunctionDef) and n.name in names]
    assert sorted(n.name for n in picked) == sorted(names), [n.name for n in picked]
    ns = {}
    exec(compile(_ast.Module(body=picked, type_ignores=[]), "discord_bot.py", "exec"), ns)
    return ns


def test_lx4_census_every_named_stream_read_takes_the_rule():
    """(1)-(2): the name lint over every tracked backend file (the forms it
    catches are listed in stream_census's docstring); each allow-list entry
    carries a reason and is still used."""
    total, used = 0, set()
    files = _sc.backend_files()
    for must in ("discord_bot.py", "api/title_ladders.py", "api/main.py", "api/admin_evidence.py",
                 "api/flag_evidence.py", "api/schemas.py", "api/sample_rule.py"):
        assert must in files, must
    bad_all = []
    for rel in files:
        src = open(_os.path.join(_sc.BACKEND, rel), encoding="utf-8").read()
        sites, bad, u = _sc.census_py(rel, src, _sc.ALLOW_PY)
        total += len(sites)
        used |= u
        bad_all += [(rel,) + b for b in bad]
    assert bad_all == [], bad_all
    assert all(isinstance(r, str) and len(r) > 20 for r in _sc.ALLOW_PY.values())
    assert set(_sc.ALLOW_PY) - used == set(), sorted(set(_sc.ALLOW_PY) - used)   # no stale entry
    print("name census backend sites:", total)
    assert total >= 128, total   # measured 128 at this tip; fewer means names went unseen


def test_lx4_census_every_rule_entry_calls_the_core_rule():
    for name, mod in _sc.RULE_ENTRIES.items():
        if mod is None:
            assert name in _sc.CORE_RULE or name.lstrip("_") in _sc.CORE_RULE or name in _sc.ENTRY_ALIASES \
                or name in ("_report_ffa_events", "_report_sample_tokens", "_sample_rows", "_block_is_v2",
                            "_sample_arity"), name
            continue
        src = open(_os.path.join(_sc.BACKEND, mod), encoding="utf-8").read()
        assert _sc.entry_calls_core(src, _sc.ENTRY_ALIASES.get(name, name)), (name, mod)
    # negative control: an entry that parses by itself is refused
    assert not _sc.entry_calls_core("def _csv_ints(s):\n    return [int(t) for t in s.split(',')]\n", "_csv_ints")


def test_lx4_census_negative_controls_for_the_missed_forms():
    """lx4 line 10: the 1v2 recent map read m[dmg_key] through a variable;
    line 11: a Split(char[]) overload in the DPS reader."""
    planted_var = (
        "def f(m, out):\n"
        "    for sid_key, dmg_key in ((\"solo_sid\", \"solo_damage_timeline\"),):\n"
        "        out[m[sid_key]] = m[dmg_key]\n")
    _s, bad, _u = _sc.census_py("api/x.py", planted_var)
    assert len(bad) == 1 and bad[0][3] == "via:dmg_key", bad
    ok_var = planted_var.replace("= m[dmg_key]", "= _sample_out(m[dmg_key], 1)")
    assert _sc.census_py("api/x.py", ok_var)[1] == []
    wrong_arity = planted_var.replace("= m[dmg_key]", "= _sample_out(m[dmg_key], 2)")
    assert len(_sc.census_py("api/x.py", wrong_arity)[1]) == 1
    # literal forms and the SQL alias stay seen
    for src in ('x = row["p1_fps_timeline"]', 'x = t.get("ping_timeline")', 'x = getattr(p, "kill_timeline", None)',
                'x = match.p1_fps_timeline', 'x = game.get("timeline")', 'x = {"fps_timeline": raw}',
                'Q = "SELECT m.p1_hit_timeline AS h1"\nx = r["h1"]'):
        assert len(_sc.census_py("api/x.py", src)[1]) == 1, src
    for src in ('x = _sample_out(row["p1_fps_timeline"], 1)', 'row["fps_timeline"] = None',
                'x = _ffa_timeline_out(row["timeline"])', 'x = {"fps_timeline": _sample_out(r.fps_timeline, 1)}'):
        assert _sc.census_py("api/x.py", src)[1] == [], src
    for form in ("x.fps_timeline.Split(',')", "x.fps_timeline.Split(new char[] { ',' })",
                 "x.fps_timeline.Split(sep, StringSplitOptions.None)", "pointTimes.Split (',')"):
        assert _sc.census_cs({"A.cs": "var p = " + form + ";"})[1], form
    assert not _sc.census_cs({"A.cs": "var p = roster.Split(',');"})[1]


def test_lx4_4_the_marker_is_stripped_once_by_the_rule_only():
    """(4): "v2|v2|3:1" from an older server is malformed; no reader strips the
    marker itself."""
    import sample_rule
    assert sample_rule.sample_rows("v2|v2|3:1") is None
    assert schemas.sample_stream_out("v2|v2|3:1", 2) is None
    assert sample_rule.block_is_v2("v2|v2|3:1") is False
    ns = _bot_ns("_pair_series", "_pair_is_v2", "_csv_ints")
    assert ns["_pair_series"]("v2|v2|3:1") == ([], []) and ns["_pair_is_v2"]("v2|v2|3:1") is False
    # the marker literal and a three-character cut live in the rule only
    for rel in _sc.backend_files():
        if rel == "api/sample_rule.py":
            continue
        src = open(_os.path.join(_sc.BACKEND, rel), encoding="utf-8").read()
        for n, line in enumerate(src.splitlines(), 1):
            code = line.split("#")[0]
            if ('"v2|"' in code or "'v2|'" in code) and ("startswith" in code or "[3:]" in code or "replace" in code):
                raise AssertionError((rel, n, line.strip()))


def test_lx4_5_6_8_one_era_rule_for_block_streams():
    """(5), lines 6 and 8: the marker decides the era, on the server and in the
    bot; no totals-based second check."""
    import sample_rule
    assert sample_rule.block_is_v2("v2|8:4") and not sample_rule.block_is_v2("90:1")
    assert main._report_block_era("v2|8:4") == "v2|8:4" and main._report_block_era("90:1") is None
    ns = _bot_ns("_pair_series", "_pair_is_v2", "_block_panel_series")
    players = [{"name": "A", "block_timeline": "v2|3:1"}, {"name": "B", "block_timeline": "90:1"}]
    out = ns["_block_panel_series"](players, lambda i, p: i)
    act, ok = out["v2"]
    assert act == [("A", [3], "-", 0)] and ok == [("A", [1], "-", 0)], (act, ok)
    assert out["legacy"] == ([("B", [90], "-", 1)], [("B", [1], "-", 1)]), "legacy keeps its own meaning (SR-CEIL6)"


def test_lx4_2_a_non_string_stream_is_stored_null():
    """Line 2: opp_fps_timeline=[60] answered 422 and the match was lost."""
    body = MatchReport(**sr._min_report(opp_fps_timeline=[60], local_hit_timeline=7, point_times={"a": 1}))
    assert body.opp_fps_timeline is None and body.local_hit_timeline is None and body.point_times is None
    assert TeamPlayerTelemetry(fps_timeline=60).fps_timeline is None
    assert _ovt(solo_damage_timeline=[1, 2]).solo_damage_timeline is None
    assert FfaPlayerEntry(steam_id=sr.CALLER, kill_timeline=3).kill_timeline is None
    players = [{"steam_id": sr.CALLER}, {"steam_id": sr.OPP}]
    base = {"lobby_id": "L", "players": players, "winner_steam_id": sr.CALLER, "reported_by_steam_id": sr.CALLER}
    assert schemas.FfaMatchReport(**base, timeline=5).timeline is None
    assert schemas.sample_ceiling_applied({"opp_fps_timeline": [60], "timeline": 5}) == \
        {"opp_fps_timeline": None, "timeline": None}
    # the sweep: an optional number of the wrong type is NULL as well
    assert MatchReport(**sr._min_report(local_avg_fps=[1])).local_avg_fps is None
    assert TeamPlayerTelemetry(ping_avg="x").ping_avg is None
    # controls
    assert MatchReport(**sr._min_report(opp_fps_timeline="60,61")).opp_fps_timeline == "60,61"
    with pytest.raises(ValidationError):
        MatchReport(**sr._min_report(p1_rounds_won="ten"))


def test_lx4_3_a_null_damage_entry_does_not_hide_later_ones():
    """Line 3: the 1v2 recent map put a null first; the server omits it."""
    import inspect
    src = inspect.getsource(main)
    assert "if _sample_out(m[dmg_key], 1):\n                    damage_timeline_by_steam[m[sid_key]] = _sample_out(m[dmg_key], 1)" in src


def test_lx4_4_a_marked_title_progression_earns_credit():
    """Line 4: a "v2|1:0,...,10:0" progression was rejected at its first score."""
    import title_ladders as tl
    marked = "v2|" + ",".join(f"{i}:0" for i in range(1, 11))
    assert tl.parse_timeline(marked) == [(i, 0) for i in range(1, 11)]
    assert tl.parse_timeline("v2|v2|1:0") is None and tl.parse_timeline("1:0:2") is None
    assert tl.parse_timeline("") is None and tl.parse_timeline("1:0,2:0") == [(1, 0), (2, 0)]


def test_lx4_5_the_lag_reader_reads_a_marked_series(monkeypatch):
    """Line 5: "v2|" made the dip reader clear every bucket."""
    import asyncio
    from types import SimpleNamespace
    flags = []

    async def add(db, flag):
        flags.append(flag)
    monkeypatch.setattr(main, "_add_advisory_flag", add)
    fields = {f"p{k}_{f}": None for k in (1, 2) for f in (
        "fps_timeline", "fps_avg", "freeze_count", "freeze_focused_count", "freeze_total_sec",
        "recv_gap_count", "hb_gap_count", "recv_gap_max_ms")}
    fields["p1_fps_timeline"] = "v2|120,120,20,120,20,120"
    match = SimpleNamespace(id=1, **fields)
    p1, p2 = SimpleNamespace(steam_id="1"), SimpleNamespace(steam_id="2")
    asyncio.run(main._check_fps_lag_flags(None, match, None, p1, p2))
    assert [f.flag_reason for f in flags] == ["fps_dip_pattern"], flags
    assert flags[0].flag_details["dip_buckets"] == 2


def test_lx4_6_7_the_bot_reads_every_stream_by_the_rule():
    """Lines 6 and 7: Discord labelled legacy damage as activations and
    dropped a marked point time."""
    ns = _bot_ns("_csv_ints", "_pair_series", "_pair_is_v2", "_ffa_point_series")
    assert ns["_csv_ints"]("v2|12,24") == [12, 24]
    assert ns["_csv_ints"]("12,x") == [] and ns["_csv_ints"](None) == []
    assert ns["_pair_series"]("v2|3:1,5:2") == ([3, 5], [1, 2]) and ns["_pair_series"]("3:1,5") == ([], [])
    players = [{"name": "a", "slot": 0}, {"name": "b", "slot": 1}]
    assert ns["_ffa_point_series"]("0,1R", players)
    assert ns["_ffa_point_series"]("0,\n1R", players) == []   # outside the grammar: the whole timeline


def test_lx4_12_an_empty_marked_stream_is_not_recorded():
    """Line 12: "v2|" alone was marked recorded in admin evidence."""
    import admin_evidence as ae

    class _E:
        kind, var = "D", "conn.fps_timeline"
    assert ae._display_value(_E(), "v2|") is None
    assert ae._display_value(_E(), "") is None
    assert ae._display_value(_E(), "60") == "60"
    assert schemas.sample_stream_out("v2|", 1) is None and schemas.sample_stream_out("v2|3:1", 2) == "v2|3:1"


# ── SR-CEIL6 (round lx5): fixes by class ────────────────────────────────────
def _report_models():
    """Every model reachable from the four report roots through field types."""
    seen, todo = [], [MatchReport, schemas.TeamMatchReport, OvtMatchReport, schemas.FfaMatchReport]
    while todo:
        cls = todo.pop()
        if cls in seen:
            continue
        seen.append(cls)
        for f in cls.model_fields.values():
            stack = [f.annotation]
            while stack:
                a = stack.pop()
                stack += list(getattr(a, "__args__", ()) or ())
                if isinstance(a, type) and issubclass(a, schemas.BaseModel):
                    todo.append(a)
    return seen


def _advisory_gaps(models):
    """(model, field, why) for every optional non-result numeric field the
    NULL-never-refuse handling does not cover."""
    gaps = []
    for cls in models:
        decs = cls.__pydantic_decorators__.model_validators.values()
        has = any(getattr(d.func, "__func__", d.func) is schemas.null_scalars_over_bound
                  and d.info.mode == "before" for d in decs)
        for name, f in cls.model_fields.items():
            if not schemas._numeric_field(f) or f.is_required():
                continue
            if f.default is not None:
                if name not in schemas.RESULT_FIELDS:
                    gaps.append((cls.__name__, name, "a defaulted number that is not a named result field"))
                continue
            if name in schemas.SCALAR_REFUSAL_KEPT:
                continue
            if not has:
                gaps.append((cls.__name__, name, "the model lacks the before-coercion handling"))
                continue
            bad = ["x", [1], True, float("nan"), float("inf"), 1e300]
            if schemas._int_field(f):
                bad += [60.5, 2 ** 40]
            for v in bad:
                if name == "match_duration" and schemas._whole_number(v):   # goes on to the field's own validator
                    if "_length" not in cls.__pydantic_decorators__.field_validators:
                        gaps.append((cls.__name__, name, "a length without its own validator"))
                elif schemas.null_scalars_over_bound(cls, {name: v}).get(name) is not None:
                    gaps.append((cls.__name__, name, f"{v!r} kept"))
    return gaps


def test_lx5_A_no_advisory_number_is_ever_refused():
    """Class (A), line Q2: local_avg_fps=60.5 passed the range check and the
    int field refused the report."""
    models = _report_models()
    assert {m.__name__ for m in models} >= {"MatchReport", "TeamMatchReport", "OvtMatchReport", "FfaMatchReport",
                                            "TeamPlayerTelemetry", "FfaPlayerEntry"}
    assert _advisory_gaps(models) == []
    assert sum(len(schemas.advisory_numeric_fields(m)) for m in models) >= 90
    # the reported line and its siblings, end to end
    assert MatchReport(**sr._min_report(local_avg_fps=60.5)).local_avg_fps is None
    assert MatchReport(**sr._min_report(match_duration=2 ** 40)).match_duration is None
    assert MatchReport(**sr._min_report(local_active_seconds=float("inf"))).local_active_seconds is None
    assert MatchReport(**sr._min_report(local_avg_fps=60.0)).local_avg_fps == 60
    assert TeamPlayerTelemetry(ping_avg=40.5).ping_avg is None
    # result fields keep their refusals
    for bad in ({"p1_rounds_won": "x"}, {"p1_rounds_won": 2.5}, {"p1_points_total": "x"}):
        with pytest.raises(ValidationError):
            MatchReport(**sr._min_report(**bad))
    # negative control: a model with an unhandled optional number is reported
    from pydantic import BaseModel as _BM

    class _Bare(_BM):
        x: int | None = None
    assert _advisory_gaps([_Bare]) == [("_Bare", "x", "the model lacks the before-coercion handling")]

    class _Defaulted(_BM):
        y: int = 0
    assert _advisory_gaps([_Defaulted])[0][1] == "y"


def test_lx5_C_legacy_block_streams_keep_their_meaning(session_ok):
    """Class (C), lines Q4, Q5 and Q18."""
    ns = _bot_ns("_pair_series", "_pair_is_v2", "_block_panel_series", "_block_panels")
    legacy = [{"name": "A", "block_timeline": "90:1,180:2"}, {"name": "B", "block_timeline": "40:0"}]
    panels = ns["_block_panels"](legacy, lambda i, p: i, "1v1")
    assert [p[0] for p in panels] == ["Damage taken (dashed, left) vs successful blocks (solid, right)"]
    assert panels[0][2] == "dual" and panels[0][1][0] == ("A dmg", [90, 180], "--", 0)
    mixed = [{"name": "A", "block_timeline": "v2|3:1"}, {"name": "B", "block_timeline": "90:1"}]
    titles = [p[0] for p in ns["_block_panels"](mixed, lambda i, p: i, "ffa")]
    assert titles == ["Blocks activated", "Successful blocks", "Damage taken", "Successful blocks (older format)"]
    # the server names each player's era; legacy samples are never sent as blocks
    mid = "5e55a0e0-0000-4000-8000-00000000c318"
    row = sr.match_row(mid, sr.PID_A, sr.PID_B, minute=0, ranked=False)
    row["p1_block_timeline"], row["p2_block_timeline"] = "90:1,180:2", "v2|2:1,5:2"
    g = sr._call(sr.FakeDb(matches=[row], gold=[]), sr.CALLER, match=mid)["games"][0]
    assert g["block_era"] == {sr.CALLER: "legacy", sr.OPP: "v2"}, g.get("block_era")
    assert "blocks" not in g["timelines"][sr.CALLER]
    row["p1_block_timeline"] = None
    g = sr._call(sr.FakeDb(matches=[row], gold=[]), sr.CALLER, match=mid)["games"][0]
    assert sr.CALLER not in g.get("block_era", {}), "no stream names no era: not recorded"


def test_lx5_D_a_malformed_field_never_hides_a_valid_sibling():
    """Class (D), line Q6."""
    import flag_evidence as fe

    class _Row(dict):
        def __getitem__(self, k):
            return dict.get(self, k)
    row = _Row(flag_reason="suspected_macro", flag_details={"suspect_windows": "30:5:x", "suspect_steam": "1"},
               local_macro_timeline="30:5:1", discord_evidence_revision=0, id=1, match_id="m-1",
               reporter_steam_id="1")   # a flag about the account that reported: both fields are its own
    text = json.dumps(fe.flag_payload(row))
    assert "Flagged windows: Per-second KPS/CPS windows were malformed." in text, text[:600]
    assert "Recorded timeline: 30s: 5 KPS + 1 CPS = 6/s" in text, text[:600]
    row["flag_details"] = {"suspect_windows": "30:5:1", "suspect_steam": "1"}
    row["local_macro_timeline"] = "30:x:1"
    text = json.dumps(fe.flag_payload(row))
    assert "Flagged windows: 30s: 5 KPS" in text, "a timeline failing the rule hides nothing it could show"
    assert "Recorded timeline: Per-second KPS/CPS windows were malformed." in text   # SR-CEIL7: and is marked
    row["flag_details"] = {"suspect_windows": "30:5:x", "suspect_steam": "1"}
    row["local_macro_timeline"] = "30:5:1,60:7:2"
    assert "Recorded timeline: 30s: 5 KPS + 1 CPS = 6/s; 60s: 7 KPS" in json.dumps(fe.flag_payload(row))


def test_lx5_E_census_sees_the_four_missed_forms():
    """Class (E), lines Q19 to Q22, each with its negative control."""
    # Q19: an f-string name
    src = 'def f(row, o):\n    return row[f"{o}_fps_timeline"]\n'
    assert len(_sc.census_py("api/x.py", src)[1]) == 1
    assert _sc.census_py("api/x.py", src.replace('row[f"{o}_fps_timeline"]', '_sample_out(row[f"{o}_fps_timeline"], 1)'))[1] == []
    assert _sc.census_py("api/x.py", 'x = row[f"{o}_fps_avg"]')[1] == []
    # Q20: bound on one line, split on a later one
    cs = "var raw = row.player_fps_timeline;\nint n = 0;\nvar parts = raw.Split(',');\n"
    assert _sc.census_cs({"A.cs": cs})[1]
    assert _sc.census_cs({"A.cs": "raw = row.player_fps_timeline;\nvar parts = raw.Split(',');\n"})[1]
    assert not _sc.census_cs({"A.cs": "var raw = roster;\nvar parts = raw.Split(',');\n"})[1]
    # Q21: the entry must pass its OWN argument to the rule
    assert not _sc.entry_calls_core("def w(x):\n    sample_values('1', 1)\n    return x\n", "w")
    assert _sc.entry_calls_core("def w(x):\n    y = x.strip()\n    return sample_values(y, 1)\n", "w")
    # Q22: backend/sql is in scope
    assert _sc.census_scope(["sql/reader.py", "api/main.py", "tests/t.py", "sql/a.sql"]) == ["api/main.py", "sql/reader.py"]


# ── SR-CEIL7 (round lx6) ────────────────────────────────────────────────────
import re as _re7


def _ffa_body(entry=None, **extra):
    """One FFA report as the wire carries it; `entry` changes the second seat."""
    body = {"lobby_id": "L", "winner_steam_id": sr.CALLER, "reported_by_steam_id": sr.CALLER,
            "photon_room_id": "room_r1",
            "players": [{"steam_id": sr.CALLER, "display_name": "A", "slot": 0, "rounds_won": 5},
                        dict({"steam_id": sr.OPP, "display_name": "B", "slot": 1}, **(entry or {}))]}
    body.update(extra)
    return body


MALFORMED_FIGURES = (0.5, "x", -1, 32001, True, [1], {"a": 1}, float("inf"), 2 ** 40)


def test_lx6_7_the_leave_figure_of_a_player_who_stayed_never_refuses():
    """Line 7: the settlement reads game_points_at_leave on a left_early entry
    only, yet a malformed one on a player who stayed refused the report."""
    for v in MALFORMED_FIGURES:
        for stayed in ({}, {"left_early": False}, {"left_early": "false"}, {"left_early": 0}):
            rep = schemas.FfaMatchReport(**_ffa_body(dict(stayed, game_points_at_leave=v)))
            assert rep.players[1].game_points_at_leave is None, (v, stayed)
            assert rep.players[1].left_early is False and rep.players[0].rounds_won == 5
        # a leaver's figure decides whether the player is rated: strict (a JSON
        # true reads as 1 there, as it did before)
        for left in (True, "true", 1) if v is not True else ():
            with pytest.raises(ValidationError):
                schemas.FfaMatchReport(**_ffa_body({"left_early": left, "game_points_at_leave": v}))
        # a left_early that reads as no bool is refused on its own account
        with pytest.raises(ValidationError):
            schemas.FfaMatchReport(**_ffa_body({"left_early": "maybe", "game_points_at_leave": v}))
    # a good figure is untouched on both, and an absent one stays absent
    for left in (True, False):
        assert schemas.FfaMatchReport(**_ffa_body(
            {"left_early": left, "game_points_at_leave": 3})).players[1].game_points_at_leave == 3
    # a leaver with no figure is still named by the route's own refusal
    gone = schemas.FfaMatchReport(**_ffa_body({"left_early": True}))
    assert main._ffa_missing_leave_figure(gone) == [sr.OPP]


_RATE_NUM = _re7.compile(r"^(?:local_|opp_)?(?:bullets_hit|blocks_successful|keys_pressed)$")
_RATE_DEN = _re7.compile(r"^(?:local_|opp_)?(?:bullets_fired|blocks_activated|active_seconds)$")


def test_lx6_11_a_rate_pair_is_stored_whole_or_not_at_all():
    """Line 11: 10 hits with local_bullets_fired=60.5 kept the hits and dropped
    the shots, so the lifetime rate gained a numerator alone. Every pair of
    every report model, each half refused in each way."""
    pairs = [(cls, num, den) for cls in _report_models() for num, den in schemas.rate_pairs(cls)]
    assert sorted((c.__name__, n, d) for c, n, d in pairs) == sorted(
        [("MatchReport", p + n, p + d) for p in ("local_", "opp_") for n, d in schemas.RATE_PAIR_STEMS]
        + [("TeamPlayerTelemetry", n, d) for n, d in schemas.RATE_PAIR_STEMS])
    # every field with a rate half's name, in every model, belongs to a pair
    halves = {(c, f) for c, n, d in pairs for f in (n, d)}
    named = {(c, f) for c in _report_models() for f in c.model_fields if _RATE_NUM.match(f) or _RATE_DEN.match(f)}
    assert named == halves
    # the reporter's two input totals are fed by the halves _fit_1v1_running_sums returns, never by the report
    # itself, and that function reads the report's own three pairs, each whole
    import inspect
    src = inspect.getsource(main)
    fed = _re7.findall(r"reporter\.\w+ = \(reporter\.\w+ or 0\) \+ ([\w.]+)", src)
    calls = _re7.findall(r"^ +([\w, ]+) = _fit_1v1_running_sums\(report\)$", src, _re7.M)
    assert len(calls) == 1 and len(fed) == 2 and sorted(fed) == sorted(calls[0].split(", ")[4:]), (calls, fed)
    # bullets and blocks: one loop over both seats (migration 479), fed by _loc and _opp alone; the request model
    # takes each of their pairs whole or not at all, for both seats (below)
    loop = _re7.findall(r"_seatrow\.\w+ = \(_seatrow\.\w+ or 0\) \+ (_cnt\[\d\])", src)
    assert loop == ["_cnt[%d]" % i for i in range(4)], loop
    assert src.count("in ((reporter, _loc, True),\n") == 1 and src.count("(_other, _opp, _opp_cmb[0] is not None)):\n") == 1
    read = _re7.findall(r"_fit_pair\(report\.(\w+), report\.(\w+)", inspect.getsource(main._fit_1v1_running_sums))
    assert sorted(map(sorted, read)) == sorted(
        sorted((n, d)) for c, n, d in pairs if c is MatchReport and n.startswith("local_")), read
    build = {"MatchReport": lambda kw: MatchReport(**sr._min_report(**kw)),
             "TeamPlayerTelemetry": lambda kw: TeamPlayerTelemetry(**kw)}
    for cls, num, den in pairs:
        make = build[cls.__name__]
        for bad_half, good_half in ((num, den), (den, num)):
            for v in ("x", -5, float("nan"), 2 ** 60, True, [1]):
                got = make({bad_half: v, good_half: 10})
                assert (getattr(got, num), getattr(got, den)) == (None, None), (cls.__name__, bad_half, v)
        # controls: a whole pair is kept; a half never sent is not a refused half;
        # a refused pair takes no other pair with it
        got = make({num: 4, den: 10})
        assert (getattr(got, num), getattr(got, den)) == (4, 10)
        assert getattr(make({num: 4}), num) == 4 and getattr(make({num: 4, den: None}), num) == 4
        for c2, n2, d2 in pairs:
            if c2 is cls and n2 != num:
                got = make({num: "x", den: 10, n2: 4, d2: 10})
                assert (getattr(got, n2), getattr(got, d2)) == (4, 10), (num, n2)
    # the reported line
    rep = MatchReport(**sr._min_report(local_bullets_hit=10, local_bullets_fired=60.5))
    assert (rep.local_bullets_hit, rep.local_bullets_fired) == (None, None)


def _team_body(**extra):
    body = {"series_id": "s", "t1_rounds_won": 2, "t2_rounds_won": 0, "winner_team": 1,
            "reported_by_steam_id": sr.CALLER}
    for i, seat in enumerate(("t1a", "t1b", "t2a", "t2b")):
        body[seat] = {"steam_id": f"seat-{i}", "display_name": seat}
    body.update(extra)
    return body


def _held_and_retry(model, body, as_held):
    """(the row a report was held as before these rules, the body its unchanged
    redelivery is compared with now). `as_held` puts back the values the old
    models kept, as {path: value}."""
    now = model(**body).model_dump()
    held = json.loads(json.dumps(now, default=str))
    for path, v in as_held.items():
        at = held
        for k in path[:-1]:
            at = at[k]
        at[path[-1]] = v
    return json.dumps(held), json.dumps(now, default=str)


def test_lx6_12_a_report_held_before_the_rules_is_the_same_report():
    """Line 12: an FFA report held with match_duration=2147483648 came back
    with NULL there, was taken for another account of the game and spent a
    second quarantine slot. Every advisory number of both held shapes."""
    held, retry = _held_and_retry(schemas.FfaMatchReport, _ffa_body(match_duration=2 ** 31),
                                  {("match_duration",): 2 ** 31})
    assert main._quarantine_same_payload(held, retry) is True
    assert main._quarantine_same_payload(json.loads(held), retry) is True   # the driver may decode it
    # every advisory number of the model, its nested ones and the 2v2 shape
    big = 2 ** 40
    cases = [(schemas.FfaMatchReport, _ffa_body, "match_duration", ("match_duration",)),
             (schemas.TeamMatchReport, _team_body, "match_duration", ("match_duration",))]
    for model, make, field, path in cases:
        held, retry = _held_and_retry(model, make(**{field: big}), {path: big})
        assert main._quarantine_same_payload(held, retry) is True, (model.__name__, field)
    tele = {"bullets_hit": 3, "bullets_fired": 7, "ping_avg": big}
    held, retry = _held_and_retry(schemas.FfaMatchReport, _ffa_body({"telemetry": tele}),
                                  {("players", 1, "telemetry", "ping_avg"): big})
    assert main._quarantine_same_payload(held, retry) is True
    held, retry = _held_and_retry(schemas.TeamMatchReport, _team_body(t2a_telemetry=tele, t1a_fps=big),
                                  {("t2a_telemetry", "ping_avg"): big, ("t1a_fps",): big})
    assert main._quarantine_same_payload(held, retry) is True
    # a failing stream beside a failing number, as one old row holds them
    held, retry = _held_and_retry(
        schemas.FfaMatchReport, _ffa_body({"kill_timeline": "1,99999999999"}, match_duration=big),
        {("match_duration",): big, ("players", 1, "kill_timeline"): "1,99999999999"})
    assert main._quarantine_same_payload(held, retry) is True
    # controls: another account of the room is still another account
    for change in ({"match_duration": 90}, {"region": "eu"}, {"winner_steam_id": sr.OPP}):
        other = json.dumps(schemas.FfaMatchReport(**_ffa_body(**change)).model_dump(), default=str)
        assert main._quarantine_same_payload(held, other) is False, change
    for entry in ({"rounds_won": 1}, {"points_total": 1}, {"left_early": True, "game_points_at_leave": 2},
                  {"telemetry": tele}):
        other = json.dumps(schemas.FfaMatchReport(**_ffa_body(entry)).model_dump(), default=str)
        assert main._quarantine_same_payload(json.dumps(schemas.FfaMatchReport(**_ffa_body()).model_dump(),
                                                        default=str), other) is False, entry
    # a payload no model takes is compared as it stands, and an unreadable one is never the same
    assert main._quarantine_same_payload({"players": "gone", "a": 1}, '{"players": "gone", "a": 1}') is True
    assert main._quarantine_same_payload({"players": "gone", "a": 1}, '{"players": "gone", "a": 2}') is False
    assert main._quarantine_same_payload("{", retry) is False


class _FlagRow(dict):
    def __getitem__(self, k):
        return dict.get(self, k)


def _macro_text(details, **row):
    import flag_evidence as fe
    base = dict(flag_reason="suspected_macro", flag_details=details, reporter_steam_id="rep-1",
                discord_evidence_revision=0, id=1, match_id="m-1")
    return fe.flag_payload(_FlagRow(dict(base, **row)))["evidence_summary"]


def test_lx6_13_a_flag_of_the_other_player_shows_none_of_the_reporters_input():
    """Line 13: the match's local_macro_* columns are the reporter's own input;
    on a flag of the opponent they stood beside its windows unlabelled. Main's
    rule since 22 Dec 2026: they stand there under no name (the text itself:
    test_flag_evidence_macro.py)."""
    peer = {"suspect_steam": "opp-2", "suspect_windows": "30:5:1", "macro_suspect_seconds": 12,
            "evidence_source": "peer cr_gstats snapshot"}
    out = _macro_text(peer, local_macro_timeline="60:7:2")
    assert out.endswith("Windows: 30s: 5 KPS + 1 CPS = 6/s") and "60s" not in out and "Recorded timeline" not in out, out
    # no windows of the suspect: the reporter's are never put forward as theirs
    out = _macro_text(dict(peer, suspect_windows=""), local_macro_timeline="60:7:2")
    assert "Windows: Per-second KPS/CPS windows were not recorded" in out and "60s" not in out, out
    assert "holds totals only for this player" in out and "Legacy telemetry" not in out, out
    # the reporter's own peaks and count never stand in for the suspect's
    out = _macro_text(peer, local_macro_peak_kps=41, local_macro_peak_cps=42, local_macro_peak_eps=43)
    assert "KPS/CPS/total = not recorded/not recorded/not recorded" in out, out
    out = _macro_text({"suspect_steam": "opp-2"}, local_macro_suspect_seconds=77)
    assert "77" not in out and "not recorded suspect second(s)" in out, out
    # with no reporter on the row nobody's input is known to be the suspect's
    out = _macro_text(peer, local_macro_timeline="60:7:2", reporter_steam_id=None)
    assert "Windows: 30s: 5 KPS" in out and "60s" not in out, out
    # controls: the reporter's own flag keeps both fields and the column fallbacks
    own = {"suspect_steam": "rep-1", "suspect_windows": "30:5:1", "evidence_source": "local sampler"}
    out = _macro_text(own, local_macro_timeline="60:7:2", local_macro_peak_kps=41, local_macro_suspect_seconds=77)
    assert "Flagged windows: 30s: 5 KPS + 1 CPS = 6/s Recorded timeline: 60s: 7 KPS" in out, out
    assert "KPS/CPS/total = 41/" in out and "77 suspect second(s)" in out and "different player" not in out, out


def test_lx6_18_a_malformed_recorded_timeline_is_marked_beside_a_valid_flag():
    """Line 18: only the valid flagged windows were shown."""
    own = {"suspect_steam": "rep-1", "suspect_windows": "30:5:1"}
    malformed = "Per-second KPS/CPS windows were malformed."
    out = _macro_text(own, local_macro_timeline="30:x:1")
    assert f"Flagged windows: 30s: 5 KPS + 1 CPS = 6/s Recorded timeline: {malformed}" in out, out
    out = _macro_text({"suspect_steam": "rep-1"}, local_macro_timeline="30:x:1")
    assert f"Windows: {malformed}" in out, out
    out = _macro_text(dict(own, suspect_steam="opp-2"), local_macro_timeline="30:x:1")
    assert out.endswith("Windows: 30s: 5 KPS + 1 CPS = 6/s") and malformed not in out, out
    # control: nothing recorded adds no marker
    out = _macro_text(own)
    assert "Windows: 30s: 5 KPS + 1 CPS = 6/s" in out and "Recorded" not in out and malformed not in out, out


def test_sj1_17_a_flags_own_details_leave_under_the_same_rule():
    """The evidence text said "malformed" while `flag_details`, beside it in the same answer, still held the stream.
    Both answers of a flag (a 1v1 one; a 2v2 or FFA one) hold null there, and every other key as stored."""
    import flag_evidence as fe
    base = dict(reporter_steam_id="rep-1", discord_evidence_revision=0, id=1, match_id="m-1", game_id="g-1", mode="2v2")
    good = "30:5:1,60:7:2"
    for answer in (fe.flag_payload, fe.mode_flag_payload):
        for windows, want in (("30:5:1,60:x:1", None), ("30:5", None), ([30, 5, 1], None), ([], None), ({}, None),
                              (False, None), (0, None), (None, None), (good, good), ("", "")):
            stored = {"suspect_steam": "rep-1", "suspect_windows": windows, "macro_suspect_seconds": 12}
            for raw in (stored, json.dumps(stored)):     # as an object and as JSON text
                got = answer(_FlagRow(base, flag_reason="suspected_macro", flag_details=raw))["flag_details"]
                got = json.loads(got) if isinstance(got, str) else got
                assert got == dict(stored, suspect_windows=want), (answer.__name__, windows, got)
            assert stored["suspect_windows"] == windows, "the row itself is not changed"
        for raw in ({"line": "x"}, "no object", None):   # details with no windows in them leave as stored
            assert answer(_FlagRow(base, flag_reason="review", flag_details=raw))["flag_details"] == raw, raw


def test_lx6_21_the_bot_and_the_mod_place_a_sample_at_the_same_time():
    """Line 21: "90:1,180:2" of a 30 s game started at 0 s on Discord and at
    15 s in the mod. One placement, (i + 1) * duration / n, on every surface."""
    times = _bot_ns("_sample_times")["_sample_times"]
    assert times(2, 30, 3.0) == [15.0, 30.0] and times(1, 30, 3.0) == [30.0]
    for n in (1, 2, 3, 7, 128):
        for dur in (1, 30, 419, 3000):
            server = [t for t, _v in main._report_samples(",".join(["5"] * n), dur, cap=10 ** 6)]
            assert [round(t, 1) for t in times(n, dur, 3.0)] == server, (n, dur)
    # no duration on the row: the emitter's step, again at the end of each interval
    for none in (None, 0, "", "x"):
        assert times(3, none, 5.0) == [5.0, 10.0, 15.0]
    assert times(0, 30, 3.0) == []
    bot = open(_os.path.join(_sc.BACKEND, "discord_bot.py"), encoding="utf-8").read()
    assert "return _sample_times(len(vals), game.get(\"duration_seconds\"), step_seconds)" in bot
    assert "/ (len(vals) - 1)" not in bot and "i * step_seconds" not in bot


def _drawn(game):
    """{panel title: the plot calls of its lines} of the bot's /game picture, drawn by its own renderer."""
    import contextlib
    from unittest import mock
    ns = _bot_ns("_render_game_detail_png_locked", "_csv_ints", "_sample_times", "_pair_series",
                 "_pair_is_v2", "_block_panel_series", "_block_panels", "_ffa_point_series")
    axes = [mock.MagicMock(name="ax%d" % i) for i in range(4)]
    for ax in axes:
        ax.get_legend_handles_labels.return_value = ([], [])
    plt = mock.MagicMock()
    plt.subplots.side_effect = lambda n, *a, **k: (mock.MagicMock(), axes[:n])
    ns.update(plt=plt, mticker=mock.MagicMock(), io=__import__("io"), _style_axes=lambda ax: None,
              _mpl_render_lock=contextlib.nullcontext(),
              _CHART_BG="", _CHART_FG="", _CHART_GRID="", _CHART_MUTED="")
    assert ns["_render_game_detail_png_locked"](game) is not None
    return {ax.set_title.call_args[0][0]: ax.plot.call_args_list for ax in axes if ax.plot.called}


def test_lx6_21b_the_picture_draws_both_frame_rate_lines_over_the_games_length():
    """The reporter of a 1v1 samples its own frame rate every 5 s and the other player's every 3 s. With the game's
    length on the row the step does not matter: both lines end where the game ends, sample i at (i + 1) / n of it, as
    the mod draws them (SessionReportRules.SampleFraction). Without a length the ping stands at 3 s a sample for both.
    The frame rates of a 1v1 without a length are not compared: the answer behind the picture names no reporter."""
    game = {"mode": "1v1", "duration_seconds": 30, "players": [
        {"name": "a", "fps_timeline": "60,61,62", "ping_timeline": "40,41"},
        {"name": "b", "fps_timeline": "50,51", "ping_timeline": "30,31,32"}]}
    lines = {title: [c[0][:2] for c in calls] for title, calls in _drawn(game).items()}
    assert lines == {"FPS": [([10.0, 20.0, 30.0], [60, 61, 62]), ([15.0, 30.0], [50, 51])],
                     "Ping (ms)": [([15.0, 30.0], [40, 41]), ([10.0, 20.0, 30.0], [30, 31, 32])]}
    lines = {title: [c[0][:2] for c in calls] for title, calls in _drawn(dict(game, duration_seconds=0)).items()}
    assert lines["Ping (ms)"] == [([3.0, 6.0], [40, 41]), ([3.0, 6.0, 9.0], [30, 31, 32])]


def test_lx7_20_the_bot_draws_no_zero_frame_rate_or_ping():
    """Round lx7 line 20: FPS samples 60,0,60 of a 30 s game were drawn on
    Discord as a drop to zero at 20 s; the mod leaves such a sample out. A
    zero of any other series is a value and is still drawn."""
    game = {"mode": "ffa", "duration_seconds": 30, "players": [
        {"name": "a", "slot": 0, "fps_timeline": "60,0,60", "ping_timeline": "0,40,0", "kill_timeline": "0,0,1"}]}
    drawn = {title: calls[-1] for title, calls in _drawn(game).items()}
    assert sorted(drawn) == ["FPS", "Kills", "Ping (ms)"]
    assert drawn["FPS"][0][:2] == ([10.0, 30.0], [60, 60])      # the times of the kept samples do not move
    assert drawn["Ping (ms)"][0][:2] == ([20.0], [40]) and drawn["Ping (ms)"][1]["marker"] == "o"
    assert drawn["Kills"][0][:2] == ([10.0, 20.0, 30.0], [0, 0, 1])


def test_lx6_12b_the_digest_reads_a_held_report_by_type_then_by_the_rules():
    """The line 12 sweep: the quarantine digest reads a held body in strict
    JSON form. With before-validators on the models that form refused every
    ISO time and passed a wrong type as NULL, so no held row could be filed."""
    now = "2026-12-01T10:00:00Z"
    ffa = _ffa_body({"telemetry": {"bullets_hit": 3, "bullets_fired": 7}}, started_at=now)
    team = _team_body(started_at=now, t2a_telemetry={"bullets_hit": 3, "bullets_fired": 7})
    for model, body in ((schemas.FfaMatchReport, ffa), (schemas.TeamMatchReport, team)):
        assert isinstance(main._qdig_strict_model(model, body), model)
        for key, wrong in (("match_duration", "90"), ("match_duration", True), ("is_ranked", "yes")):
            with pytest.raises(main._QdigMalformed):
                main._qdig_strict_model(model, dict(body, **{key: wrong}))
        # what is returned carries the intake rules (the settlement writes it)
        assert main._qdig_strict_model(model, dict(body, match_duration=2 ** 40)).match_duration is None
        # the check has every field and bound of the model, nested ones included
        bare = schemas.fields_only_model(model)
        assert set(bare.model_fields) == set(model.model_fields)
        for name, f in model.model_fields.items():
            bounds = [m for m in f.metadata if getattr(m, "func", None) is not schemas._not_recorded_when_invalid]
            assert [repr(m) for m in bare.model_fields[name].metadata] == [repr(m) for m in bounds], name
            assert bare.model_fields[name].is_required() == f.is_required(), name
    with pytest.raises(main._QdigMalformed):
        main._qdig_strict_model(schemas.TeamMatchReport, dict(team, t2a_telemetry={"ping_timeline": {}}))
    with pytest.raises(main._QdigMalformed):
        main._qdig_strict_model(schemas.FfaMatchReport, dict(ffa, players=[
            ffa["players"][0], dict(ffa["players"][1], telemetry={"ping_avg": "5"})]))
