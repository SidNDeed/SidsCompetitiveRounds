"""After ANY of the eight migrations of set 5 the api that is live BEFORE set 5
(the ground that set 5 was joined with, set5_ground) answers as it did before the first:
the sentence "a stop after any of the eight is a state that can stand".

TWO case schemas with the same rows. A stays in main's shape. B gets the eight
one after the other. Before the first file and after each of the eight, main's
api is started on each of the two and sent the same requests:

    health    GET  /api/v1/health
    report    POST /api/v1/matches                      a ranked 1v1, another room each time
    stats     GET  /api/v1/players/{id}
    overview  GET  /api/v1/admin/cheat-tab/overview     signed
    flags     GET  /api/v1/admin/flagged-matches        signed, the reviewed ones too
    ffa       GET  /api/v1/ffa/recent

B's answers must equal A's: status, headers, body. A report adds games, gold and
XP, so an answer can not be held against the one before file 1 word for word;
schema A is "before file 1" with the same reports sent. The first round, before
any file, compares the two sides on nothing but the schema build: a red THERE
is a value that moves by itself, not the work of a migration.
Taken out of both sides: uuids, times, the flag list's game_code (a piece of a
uuid), content-length (a time's digits vary).
The reports come seconds apart, which main would flag as too fast a series, with
the seconds in the flag's text. So each round's game is set ten minutes back when
its round is over (_earlier), on both sides; no such flag may then stand.

CONTROLS THAT MUST GO RED, on B after the eighth:
  - a column of flagged_matches renamed: the flag list differs, health does not
  - a NOT NULL column without a default on matches: the report differs

HOW THE ROW GETS MAIN'S API. As test_read_gate_trunk_oracle does it: `git
archive <sha> backend/api` out of the seat's own clone, unpacked under tmp_path,
served by read_gate_oracle_runner.py in a process of its own. No second clone.
The clone holds that commit: it is a parent of the join, and set5_ground finds it.
Below, "main" is this commit.

WHAT THIS DOES NOT PROVE. The runner starts no lifespan, so main's review worker
and its other loops do not run on the prefixes. What they write into the two
altered tables is stood in for by _old_writes: one INSERT each into
seat_evidence_findings and flagged_matches that names only old columns. The bot
is not started. The schema is "the clone's minus the eight", see
test_set5_migrations_trial_pg. Each round starts the api anew: that an api
ALREADY RUNNING goes on through a file, with its open connections and prepared
statements, is not shown here; on the live server that is the case that happens.

    LADDER_TEST_PG_DSN        a throwaway database the role may make schemas in
    BAN_TEST_PSQL / CF_PSQL   the psql client, else PATH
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
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import pytest  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

import ladder_pg_harness as harness  # noqa: E402
import set5_ground as ground  # noqa: E402
import test_read_gate_trunk_oracle as oracle  # noqa: E402
import test_set5_migrations_trial_pg as trial  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

ADMIN = "76561190047600003"                    # made up, as trial.P1 and trial.P2
ADMIN_KEY = "set5-prefix-trial-admin"
NAMES = ("health", "report", "stats", "overview", "flags", "ffa")

# What each mask hides, on both sides alike:
#   UUIDS      WHICH row an id names (ids are random on each side), not whether an id is there
#   TIMES      WHEN, to the last digit; not whether a time is there
#   GAME_CODE  the value of the flag list's field `game_code` alone: the first twelve signs of the row's own
#              match_id (main's flag_evidence.py 291), random like it. Empty or of another form it is not hidden
UUIDS = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
TIMES = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d[0-9.:+Z]*")
GAME_CODE = re.compile(r'("game_code":\s?)"[0-9A-F]{12}"')


# -- the two schemas ---------------------------------------------------------------

@pytest.fixture(scope="module")
def sides():
    """(A, B): two schemas built alike, taken back to main's shape."""
    lh._require_live_pg()
    built = []
    at = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=1)

    async def build(prefix):
        c = harness.CaseSchema(lh.DSN, prefix)
        await c.__aenter__()
        try:
            await lh._build(c)
            await trial._seed(c.schema)
            await _seed_more(c.schema, at)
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
        for prefix in ("set5_pre_a", "set5_pre_b"):
            asyncio.run(build(prefix))
        for schema, _own in built:
            trial._back_to_main(schema)
        print("\n[SET5-PRE] two case schemas in %.0f s" % (time.monotonic() - t0))
        yield tuple(schema for schema, _own in built)
    finally:
        for schema, own in built:
            asyncio.run(drop(schema, own))


async def _seed_more(schema, at):
    """An admin, and one ranked FFA game of the two players."""
    engine = harness.bound_engine(lh.DSN, schema)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            lobby, game = uuid.uuid4(), uuid.uuid4()
            await lh._insert(db, "admin_users", {"steam_id": ADMIN})
            await lh._insert(db, "ffa_lobbies", {"id": lobby, "status": "completed", "created_at": at})
            await lh._insert(db, "ffa_matches", {
                "id": game, "lobby_id": lobby, "photon_room_id": "set5-pre-ffa", "player_count": 2,
                "is_ranked": True, "game_number": 1, "ended_at": at, "created_at": at})
            await db.commit()
    finally:
        await engine.dispose()
    conn = await harness.connect_bound(lh.DSN, schema)
    try:
        for place, steam in enumerate((trial.P1, trial.P2), 1):
            await conn.execute("INSERT INTO ffa_match_players (match_id, player_id, placement, rounds_won, points_total)"
                               " SELECT $1::uuid, id, $2::int, $3::int, 0 FROM players WHERE steam_id = $4",
                               game, place, 5 - place, steam)
    finally:
        await conn.close()


def _old_writes(schema, step):
    """What today's api may write into the two altered tables, by old column names only."""
    trial._ask(schema, "INSERT INTO seat_evidence_findings (domain, scope, dedup_key, rule_id, rules_rev, match_id)"
                       " SELECT 'seat', 'game', $1::text, 'TRIAL', 'trial', id FROM matches"
                       "  WHERE photon_room_id = 'set5-trial'", "prefix-%d" % step)
    # the four at the end have a default in production; in this schema the ORM made them, without one
    trial._ask(schema, "INSERT INTO flagged_matches (id, match_id, player_steam_ids, flag_reason,"
                       " auto_invalidated, restoration_required, discord_evidence_revision, created_at)"
                       " SELECT gen_random_uuid(), id, ARRAY[$1::text], $2::text, false, false, 1, now() FROM matches"
                       "  WHERE photon_room_id = 'set5-trial'", trial.P1, "prefix-%d" % step)


# -- main's api on one schema -----------------------------------------------------

def _signed(action):
    sig = hmac.new(ADMIN_KEY.encode(), ("admin:%s:%s:" % (ADMIN, action)).encode(), hashlib.sha256).hexdigest()
    return "admin_steam_id=%s&hmac_signature=%s" % (ADMIN, sig)


def _requests(step):
    """The six, the report before the reads that show it."""
    head = {"X-Mod-Version": "1.41.0"}
    report = {"player1": {"steam_id": trial.P1, "display_name": "Trial one"},
              "player2": {"steam_id": trial.P2, "display_name": "Trial two"},
              "p1_rounds_won": 5, "p2_rounds_won": 3, "photon_room_id": "set5pre%s_r1" % step, "is_ranked": True,
              "reported_by_steam_id": trial.P1, "match_duration": 300, "local_bullets_fired": 70,
              "local_bullets_hit": 30, "local_blocks_activated": 8, "local_blocks_successful": 6}
    urls = {"health": "/api/v1/health", "report": "/api/v1/matches", "stats": "/api/v1/players/" + trial.P1,
            "overview": "/api/v1/admin/cheat-tab/overview?" + _signed("cheat_tab_overview"),
            "flags": "/api/v1/admin/flagged-matches?include_reviewed=true&" + _signed("list_flagged"),
            "ffa": "/api/v1/ffa/recent?ranked=true"}
    out = []
    for name in NAMES:
        r = {"method": "GET", "url": urls[name], "headers": dict(head)}
        if name == "report":
            r.update(method="POST", headers=dict(head, **{"Content-Type": "application/json"}), body=json.dumps(report))
        out.append(r)
    return out


def _serve(tree, schema, folder, label, step, names, freeze):
    """{name: (status, headers, body as text)} of main's api on `schema`."""
    req, out = (os.path.join(str(folder), "%s-%s-%s.json" % (label, step, x)) for x in ("req", "out"))
    wanted = [r for n, r in zip(NAMES, _requests(step)) if n in names]
    with open(req, "w", encoding="utf-8") as fh:
        json.dump(wanted, fh)
    env = dict(os.environ, API_SECRET_KEY="set5-prefix-trial", ADMIN_HMAC_SECRET=ADMIN_KEY, MATCH_HMAC_SECRET="",
               PYTHONDONTWRITEBYTECODE="1")
    env.pop("SCR_REPLICA_MODE", None)
    p = subprocess.run([sys.executable, oracle.RUNNER, tree, lh.DSN, schema, req, out, str(freeze)],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=240)
    assert p.returncode == 0, (label, step, p.stdout[-1500:], p.stderr[-3000:])
    with open(out, encoding="utf-8") as fh:
        got = json.load(fh)
    assert os.path.normcase(os.path.abspath(tree)) in got["main"], got["main"]      # main's api, not the clone's
    return {n: (r["status"], [h for h in r["headers"] if h[0] != "content-length"],
                base64.b64decode(r["body"]).decode("utf-8", "replace"))
            for n, r in zip([n for n in NAMES if n in names], got["results"])}


def _still(answer):
    status, headers, body = answer
    return status, headers, GAME_CODE.sub(r'\1"G"', TIMES.sub("T", UUIDS.sub("U", body)))


def _both(tree, sides, folder, step, names=NAMES):
    """(A's answers, B's answers), each side served at the same time on one frozen clock."""
    freeze = int(time.time())
    with ThreadPoolExecutor(2) as pool:
        a, b = [pool.submit(_serve, tree, schema, folder, label, step, names, freeze)
                for label, schema in zip("AB", sides)]
        return a.result(), b.result()


def _apart(a, b):
    """The names of the requests that the two sides answer differently."""
    return [n for n in a if _still(a[n]) != _still(b[n])]


def _where(a, b, names):
    """What to read: both statuses, and where the two texts part."""
    out = []
    for n in names:
        (sa, _ha, ta), (sb, _hb, tb) = _still(a[n]), _still(b[n])
        at = next((i for i, (x, y) in enumerate(zip(ta, tb)) if x != y), min(len(ta), len(tb)))
        out.append((n, sa, sb, ta[max(0, at - 80):at + 80], tb[max(0, at - 80):at + 80]))
    return out


def _says_something(answers, step):
    """An empty or refused answer on both sides would be equal and prove nothing."""
    assert {n: a[0] for n, a in answers.items()} == dict.fromkeys(NAMES, 200), {n: a[:1] + a[2:] for n, a in
                                                                               answers.items() if a[0] != 200}
    body = {n: json.loads(a[2]) for n, a in answers.items()}
    assert (body["health"]["status"], body["health"]["database"]) == ("ok", "connected"), body["health"]
    # the seeded flag and one of _old_writes a file; a report may add one of its own
    assert len(body["flags"]["flags"]) >= step + 1, body["flags"]
    assert "suspected_speedhack" not in answers["flags"][2], "_earlier did not keep the too-fast flag away"
    assert body["ffa"]["matches"] and trial.P1 in answers["ffa"][2] and "Trial one" in answers["stats"][2]
    assert body["overview"]


def _games(schema):
    return trial._ask(schema, "SELECT count(*) FROM matches WHERE photon_room_id LIKE 'set5pre%'")[0][0]


def _earlier(schema, step):
    """This round's game ended ten minutes before it did (main.py 11782 to 11834 measures from a series' first game)."""
    moved = trial._ask(schema, "UPDATE matches SET ended_at = ended_at - interval '10 minutes'"
                               " WHERE photon_room_id = $1::text RETURNING id", "set5pre%s_r1" % step)
    assert len(moved) <= 1, moved                # none: the report was not stored, which the round itself says


# -- the test ------------------------------------------------------------------------

def test_todays_api_answers_alike_after_every_prefix_of_the_eight(sides, tmp_path):
    main_sha = ground.old_api()
    print("\n[SET5-PRE] the old api is %s" % main_sha)
    tree = oracle._export(main_sha, str(tmp_path / "main"))
    a_side, b_side = sides
    said, wrong = [], []

    def round_(step, label):
        t0 = time.monotonic()
        a, b = _both(tree, sides, tmp_path, step)
        apart = _apart(a, b)
        said.append("[SET5-PRE] after %s: %s; apart: %s; %.0f s" % (
            label, " ".join("%s %s" % (n, b[n][0]) for n in NAMES), apart or "none", time.monotonic() - t0))
        print("\n" + said[-1])
        _says_something(a, step)
        if apart:
            wrong.append((label, _where(a, b, apart)))
        assert _games(a_side) == step + 1, "the report was not stored on the side in main's shape"
        if _games(b_side) != step + 1:
            wrong.append((label, "the report was not stored"))
        for schema in sides:
            _earlier(schema, step)

    round_(0, "no file")
    assert not wrong, "the two sides differ before any file: a value that moves by itself: %r" % (wrong,)
    for step, name in enumerate(trial.FILES, 1):
        ran = trial._go(b_side, [trial._sql(name)])
        assert trial._wrong(ran, [name]) is None, trial._wrong(ran, [name])
        have = trial._reads(b_side)
        assert have == {f: (trial.AFTER if i < step else trial.BEFORE)[f] for i, f in enumerate(trial.FILES)}
        for schema in sides:
            _old_writes(schema, step)
        round_(step, "file %d, %s" % (step, name))
    assert trial._reads(a_side) == trial.BEFORE, "side A must have stayed in main's shape"

    # the controls: the comparison can go red, and only where it should
    reads = tuple(n for n in NAMES if n != "report")
    trial._ask(b_side, "ALTER TABLE flagged_matches RENAME COLUMN flag_reason TO zz_flag_reason")
    a, b = _both(tree, sides, tmp_path, "plant1", reads)
    planted_flag = _apart(a, b)
    trial._ask(b_side, "ALTER TABLE flagged_matches RENAME COLUMN zz_flag_reason TO flag_reason")
    a, b = _both(tree, sides, tmp_path, "mended", reads)
    mended = _apart(a, b)
    trial._ask(b_side, "ALTER TABLE matches ADD COLUMN zz_planted INTEGER NOT NULL DEFAULT 0")
    trial._ask(b_side, "ALTER TABLE matches ALTER COLUMN zz_planted DROP DEFAULT")
    a, b = _both(tree, sides, tmp_path, "plant2")
    planted_report = _apart(a, b)
    trial._ask(b_side, "ALTER TABLE matches DROP COLUMN zz_planted")
    print("\n[SET5-PRE] planted: a renamed flag column: apart %s; mended: %s; a NOT NULL column on matches: apart %s,"
          " statuses %s and %s" % (planted_flag, mended or "none", planted_report, a["report"][0], b["report"][0]))
    for line in said:
        print(line)

    assert not wrong, wrong
    assert "flags" in planted_flag and "health" not in planted_flag, planted_flag
    assert mended == [], mended
    assert "report" in planted_report and a["report"][0] == 200 != b["report"][0], planted_report
