"""A whole match report and the four whole evidence records of v1.41.1 are
answered the same by the api before set 5 and by this tree's api.

test_read_gate_trunk_oracle sends every request of the released clients, but
each POST with an empty body: what it holds equal is a refusal. Here the bodies
are whole ones.

    report     POST /api/v1/matches: every field that v1.41.1 writes (ApiClient.cs,
               held against its source by name), signed as it signs
    seat, card, identity
               POST /api/v1/matches/{seat,card,identity-clock}-evidence: the
               records of the lanes' own kits, signed
    combat     POST /api/v1/matches/combat-evidence: the two records that the
               client wrote in its own scenario run (fixtures/combat_evidence_a1)

Each is sent once, sent again, sent with a wrong signature; an evidence record
also without a session, and one seat record changed under the same game. Two
case schemas are built and seeded alike, both with this tree's tables. The old
api (set5_ground) serves A, this tree's api serves B, at the same time and on
one frozen clock. Status, headers and body must be equal.

MAY DIFFER, and is masked on both sides: ids, times, content-length.
MUST DIFFER, by name: the two good answers to a seat record also carry "takes",
the optional record keys this api accepts. All else in them is equal.
MUST DIFFER, by name: what is stored of the player who did NOT report: the
lifetime bullets and blocks (since 479 both seats of a game count), and the name
(a report names its sender; the other's own name stays). The rest of the two
players' rows, the games, the series and the evidence rows are equal.

CONTROLS on B after that: the seat lane switched off and a NOT NULL column on
matches. A new report and a new seat record are then answered differently, a
new card record is not.

WHAT THIS DOES NOT PROVE. The old api on the tables before set 5 is the case of
test_set5_prefixes_main_api_pg. The seat, card and identity records come from
the kits, not from a client's run. The worker that reads the records does not
run here (no lifespan). The reports of the other modes are not sent: set 5 does
not change their routes.

    LADDER_TEST_PG_DSN   a throwaway database the role may make schemas in
    git on PATH; run with -s, or the printed lines are lost
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import pytest  # noqa: E402

import card_revision_kit as card_kit  # noqa: E402
import combat_evidence_fixtures as combat_kit  # noqa: E402
import identity_clock_fixtures as identity_kit  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import net_seat_contract as net  # noqa: E402
import read_gate_1411_requests as released  # noqa: E402
import seat_evidence_fixtures as seat_kit  # noqa: E402
import set5_ground as ground  # noqa: E402
import test_read_gate_trunk_oracle as oracle  # noqa: E402
import test_set5_migrations_trial_pg as trial  # noqa: E402
import test_set5_prefixes_main_api_pg as pre  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

KEY = "set5-post-answers-key"
P1, P2 = trial.P1, trial.P2                              # made up
TOKENS = {P1: "set5-post-session-1", P2: "set5-post-session-2"}
SWITCHES = ("seat_evidence_accept", "card_evidence_accept", "combat_evidence_accept",
            "identity_clock_evidence_accept")
TABLES = ("seat_evidence", "card_evidence", "combat_evidence", "identity_clock_evidence")
TOTALS = ("bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful")
VERSION = "1.41.1"
# The 80 names that v1.41.1's ApiClient.cs writes at the top of a report itself, sorted, one a line.
FIELDS_SHA256 = "726f776f88d7235fe092ea70f8304a255c7e8173c96fd1e6a340590e720cc848"


# -- the bodies ----------------------------------------------------------------------

def _sign(text):
    return hmac.new(KEY.encode(), text.encode(), hashlib.sha256).hexdigest()


def _player(steam, name, cards, end_stats):
    return {"steam_id": steam, "display_name": name,
            "cards": [{"card_name": c, "card_rarity": "Common", "pick_order": i, "round_number": i}
                      for i, c in enumerate(cards, 1)],
            "card_offers": [{"card_name": c, "round_number": i, "was_picked": True} for i, c in enumerate(cards, 1)],
            "end_stats": end_stats}


def report(room, rounds, started, ranked=True, bullets=(64, 21), blocks=(9, 5)):
    """A v1.41.1 report by P1, field by field in the client's order. `bullets` None:
    the other game named no way of counting that this client knows."""
    r = {
        "player1": _player(P1, "Post one", ("Buckshot", "Quick Reload"), "1" + "|7" * 21),
        "player2": _player(P2, "Post two", ("Tank",), "1" + "|-" * 21),
        "p1_rounds_won": rounds[0], "p2_rounds_won": rounds[1],
        "p1_points_total": 2 * rounds[0] + 1, "p2_points_total": 2 * rounds[1] + 1,
        "photon_room_id": room, "game_version": "v1.1.2", "region": "us", "match_duration": 412,
        "started_at": started, "is_ranked": ranked, "reported_by_steam_id": P1,
        "session_uuid": "5e500000-0000-4000-8000-000000000001",
        "local_shots_fired": 71, "local_blocks_raised": 9,
        "local_bullets_fired": 70, "local_bullets_hit": 30,
        "local_blocks_activated": 8, "local_blocks_successful": 6,
        "local_avg_fps": 141, "opponent_avg_fps": 60,
        "local_keys_pressed": 930, "local_active_seconds": 301.5,
        "local_macro_suspect_seconds": 0, "local_macro_peak_kps": 9, "local_macro_peak_cps": 6,
        "local_macro_peak_eps": 12, "local_macro_timeline": "",
        "opp_macro_suspect_seconds": 0, "opp_macro_peak_kps": 8, "opp_macro_peak_cps": 7,
        "opp_macro_peak_eps": 11, "opp_macro_timeline": "",
        "opp_bullets_fired": bullets and bullets[0], "opp_bullets_hit": bullets and bullets[1],
        "opp_blocks_activated": blocks[0], "opp_blocks_successful": blocks[1],
        "opp_keys_pressed": 877, "opp_active_seconds": 288.0,
        # "p1:p2" after each point, one entry for each of point_times (GameStateWatcher.TimelineAppend)
        "point_timeline": "1:0,2:0,2:1,3:1", "local_fps_timeline": "140,141,143", "opp_fps_timeline": "60,60,59",
        "local_fps_focus_timeline": "1,1,1",
        "local_freeze_count": 1, "local_freeze_focused_count": 0, "local_freeze_total_sec": 1.2,
        "local_ping_avg": 48, "local_ping_max": 97, "local_recv_gap_count": 2, "local_recv_gap_max_ms": 640,
        "opp_hb_gap_count": 1, "opp_freeze_count": None, "opp_freeze_focused_count": None,
        "local_freeze_epoch": 2, "opp_freeze_epoch": 0, "opp_recv_gap_count": 0,
        "local_ping_timeline": "47,48,50", "opp_ping_timeline": "51,52,50", "opp_ping_avg": 51,
        **net.request_sentinels(),
        "local_hit_timeline": "10:3,25:9", "opp_hit_timeline": "12:2,31:8",
        "local_block_timeline": "3:2,5:4", "opp_block_timeline": "4:2,6:3", "point_times": "31,64,98,130",
        "local_damage_dealt": 1840, "opp_damage_dealt": 1310, "local_max_single_hit": 220,
        "opp_max_single_hit": 160, "local_max_health": 300, "opp_max_health": 410,
        "local_best_bounce_kill": 1, "opp_best_bounce_kill": -1,
        "local_damage_timeline": "300,900,1840", "opp_damage_timeline": "200,700,1310",
        "local_deaths": 6, "local_deaths_boundary": 1, "local_deaths_own_bullet": 0,
        "opp_deaths": 11, "opp_deaths_boundary": 2, "opp_deaths_own_bullet": 1,
    }
    r["hmac_signature"] = _sign("%s:%s:%d:%d:%s:%s:%s" % (
        P1, P2, rounds[0], rounds[1], "true" if ranked else "false", P1, room))
    return r


def _combat_text(name):
    with open(os.path.join(combat_kit.A1_FIXTURE_DIR, name), "rb") as fh:
        raw = fh.read()
    assert hashlib.sha256(raw).hexdigest() == combat_kit.A1_CLIENT_SHA256[name], name
    return raw.decode("ascii")


def _records(stable):
    """{name: (route, the seat that sends it, body)}, one game's five records."""
    one = dict(seat=P1, other=P2, stable=stable, key=KEY)
    two = dict(one, seat=P2, other=P1)
    first, second = (_combat_text(n) for n in combat_kit.A1_FIXTURES)
    return {
        "seat": ("seat-evidence", P1, seat_kit.envelope(seat_kit.base_record(), **one)),
        "card": ("card-evidence", P1, card_kit.envelope(card_kit.fixture_record("full_game"), **one)),
        "combat1": ("combat-evidence", P1, combat_kit.envelope(None, text=first, **one)),
        "combat2": ("combat-evidence", P2, combat_kit.envelope(None, text=second, **two)),
        "identity": ("identity-clock-evidence", P1, identity_kit.envelope(identity_kit.base_record(), **one)),
    }


def _request(path, body, seat=None):
    head = {"X-Mod-Version": VERSION, "Content-Type": "application/json"}
    if seat:
        head["X-Session-Token"] = TOKENS[seat]
    if path == "identity-clock-evidence":
        head["X-Seat-Clock"] = identity_kit.clock()
    url = "/api/v1/matches" + ("/" + path if path else "")
    return {"method": "POST", "url": url, "headers": head, "body": json.dumps(body, separators=(",", ":"))}


def _unsigned(body, field):
    return dict(body, **{field: "0" * 64})


def main_part(freeze):
    """[(name, wanted status, wanted word in the answer, request)] in the order sent."""
    started = datetime.fromtimestamp(freeze - 500, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    one = report("set5posta_ab12cd34_r8", (5, 3), started)
    two = report("set5postb_ab12cd35_r7", (5, 2), started, bullets=None, blocks=(7, 4))
    three = report("set5postc_ab12cd36_r8", (3, 5), started, ranked=False, bullets=(50, 20), blocks=(3, 2))
    done, again = "Match recorded successfully", "already recorded (duplicate)"
    out = [("report 1", 200, done, _request("", one, P1)), ("report 1 again", 200, again, _request("", one, P1)),
           ("report 2", 200, done, _request("", two, P1)), ("report 2 again", 200, again, _request("", two, P1)),
           ("report 3", 200, done, _request("", three, P1)),
           ("report, wrong signature", 403, "Invalid match signature",
            _request("", _unsigned(one, "hmac_signature"), P1))]
    for name, (path, seat, body) in _records("set5posta_ab12cd34").items():
        out += [(name + ", no session", 401, "seat_session", _request(path, body)),
                (name + ", wrong signature", 403, "signature", _request(path, _unsigned(body, "sig"), seat)),
                (name, 200, '"recorded"', _request(path, body, seat)),
                (name + " again", 200, '"already_recorded"', _request(path, body, seat))]
    changed = seat_kit.envelope(seat_kit.base_record(fire_floor=1), seat=P1, other=P2, stable="set5posta_ab12cd34",
                                key=KEY)
    return out + [("seat, changed", 409, "conflict", _request("seat-evidence", changed, P1))]


def control_part(freeze):
    started = datetime.fromtimestamp(freeze - 500, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    records = _records("set5postd_ab12cd37")
    return [("report", 200, "", _request("", report("set5postd_ab12cd37_r6", (5, 1), started), P1))] + [
        (n, 200, "", _request(records[n][0], records[n][2], records[n][1])) for n in ("seat", "card")]


# -- the two sides --------------------------------------------------------------------

async def _seed(schema):
    await trial._seed(schema)
    conn = await harness.connect_bound(lh.DSN, schema)
    try:
        await conn.execute("UPDATE players SET ranked_enabled = true WHERE steam_id = ANY($1::text[])", [P1, P2])
        for steam, token in TOKENS.items():
            await conn.execute(
                "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at)"
                " VALUES ($1, $2, true, now(), now() + interval '1 hour')",
                steam, hashlib.sha256(token.encode()).hexdigest())
        for key in SWITCHES:
            await conn.execute("INSERT INTO runtime_settings (key, value) VALUES ($1, '1')"
                               " ON CONFLICT (key) DO UPDATE SET value = '1'", key)
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def sides():
    """(A, B): two schemas built and seeded alike, with this tree's tables."""
    lh._require_live_pg()
    built = []

    async def build(prefix):
        c = harness.CaseSchema(lh.DSN, prefix)
        await c.__aenter__()
        try:
            await lh._build(c)
            await _seed(c.schema)
        except BaseException:
            await c.__aexit__(None, None, None)
            raise
        built.append((c.schema, c.own))
        await c.conn.close()

    async def drop(schema, own):
        conn = await harness.connect_bound(lh.DSN, schema)
        try:
            await harness.drop_case_schema(conn, schema, own)
        finally:
            await conn.close()
    t0 = time.monotonic()
    try:
        for prefix in ("set5_post_a", "set5_post_b"):
            asyncio.run(build(prefix))
        print("\n[SET5-POST] two case schemas in %.0f s" % (time.monotonic() - t0))
        yield tuple(schema for schema, _own in built)
    finally:
        for schema, own in built:
            asyncio.run(drop(schema, own))


def _serve(tree, schema, folder, label, asked, freeze):
    """{name: (status, headers, body as text)} of the api of `tree` on `schema`."""
    req, out = (os.path.join(str(folder), "%s-%s.json" % (label, x)) for x in ("req", "out"))
    with open(req, "w", encoding="utf-8") as fh:
        json.dump([r for _n, _s, _w, r in asked], fh)
    env = dict(os.environ, API_SECRET_KEY="set5-post-trial", MATCH_HMAC_SECRET=KEY, PYTHONDONTWRITEBYTECODE="1")
    env.pop("SCR_REPLICA_MODE", None)
    p = subprocess.run([sys.executable, oracle.RUNNER, tree, lh.DSN, schema, req, out, str(freeze)],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=240)
    assert p.returncode == 0, (label, p.stdout[-1500:], p.stderr[-3000:])
    with open(out, encoding="utf-8") as fh:
        got = json.load(fh)
    assert os.path.normcase(os.path.abspath(tree)) in got["main"], got["main"]      # that tree's api, no other
    return {n: (r["status"], [h for h in r["headers"] if h[0] != "content-length"],
                base64.b64decode(r["body"]).decode("utf-8", "replace"))
            for (n, _s, _w, _r), r in zip(asked, got["results"], strict=True)}


def _both(trees, sides, folder, label, asked, freeze):
    with ThreadPoolExecutor(2) as pool:
        a, b = [pool.submit(_serve, tree, schema, folder, "%s-%s" % (label, side), asked, freeze)
                for side, tree, schema in zip("AB", trees, sides)]
        return a.result(), b.result()


def _rows(schema, sql, *args):
    """Rows as JSON objects, ids and times masked as in the answers."""
    return [json.loads(pre.TIMES.sub("T", pre.UUIDS.sub("U", r[0]))) for r in trial._ask(schema, sql, *args)]


def _stored(schema):
    """What the requests left: the games, the series, the evidence rows, the two players."""
    out = {t: _rows(schema, "SELECT to_jsonb(e)::text FROM %s e ORDER BY e.id" % t) for t in TABLES}
    out["matches"] = _rows(schema, "SELECT to_jsonb(m)::text FROM matches m WHERE photon_room_id LIKE 'set5post%'"
                                   " ORDER BY photon_room_id")
    out["ranked_series"] = _rows(schema, "SELECT to_jsonb(s)::text FROM ranked_series s ORDER BY s.created_at")
    out["players"] = _rows(schema, "SELECT to_jsonb(p)::text FROM players p WHERE steam_id = ANY($1::text[])"
                                   " ORDER BY steam_id", [P1, P2])
    return out


# -- the tests -------------------------------------------------------------------------

def test_the_report_has_every_field_that_1411_writes():
    """The names by their digest; against v1.41.1's own source where the clone holds that commit."""
    # written by helpers of their own: AppendEndStats, PeerFreezeStats.ReportFields, NetworkSeatTelemetry
    helpers = set(net.REQUEST_FIELDS) | {"opp_freeze_count", "opp_freeze_focused_count"}
    body = set(report("set5postz_ab12cd39_r8", (5, 3), "2026-12-24T00:00:00Z"))
    assert helpers < body
    written = "\n".join(sorted(body - helpers))
    assert hashlib.sha256(written.encode()).hexdigest() == FIELDS_SHA256, written
    said = subprocess.run(["git", "-C", oracle.WORKTREE, "show", released.RELEASED_1411 + ":plugin/ApiClient.cs"],
                          capture_output=True)
    print("\n[SET5-POST] the source of v1.41.1 is %sin this clone" % ("not " if said.returncode else ""))
    if said.returncode == 0:
        text = said.stdout.decode("utf-8")
        start = text.index('sb.Append($"\\"player1\\":')
        span = text[start:text.index('\\"hmac_signature\\":', start) + 40]
        inner = {"steam_id", "display_name", "cards", "card_offers"}
        assert set(re.findall(r'\\"([a-z0-9_]+)\\":', span)) == (body - helpers) | inner


def test_whole_posts_of_1411_are_answered_as_before_set_5(sides, tmp_path):
    old = ground.old_api()
    print("\n[SET5-POST] the old api is %s" % old)
    trees = (oracle._export(old, str(tmp_path / "old")), oracle.WORKTREE)
    a_side, b_side = sides
    before = [_stored(s) for s in sides]
    assert before[0] == before[1], "the two sides differ before any request"

    freeze = int(time.time())
    asked = main_part(freeze)
    a, b = _both(trees, sides, tmp_path, "main", asked, freeze)
    for name, _status, _word, _r in asked:
        print("[SET5-POST] %-26s old %s, new %s: %s" % (name, a[name][0], b[name][0], pre._still(a[name])[2][:200]))
    # the old side first: what it says is an answer to a whole body
    odd = {n: (a[n][0], a[n][2][:300]) for n, status, word, _r in asked if a[n][0] != status or word not in a[n][2]}
    assert not odd, odd
    assert json.loads(a["report 2"][2])["series_status"] == "completed", a["report 2"][2]
    apart = pre._apart(a, b)
    assert apart == ["seat", "seat again"], pre._where(a, b, apart)
    for n in apart:
        (sa, ha, ta), (sb, hb, tb) = pre._still(a[n]), pre._still(b[n])
        assert (sa, ha, {**json.loads(ta), "takes": ["dll_id"]}) == (sb, hb, json.loads(tb)), pre._where(a, b, [n])

    was, (old_db, new_db) = before[0], [_stored(s) for s in sides]
    assert [len(old_db[t]) for t in TABLES] == [1, 1, 2, 1], {t: len(old_db[t]) for t in TABLES}
    assert len(old_db["matches"]) == 3 and old_db["ranked_series"] != was["ranked_series"]
    # the named fields: the lifetime totals of the player who did not report
    grew = [{p["steam_id"]: tuple((p[t] or 0) - (q[t] or 0) for t in TOTALS)
             for p, q in zip(db["players"], was["players"], strict=True)} for db in (old_db, new_db)]
    print("[SET5-POST] lifetime totals added, old %s, new %s" % tuple(grew))
    reporter = (210, 90, 24, 18)
    assert grew == [{P1: reporter, P2: (0, 0, 0, 0)}, {P1: reporter, P2: (114, 41, 19, 11)}], grew
    for db in (old_db, new_db):
        for p in db["players"]:
            for t in TOTALS:
                del p[t]
    names = [{p["steam_id"]: p.pop("display_name") for p in db["players"]} for db in (old_db, new_db)]
    own = {p["steam_id"]: p["display_name"] for p in was["players"]}
    assert names == [{P1: "Post one", P2: "Post two"}, {P1: "Post one", P2: own[P2]}] and own[P2] != "Post two", names
    unlike = [(t, x, y) for t in old_db for x, y in zip(old_db[t], new_db[t]) if x != y]
    assert not unlike and old_db == new_db, [
        (t, {k: (x.get(k), y.get(k)) for k in set(x) | set(y) if x.get(k) != y.get(k)}) for t, x, y in unlike]

    # the controls: the comparison can go red, and only where it should
    trial._ask(b_side, "UPDATE runtime_settings SET value = '0' WHERE key = 'seat_evidence_accept'")
    trial._ask(b_side, "ALTER TABLE matches ADD COLUMN zz_planted INTEGER NOT NULL DEFAULT 0")
    trial._ask(b_side, "ALTER TABLE matches ALTER COLUMN zz_planted DROP DEFAULT")
    a, b = _both(trees, sides, tmp_path, "control", control_part(freeze), freeze)
    print("[SET5-POST] planted: apart %s, statuses %s" % (pre._apart(a, b), {n: (a[n][0], b[n][0]) for n in a}))
    assert {n: r[0] for n, r in a.items()} == dict.fromkeys(a, 200), a
    assert pre._apart(a, b) == ["report", "seat"], pre._where(a, b, list(a))
    assert b["report"][0] != 200 and b["seat"][0] == 503, (b["report"][0], b["seat"][0])
