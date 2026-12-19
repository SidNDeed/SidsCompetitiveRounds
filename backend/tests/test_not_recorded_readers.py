"""No reader shows a not-recorded observation as a measured zero (client fold fix 1, R2-M1).

An observation the report's declaration refuses is stored as NULL beside the
recorded fields of the same blob (test_observation_not_recorded.py). Each
reader below was found by the census of every reader of the blob columns and
the two point fields; the ones that turned a NULL into a measured 0 or a ratio
are held here:

* the bot's game stats line (discord_bot.cmd_game): a ratio only when both
  operands were recorded, "not recorded" beside a recorded one, never "0%";
* the server's 2v2 history telemetry map (team all-series-paged): the five
  counters are never `value or 0` (a census over every dict literal of
  main.py that serves one of those keys). Since landing 2 fix R1 a counter
  not recorded is null only to a caller that says it reads "not recorded"
  (its X-Mod-Version at or above main.NOT_RECORDED_READER_VERSION: the fold
  client) and main's integer 0 to every other caller (main._history_counter);
* the fold client: the 2v2 and FFA parses read the five counters as nullable
  (RECORD_NONE), and the three rows that print a hit or block ratio print it
  only when both of its operands were recorded.

The released client reads a JSON null for these keys as 0 with its own
ExtractJsonInt (no exception); since R1 the 2v2 history sends it main's 0.
"""
import ast
import asyncio
import inspect
import re
import textwrap
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import discord_bot as bot
import main
import read_gate_testkit as K

ROOT = Path(main.__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
COUNTERS = ("ping_avg", "bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful")


def _read(name):
    return (PLUGIN / name).read_text(encoding="utf-8").replace("\r\n", "\n")


# ── the bot ────────────────────────────────────────────────────────────────────

def _ratio_problems(ratio_part):
    out = []
    for args, want in ((("Hit", None, 10), "Hit not recorded"), (("Hit", 4, None), "Hit not recorded"),
                       (("Block", None, None), ""), (("Hit", 4, 10), "Hit 40% (4/10)"),
                       (("Block", 0, 0), "Block 0% (0/0)"), (("Block", 3, 5), "Block 60% (3/5)")):
        got = ratio_part(*args)
        if got != want:
            out.append("%r -> %r, want %r" % (args, got, want))
    return out


def _line_problems(src):
    out = []
    if '_ratio_part("Hit", bh, bf)' not in src or '_ratio_part("Block", bs, ba)' not in src:
        out.append("cmd_game does not build the ratios through _ratio_part")
    if re.search(r"\{b[hfsa] or 0\}", src):
        out.append("cmd_game prints an operand that was not recorded as 0")
    return out


def _mutated(fn, old, new):
    src = textwrap.dedent(inspect.getsource(fn))
    assert src.count(old) == 1, old
    ns = dict(vars(bot))
    exec(compile(src.replace(old, new), "<mutant>", "exec"), ns)
    return ns[fn.__name__]


def test_the_bot_prints_a_ratio_only_when_both_operands_were_recorded():
    assert _ratio_problems(bot._ratio_part) == []
    assert _line_problems(inspect.getsource(getattr(bot.cmd_game, 'callback', bot.cmd_game))) == []


def test_a_bot_ratio_with_a_not_recorded_operand_read_as_0_reds():
    mutant = _mutated(bot._ratio_part, '    if num is None or den is None:\n        return f"{label} not recorded"\n', "")
    assert _ratio_problems(mutant), "the mutant (None read as 0) passed"


def test_the_old_stats_line_reds():
    old = ('lines.append(f"Hit {_pct(bh, bf):.0f}% ({bh or 0}/{bf or 0}) · '
           'Block {_pct(bs, ba):.0f}% ({bs or 0}/{ba or 0})")')
    src = inspect.getsource(getattr(bot.cmd_game, 'callback', bot.cmd_game))
    assert _line_problems(src.replace('_ratio_part("Hit", bh, bf)', "").replace("lines.append(\" · \".join(_ratios))", old))


# ── the server's transports ───────────────────────────────────────────────────

def _or_zero(node):
    return isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and \
        isinstance(node.values[-1], ast.Constant) and node.values[-1].value == 0


def _transport_problems(text):
    """Every dict literal of main.py that carries one of the five counters under its own
    key carries the stored value, or main's 0 only by the caller's own statement
    (main._history_counter, landing 2 fix R1): never an unconditional `value or 0`."""
    out, seen = [], 0
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Dict):
            continue
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant) and k.value in COUNTERS:
                seen += 1
                if _or_zero(v):
                    out.append("line %d serves %s as %s" % (v.lineno, k.value, ast.unparse(v)))
    if seen < 10:
        out.append("the census found %d serving sites (the 2v2 map and the FFA recent list hold 10)" % seen)
    return out


def test_no_transport_serves_a_not_recorded_counter_as_0():
    assert _transport_problems(Path(main.__file__).read_text(encoding="utf-8")) == []


def test_the_2v2_history_map_serving_or_0_reds():
    text = Path(main.__file__).read_text(encoding="utf-8")
    old = '"bullets_hit": _history_counter(t["bullets_hit"], reads_null),'
    assert text.count(old) == 1
    probs = _transport_problems(text.replace(old, '"bullets_hit": t["bullets_hit"] or 0,'))
    assert any("bullets_hit" in p for p in probs), probs


# ── the 2v2 history's answer by caller (landing 2 fix R1) ─────────────────────

class _Rows:
    """One statement's result, as the route reads it."""

    def __init__(self, rows=(), scalar=None):
        self._rows, self._scalar = list(rows), scalar

    def scalar(self):
        return self._scalar

    def first(self):
        return self._rows[0] if self._rows else None

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)


class _Savepoint:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


_SLOTS = ("t1a", "t1b", "t2a", "t2b")
_SERIES = {"series_id": "series-1", "completed_at": None, "created_at": None, "rules": None,
           "t1_series_wins": 2, "t2_series_wins": 1, "winner_team": 1}
_GAME = {"match_id": "game-1", "ended_at": None, "t1_rounds_won": 3, "t2_rounds_won": 1,
         "t1_points_total": 9, "t2_points_total": 4, "duration_seconds": 300}
for _p in _SLOTS:
    _SERIES.update({f"{_p}_id": f"pid-{_p}", f"{_p}_sid": f"sid-{_p}", f"{_p}_name": _p,
                    f"{_p}_title": None, f"{_p}_title_color": None, f"{_p}_title_sku": None,
                    f"{_p}_rating": None, f"{_p}_rating_1v1": None, f"{_p}_rating_change": None,
                    f"{_p}_gold_earned": None, f"{_p}_xp_earned": None})
    _GAME.update({f"{_p}_id": f"pid-{_p}", f"{_p}_fps_avg": None, f"{_p}_end_stats": None})


def _tele(pid, **counters):
    row = {"match_id": "game-1", "player_id": pid, "fps_timeline": None, "ping_timeline": None,
           "hit_timeline": None, "block_timeline": None, "damage_dealt_timeline": None}
    row.update({k: counters.get(k) for k in COUNTERS})
    return row


# t1a recorded none of the five, t1b each of them (two recorded zeros among
# them), t2a two of them.
_RECORDED = dict(ping_avg=48, bullets_fired=0, bullets_hit=0, blocks_activated=7, blocks_successful=5)
_TELE = [_tele("pid-t1a"), _tele("pid-t1b", **_RECORDED), _tele("pid-t2a", ping_avg=61, bullets_fired=30)]


class _HistoryDb:
    """Answers the paged 2v2 history's statements: one completed series of one game."""

    def begin_nested(self):
        return _Savepoint()

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if "SELECT COUNT(*) FROM team_series" in sql:
            return _Rows(scalar=1)
        if "FROM team_match_telemetry" in sql:
            return _Rows(_TELE)
        if "FROM team_match_cards" in sql:
            return _Rows()
        if "FROM team_matches" in sql:
            return _Rows([_GAME])
        if "t1_color_name, t1_color_hex" in sql:
            return _Rows()
        if "FROM team_series s" in sql:
            return _Rows([_SERIES])
        raise AssertionError("a statement this fake does not answer: " + sql[:60])


class _Req:
    """A request as the version gate leaves it (request.state.mod_version)."""

    def __init__(self, version):
        self.state = types.SimpleNamespace(mod_version=version)


def _history(monkeypatch, request):
    async def _no_colors(db):
        return {}
    monkeypatch.setattr(main, "_rank_colors", _no_colors)
    return _counters(asyncio.run(main.team_all_series_paged(
        page=0, page_size=3, participant_steam_id=None, db=_HistoryDb(), request=request)))


def _counters(out):
    """{steam id: its five counters} of the one game the fake history holds."""
    [series] = out["series"]
    [game] = series["matches"]
    return {sid: {k: tele[k] for k in COUNTERS} for sid, tele in game["telemetry_by_player"].items()}


def test_the_2v2_history_answers_0_to_a_caller_that_has_not_said_it_reads_not_recorded(monkeypatch):
    """Landing 2 fix R1: a caller with no version, the released client's
    version or one that does not parse gets main's integer 0 for a counter
    that was not recorded; a recorded value, a recorded 0 included, is served
    as it is."""
    assert not main._mod_version_at_least("1.41.0", main.NOT_RECORDED_READER_VERSION), \
        "the released client is below the floor"
    for request in (None, _Req(None), _Req("1.41.0"), _Req("not-a-version")):
        tele = _history(monkeypatch, request)
        assert tele["sid-t1a"] == dict.fromkeys(COUNTERS, 0), request
        assert all(type(v) is int for v in tele["sid-t1a"].values())
        assert tele["sid-t1b"] == _RECORDED
        assert tele["sid-t2a"] == dict(ping_avg=61, bullets_fired=30, bullets_hit=0,
                                       blocks_activated=0, blocks_successful=0)


def test_the_2v2_history_answers_null_to_a_caller_that_reads_not_recorded(monkeypatch):
    """The fold client says it reads a null counter as "not recorded" by its
    X-Mod-Version at or above main.NOT_RECORDED_READER_VERSION, and gets null
    where nothing was recorded; a recorded 0 stays 0."""
    for version in (main.NOT_RECORDED_READER_VERSION, "99.0.0"):
        tele = _history(monkeypatch, _Req(version))
        assert tele["sid-t1a"] == dict.fromkeys(COUNTERS), version
        assert tele["sid-t1b"] == _RECORDED
        assert tele["sid-t2a"] == dict(ping_avg=61, bullets_fired=30, bullets_hit=None,
                                       blocks_activated=None, blocks_successful=None)


class _CountedHistoryDb(_HistoryDb):
    """_HistoryDb that counts the statements the route sends it."""

    def __init__(self):
        self.sent = 0

    async def execute(self, stmt, params=None):
        self.sent += 1
        return await super().execute(stmt, params)


def test_a_raw_version_header_decides_the_2v2_historys_answer_through_the_real_gate(monkeypatch):
    """The same answers over the wire: the app as the server runs it, its
    version gate and that gate's parser included, given only the header a
    client sends. No header, an empty one and a text that is no version stop
    at the gate and no statement of the route runs; the released client's
    1.41.0 gets main's 0 for a counter that was not recorded; 1.42.0, the
    release after it, gets null. A caller the gate passes without a version
    (the internal key) gets main's 0. The versions are written out here: a
    floor set to another release fails this case, which is then written anew."""
    async def _no_colors(db):
        return {}
    monkeypatch.setattr(main, "_rank_colors", _no_colors)

    def get(headers):
        db = _CountedHistoryDb()

        async def _history_db():
            yield db
        monkeypatch.setitem(main.app.dependency_overrides, main.get_db, _history_db)
        return client.get("/api/v1/team/all-series-paged", headers=headers), db.sent

    def not_recorded(answer):
        return {"sid-t1a": dict.fromkeys(COUNTERS, answer), "sid-t1b": _RECORDED,
                "sid-t2a": dict(ping_avg=61, bullets_fired=30, bullets_hit=answer,
                                blocks_activated=answer, blocks_successful=answer)}
    with K.gate_env(monkeypatch):
        client = TestClient(main.app, raise_server_exceptions=False)
        for headers, current in (({}, None), ({"X-Mod-Version": ""}, None),
                                 ({"X-Mod-Version": "not-a-version"}, "not-a-version")):
            r, sent = get(headers)
            assert (r.status_code, r.json()["error"], r.json()["current"], sent) == (
                426, "outdated", current, 0), (headers, r.text)
        for headers, answer in (({"X-Mod-Version": "1.41.0"}, 0), ({"X-Mod-Version": "1.42.0"}, None),
                                ({"X-Internal-Key": K.INTERNAL_KEY}, 0)):
            r, sent = get(headers)
            assert r.status_code == 200 and sent > 0, (headers, r.text)
            assert _counters(r.json()) == not_recorded(answer), headers


# ── the fold client ───────────────────────────────────────────────────────────

def _block(text, opener):
    at = text.index(opener)
    return text[at:text.index("};", at)]


def _client_problems(api, ui, psr):
    out = []
    for opener in ("new TeamPlayerTele", "new FfaRecentPlayer"):
        blk = _block(api, opener)
        for key in COUNTERS:
            if not re.search(r"\b%s = ExtractNullableInt\(\w+, \"%s\"\)" % (key, key), blk):
                out.append("%s does not read %s as nullable" % (opener, key))
    tele = _block(api, "public class TeamPlayerTele")
    for want in ("public bool HitRecorded() { return bullets_fired >= 0 && bullets_hit >= 0; }",
                 "public bool BlockRecorded() { return blocks_activated >= 0 && blocks_successful >= 0; }"):
        if want not in tele:
            out.append("TeamPlayerTele lacks %s" % want)
    if '(tele.HitRecorded() ? $"Hit {hp:F0}% " : "") + (tele.BlockRecorded() ? $"Blk {bp:F0}%" : "")' not in ui:
        out.append("the 2v2 history row prints a ratio without both operands")
    if "Hit {hp:F0}% Blk {bp:F0}%" in ui:
        out.append("the 2v2 history row keeps the ungated ratio pair")
    if "if(player.bullets_fired>0&&player.bullets_hit>=0)" not in ui \
            or "if(player.blocks_activated>0&&player.blocks_successful>=0)" not in ui:
        out.append("the FFA row prints a ratio without both operands")
    if "string ratios = tele.HitRecorded() && tele.BlockRecorded()" not in psr \
            or ": tele.HitRecorded() ? " not in psr or ": tele.BlockRecorded() ? " not in psr:
        out.append("the session report's 2v2 row prints a ratio without both operands")
    return out


def _client():
    return _read("ApiClient.cs"), _read("NativeUI.cs"), _read("PostSessionReport.cs")


def test_the_fold_client_reads_the_counters_as_nullable_and_gates_each_ratio():
    assert _client_problems(*_client()) == []


_CLIENT_MUTANTS = [
    ("team-parse", 0, 'bullets_hit = ExtractNullableInt(ob, "bullets_hit")', 'bullets_hit = ExtractJsonInt(ob, "bullets_hit")',
     "new TeamPlayerTele does not read bullets_hit"),
    ("ffa-parse", 0, 'blocks_successful = ExtractNullableInt(pObj, "blocks_successful")',
     'blocks_successful = ExtractJsonInt(pObj, "blocks_successful")', "new FfaRecentPlayer does not read blocks_successful"),
    ("team-row", 1, '(tele.HitRecorded() ? $"Hit {hp:F0}% " : "")', '$"Hit {hp:F0}% "', "the 2v2 history row"),
    ("ffa-row", 1, "if(player.bullets_fired>0&&player.bullets_hit>=0)", "if(player.bullets_fired>0)", "the FFA row"),
    ("report-row", 2, "string ratios = tele.HitRecorded() && tele.BlockRecorded()", "string ratios = true",
     "the session report's 2v2 row"),
]


@pytest.mark.parametrize("case", _CLIENT_MUTANTS, ids=[c[0] for c in _CLIENT_MUTANTS])
def test_each_client_reader_reds_on_its_mutant(case):
    _cid, which, old, new, want = case
    files = list(_client())
    assert files[which].count(old) == 1, old
    files[which] = files[which].replace(old, new)
    probs = _client_problems(*files)
    assert any(p.startswith(want) for p in probs), probs


def test_control_a_comment_changes_no_reader():
    api, ui, psr = _client()
    assert _client_problems(api + "\n// control\n", ui, psr) == []
