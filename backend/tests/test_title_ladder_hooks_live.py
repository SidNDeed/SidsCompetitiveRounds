"""The ladder hook, DRIVEN: the three ranked game-reporting paths through their
real handlers, against a real PostgreSQL built from the migrations.

test_title_ladders.py proves from the parse tree that main.py calls the hook
once per ranked game-reporting path, awaited, with the right reference. This
file proves what those calls DO, per site. The unit is the GAME (board row
29, the title ladders build): every ranked game credits each player once,
keyed by that game's own row id, so a 1v1 or 2v2 series of two games credits
two. The bar, from LADDER-HOOK-DESIGN-LITE-V3 sections 3, 4 and 12.5 with the
unit moved from the series to the game:

  H3  one game delivered twice is credited once: 1v1's second delivery meets
      unique_match at the match insert's flush and is answered as already
      recorded, nothing written; 2v2's is the duplicate echo; FFA's is
      refused by the room gate (the replay echo), no second ffa_matches row.
      The after-the-fact 2v2 settlement (admin completion, lead forfeit)
      plays no game and credits nothing, whichever path completed the series.
  H5  a DATABASE fault inside the hook's call -- the real hook runs, then a
      failing statement -- costs the completion nothing. The same completion
      runs twice, clean and faulted, each in a fresh schema: the result,
      ratings, XP, gold and items match, the faulted run holds no credit and
      no ladder change anywhere, and it printed exactly one
      `[LADDER-CREDIT] ... dropped` line. The control removes only the
      savepoint around the call -- the handler's own source, compiled without
      that one `async with` -- and the same fault then loses the whole
      completion (#235/#536).
  H6  what a game wrote reads back through main.app's own GET, on a session
      of its own: +1 on the worn line per game.
  H8  every must-not-count line leaves no credit and no progress change:
      1v1 casual after the downgrade, an anti-cheat-invalidated match, a
      closed bracket room and the abandoned idle series; 2v2 a roster, room
      or partition mismatch and a series that is not active; every 2v2
      settlement (admin completion, lead forfeit, the helper's missing-row,
      completed and unfilled-slot returns -- that slot's NOT NULL relaxed in
      the throwaway schema alone, 053_2v2_schema.sql makes all four NOT NULL
      -- an admin void and a disconnect that is not a clear forfeit); FFA a
      casual lobby, the refusals before the insert (lobby not active, score
      shape, game number), a failed insert and a failed strict skew refund.
      FFA's ghost and grace controls are read per game in the game-keyed test
      below.

Beside the three sites: the FFA game-keyed test (two games of one lobby
credit each rated player per game; a ghost or a graced leaver gets nothing
for the game it did not play), and three of Codex round 2's LOW residual
sentences (design 12.6) made tests, re-read for the game unit: R1 (a fault
in game 1 costs game 1's credit and nothing else; game 2 credits its own),
R3 (the 1v1 credit stands when the rating pass fails or skips, and causes
nothing else) and Q-G (the resent deciding 1v1 report answers 200
"duplicate" with the stored match's id and writes nothing; closed by lane
server-fix-1114).

Every H3 and H8 case also records each call main.py makes to the hook, the
real hook still doing the work (the hook_calls fixture), and asserts it: a
must-not-count line must never REACH the hook (design 4.1), a counted one
reaches it exactly once, with its mode, its reference and every participant,
and the one line that reaches it and is then rolled back -- the failed strict
skew refund -- is told apart from a line that never got there.

THE SCHEMA. Every case builds its own, in a throwaway schema through
ladder_pg_harness: every connection bound to it at connect, a census before
anything is created or dropped. The DDL of every numbered migration but the
ladder catalogue files (331, 365) and the refund (366, a production-census
data migration) is replayed -- statements that create or alter a table, index, function, trigger,
type or sequence, and DO blocks that do; no data statement, no extension, and
nothing that names a session's temporary schema (backfill helpers) -- then the
ORM's create_all makes the tables no migration creates, the mapped tables are
widened to every column the models map, and the DDL is replayed again now that
the tables it alters exist. That second pass may fail only with an
already-exists code or on one of REPLAY_KNOWN, statements on tables none of
the three paths touch; anything else fails the case. Migrations 331 and 365
then run whole, as written, in that order, and the tables and the five-tier
rungs are confirmed. A case that needs a
schema change of its own makes it next, and only then is the build sealed.

There is no defaults fill here, unlike test_title_ladders' ORM-only listing
schema: the replayed tables carry production's own defaults, and a default
given here to a NOT NULL column that production leaves without one would turn
a production NOT NULL failure into a pass. Rows a fixture writes into an
ORM-made table get explicit values for such columns instead (_insert).

The handlers run with MATCH_HMAC_SECRET cleared -- the module's own "no secret
configured" path -- and the Steam session check replaced, as
test_ffa_game_number_anchor.py drives submit_ffa_match; neither is what this
file is about. The one exception is the lead-forfeit test's two signed
live-points posts (the comment above _live_points_sig). Every observation is
made on a connection of its own, never on the session that ran the write.

Live PostgreSQL is REQUIRED, and a missing DSN FAILS, naming the variable --
the gate test_title_ladders.py's live half uses:
    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
    LADDER_TEST_PG_OPTOUT=1   waives the live cases deliberately
"""

import ast
import asyncio
import contextlib
import glob
import hashlib
import hmac
import io
import os
import re
import sys
import time
import types
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import database  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import schemas  # noqa: E402
import title_ladders as tl  # noqa: E402
from test_title_ladders import MAIN_PY, MIGRATION, MIGRATION_365  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402

try:
    import asyncpg as _asyncpg
except ImportError:                                    # pragma: no cover
    _asyncpg = None

DSN_VAR = "LADDER_TEST_PG_DSN"
OPTOUT_VAR = "LADDER_TEST_PG_OPTOUT"
DSN = (os.environ.get(DSN_VAR) or "").replace("postgresql+asyncpg://", "postgresql://")
OPTOUT = os.environ.get(OPTOUT_VAR) == "1"

SQL_DIR = os.path.join(HERE, "..", "sql")
# 442 (VOID-COUNTERS-1) adds title_ladder_credits.delta, which the hook's
# INSERT names, to 331's table: run whole right after 365, never replayed.
MIGRATION_442 = os.path.join(SQL_DIR, "442_void_counters_credit_delta.sql")
HOOK = "record_completed_games"
MODES = ("1v1", "2v2", "ffa")
# Games per completion _complete plays: a 1v1 or 2v2 series of two, one FFA game.
GAMES = {"1v1": 2, "2v2": 2, "ffa": 1}
# Run whole after the replay, never replayed: the ladder catalogue files. 366
# is not run at all -- it refunds a production census and refuses elsewhere.
NOT_REPLAYED = {os.path.basename(MIGRATION), os.path.basename(MIGRATION_365),
                os.path.basename(MIGRATION_442),
                "366_title_refunds_voidshot_kingslayer.sql"}

# Synthetic ids below 76561197960265728, the first individual-account id, so
# none of them can name a real account.
P1, P2, P3, P4 = ("76561190000000401", "76561190000000402",
                  "76561190000000403", "76561190000000404")
BYSTANDER = "76561190000000405"     # wears a rung, plays in nothing
OUTSIDER = "76561190000000406"      # wears nothing, for the roster control

LINES = [ld["line"] for ld in tl.LADDERS]


def _entry_sku(line):
    return tl.rungs_at_tier(line, 1)[0]["sku"]


def _tier2_threshold(line):
    return tl.next_rung(line, 1)["threshold"]


# P1 sits one game below its line's second rung, so a credit that lands
# moves a real rung -- a grant, an ownership row and an auto-equip --
# and not only a counter.
WEAR = {
    P1: (LINES[0], _tier2_threshold(LINES[0]) - 1),
    P2: (LINES[1], 3),
    P3: (LINES[2], 3),
    P4: (LINES[3], 3),
    BYSTANDER: (LINES[0], 5),
}


def _require_live_pg():
    """Fail, not skip: a skipped live case reports exit 0 for coverage that
    did not run."""
    if DSN and _asyncpg is not None:
        return
    if OPTOUT:
        pytest.skip("%s is unset and %s=1: the driven-hook coverage is "
                    "deliberately waived." % (DSN_VAR, OPTOUT_VAR))
    if _asyncpg is None:
        pytest.fail("asyncpg is not installed, so no completion path was driven "
                    "against a real server. Install it, or set %s=1 to waive "
                    "deliberately." % OPTOUT_VAR)
    pytest.fail(
        "%s is unset, so none of the three ranked-game hook sites was driven through "
        "its real handler against migration 331's tables. Point it at a "
        "throwaway database, or set %s=1 to waive the coverage deliberately."
        % (DSN_VAR, OPTOUT_VAR))


def _run(coro):
    return asyncio.run(coro)


# -- the schema ---------------------------------------------------------------

_TOKEN = re.compile(
    r"(?P<line>--[^\n]*)"
    r"|(?P<block>/\*.*?\*/)"
    r"|(?P<str>'(?:[^']|'')*')"
    r"|(?P<ident>\"(?:[^\"]|\"\")*\")"
    r"|(?P<dq0>\$\$.*?\$\$)"
    r"|(?P<dq>\$(?P<tag>[A-Za-z_][A-Za-z0-9_]*)\$.*?\$(?P=tag)\$)"
    r"|(?P<semi>;)",
    re.S)


def _split_sql(sql):
    """Statements, split on the semicolons that end them: not inside a quoted
    string or identifier, a dollar-quoted body or a comment."""
    out, buf, pos = [], [], 0
    for m in _TOKEN.finditer(sql):
        buf.append(sql[pos:m.start()])
        if m.group("line") is not None or m.group("block") is not None:
            buf.append(" ")
        elif m.group("semi") is not None:
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
        else:
            buf.append(m.group(0))
        pos = m.end()
    buf.append(sql[pos:])
    s = "".join(buf).strip()
    if s:
        out.append(s)
    return out


_DDL_HEAD = re.compile(
    r"^(CREATE\s+(?:UNIQUE\s+)?INDEX|DROP\s+INDEX|CREATE\s+TABLE|ALTER\s+TABLE"
    r"|CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION|CREATE\s+(?:OR\s+REPLACE\s+)?TRIGGER"
    r"|DROP\s+TRIGGER|CREATE\s+TYPE|CREATE\s+SEQUENCE)\b", re.I)
_DO_DDL = re.compile(r"\b(ALTER\s+TABLE|CREATE\s+(?:UNIQUE\s+)?INDEX|CREATE\s+TABLE"
                     r"|ADD\s+COLUMN)\b", re.I)

# Codes the second pass answers because the first one (or the ORM) already
# made the object: duplicate table/relation, object, column, schema, function.
_ALREADY = {"42P07", "42710", "42701", "42P06", "42723"}
# The second pass's other failures, each on a table none of the three hook sites
# touches: the card_stats unique indexes (card_stats is made by neither a
# migration's DDL nor the ORM), the bug_reports numbering sequence (made by a
# data statement), and a VALIDATE of a constraint whose ADD sits in a
# statement the replay does not select.
REPLAY_KNOWN = {
    ("001_schema.sql", "42P01"),
    ("013_dedup_poison_and_card_stats_index.sql", "42P01"),
    ("086_bug_report_number.sql", "42P01"),
    ("279_clavar_and_hardening.sql", "42704"),
}


def _ddl_statements():
    out = []
    for path in sorted(glob.glob(os.path.join(SQL_DIR, "*.sql"))):
        name = os.path.basename(path)
        if not re.match(r"^\d{3}_", name) or name in NOT_REPLAYED:
            continue
        for s in _split_sql(io.open(path, encoding="utf-8").read()):
            head = s.lstrip()
            if re.search(r"\bpg_temp\.", s):
                continue
            if _DDL_HEAD.match(head) or (re.match(r"^DO\b", head, re.I)
                                         and _DO_DDL.search(head)):
                s = re.sub(r"\buuid_generate_v4\(\)", "gen_random_uuid()", s)
                s = re.sub(r"\s+CONCURRENTLY\b", "", s, flags=re.I)
                out.append((name, s))
    return out


async def _replay(conn, statements):
    """Run each statement on its own; return (file, sqlstate, message) for
    every one the server refused."""
    failed = []
    for name, s in statements:
        try:
            await conn.execute(s)
        except _asyncpg.PostgresError as e:
            failed.append((name, e.sqlstate, str(e).split("\n")[0][:200]))
    return failed


async def _widen(conn, schema):
    """Every column a model maps, on the table it maps it to: added nullable
    and default-free where the replayed DDL did not make it.

    472 runs whole first. Its one block is refused in the first pass, before the
    ORM's tables stand; the loop below would then add its NOT NULL column in
    another shape, and 472's own last check would rightly refuse that shape in
    the second pass. Production has none of its columns before it."""
    await conn.execute(io.open(os.path.join(SQL_DIR, "472_cheat_modes.sql"), encoding="utf-8").read())
    dialect = postgresql.dialect()
    for table in models.Base.metadata.sorted_tables:
        have = {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            " WHERE table_schema = $1 AND table_name = $2", schema, table.name)}
        for col in table.columns:
            if col.name not in have:
                await conn.execute('ALTER TABLE %s."%s" ADD COLUMN "%s" %s' % (
                    harness.quoted(schema), table.name, col.name,
                    col.type.compile(dialect=dialect)))


async def _build(case, extra_ddl=None):
    """Into case.schema, on case.conn (bound to it): replay, ORM, widen,
    replay, 331, 365 then 442 run and confirmed, the case's own change, sealed."""
    conn, schema = case.conn, case.schema
    statements = _ddl_statements()
    await _replay(conn, statements)      # the ORM's tables are not there yet
    engine = harness.bound_engine(DSN, schema)
    try:
        async with engine.begin() as c:
            await c.run_sync(models.Base.metadata.create_all)
    finally:
        await engine.dispose()
    await _widen(conn, schema)
    second = await _replay(conn, statements)
    unexpected = [f for f in second
                  if f[1] not in _ALREADY and (f[0], f[1]) not in REPLAY_KNOWN]
    assert not unexpected, (
        "the second DDL pass failed on statements outside REPLAY_KNOWN: %r"
        % unexpected[:5])
    await conn.execute(io.open(MIGRATION, encoding="utf-8").read())
    await conn.execute(io.open(MIGRATION_365, encoding="utf-8").read())
    await conn.execute(io.open(MIGRATION_442, encoding="utf-8").read())
    rungs = await conn.fetchval("SELECT count(*) FROM title_ladders")
    items = await conn.fetchval(
        "SELECT count(*) FROM shop_items WHERE sku = ANY($1::text[])", list(tl.ALL_SKUS))
    tables = [await conn.fetchval("SELECT to_regclass($1)::text", t)
              for t in ("title_ladder_credits", "title_ladder_progress")]
    assert rungs == items == len(tl.ALL_SKUS) and None not in tables, (
        "331 and 365 did not land: %d rungs, %d shop rows, tables %r" % (rungs, items, tables))
    delta = await conn.fetchval(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = $1 "
        " AND table_name = 'title_ladder_credits' AND column_name = 'delta'", schema)
    assert delta == 1, (
        "442 did not land: title_ladder_credits.delta stands %d times in %s" % (delta, schema))
    if extra_ddl is not None:
        await extra_ddl(conn, schema)
    await case.seal()


@contextlib.asynccontextmanager
async def _case(extra_ddl=None):
    """A built, sealed case schema and a session factory bound to it.

    The 1v1 podium cache (main._podium_cache, a 60 s process-wide copy) is
    emptied for the case and put back after it: a podium read from another
    case's players answers about a different database, and the series-gold
    "Podium beaten x2" of two runs compared here then depended on which ran
    first (the v1.41.0 beta's refresh reads the case's own podium)."""
    saved = dict(main._podium_cache)
    main._podium_cache.update({"at": 0.0, "ok": False, "ids": [], "map": {}})
    try:
        async with harness.CaseSchema(DSN, "ladder_hooks") as case:
            await _build(case, extra_ddl)
            engine = harness.bound_engine(DSN, case.schema)
            try:
                yield case.schema, async_sessionmaker(engine, expire_on_commit=False)
            finally:
                await engine.dispose()
    finally:
        main._podium_cache.clear()
        main._podium_cache.update(saved)


# -- fixtures -----------------------------------------------------------------

async def _insert(db, table, values):
    """INSERT one row, giving every NOT NULL column that has no default and
    is not in `values` a plain value of its type. Test data for a table the
    ORM made, never a schema change."""
    missing = (await db.execute(text(
        "SELECT column_name, data_type FROM information_schema.columns "
        " WHERE table_schema = current_schema() AND table_name = :t "
        "   AND is_nullable = 'NO' AND column_default IS NULL"), {"t": table})).all()
    row = dict(values)
    for col, dtype in missing:
        if col in row:
            continue
        if dtype.startswith("timestamp") or dtype == "date":
            row[col] = None
        elif dtype == "boolean":
            row[col] = False
        elif dtype in ("integer", "bigint", "smallint", "numeric", "double precision", "real"):
            row[col] = 0
        elif dtype == "uuid":
            row[col] = uuid.uuid4()
        elif dtype in ("json", "jsonb"):
            row[col] = "{}"
        elif dtype == "ARRAY":
            row[col] = []
        else:
            row[col] = "lh"
    cols = sorted(row)
    exprs = []
    for c in cols:
        if row[c] is None:
            exprs.append("NOW()")
        else:
            exprs.append(":" + c)
    params = {c: row[c] for c in cols if row[c] is not None}
    return (await db.execute(text(
        'INSERT INTO "%s" (%s) VALUES (%s) RETURNING *' % (
            table, ", ".join('"%s"' % c for c in cols), ", ".join(exprs))),
        params)).mappings().one()


async def _seed(sm, wear=None, plain=(OUTSIDER,)):
    """The players, created through main.get_or_create_player as a first
    report or registration creates them -- the player row AND its initial
    1v1 rating row, without which submit_match's rating pass has nothing to
    update and skips -- each in `wear` wearing the first rung of a line it
    owns, at a recorded count. Returns {steam: player id}."""
    wear = WEAR if wear is None else wear
    ids = {}
    async with sm() as db:
        for steam in list(wear) + [s for s in plain if s not in wear]:
            ids[steam] = (await main.get_or_create_player(db, steam, "Ladder " + steam[-3:])).id
        for steam, (line, games) in wear.items():
            item = (await db.execute(text("SELECT id FROM shop_items WHERE sku = :s"),
                                     {"s": _entry_sku(line)})).scalar_one()
            await db.execute(text(
                "INSERT INTO player_items (player_id, item_id, purchase_price) "
                "VALUES (:p, :i, 0)"), {"p": ids[steam], "i": item})
            await db.execute(text("UPDATE players SET active_title_id = :i WHERE id = :p"),
                             {"i": item, "p": ids[steam]})
            await db.execute(text(
                "INSERT INTO title_ladder_progress (player_id, line, games, tier) "
                "VALUES (:p, :l, :g, 1)"), {"p": ids[steam], "l": line, "g": games})
        await db.commit()
    return ids


class _NoHeaders(dict):
    def get(self, k, d=None):
        return d


class _FakeRequest:
    """Only what the handlers read off a request once the session check is
    replaced."""
    headers = _NoHeaders()
    client = None
    url = "http://ladder.test/"

    def __init__(self):
        self.state = types.SimpleNamespace()


@pytest.fixture
def opened(monkeypatch):
    """The signature and session checks out of the way (module docstring),
    and an internal key for the admin route. Returns that key."""
    from soft_check_standin import SoftCheckStandIn
    _no_session_check = SoftCheckStandIn()   # admits every caller; records keywords (M3)
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_check_steam_session", _no_session_check)
    key = "ladder-hooks-" + uuid.uuid4().hex
    monkeypatch.setenv("API_SECRET_KEY", key)
    return key


@pytest.fixture
def hook_calls(monkeypatch):
    """Every call main.py makes to the hook, as (mode, reference id, number of
    players), the real hook still doing the work -- so a control can tell
    "never reached the hook" (design 4.1) from "reached it, and the claim
    was rolled back"."""
    real = tl.record_completed_games
    calls = []

    async def _spy(db, player_ids, *, mode, reference_id, rows=None):
        player_ids = list(player_ids)
        calls.append((mode, str(reference_id), len(player_ids)))
        return await real(db, player_ids, mode=mode, reference_id=reference_id, rows=rows)
    monkeypatch.setattr(tl, HOOK, _spy)
    return calls


async def _call(fn, *args, **kwargs):
    """Await one handler call; return (answer, exception, printed lines)."""
    buf = io.StringIO()
    answer = exc = None
    with contextlib.redirect_stdout(buf):
        try:
            answer = await fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 -- the caller asserts on it
            exc = e
    return answer, exc, buf.getvalue().splitlines()


def _dropped(lines, mode):
    return [ln for ln in lines if ln.startswith("[LADDER-CREDIT] %s credit dropped" % mode)]


# -- the three ranked-game hook sites (the 2v2 settlement is unhooked) -------

def _pd(steam):
    return schemas.PlayerMatchData(steam_id=steam, display_name="Ladder " + steam[-3:])


def _report_1v1(room, *, a=P1, b=P2, a_wins=True, ranked=True, duration=300):
    return schemas.MatchReport(
        player1=_pd(a), player2=_pd(b),
        p1_rounds_won=5 if a_wins else 2, p2_rounds_won=2 if a_wins else 5,
        photon_room_id=room, is_ranked=ranked, reported_by_steam_id=a,
        match_duration=duration)


def _report_2v2(sid, room, roster=(P1, P2, P3, P4), *, winner_team=1):
    t1a, t1b, t2a, t2b = roster
    return schemas.TeamMatchReport(
        series_id=str(sid), photon_room_id=room, is_ranked=True,
        t1_rounds_won=5 if winner_team == 1 else 1,
        t2_rounds_won=1 if winner_team == 1 else 5, winner_team=winner_team,
        reported_by_steam_id=t1a, t1a=_pd(t1a), t1b=_pd(t1b), t2a=_pd(t2a), t2b=_pd(t2b))


def _entry(steam, slot, rounds, points, *, left=False, absent=False, gp=None):
    return schemas.FfaPlayerEntry(
        steam_id=steam, slot=slot, rounds_won=rounds, points_total=points,
        left_early=left, absent=absent, game_points_at_leave=gp)


def _report_ffa(lobby, room, entries, winner):
    return schemas.FfaMatchReport(
        lobby_id=str(lobby), photon_room_id=room, winner_steam_id=winner,
        reported_by_steam_id=winner, is_ranked=True, players=entries)


def _ffa_game(members=(P1, P2, P3, P4)):
    """A complete four-seat game won by the first member at the default
    target, everyone present."""
    tallies = [(5, 10), (3, 6), (2, 4), (1, 2)]
    return [_entry(s, i, r, p) for i, (s, (r, p)) in enumerate(zip(members, tallies))]


async def _team_series(sm, ids, room, roster=(P1, P2, P3, P4), status="active"):
    sid = uuid.uuid4()
    async with sm() as db:
        await db.execute(text(
            "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, status, "
            "                         photon_room_id) "
            "VALUES (:i, :a, :b, :c, :d, :st, :r)"),
            {"i": sid, "a": ids[roster[0]], "b": ids[roster[1]], "c": ids[roster[2]],
             "d": ids[roster[3]], "st": status, "r": room})
        await db.commit()
    return sid


async def _ffa_lobby(sm, ids, members=(P1, P2, P3, P4), *, ranked=True,
                     status="active", score_target=None):
    lid = uuid.uuid4()
    async with sm() as db:
        await db.execute(text(
            "INSERT INTO ffa_lobbies (id, status, player_count, member_ids, games_played, "
            "                         created_at, is_ranked) "
            "VALUES (:i, :st, :n, CAST(:m AS uuid[]), 0, NOW() - interval '10 minutes', :rk)"),
            {"i": lid, "st": status, "n": len(members),
             "m": [str(ids[s]) for s in members], "rk": ranked})
        if score_target is not None:
            await db.execute(text("UPDATE ffa_lobbies SET score_target = :t WHERE id = :i"),
                             {"t": score_target, "i": lid})
        await db.commit()
    return lid


async def _submit(sm, fn, *args):
    async with sm() as db:
        return await _call(fn, *args, _FakeRequest(), db)


async def _admin(sm, key, sid, action, winner_team=None):
    async with sm() as db:
        return await _call(main.admin_resolve_team_series, series_id=str(sid),
                           action=action, winner_team=winner_team, x_internal_key=key,
                           admin_steam_id=None, hmac_signature=None, db=db)


async def _team_dc(sm, sid, reporter, dc_player, t1_points, t2_points, room):
    async with sm() as db:
        # A direct call gets no FastAPI resolution: an omitted is_fallback would be
        # its Query(False) default object, which is truthy, and the handler would
        # take the 2v2 fallback deferral. This report is a real one (886bed8 LAND).
        # It names the game token of a series the lead-forfeit test stored one for
        # (_LF_TOKENS; the v1.41.0 beta's rule), and none elsewhere; with
        # MATCH_HMAC_SECRET cleared the token's own signature is not checked.
        return await _call(main.team_series_report_dc, series_id=str(sid),
                           reporter_steam_id=reporter, dc_player_steam_id=dc_player,
                           t1_points_total=t1_points, t2_points_total=t2_points,
                           photon_room_id=room, is_fallback=False,
                           hmac_sig="unsigned", game_token=_LF_TOKENS.get(str(sid)),
                           token_sig="", db=db)


async def _ranked_series_id(sm, ids, a=P1, b=P2):
    async with sm() as db:
        return (await db.execute(text(
            "SELECT id FROM ranked_series WHERE (player1_id = :a AND player2_id = :b) "
            "   OR (player1_id = :b AND player2_id = :a) ORDER BY created_at DESC LIMIT 1"),
            {"a": ids[a], "b": ids[b]})).scalar_one()


async def _complete(mode, sm, ids, key, tag, submit=None):
    """One rated completion of `mode`, through its real handler(s): a 1v1 or
    2v2 series of GAMES[mode] games, or one FFA game. `submit` replaces the
    handler (the no-savepoint control). Returns (the game ids a credit is
    keyed by, one per game that answered one, participants, answers, printed
    lines)."""
    answers, lines = [], []

    def keep(res):
        answers.append(res)
        lines.extend(res[2])
        return res
    if mode == "1v1":
        fn = submit or main.submit_match
        for g in (1, 2):
            keep(await _submit(sm, fn, _report_1v1("ranked_lh%s_00000%d_r%d" % (tag, g, g))))
        return _game_refs(answers), [P1, P2], answers, lines
    if mode == "2v2":
        fn = submit or main.submit_team_match
        sid = await _team_series(sm, ids, "team_lh%s" % tag)
        for g in (1, 2):
            keep(await _submit(sm, fn, _report_2v2(sid, "team_lh%s_00000%d_r%d" % (tag, g, g))))
        return _game_refs(answers), [P1, P2, P3, P4], answers, lines
    fn = submit or main.submit_ffa_match
    lid = await _ffa_lobby(sm, ids)
    keep(await _submit(sm, fn, _report_ffa(lid, "ffa_lh%s_r1" % tag, _ffa_game(), P1)))
    return _game_refs(answers), [P1, P2, P3, P4], answers, lines


def _game_refs(answers):
    """The game id each answered report recorded -- the credit key."""
    return [str(a.match_id) for a, exc, _l in answers if exc is None and a is not None]


# -- observation, on connections of their own ---------------------------------

async def _ladder(conn):
    progress = {(r["steam_id"], r["line"]): (r["games"], r["tier"]) for r in await conn.fetch(
        "SELECT p.steam_id, t.line, t.games, t.tier FROM title_ladder_progress t "
        "  JOIN players p ON p.id = t.player_id")}
    credits = sorted((r["steam_id"], r["reference_id"], r["line"], r["mode"])
                     for r in await conn.fetch(
        "SELECT p.steam_id, c.reference_id, c.line, c.mode FROM title_ladder_credits c "
        "  JOIN players p ON p.id = c.player_id"))
    worn = {r["steam_id"]: r["sku"] for r in await conn.fetch(
        "SELECT p.steam_id, si.sku FROM players p "
        "  LEFT JOIN shop_items si ON si.id = p.active_title_id")}
    rungs = sorted((r["steam_id"], r["sku"]) for r in await conn.fetch(
        "SELECT p.steam_id, si.sku FROM player_items pi "
        "  JOIN players p ON p.id = pi.player_id JOIN shop_items si ON si.id = pi.item_id "
        " WHERE si.sku = ANY($1::text[])", list(tl.ALL_SKUS)))
    return {"progress": progress, "credits": credits, "worn": worn, "rungs": rungs}


def _rounded(rows, places):
    """Rows as tuples, floats rounded to `places`, sorted on a key that puts
    NULL apart from every value -- an unrated player's rating_change is NULL
    beside a rated one's float."""
    out = [tuple(round(v, places) if isinstance(v, float) else v for v in r) for r in rows]
    return sorted(out, key=lambda t: tuple((v is None, 0 if v is None else v) for v in t))


async def _economy(conn):
    """Everything a completion writes that is not ladder state, keyed by
    steam id so two schemas' runs compare."""
    out = {
        "gold": sorted(tuple(r) for r in await conn.fetch(
            "SELECT p.steam_id, g.reason, g.amount FROM gold_transactions g "
            "  JOIN players p ON p.id = g.player_id")),
        "xp": sorted(tuple(r) for r in await conn.fetch(
            "SELECT steam_id, total_xp FROM players")),
        "balances": sorted(tuple(r) for r in await conn.fetch(
            "SELECT steam_id, gold_earned, gold_spent, team_gold_earned, team_xp_earned "
            "  FROM players")),
        "items": sorted(tuple(r) for r in await conn.fetch(
            "SELECT p.steam_id, si.sku FROM player_items pi "
            "  JOIN players p ON p.id = pi.player_id JOIN shop_items si ON si.id = pi.item_id "
            " WHERE NOT (si.sku = ANY($1::text[]))", list(tl.ALL_SKUS))),
        "achievements": await conn.fetchval("SELECT count(*) FROM player_achievements"),
        "rating_history": await conn.fetchval("SELECT count(*) FROM rating_history"),
        "matches": sorted(tuple(r) for r in await conn.fetch(
            "SELECT a.steam_id, b.steam_id, m.p1_rounds_won, m.p2_rounds_won, m.is_ranked, "
            "       m.invalidated_at IS NOT NULL "
            "  FROM matches m JOIN players a ON a.id = m.player1_id "
            "  JOIN players b ON b.id = m.player2_id")),
        "ranked_series": sorted(tuple(r) for r in await conn.fetch(
            "SELECT rs.status, rs.p1_series_wins, rs.p2_series_wins, w.steam_id "
            "  FROM ranked_series rs LEFT JOIN players w ON w.id = rs.winner_id")),
        "team_matches": await conn.fetchval("SELECT count(*) FROM team_matches"),
        "team_series": sorted(tuple(r) for r in await conn.fetch(
            "SELECT status, t1_series_wins, t2_series_wins, winner_team FROM team_series")),
        "ffa_matches": await conn.fetchval("SELECT count(*) FROM ffa_matches"),
        "ffa_match_players": _rounded(await conn.fetch(
            "SELECT p.steam_id, f.placement, f.rating_change, f.xp_gained, f.gold_gained, "
            "       f.absent FROM ffa_match_players f JOIN players p ON p.id = f.player_id"), 6),
        "ffa_lobbies": sorted(tuple(r) for r in await conn.fetch(
            "SELECT status, games_played FROM ffa_lobbies")),
    }
    for table in ("glicko_ratings", "glicko_ratings_2v2", "glicko_ratings_ffa"):
        out[table] = _rounded(await conn.fetch(
            "SELECT p.steam_id, g.rating, g.rating_deviation, g.volatility "
            "  FROM %s g JOIN players p ON p.id = g.player_id" % table), 6)
    return out


async def _look(schema):
    conn = await harness.connect_bound(DSN, schema)
    try:
        return await _ladder(conn), await _economy(conn)
    finally:
        await conn.close()


async def _on_disk(schema):
    """What another connection sees at this moment: the match rows, the
    completed series and the rating_history rows."""
    conn = await harness.connect_bound(DSN, schema)
    try:
        return (await conn.fetchval("SELECT COUNT(*) FROM matches"),
                await conn.fetchval(
                    "SELECT COUNT(*) FROM ranked_series WHERE status = 'completed'"),
                await conn.fetchval("SELECT COUNT(*) FROM rating_history"))
    finally:
        await conn.close()


def _others(snap, steams):
    """A _ladder reading without the rows of `steams`: what a hook writing
    for them must leave alone -- everyone else's progress, credits, worn
    title and rungs."""
    return {"progress": {k: v for k, v in snap["progress"].items() if k[0] not in steams},
            "credits": [c for c in snap["credits"] if c[0] not in steams],
            "worn": {s: v for s, v in snap["worn"].items() if s not in steams},
            "rungs": [r for r in snap["rungs"] if r[0] not in steams]}


async def _get_ladders(schema, steams):
    """GET each player's ladders from main.app, each request on a session of
    its own bound to `schema`. Returns {steam: (status, body)}."""
    engine = harness.bound_engine(DSN, schema)
    session = async_sessionmaker(engine, expire_on_commit=False)

    async def _db():
        async with session() as db:
            yield db
    out = {}
    main.app.dependency_overrides[database.get_db] = _db
    try:
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://ladder.test") as c:
            for steam in steams:
                r = await c.get("/api/v1/players/%s/title-ladders" % steam,
                                headers={"X-Mod-Version": main.MIN_MOD_VERSION_EFFECTIVE})
                out[steam] = (r.status_code, r.json())
    finally:
        main.app.dependency_overrides.pop(database.get_db, None)
        await engine.dispose()
    return out


def _worn_games(body):
    """(active line, games on it) from a GET answer."""
    line = body["active_line"]
    return line, next(ld["games"] for ld in body["ladders"] if ld["line"] == line)


def _plus_n(before, after, steams, n):
    """The progress rows `after` holds, for `steams`, when each moved by
    exactly `n` on its worn line and nothing else moved anywhere."""
    want = dict(before["progress"])
    for s in steams:
        line = WEAR[s][0]
        games, tier = want[(s, line)]
        want[(s, line)] = (games + n, tl.tier_for_games(line, games + n))
    return after["progress"] == want, want


def _plus_one(before, after, steams):
    return _plus_n(before, after, steams, 1)


def _credited(after, ref, mode, steams):
    return [c for c in after["credits"] if c[1] == ref] == sorted(
        (s, ref, WEAR[s][0], mode) for s in steams)


# -- H3 / H6 / H8 per site ----------------------------------------------------

def test_pg_1v1_a_series_of_two_games_credits_two(opened, hook_calls):
    """1v1, H3 + H6, and the brief's series-to-games test: ONE series of TWO
    games credits each player TWO, not one. Game 1 (mid-series) reaches the
    hook for both players keyed by its own match id and credits each +1 --
    P1 across its second rung (granted, owned, worn); game 2 completes the
    series and credits each +1 again under ITS id; both GETs read +2; the
    deciding report sent again meets unique_match at the flush, before the
    hook, and is answered as already recorded with nothing written; the bystander never moves.

    Negative control (recorded in the build notes): main.py's 1v1 call keyed
    by str(series.id) again turns this red -- the second game's claim
    collides with the first and each player reads +1."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            g1 = await _submit(sm, main.submit_match, _report_1v1("ranked_lhA_000001_r1"))
            assert g1[1] is None and g1[0].series_status == "active", g1
            m1 = str(g1[0].match_id)
            assert hook_calls == [("1v1", m1, 2)], ("game 1 did not reach the hook once",
                                                    hook_calls)
            mid, _ = await _look(schema)
            ok, want = _plus_one(seeded, mid, [P1, P2])
            assert ok, ("H3: after game 1, mid-series", mid["progress"], want)
            p1_line = WEAR[P1][0]
            top = tl.rungs_at_tier(p1_line, 2)[0]["sku"]
            assert mid["worn"][P1] == top and (P1, top) in mid["rungs"], (
                "the crossing credit did not grant and equip the second rung",
                mid["worn"][P1], mid["rungs"])
            deciding = _report_1v1("ranked_lhA_000002_r2")
            g2 = await _submit(sm, main.submit_match, deciding)
            assert g2[1] is None and g2[0].series_status == "completed", g2
            m2 = str(g2[0].match_id)
            assert m2 != m1 and hook_calls == [("1v1", m1, 2), ("1v1", m2, 2)], hook_calls
            done, econ = await _look(schema)
            ok, want = _plus_n(seeded, done, [P1, P2], 2)
            assert ok, ("series-to-games: one series of two games must credit two",
                        done["progress"], want)
            assert _credited(done, m1, "1v1", [P1, P2]), done["credits"]
            assert _credited(done, m2, "1v1", [P1, P2]), done["credits"]
            assert len(done["credits"]) == 4, done["credits"]
            rated = {r[0]: r[1] for r in econ["glicko_ratings"]}
            assert econ["rating_history"] == 2 and rated[P1] > rated[P2], (
                "the series' rating pass did not run", econ["rating_history"], rated)
            read = await _get_ladders(schema, [P1, P2])
            for s in (P1, P2):
                status, body = read[s]
                assert status == 200, (s, status)
                assert _worn_games(body) == (WEAR[s][0], WEAR[s][1] + 2), (
                    "H6: the GET after the series", s, _worn_games(body))
            again = await _submit(sm, main.submit_match, deciding)
            assert again[1] is None and again[0].series_status == "duplicate", (
                "H3: the resent deciding report was not answered as recorded", again)
            assert str(again[0].match_id) == m2, ("H3: not the existing match", again[0])
            assert any(ln.startswith("[MATCH] repeated report answered as already recorded")
                       for ln in again[2]), again[2]
            after, econ2 = await _look(schema)
            assert after == done and econ2 == econ, (
                "H3: the resent deciding report wrote something")
            assert len(hook_calls) == 2, (
                "H3: the resent deciding report reached the hook", hook_calls)
            assert not _dropped(g1[2] + g2[2], "1v1")
    _run(_go())


def test_pg_1v1_casual_after_the_downgrade_credits_nothing(opened, hook_calls):
    """1v1, H8: a report claiming ranked, from a room that is not the mod's,
    between players one of whom has ranked disabled, is downgraded to casual
    before the series logic -- two such wins complete nothing and credit
    nothing."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            async with sm() as db:
                await db.execute(text("UPDATE players SET ranked_enabled = FALSE WHERE id = :p"),
                                 {"p": ids[P2]})
                await db.commit()
            seeded, _ = await _look(schema)
            for g in (1, 2):
                res = await _submit(sm, main.submit_match,
                                    _report_1v1("quick_lhB_00000%d_r%d" % (g, g)))
                assert res[1] is None, res
                assert any("downgraded to casual" in ln for ln in res[2]), res[2]
            after, econ = await _look(schema)
            assert after == seeded, "H8: a downgraded casual 1v1 moved the ladder"
            assert hook_calls == [], hook_calls
            assert econ["ranked_series"] == [] and len(econ["matches"]) == 2, econ["matches"]
            assert not any(m[4] for m in econ["matches"]), econ["matches"]
    _run(_go())


async def _credit_deltas(sm, ref):
    """[(steam id, line, delta)] of every ladder credit keyed by `ref`."""
    async with sm() as db:
        rows = (await db.execute(text(
            "SELECT p.steam_id, c.line, c.delta FROM title_ladder_credits c "
            "  JOIN players p ON p.id = c.player_id WHERE c.reference_id = :ref"),
            {"ref": ref})).all()
    return sorted(tuple(r) for r in rows)


async def _h8_world(schema, sm):
    """H8's two reports on a seeded case, and what each left: game 1, valid
    and credited (checked here); then game 2, the pair's second sub-minute
    ranked game, which the anti-cheat marks invalid at its report."""
    await _seed(sm)
    seeded, _ = await _look(schema)
    first = await _submit(sm, main.submit_match,
                          _report_1v1("ranked_lhC_000001_r1", duration=20))
    assert first[1] is None and first[0].series_status == "active", first
    m1 = str(first[0].match_id)
    after1, _ = await _look(schema)
    ok, want = _plus_one(seeded, after1, [P1, P2])
    assert ok, ("the valid first game did not credit", after1["progress"], want)
    assert _credited(after1, m1, "1v1", [P1, P2]), after1["credits"]
    assert await _credit_deltas(sm, m1) == sorted((s, WEAR[s][0], 1) for s in (P1, P2))
    second = await _submit(sm, main.submit_match,
                           _report_1v1("ranked_lhC_000002_r2", duration=20))
    assert second[1] is None and second[0].series_status == "invalidated", second
    after, econ = await _look(schema)
    return {"seeded": seeded, "after1": after1, "after": after, "econ": econ, "m1": m1,
            "deltas": await _credit_deltas(sm, m1)}


def _h8_taken_back(w):
    """[] when game 1's credit was taken back and nothing else moved: each
    player's worn line has its games back at the seeded count and its tier as
    game 1 left it; every other progress row, the credits, the worn titles
    and the rungs are as after game 1; game 1's credits hold delta 0. Else one
    (what, got, wanted) per difference."""
    seeded, after1, after = w["seeded"], w["after1"], w["after"]
    back = dict(after1["progress"])
    for s in (P1, P2):
        key = (s, WEAR[s][0])
        back[key] = (seeded["progress"][key][0], after1["progress"][key][1])
    out = []
    if after["progress"] != back:
        out.append(("progress", after["progress"], back))
    for k in ("credits", "worn", "rungs"):
        if after[k] != after1[k]:
            out.append((k, after[k], after1[k]))
    spent = sorted((s, WEAR[s][0], 0) for s in (P1, P2))
    if w["deltas"] != spent:
        out.append(("deltas", w["deltas"], spent))
    return out


def test_pg_1v1_anticheat_invalidated_match_credits_nothing(opened, hook_calls):
    """1v1, H8, under VOID-COUNTERS-1's rule (part
    B1, as main._void_recount's docstring states it: a voided game counts in
    no stored counter; the count ladders are taken back by the stored delta,
    best run and tier never lowered; the walk never takes a held thing away).
    Game 1 is a valid ranked game at its report and credits each player +1
    through the hook. A second sub-minute ranked game of the pair marks BOTH
    invalid: the second at its own report (the anti-cheat returns before the
    hook, the series never completes) and the first by the retro pass
    (short_duration_pattern_retro). The void's walk (main._void_recount,
    title_ladders.void_recount_ladders) then takes game 1's credit back: each
    player's games are back at the seeded count and game 1's credit rows
    stay, with their delta at 0. The tier, the rung and the worn title game 1
    reached stay as they were. No other row moves; the hook ran once, for
    game 1."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            w = await _h8_world(schema, sm)
            got = _h8_taken_back(w)
            print("H8 differences:", [g[0] for g in got])
            assert got == [], ("H8: the retro void did not take game 1's credit back", got)
            assert sorted(m[5] for m in w["econ"]["matches"]) == [True, True], w["econ"]["matches"]
            assert hook_calls == [("1v1", w["m1"], 2)], hook_calls
            assert not any(s[0] == "completed" for s in w["econ"]["ranked_series"]), w["econ"]
    _run(_go())


def test_pg_1v1_without_the_recount_the_retro_void_keeps_the_credit(opened, hook_calls,
                                                                   monkeypatch):
    """H8's control: the same two reports with main._void_recount made to do
    nothing (submit_match's call after the retro pass then writes nothing).
    The retro pass still marks game 1 invalid, but each player's row stays at
    plus one and game 1's credits keep delta 1: _h8_taken_back names exactly
    the progress rows and the deltas. So the H8 case above is green because
    the recount ran, not by an accident of the build."""
    _require_live_pg()

    async def _no_recount(db, player_ids):
        return {}
    monkeypatch.setattr(main, "_void_recount", _no_recount)

    async def _go():
        async with _case() as (schema, sm):
            w = await _h8_world(schema, sm)
            got = _h8_taken_back(w)
            assert [g[0] for g in got] == ["progress", "deltas"], got
            assert w["after"]["progress"] == w["after1"]["progress"], w["after"]["progress"]
            assert sorted(m[5] for m in w["econ"]["matches"]) == [True, True], w["econ"]["matches"]
            assert hook_calls == [("1v1", w["m1"], 2)], hook_calls
    _run(_go())


def test_pg_1v1_a_threshold_crossed_again_after_the_take_back_grants_nothing(opened,
                                                                           monkeypatch):
    """After H8's take-back P1 sits one game under its tier-2 threshold with
    tier 2 still stored (the recount never lowers a tier). A third, valid
    ranked game of the pair crosses that threshold again. The hook decides a
    grant on the STORED tier (title_ladders.record_completed_games: `earned
    = tier_for_games(line, games)`, `if earned <= tier_before: continue`), so
    the second crossing grants, equips and announces nothing: the hook's
    events for game 1 are P1's one step to tier 2, its events for game 3 are
    none, and every progress row, rung and worn title after game 3 reads as
    after game 1. Game 3's credits are claimed as any valid game's."""
    _require_live_pg()
    real = getattr(tl, HOOK)
    seen = []

    async def _spy(db, player_ids, *, mode, reference_id, rows=None):
        out = await real(db, list(player_ids), mode=mode, reference_id=reference_id, rows=rows)
        seen.append((mode, str(reference_id), out))
        return out
    monkeypatch.setattr(tl, HOOK, _spy)

    async def _go():
        async with _case() as (schema, sm):
            w = await _h8_world(schema, sm)
            assert _h8_taken_back(w) == [], _h8_taken_back(w)
            p1 = (P1, WEAR[P1][0])
            assert w["after"]["progress"][p1] == (WEAR[P1][1], 2), w["after"]["progress"][p1]
            third = await _submit(sm, main.submit_match, _report_1v1("ranked_lhT_000001_r1"))
            assert third[1] is None and third[0].series_status == "active", third
            m3 = str(third[0].match_id)
            after3, _ = await _look(schema)
            return w, m3, after3, await _credit_deltas(sm, m3)

    w, m3, after3, deltas3 = _run(_go())
    assert [(mode, ref) for mode, ref, _o in seen] == [("1v1", w["m1"]), ("1v1", m3)], seen
    assert [(e["line"], e["from_tier"], e["to_tier"]) for e in seen[0][2]] == [
        (WEAR[P1][0], 1, 2)], seen[0][2]
    assert seen[1][2] == [], ("the threshold crossed again granted twice", seen[1][2])
    after1 = w["after1"]
    assert {k: after3[k] for k in ("progress", "worn", "rungs")} == {
        k: after1[k] for k in ("progress", "worn", "rungs")}
    assert _credited(after3, m3, "1v1", [P1, P2]), after3["credits"]
    assert deltas3 == sorted((s, WEAR[s][0], 1) for s in (P1, P2)), deltas3


def test_pg_1v1_closed_bracket_room_credits_nothing(opened, hook_calls):
    """1v1, H8: a report from the room of a bracket match that is already
    completed is refused 409 before anything records."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            await _seed(sm)
            async with sm() as db:
                tour = await _insert(db, "tournaments", {})
                await _insert(db, "tournament_matches", {
                    "tournament_id": tour["id"], "round": 1, "slot_idx": 0,
                    "status": "completed", "photon_room_name": "sct-lhclosed"})
                await db.commit()
            seeded, econ0 = await _look(schema)
            for g in (1, 2):
                res = await _submit(sm, main.submit_match,
                                    _report_1v1("sct-lhclosed_00000%d_r%d" % (g, g)))
                assert getattr(res[1], "status_code", None) == 409, res
            after, econ = await _look(schema)
            assert after == seeded and econ == econ0, (
                "H8: a report from a closed bracket room wrote something")
            assert hook_calls == [], hook_calls
    _run(_go())


def test_pg_1v1_abandoned_idle_series_credits_nothing(opened, hook_calls):
    """1v1, H8: the prune's abandon of a ranked series that never recorded a
    match writes 'abandoned' and applies nothing."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            async with sm() as db:
                row = await _insert(db, "ranked_series", {
                    "player1_id": ids[P1], "player2_id": ids[P2], "status": "active"})
                await db.execute(text(
                    "UPDATE ranked_series SET created_at = NOW() - interval '40 minutes' "
                    " WHERE id = :i"), {"i": row["id"]})
                await db.commit()
            seeded, _ = await _look(schema)
            async with sm() as db:
                changed, exc, _lines = await _call(main._prune_stale_series, db)
            assert exc is None and changed == 1, (changed, exc)
            after, econ = await _look(schema)
            assert econ["ranked_series"] == [("abandoned", 0, 0, None)], econ["ranked_series"]
            assert after == seeded, "H8: the abandon of an idle series moved the ladder"
            assert hook_calls == [], hook_calls
    _run(_go())


def test_pg_2v2_credits_every_game_once_and_reads_back(opened, hook_calls):
    """2v2, H3 + H6 + H8. Game 1 credits all four once, keyed by its own
    team_matches id; a report naming an outsider, one from another room and
    one with the teams split differently are each refused and credit
    nothing; game 2 completes the series and credits all four again under
    its id; the GETs read +2; the deciding report sent again is the
    duplicate echo; a report on the completed series is refused."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            sid = await _team_series(sm, ids, "team_lhD")
            g1 = await _submit(sm, main.submit_team_match,
                               _report_2v2(sid, "team_lhD_000001_r1"))
            assert g1[1] is None and g1[0].series_status == "active", g1
            m1 = str(g1[0].match_id)
            assert hook_calls == [("2v2", m1, 4)], hook_calls
            after1, _ = await _look(schema)
            refused = [
                ("roster", _report_2v2(sid, "team_lhD_000002_r2", (P1, P2, P3, OUTSIDER))),
                ("room", _report_2v2(sid, "team_elsewhere_000002_r2")),
                ("partition", _report_2v2(sid, "team_lhD_000002_r2", (P1, P3, P2, P4))),
            ]
            for label, rep in refused:
                res = await _submit(sm, main.submit_team_match, rep)
                assert getattr(res[1], "status_code", None) in (400, 403), (label, res)
            mid, _ = await _look(schema)
            ok, want = _plus_one(seeded, mid, [P1, P2, P3, P4])
            assert ok, ("H3: after game 1", mid["progress"], want)
            assert mid == after1, "H8: a refused 2v2 report moved the ladder"
            assert hook_calls == [("2v2", m1, 4)], (
                "H8: a refused 2v2 report reached the hook", hook_calls)
            deciding = _report_2v2(sid, "team_lhD_000002_r2")
            g2 = await _submit(sm, main.submit_team_match, deciding)
            assert g2[1] is None and g2[0].series_status == "completed", g2
            m2 = str(g2[0].match_id)
            assert hook_calls == [("2v2", m1, 4), ("2v2", m2, 4)], hook_calls
            done, econ = await _look(schema)
            ok, want = _plus_n(seeded, done, [P1, P2, P3, P4], 2)
            assert ok, ("H3/H6: after the series of two games", done["progress"], want)
            assert _credited(done, m1, "2v2", [P1, P2, P3, P4]), done["credits"]
            assert _credited(done, m2, "2v2", [P1, P2, P3, P4]), done["credits"]
            read = await _get_ladders(schema, [P1, P2, P3, P4])
            for s in (P1, P2, P3, P4):
                assert read[s][0] == 200, (s, read[s][0])
                assert _worn_games(read[s][1]) == (WEAR[s][0], WEAR[s][1] + 2), (
                    "H6", s, _worn_games(read[s][1]))
            again = await _submit(sm, main.submit_team_match, deciding)
            assert again[1] is None and "duplicate" in again[0].message, again
            late = await _submit(sm, main.submit_team_match,
                                 _report_2v2(sid, "team_lhD_000003_r3"))
            assert getattr(late[1], "status_code", None) == 400, late
            after, econ2 = await _look(schema)
            assert after == done and econ2 == econ, (
                "H3/H8: the duplicate or the late report wrote something")
            assert len(hook_calls) == 2, (
                "H3/H8: the duplicate or the late report reached the hook", hook_calls)
    _run(_go())


def test_pg_2v2_settled_admin_completion_credits_nothing(opened, hook_calls):
    """2v2 settlement, H8. The admin completion completes the series and
    rates it, but plays no game: it never reaches the hook and nothing is
    credited; the GETs read the seeded counts; the same completion asked
    again is the route's noop, the helper called again on the completed
    series returns before anything, and a report on the series the helper
    completed is refused -- none of them credits."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            sid = await _team_series(sm, ids, "team_lhE")
            res = await _admin(sm, opened, sid, "complete", 1)
            assert res[1] is None and res[0]["status"] == "completed", res
            assert hook_calls == [], hook_calls
            done, econ = await _look(schema)
            assert done == seeded, ("H8: the admin completion moved the ladder",
                                    done["progress"])
            assert econ["glicko_ratings_2v2"], "the admin completion rated nobody"
            read = await _get_ladders(schema, [P1, P2, P3, P4])
            for s in (P1, P2, P3, P4):
                assert _worn_games(read[s][1]) == (WEAR[s][0], WEAR[s][1]), (
                    "H6", s, read[s])
            noop = await _admin(sm, opened, sid, "complete", 1)
            assert noop[1] is None and noop[0]["status"] == "noop", noop
            async with sm() as db:
                direct = await _call(main._complete_team_series_with_ratings, db, sid, 1,
                                     "ladder-hooks-probe")
                await db.commit()
            assert direct[1] is None and direct[0] == {}, direct
            late = await _submit(sm, main.submit_team_match,
                                 _report_2v2(sid, "team_lhE_000001_r1"))
            assert getattr(late[1], "status_code", None) == 400, late
            after, econ2 = await _look(schema)
            assert after == done and econ2 == econ, (
                "H3/H8: a repeat of the settled completion wrote something")
            assert hook_calls == [], (
                "H3/H8: a repeat of the settled completion reached the hook", hook_calls)
    _run(_go())


# The per-game record a 2v2 lead forfeit is settled from. Since the lead-forfeit
# hotfix (migrations 348, 351 and 352), team_series_report_dc settles a lead
# forfeit from team_series_games -- the record update_team_live_points writes
# during play -- and never from the DC report's own point snapshot: the
# abandoned game counts as played only when the posts that count for it show a
# pair of two points or more from a seat of EACH team, and in any game but the
# first of the original sitting only the posts that named exactly that game and
# sitting count (_team_game_crossed_two). A report on a series with no such
# record parks the series as dc_incomplete for an admin, by design.
# The lead-forfeit test therefore writes that record the way a client does: one
# attested post naming game 2 of the stored sitting from a seat of each team.
# Those two posts are signed, so for them alone the secret is set and the seat
# gate answers unbound, as the hotfix's own tests post; every other handler
# call in this file runs with MATCH_HMAC_SECRET cleared (module docstring).
_LIVE_POINTS_SECRET = "ladder-hooks-live-points"


def _live_points_sig(sid, reporter, t1, t2, game, room):
    msg = "team-live-points-game:%s:%s:%s:%s:%s:%s" % (sid, reporter, t1, t2, game, room)
    return hmac.new(_LIVE_POINTS_SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()


async def _unbound_seat(request, steam_id, db):
    return main.SEAT_UNBOUND


# THE GAME TOKEN (the v1.41.0 beta). A crossing is read only from the posts
# that carried the physical game's token, counted from the series' own first
# game (team_series.first_game_nonce, migration 359). The lead-forfeit series
# stores the beta lab's origin (test_team_series_report_dc.LAB_FIRST), each
# post carries game 2's token signed as the client signs it, and the DC report
# names the same token, so the three runs differ only in which seats posted.
LAB_FIRST = "5eed1ab00f1e2d3c"
_LF_TOKENS = {}


async def _lead_forfeit_series(monkeypatch, sm, ids, posters):
    """Team 1 wins game 1 of a team_lhF series through submit_team_match; then
    each seat in `posters` posts the pair 1-1 for game 2 of the stored sitting,
    naming it (attested) and carrying its token. Returns the series id."""
    sid = await _team_series(sm, ids, "team_lhF")
    g1 = await _submit(sm, main.submit_team_match,
                       _report_2v2(sid, "team_lhF_000001_r1"))
    assert g1[1] is None and g1[0].series_status == "active", g1
    async with sm() as db:
        row = (await db.execute(text(
            "SELECT t1_series_wins, t2_series_wins, photon_room_id FROM team_series "
            " WHERE id = :i"), {"i": sid})).first()
        await db.execute(text("UPDATE team_series SET first_game_nonce = :n WHERE id = :i"),
                         {"n": LAB_FIRST, "i": sid})
        await db.commit()
    ordinal = main._team_game_identity(row[0], row[1], row[2])[0]
    assert ordinal == 2, row
    wire = "%s:%d:%d" % (main._team_game_chain_nonce(LAB_FIRST, ordinal, ordinal),
                         ordinal, ordinal)
    _LF_TOKENS[str(sid)] = wire
    if posters:
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", _LIVE_POINTS_SECRET)
        monkeypatch.setattr(main, "_seat_gate_for_live_points", _unbound_seat)
        for reporter in posters:
            token_sig = main._team_game_token_mac(
                "team-live-points-token:%s:%s:1:1:2:team_lhF:%s" % (sid, reporter, wire))
            async with sm() as db:
                post = await _call(main.update_team_live_points, series_id=str(sid),
                                   request=None, t1_points=1, t2_points=1,
                                   reporter_steam_id=reporter,
                                   sig=_live_points_sig(str(sid), reporter, 1, 1, 2,
                                                        "team_lhF"),
                                   game_number=2, photon_room_id="team_lhF",
                                   game_token=wire, token_sig=token_sig, db=db)
            assert post[1] is None and post[0]["status"] == "ok", post
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    return sid


def test_pg_2v2_settled_lead_forfeit_credits_only_the_game_played(opened, hook_calls,
                                                                  monkeypatch):
    """2v2 settlement through the helper's other caller: team 1 wins game 1
    through submit_team_match -- one credit per player, keyed by that game --
    then a team-2 disconnect in game 2 whose per-game record shows the pair
    from a seat of each team is a lead forfeit and completes the series
    through the helper, which plays no game and credits nothing more; the
    same report again is ignored. Two controls come first, the same steps
    each on a schema of its own: with no per-game record, and with team 1's
    post alone, the same report parks the series as dc_incomplete and the
    ladder holds game 1's credit alone (the comment above
    _live_points_sig)."""
    _require_live_pg()

    async def _control(posters):
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            sid = await _lead_forfeit_series(monkeypatch, sm, ids, posters)
            game1, _ = await _look(schema)
            calls = list(hook_calls)
            dc = await _team_dc(sm, sid, P1, P3, 2, 1, "team_lhF_000002_r2")
            assert dc[1] is None and dc[0]["status"] == "dc_incomplete", (posters, dc)
            assert hook_calls == calls and [c[0] for c in calls] == ["2v2"], (
                posters, hook_calls)
            after, _ = await _look(schema)
            ok, want = _plus_one(seeded, after, [P1, P2, P3, P4])
            assert ok and after == game1, ("the parked DC moved the ladder", posters,
                                           after["progress"], want)
            del hook_calls[:]

    async def _go():
        await _control(())
        await _control((P1,))
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            sid = await _lead_forfeit_series(monkeypatch, sm, ids, (P1, P3))
            assert [(c[0], c[2]) for c in hook_calls] == [("2v2", 4)], hook_calls
            m1 = hook_calls[0][1]
            dc = await _team_dc(sm, sid, P1, P3, 2, 1, "team_lhF_000002_r2")
            assert dc[1] is None and dc[0].get("reason") == "dc_leadforfeit", dc
            assert len(hook_calls) == 1, ("the lead forfeit reached the hook", hook_calls)
            done, econ = await _look(schema)
            ok, want = _plus_one(seeded, done, [P1, P2, P3, P4])
            assert ok, ("H8: the lead forfeit credited more than game 1",
                        done["progress"], want)
            assert _credited(done, m1, "2v2", [P1, P2, P3, P4]), done["credits"]
            assert len(done["credits"]) == 4, done["credits"]
            assert [s[0] for s in econ["team_series"]] == ["completed"], econ["team_series"]
            again = await _team_dc(sm, sid, P1, P3, 2, 1, "team_lhF_000002_r2")
            assert again[1] is None and again[0].get("ignored") is True, again
            after, econ2 = await _look(schema)
            assert after == done and econ2 == econ, "H3: the repeated DC report wrote something"
            assert len(hook_calls) == 1, hook_calls
    _run(_go())


def test_pg_2v2_settled_returns_void_and_unclear_forfeit_credit_nothing(opened, hook_calls):
    """2v2-settled, H8: the helper on a series id with no row returns before
    anything; an admin void cancels with no result; a disconnect in a level
    series with no points is not a clear forfeit and parks the series for an
    admin. None of them credits."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            async with sm() as db:
                missing = await _call(main._complete_team_series_with_ratings, db,
                                      uuid.uuid4(), 1, "ladder-hooks-probe")
                await db.commit()
            assert missing[1] is None and missing[0] == {}, missing
            void_sid = await _team_series(sm, ids, "team_lhG")
            void = await _admin(sm, opened, void_sid, "void")
            assert void[1] is None and void[0]["status"] == "voided", void
            dc_sid = await _team_series(sm, ids, "team_lhH")
            dc = await _team_dc(sm, dc_sid, P1, P3, 0, 0, "team_lhH_000001_r1")
            assert dc[1] is None and dc[0]["status"] == "dc_incomplete", dc
            after, econ = await _look(schema)
            assert after == seeded, "H8: a settlement return, void or unclear DC moved the ladder"
            assert hook_calls == [], hook_calls
            assert sorted(s[0] for s in econ["team_series"]) == ["cancelled", "dc_incomplete"], (
                econ["team_series"])
    _run(_go())


async def _relax_t2b(conn, schema):
    await conn.execute("ALTER TABLE %s.team_series ALTER COLUMN t2b_id DROP NOT NULL"
                       % harness.quoted(schema))


def test_pg_2v2_settled_unfilled_slot_credits_nothing(opened, hook_calls):
    """2v2-settled, H8: the helper's unfilled-slot return. Unreachable on the
    real schema -- all four slot columns are NOT NULL (053_2v2_schema.sql) --
    so this case's schema, and only this case's, relaxes one of them: the
    series completes with no ratings and nothing is credited."""
    _require_live_pg()

    async def _go():
        async with _case(extra_ddl=_relax_t2b) as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            sid = uuid.uuid4()
            async with sm() as db:
                await db.execute(text(
                    "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, status, "
                    "                         photon_room_id) "
                    "VALUES (:i, :a, :b, :c, NULL, 'active', 'team_lhI')"),
                    {"i": sid, "a": ids[P1], "b": ids[P2], "c": ids[P3]})
                await db.commit()
            async with sm() as db:
                res = await _call(main._complete_team_series_with_ratings, db, sid, 1,
                                  "ladder-hooks-probe")
                await db.commit()
            assert res[1] is None and res[0] == {}, res
            after, econ = await _look(schema)
            assert econ["team_series"] == [("completed", 0, 0, 1)], econ["team_series"]
            assert econ["glicko_ratings_2v2"] == [], econ["glicko_ratings_2v2"]
            assert after == seeded, "H8: the unfilled-slot return moved the ladder"
            assert hook_calls == [], hook_calls
    _run(_go())


def test_pg_either_2v2_path_after_the_other_adds_nothing(opened, hook_calls):
    """2v2, H3 across the two paths: a series completed by its two reported
    games credits each player once per game and is then the admin route's
    noop; a series completed by the admin route credits nothing and refuses
    the report. Two series, two games played, eight credits."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            by_reports = await _team_series(sm, ids, "team_lhJ")
            games = []
            for g in (1, 2):
                res = await _submit(sm, main.submit_team_match,
                                    _report_2v2(by_reports, "team_lhJ_00000%d_r%d" % (g, g)))
                assert res[1] is None, res
                games.append(str(res[0].match_id))
            noop = await _admin(sm, opened, by_reports, "complete", 1)
            assert noop[0]["status"] == "noop", noop
            by_admin = await _team_series(sm, ids, "team_lhK")
            res = await _admin(sm, opened, by_admin, "complete", 1)
            assert res[0]["status"] == "completed", res
            late = await _submit(sm, main.submit_team_match,
                                 _report_2v2(by_admin, "team_lhK_000001_r1"))
            assert getattr(late[1], "status_code", None) == 400, late
            after, _ = await _look(schema)
            four = [P1, P2, P3, P4]
            for m in games:
                assert _credited(after, m, "2v2", four), after["credits"]
            assert len(after["credits"]) == 8, after["credits"]
            assert hook_calls == [("2v2", m, 4) for m in games], hook_calls
            for s in four:
                line, games = WEAR[s]
                assert after["progress"][(s, line)][0] == games + 2, (s, after["progress"])
    _run(_go())


def test_pg_ffa_credits_once_per_game_and_reads_back(opened, hook_calls):
    """FFA, H3 + H6. The game credits every rated member once, keyed by the
    GAME's ffa_matches id; the GETs read +1; the same report again is
    refused by the room gate -- the replay echo -- with no second
    ffa_matches row and nothing else written."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            lid = await _ffa_lobby(sm, ids)
            report = _report_ffa(lid, "ffa_lhL_r1", _ffa_game(), P1)
            res = await _submit(sm, main.submit_ffa_match, report)
            assert res[1] is None, res
            m1 = str(res[0].match_id)
            assert hook_calls == [("ffa", m1, 4)], hook_calls
            done, econ = await _look(schema)
            ok, want = _plus_one(seeded, done, [P1, P2, P3, P4])
            assert ok, ("H3/H6: after the game", done["progress"], want)
            assert _credited(done, m1, "ffa", [P1, P2, P3, P4]), done["credits"]
            read = await _get_ladders(schema, [P1, P2, P3, P4])
            for s in (P1, P2, P3, P4):
                assert _worn_games(read[s][1]) == (WEAR[s][0], WEAR[s][1] + 1), (
                    "H6", s, read[s])
            again = await _submit(sm, main.submit_ffa_match, report)
            assert again[1] is None and again[0].match_id == res[0].match_id, (
                "H3: the resend was not the replay echo of the recorded game", again)
            after, econ2 = await _look(schema)
            assert econ2["ffa_matches"] == 1 and after == done and econ2 == econ, (
                "H3: the resend wrote something")
            assert hook_calls == [("ffa", m1, 4)], (
                "H3: the replay echo reached the hook", hook_calls)
    _run(_go())


def test_pg_ffa_casual_and_refused_reports_credit_nothing(opened, hook_calls):
    """FFA, H8: a casual lobby's game records and credits nothing; a report
    to a lobby that is not active, one whose winner does not hold a complete
    game's rounds, and one naming the wrong game number are each refused
    before the insert and credit nothing."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            casual = await _ffa_lobby(sm, ids, ranked=False)
            res = await _submit(sm, main.submit_ffa_match,
                                _report_ffa(casual, "ffa_lhM_r1", _ffa_game(), P1))
            assert res[1] is None, res
            closed = await _ffa_lobby(sm, ids, status="completed")
            short = await _ffa_lobby(sm, ids)
            short_game = _ffa_game()
            short_game[0] = _entry(P1, 0, 4, 8)
            numbered = await _ffa_lobby(sm, ids)
            for label, rep in (
                    ("not active", _report_ffa(closed, "ffa_lhN_r1", _ffa_game(), P1)),
                    ("score shape", _report_ffa(short, "ffa_lhO_r1", short_game, P1)),
                    ("game number", _report_ffa(numbered, "ffa_lhP_r3", _ffa_game(), P1))):
                refused = await _submit(sm, main.submit_ffa_match, rep)
                assert refused[1] is not None and refused[1].status_code >= 400, (label, refused)
            after, econ = await _look(schema)
            assert after == seeded, "H8: a casual or refused FFA report moved the ladder"
            assert hook_calls == [], hook_calls
            assert econ["ffa_matches"] == 1, econ["ffa_matches"]
    _run(_go())


_FAILING_INSERT = """
CREATE FUNCTION {schema}.ladder_hooks_refuse_ffa_insert() RETURNS trigger
LANGUAGE plpgsql AS $f$
BEGIN
    RAISE EXCEPTION 'ladder hooks: ffa_matches insert refused' USING ERRCODE = '{code}';
END $f$;
CREATE TRIGGER ladder_hooks_refuse_ffa_insert BEFORE INSERT ON {schema}.ffa_matches
    FOR EACH ROW EXECUTE FUNCTION {schema}.ladder_hooks_refuse_ffa_insert();
"""


@pytest.mark.parametrize("code,status", [("23505", 500), ("P0001", 503)])
def test_pg_ffa_failed_insert_credits_nothing(opened, hook_calls, code, status):
    """FFA, H8: the ffa_matches insert failing -- as a constraint violation
    (the IntegrityError branch) or as any other database error -- rolls the
    report back and answers the refusal; nothing is credited. The failure
    is a trigger this case's schema alone carries."""
    _require_live_pg()

    async def _refuse(conn, schema):
        await conn.execute(_FAILING_INSERT.format(schema=harness.quoted(schema), code=code))

    async def _go():
        async with _case(extra_ddl=_refuse) as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            lid = await _ffa_lobby(sm, ids)
            res = await _submit(sm, main.submit_ffa_match,
                                _report_ffa(lid, "ffa_lhQ_r1", _ffa_game(), P1))
            assert getattr(res[1], "status_code", None) == status, res
            after, econ = await _look(schema)
            assert after == seeded and econ["ffa_matches"] == 0, (
                "H8: a failed FFA insert moved the ladder")
            assert hook_calls == [], hook_calls
    _run(_go())


def test_pg_ffa_failed_skew_refund_takes_the_credit_back(opened, monkeypatch, hook_calls):
    """FFA, H8: a game played to the module default in a lobby that froze
    another target settles with a strict refund of that game's wagers, AFTER
    the hook has run; when the refund fails the refusal propagates, nothing
    commits, and the credit the hook claimed goes with it. The hook WAS
    reached -- once, for the four -- so the empty ladder is the rollback's
    doing, not a path that never got there."""
    _require_live_pg()
    calls = []

    async def _refund_fails(db, lobby_id, game_number, *a, **k):
        calls.append(game_number)
        raise RuntimeError("ladder hooks: strict refund refused")
    monkeypatch.setattr(main, "_refund_ffa_game_bets_strict", _refund_fails)

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            lid = await _ffa_lobby(sm, ids, score_target=7)
            res = await _submit(sm, main.submit_ffa_match,
                                _report_ffa(lid, "ffa_lhR_r1", _ffa_game(), P1))
            assert getattr(res[1], "status_code", None) == 503, res
            assert calls == [1], calls
            assert [(m, n) for m, _r, n in hook_calls] == [("ffa", 4)], hook_calls
            after, econ = await _look(schema)
            assert after == seeded and econ["ffa_matches"] == 0, (
                "H8: a rolled-back FFA settlement kept its credit")
    _run(_go())


# -- FFA: one credit per GAME (board row 29) ----------------------------------

# W, R and G each wear the first rung of a line at a recorded count; V and X
# wear nothing. X is the second lobby's third seat: a lobby forms at
# FFA_MIN_PLAYERS (three), so the new rated lobby with W and V is played
# three-handed.
W, V, R, G, X = ("76561190000000411", "76561190000000412", "76561190000000413",
                 "76561190000000414", "76561190000000415")
SITTING_WEAR = {W: (LINES[0], 3), R: (LINES[1], 3), G: (LINES[2], 3)}
NAME = {W: "W", V: "V", R: "R", G: "G", X: "X"}


def _sitting_game_1(lobby):
    """Game 1 of the lobby: W wins and V plays it out; R leaves with six
    field points on the board, late enough to be rated; G leaves at one,
    inside the helper-derived full-points grace, and is unrated."""
    return _report_ffa(lobby, "ffa_lhS_r1", [
        _entry(W, 0, 5, 10), _entry(V, 1, 3, 6),
        _entry(R, 2, 2, 4, left=True, gp=6),
        _entry(G, 3, 0, 0, left=True, gp=1)], W)


def _sitting_game_2(lobby):
    """Game 2, in a new room: W and V play; R and G ride the frozen roster
    as ghosts (left early, absent, nothing on the board)."""
    return _report_ffa(lobby, "ffa_lhT_r2", [
        _entry(W, 0, 5, 10), _entry(V, 1, 3, 6),
        _entry(R, 2, 0, 0, left=True, absent=True),
        _entry(G, 3, 0, 0, left=True, absent=True)], W)


async def _per_game(schema, lobbies):
    """What stays per game: each lobby's ffa_matches ids in game order, the
    FFA games each player has been rated in, and the ffa_placement gold rows
    as {reference id: sorted steam ids}."""
    conn = await harness.connect_bound(DSN, schema)
    try:
        matches = {}
        for lobby in lobbies:
            matches[str(lobby)] = [str(r["id"]) for r in await conn.fetch(
                "SELECT id FROM ffa_matches WHERE lobby_id = $1 ORDER BY game_number", lobby)]
        played = {r["steam_id"]: r["games_played"] for r in await conn.fetch(
            "SELECT p.steam_id, g.games_played FROM glicko_ratings_ffa g "
            "  JOIN players p ON p.id = g.player_id WHERE g.games_played > 0")}
        placed = {}
        for r in await conn.fetch(
                "SELECT g.reference_id, p.steam_id FROM gold_transactions g "
                "  JOIN players p ON p.id = g.player_id WHERE g.reason = 'ffa_placement'"):
            placed.setdefault(r["reference_id"], []).append(r["steam_id"])
        return matches, played, {k: sorted(v) for k, v in placed.items()}
    finally:
        await conn.close()


def _sitting_problems(when, look, got, games, refs):
    """Every way the ladder disagrees with `games` (worn-line count per
    wearer) and `refs` (credit references per player), as sentences."""
    out = []
    for s, (line, _start) in sorted(SITTING_WEAR.items()):
        have = look["progress"].get((s, line), (None, None))[0]
        if have != games[s]:
            out.append("%s: %s's worn line holds %s games, want %s"
                       % (when, NAME[s], have, games[s]))
        status, body = got[s]
        read = _worn_games(body) if status == 200 else ("HTTP", status)
        if read != (line, games[s]):
            out.append("%s: the GET reads %s's worn line as %r, want %r"
                       % (when, NAME[s], read, (line, games[s])))
    for s in sorted(refs):
        have = sorted(c[1] for c in look["credits"] if c[0] == s)
        if have != sorted(refs[s]):
            out.append("%s: %s holds %d credit(s) %r, want %r"
                       % (when, NAME[s], len(have), have, sorted(refs[s])))
    return out


def test_pg_ffa_credit_is_keyed_by_the_game(opened, hook_calls):
    """FFA per game (board row 29; the steps of design V3 section 12.3 with
    the unit moved from the lobby to the game).

    One rated lobby L, two games. Game 1 rates W, V and R -- R left late --
    and not G, who left inside the grace; game 2, in a new room, rates W and
    V while R and G ride as ghosts. Every write is per game: two ffa_matches
    rows, one FFA game per rated player per game (W and V twice, R once, G
    never), one ffa_placement gold row per rated player per game referencing
    THAT game's match id -- and now the ladder too: after game 1, W and R
    each hold one credit keyed by game 1's id and read +1 through the GET;
    after game 2, W holds a second keyed by game 2's id and reads +2, R --
    a ghost in game 2 -- still one, G none. V and X wear nothing and are still
    CLAIMED for every game they are rated in (round 3: every participant of
    every ranked game), so a replay worn with a ladder would change nothing. Game 2 sent again is the replay
    echo and moves nothing. A new lobby gives W the next +1.

    The hook is reached by both games of L -- three players, then two. The
    mutation control, main.py's FFA call keyed by str(lobby_uuid) again (the
    series-unit build), must turn this red: the checks are collected and
    reported together, so the red run names W's single credit and the GET's
    +1 rather than stopping at the first difference."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm, SITTING_WEAR, plain=(V, X))
            seeded, _ = await _look(schema)
            start = {s: seeded["progress"][(s, line)][0]
                     for s, (line, _g) in SITTING_WEAR.items()}
            lobby = await _ffa_lobby(sm, ids, members=(W, V, R, G))
            L = str(lobby)
            problems = []

            # Game 1.
            g1 = await _submit(sm, main.submit_ffa_match, _sitting_game_1(lobby))
            assert g1[1] is None, g1
            assert any(ln.startswith("[FFA] early-leave grace for %s" % G) for ln in g1[2]), (
                "G's leave did not take the grace", g1[2])
            m1 = str(g1[0].match_id)
            matches, played, placed = await _per_game(schema, [lobby])
            assert matches == {L: [m1]}, ("game 1", matches)
            assert played == {W: 1, V: 1, R: 1}, ("game 1: FFA games", played)
            assert placed == {m1: sorted([W, V, R])}, ("game 1: placement gold", placed)
            assert hook_calls == [("ffa", m1, 3)], hook_calls
            after1, _ = await _look(schema)
            got1 = await _get_ladders(schema, [W, R, G])
            once = {W: start[W] + 1, R: start[R] + 1, G: start[G]}
            problems += _sitting_problems("after game 1", after1, got1, once,
                                          {W: [m1], V: [m1], R: [m1], G: []})

            # Game 2.
            game_2 = _sitting_game_2(lobby)
            g2 = await _submit(sm, main.submit_ffa_match, game_2)
            assert g2[1] is None, g2
            m2 = str(g2[0].match_id)
            assert m2 != m1, (m1, m2)
            matches, played, placed = await _per_game(schema, [lobby])
            assert matches == {L: [m1, m2]}, ("game 2", matches)
            assert played == {W: 2, V: 2, R: 1}, ("game 2: FFA games", played)
            assert placed == {m1: sorted([W, V, R]), m2: sorted([W, V])}, (
                "game 2: placement gold", placed)
            assert [(m, n) for m, _r, n in hook_calls] == [("ffa", 3), ("ffa", 2)], hook_calls
            after2, econ2 = await _look(schema)
            got2 = await _get_ladders(schema, [W, R, G])
            twice = {W: start[W] + 2, R: start[R] + 1, G: start[G]}
            problems += _sitting_problems("after game 2", after2, got2, twice,
                                          {W: [m1, m2], V: [m1, m2], R: [m1], G: []})
            by_lobby = sorted(NAME[c[0]] for c in after2["credits"] if c[1] == L)
            if by_lobby:
                problems.append("after game 2: %d credit(s) keyed by the lobby, not a "
                                "game: %r" % (len(by_lobby), by_lobby))
            keys = [r for _m, r, _n in hook_calls]
            if keys != [m1, m2]:
                problems.append("the hook was called with %r, not the games %r"
                                % (keys, [m1, m2]))

            # Game 2 sent again is the replay echo.
            again = await _submit(sm, main.submit_ffa_match, game_2)
            assert again[1] is None and str(again[0].match_id) == m2, (
                "the resend was not the replay echo of game 2", again)
            after3, econ3 = await _look(schema)
            matches3, _played, _placed = await _per_game(schema, [lobby])
            assert matches3 == {L: [m1, m2]}, ("a third ffa_matches row", matches3)
            assert after3 == after2 and econ3 == econ2, "the replay echo moved something"
            assert len(hook_calls) == 2, ("the replay echo reached the hook", hook_calls)

            assert not problems, ("the games did not count once each:\n  "
                                  + "\n  ".join(problems))

            # The lobby ends; a new lobby's game is one more game.
            async with sm() as db:
                await db.execute(text(
                    "UPDATE ffa_lobbies SET status = 'completed', completed_at = NOW() "
                    " WHERE id = :i"), {"i": lobby})
                await db.commit()
            lobby2 = await _ffa_lobby(sm, ids, members=(W, V, X))
            g3 = await _submit(sm, main.submit_ffa_match,
                               _report_ffa(lobby2, "ffa_lhU_r1", _ffa_game((W, V, X)), W))
            assert g3[1] is None, g3
            m3 = str(g3[0].match_id)
            assert hook_calls[2:] == [("ffa", m3, 3)], hook_calls
            after4, _ = await _look(schema)
            got4 = await _get_ladders(schema, [W, R, G])
            thrice = {W: start[W] + 3, R: start[R] + 1, G: start[G]}
            late = _sitting_problems("after the second lobby", after4, got4, thrice,
                                     {W: [m1, m2, m3], V: [m1, m2, m3], R: [m1], G: [], X: [m3]})
            assert not late, late
    _run(_go())


# -- H5: a database fault inside the hook call ------------------------------

def _faulting_hook(monkeypatch, *, only_first=False):
    """Replace the hook main.py calls with one that runs the REAL hook, counts
    the credit rows it wrote for this reference inside the transaction, then
    sends a statement the server refuses (division by zero). Returns the list
    those counts are appended to."""
    real = tl.record_completed_games
    wrote = []

    async def _hook(db, player_ids, *, mode, reference_id, rows=None):
        events = await real(db, player_ids, mode=mode, reference_id=reference_id, rows=rows)
        if only_first and wrote:
            return events
        wrote.append((await db.execute(text(
            "SELECT count(*) FROM title_ladder_credits WHERE reference_id = :r"),
            {"r": str(reference_id)})).scalar_one())
        await db.execute(text("SELECT 1 / 0"))
        return events
    monkeypatch.setattr(tl, HOOK, _hook)
    return wrote


async def _run_completion(mode, key, tag, submit=None):
    async with _case() as (schema, sm):
        ids = await _seed(sm)
        seeded, econ0 = await _look(schema)
        ref, who, answers, lines = await _complete(mode, sm, ids, key, tag, submit=submit)
        after, econ = await _look(schema)
        return dict(ref=ref, who=who, answers=answers, lines=lines, seeded=seeded,
                    econ0=econ0, after=after, econ=econ)


def _answer_digest(answers):
    """The handler answers with the per-run ids taken out."""
    out = []
    for answer, exc, _lines in answers:
        if hasattr(answer, "model_dump"):
            d = answer.model_dump()
        else:
            d = dict(answer or {})
        d = {k: v for k, v in d.items()
             if k not in ("match_id", "series_id", "lobby_id", "new_ratings")}
        out.append((d, type(exc).__name__ if exc else None))
    return out


@pytest.mark.parametrize("mode", MODES)
def test_pg_a_database_fault_in_the_hook_costs_the_completion_nothing(opened, monkeypatch, mode):
    """H5, per site: the same completion, clean and with the hook's call
    faulted in the database after the real hook wrote its credits -- in
    every game. The faulted run answers the same, commits the same results,
    ratings, XP, gold and items, holds no credit and no ladder change for
    anyone, and printed exactly one dropped line per game, naming it."""
    _require_live_pg()
    n = GAMES[mode]
    clean = _run(_run_completion(mode, opened, "S"))
    wrote = _faulting_hook(monkeypatch)
    faulted = _run(_run_completion(mode, opened, "S"))
    assert wrote == [len(clean["who"])] * n, (
        "the fault did not land after the real hook wrote its credits", wrote)
    assert all(exc is None for _a, exc, _l in faulted["answers"]), faulted["answers"]
    assert _answer_digest(faulted["answers"]) == _answer_digest(clean["answers"])
    assert faulted["econ"] == clean["econ"], (
        "H5: the fault changed the completion's result, rating, XP, gold or items")
    ok, _want = _plus_n(clean["seeded"], clean["after"], clean["who"], n)
    assert ok and len(clean["after"]["credits"]) == len(clean["who"]) * n, clean["after"]
    table = RATING_TABLE[mode]
    assert clean["econ"][table] != clean["econ0"][table], (
        "the clean completion rated nobody, so the comparison could not see a "
        "rating the fault lost", mode, table)
    assert faulted["after"] == faulted["seeded"], (
        "H5: the faulted completion left ladder state behind", faulted["after"])
    dropped = _dropped(faulted["lines"], mode)
    assert len(dropped) == n and len(faulted["ref"]) == n, (faulted["lines"], faulted["ref"])
    assert all(r in d for r, d in zip(faulted["ref"], dropped)), (dropped, faulted["ref"])
    assert not _dropped(clean["lines"], mode), clean["lines"]


RATING_TABLE = {
    "1v1": "glicko_ratings",
    "2v2": "glicko_ratings_2v2",
    "ffa": "glicko_ratings_ffa",
}


_SITE_FUNCTION = {
    "1v1": "submit_match",
    "2v2": "submit_team_match",
    "ffa": "submit_ffa_match",
}


def _without_hook_savepoint(name):
    """main.<name>, compiled from main.py's own source with the one
    `async with db.begin_nested():` that holds the hook's call replaced by
    its body -- nothing else changed -- and with main's globals as they are
    at the call. A route split into its checks and a settle body (the team
    report since Stage 2 V3 S5) holds the savepoint in the one module-level
    coroutine it awaits with the report: that body is stripped and compiled
    beside the route, which reaches it by name."""
    tree = ast.parse(io.open(MAIN_PY, encoding="utf-8").read())
    fns = {n.name: n for n in tree.body
           if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef))}
    fn = fns[name]
    removed = []

    class _Strip(ast.NodeTransformer):
        def visit_AsyncWith(self, node):
            self.generic_visit(node)
            ctx = node.items[0].context_expr if len(node.items) == 1 else None
            savepoint = (isinstance(ctx, ast.Call) and isinstance(ctx.func, ast.Attribute)
                         and ctx.func.attr == "begin_nested")
            if savepoint and any(isinstance(n, ast.Attribute) and n.attr == HOOK
                                 for n in ast.walk(node)):
                removed.append(node.lineno)
                return node.body
            return node
    _Strip().visit(fn)
    body = [fn]
    if not removed:
        callees = sorted({n.value.func.id for n in ast.walk(fn)
                          if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)
                          and isinstance(n.value.func, ast.Name) and n.value.func.id in fns
                          and any(isinstance(a, ast.Name) and a.id == "report"
                                  for a in list(n.value.args)
                                  + [k.value for k in n.value.keywords])})
        hits = []
        for callee in callees:
            before = len(removed)
            _Strip().visit(fns[callee])
            if len(removed) > before:
                hits.append(fns[callee])
        assert len(hits) == 1, ("expected one settle body holding the hook savepoint for %s"
                                % name, callees, removed)
        body.append(hits[0])
    assert len(removed) == 1, ("expected one hook savepoint in %s" % name, removed)
    for node in body:
        node.decorator_list = []
    module = ast.Module(body=body, type_ignores=[])
    ast.fix_missing_locations(module)
    namespace = dict(vars(main))
    exec(compile(module, "%s [%s without its hook savepoint]" % (MAIN_PY, name), "exec"),
         namespace)
    return namespace[name]


@pytest.mark.parametrize("mode", MODES)
def test_pg_without_the_savepoint_the_same_fault_costs_the_completion(opened, monkeypatch, mode):
    """H5's control (#235/#536): the handler with only the hook's savepoint
    taken out, and the same fault. The handler's own except still catches it
    and prints the dropped line -- and the game is lost with the credit: the
    transaction the fault aborted is the game's own. Every game reaches the
    hook now, so no game of the completion survives."""
    _require_live_pg()
    variant = _without_hook_savepoint(_SITE_FUNCTION[mode])
    _faulting_hook(monkeypatch)
    run = _run(_run_completion(mode, opened, "V", submit=variant))
    assert _dropped(run["lines"], mode), run["lines"]
    econ = run["econ"]
    lost = {
        "1v1": econ["matches"] == [] and not any(s[0] == "completed"
                                                 for s in econ["ranked_series"]),
        "2v2": econ["team_matches"] == 0 and [s[0] for s in econ["team_series"]] == ["active"],
        "ffa": econ["ffa_matches"] == 0,
    }[mode]
    assert lost, ("without the savepoint the completion survived the fault -- then the "
                  "savepoint would not be what protects it", mode, econ)
    assert run["after"] == run["seeded"], run["after"]


# -- LOW residual sentences made tests (design V3 section 12.6) ---------------

def test_pg_r1_a_fault_in_game_one_costs_only_game_ones_credit(opened, monkeypatch):
    """LOW-R1 (design V3 section 12.6), re-read for the game unit: "Injecting
    a SQL failure inside each hook savepoint must leave the normal
    completion, rating and gold committed while writing no credit and
    logging `[LADDER-CREDIT]`; any effect on those states or a
    nonparticipant ladder falsifies containment." A failing SQL statement is
    injected into the hook's call in game 1 of a two-game FFA lobby, and only
    there. After game 1 the game is committed exactly as a clean twin's game
    1 is -- the same answer, match row, ratings, XP, gold and items -- no
    credit exists, no ladder moved (the bystander's included) and one
    dropped line names game 1. Game 2, unfaulted, rates the same four and
    writes each one's credit under GAME 2's id: +1 each, once, and the GET
    reads it. Game 1's credit is not recovered -- under the game unit it
    belongs to game 1 alone; the residual is in the build notes."""
    _require_live_pg()
    four = [P1, P2, P3, P4]

    async def _lobby(two_games):
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            seeded, _ = await _look(schema)
            lobby = await _ffa_lobby(sm, ids)
            g1 = await _submit(sm, main.submit_ffa_match,
                               _report_ffa(lobby, "ffa_lhX_r1", _ffa_game(), P1))
            after1, econ1 = await _look(schema)
            out = dict(lobby=str(lobby), seeded=seeded, g1=g1, after1=after1, econ1=econ1)
            if two_games:
                g2 = await _submit(sm, main.submit_ffa_match,
                                   _report_ffa(lobby, "ffa_lhY_r2", _ffa_game(), P1))
                after2, _ = await _look(schema)
                out.update(g2=g2, after2=after2, got2=await _get_ladders(schema, four))
            return out

    clean = _run(_lobby(False))
    wrote = _faulting_hook(monkeypatch, only_first=True)
    run = _run(_lobby(True))
    assert wrote == [4], ("the fault did not land after the real hook wrote four credits",
                          wrote)
    assert run["g1"][1] is None, run["g1"]
    assert _answer_digest([run["g1"]]) == _answer_digest([clean["g1"]])
    assert run["econ1"] == clean["econ1"], (
        "R1: the fault changed game 1's result, rating, XP, gold or items")
    assert run["after1"] == run["seeded"], (
        "R1: game 1's fault left ladder state behind", run["after1"])
    m1 = str(run["g1"][0].match_id)
    dropped = _dropped(run["g1"][2], "ffa")
    assert len(dropped) == 1 and m1 in dropped[0], run["g1"][2]
    assert run["g2"][1] is None and not _dropped(run["g2"][2], "ffa"), run["g2"]
    m2 = str(run["g2"][0].match_id)
    ok, want = _plus_one(run["seeded"], run["after2"], four)
    assert ok, ("R1: game 2 did not write its own credit", run["after2"]["progress"], want)
    assert _credited(run["after2"], m2, "ffa", four), run["after2"]["credits"]
    assert len(run["after2"]["credits"]) == 4, run["after2"]["credits"]
    for s in four:
        status, body = run["got2"][s]
        assert status == 200 and _worn_games(body) == (WEAR[s][0], WEAR[s][1] + 1), (
            s, run["got2"][s])


async def _r3_run(how, tag, armed=None):
    """A 1v1 series to completion with the deciding report forced one way;
    game 1 runs on the case's own sessions. For `how` == "fail", `armed`
    holds the switch of the test's rating-calculation fault: the deciding
    report is sent once with the fault armed and, after the state is read,
    once more with it lifted. For `how` == "one_commit", the deciding report
    runs on a session that counts its commits and, before each, reads from
    another connection what the database holds at that moment.

    Either way the one write submit_match makes in a session of its own --
    the podium holders' sync (bug 325), which fires from a cold podium copy,
    and _case leaves the copy cold -- is routed to the case schema and
    counted: the copy is warmed on the case's own players before the state
    is read and held past the reports whatever the seat's load (_case puts
    the cache back), so a commit on that session during the reports is a
    finding, and one commit of this function's own proves the count live."""
    async with _case() as (schema, sm):
        ids = await _seed(sm)
        seeded, _ = await _look(schema)
        g1 = await _submit(sm, main.submit_match, _report_1v1("ranked_lh%s_000001_r1" % tag))
        assert g1[1] is None and g1[0].series_status == "active", g1
        seen, other = [], []

        class _Counting(AsyncSession):
            async def commit(self):
                seen.append(await _on_disk(schema))
                await super().commit()

        class _Elsewhere(AsyncSession):
            async def commit(self):
                other.append(await _on_disk(schema))
                await super().commit()
        engine = harness.bound_engine(DSN, schema)
        deciding = sm if how != "one_commit" else async_sessionmaker(
            engine, expire_on_commit=False, class_=_Counting)
        saved = database.async_session
        database.async_session = async_sessionmaker(engine, expire_on_commit=False,
                                                    class_=_Elsewhere)
        try:
            async with sm() as db:
                await main._podium_player_ids(db)
            main._podium_cache["at"] = time.monotonic() + 3600
            del other[:]
            mid, mid_econ = await _look(schema)
            room = "ranked_lh%s_000002_r2" % tag
            g2 = await _submit(deciding, main.submit_match, _report_1v1(room))
            refused, refused_econ = await _look(schema)
            g3 = None
            if how == "fail":
                armed[0] = False
                g3 = await _submit(deciding, main.submit_match, _report_1v1(room))
            other_during = len(other)
            async with database.async_session() as probe:
                await probe.execute(text("SELECT 1"))
                await probe.commit()
            other_probe = len(other)
            conn = await harness.connect_bound(DSN, schema)
            try:
                disk = [str(r["id"]) for r in await conn.fetch(
                    "SELECT id FROM matches WHERE photon_room_id = $1", room)]
            finally:
                await conn.close()
        finally:
            database.async_session = saved
            await engine.dispose()
        after, econ = await _look(schema)
        refs = [str(g[0].match_id) for g in (g1, g2, g3) if g is not None and g[1] is None]
        return dict(seeded=seeded, mid=mid, mid_econ=mid_econ, g2=g2, g3=g3,
                    refused=refused, refused_econ=refused_econ, after=after, econ=econ,
                    seen=seen, other=other, other_during=other_during,
                    other_probe=other_probe, disk=disk, refs=refs)


@pytest.mark.parametrize("how", ["fail", "one_commit"])
def test_pg_r3_the_1v1_credit_rides_the_reports_one_commit(opened, monkeypatch, how):
    """LOW-R3 (design V3 section 12.6): "Forcing the 1v1 T2 pass to fail or
    take the skip at `backend/api/main.py:9516-9528` leaves the T1 credit
    committed without a rating update; the credit must not cause a match,
    gold or unrelated-ladder mutation." (The line numbers are the base
    tree's.) Re-read for the tree this file runs on: the v1.41.0 candidate
    (0266237e) moved the 1v1 rating pass INSIDE the report's transaction --
    _apply_series_rating_pass, no savepoint, no swallow -- so the deciding
    report has no second transaction, no gap between a match commit and the
    rating pass, and no skip; a reversal landing in that gap cannot happen.
    What the credit must not do is unchanged and is proven at the two places
    the old shape had. FAIL: the rating calculation raises inside the
    deciding report, and the report is refused whole (the RuntimeError is
    its answer): no second match row, no completion, no rating, no history
    and no credit for game 2 either -- the ladder and the economy, player
    gold balances included, read exactly as they did after game 1, so the
    credit never stands without the rating it was paid with. Sent again
    with the fault lifted, the same report is an ordinary first report: the
    series completes, both ratings move, two history rows are written, the
    deciding room has exactly one match row on disk and each player's
    second credit is keyed by it. ONE COMMIT: the deciding report commits
    its session exactly once, at the moment of that commit another
    connection still sees only game 1 -- one match, no completed series, no
    history -- and no other session commits during the reports (the podium
    holders' sync is warmed beforehand and its session counted; the count
    is proven live by one commit of the test's own). Either way the credit
    causes nothing else: the same run with the hook made a no-op answers
    the same and commits the same matches, series, XP, gold, items and
    ratings, and everyone other than the two players keeps their progress,
    credits, worn title and rungs."""
    _require_live_pg()
    armed = [how == "fail"]
    real = main.calculate_new_rating

    def _calc(*a, **k):
        if armed[0]:
            raise RuntimeError("ladder hooks: rating pass refused")
        return real(*a, **k)
    monkeypatch.setattr(main, "calculate_new_rating", _calc)
    live = _run(_r3_run(how, "R", armed))

    async def _no_hook(db, player_ids, *, mode, reference_id, rows=None):
        return []
    monkeypatch.setattr(tl, HOOK, _no_hook)
    armed[0] = how == "fail"
    inert = _run(_r3_run(how, "R", armed))

    deciding = "g3" if how == "fail" else "g2"
    for label, run in (("hook live", live), ("hook no-op", inert)):
        assert run["other_during"] == 0 and run["other_probe"] == 1, (
            "R3: a session other than the report's committed during the reports",
            label, run["other"])
        if how == "fail":
            assert run["g2"][0] is None and isinstance(run["g2"][1], RuntimeError), (
                label, run["g2"])
            assert "rating pass refused" in str(run["g2"][1]), (label, run["g2"][1])
            assert run["refused_econ"] == run["mid_econ"], (
                "R3: the refused report committed a match, series, XP, gold, item or rating",
                label)
            assert run["refused"] == run["mid"], (
                "R3: the refused report left ladder state behind", label, run["refused"])
        else:
            assert run["seen"] == [(1, 0, 0)], (
                "R3: the deciding report did not commit exactly once, after all of its work",
                label, run["seen"])
        assert run[deciding][1] is None and run[deciding][0].series_status == "completed", (
            label, run[deciding])
        assert run["disk"] == [str(run[deciding][0].match_id)], (
            "R3: the deciding room does not hold exactly the match the answer names",
            label, run["disk"], run[deciding][0].match_id)
    ok, want = _plus_n(live["seeded"], live["after"], [P1, P2], 2)
    assert ok, ("R3: the two credits did not land", live["after"]["progress"], want)
    assert len(live["refs"]) == 2, live["refs"]
    assert live["refs"][1] == live["disk"][0], (live["refs"], live["disk"])
    for ref in live["refs"]:
        assert _credited(live["after"], ref, "1v1", [P1, P2]), live["after"]["credits"]
    assert len(live["after"]["credits"]) == 4, live["after"]["credits"]
    assert _others(live["after"], (P1, P2)) == _others(live["seeded"], (P1, P2)), (
        "R3: someone other than the two players moved", _others(live["after"], (P1, P2)))
    assert live["econ"]["glicko_ratings"] != live["mid_econ"]["glicko_ratings"], (
        "R3: the completion did not rate", live["econ"]["glicko_ratings"])
    for table in ("glicko_ratings_2v2", "glicko_ratings_ffa"):
        assert live["econ"][table] == live["mid_econ"][table], ("R3: an unrelated rating moved",
                                                                table)
    assert live["econ"]["rating_history"] == 2, live["econ"]["rating_history"]
    assert inert["after"] == inert["seeded"], inert["after"]
    assert live["econ"] == inert["econ"], (
        "R3: the credit changed a match, series, XP, gold, item, balance or rating")
    assert _answer_digest([live["g2"]]) == _answer_digest([inert["g2"]])
    assert _answer_digest([live[deciding]]) == _answer_digest([inert[deciding]])


@contextlib.asynccontextmanager
async def _app(schema):
    """An httpx client on main.app, every request on a session of its own
    bound to `schema`; an exception the app does not handle comes back as
    the 500 a player's client would get, not raised into the test."""
    engine = harness.bound_engine(DSN, schema)
    session = async_sessionmaker(engine, expire_on_commit=False)

    async def _db():
        async with session() as db:
            yield db
    main.app.dependency_overrides[database.get_db] = _db
    # The limit per address (20 posts in 10 s) counts the cases of one process together: each
    # client begins with empty counts, so cases that run fast do not meet it.
    main._RL_BUCKETS.clear()
    try:
        transport = httpx.ASGITransport(app=main.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
                transport=transport, base_url="http://ladder.test",
                headers={"X-Mod-Version": main.MIN_MOD_VERSION_EFFECTIVE}) as client:
            yield client
    finally:
        main.app.dependency_overrides.pop(database.get_db, None)
        await engine.dispose()


def test_pg_qg_the_resent_1v1_report_answers_duplicate_and_writes_nothing(opened):
    """LOW-Q-G (design V3 section 12.6): "Resending the same 1v1 report
    currently returns HTTP 500 ...; it must write no second result, rating,
    gold or ladder credit." Closed by lane server-fix-1114: through main.app,
    the series' two reports answer 200 and complete it, crediting both
    players once per game; the deciding report sent again meets unique_match
    at its match insert's flush, before any series logic, and answers 200
    series_status "duplicate" with the existing match's id -- and writes no
    second result, rating, gold or ladder credit."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            async with _app(schema) as client:
                first = await client.post(
                    "/api/v1/matches",
                    json=_report_1v1("ranked_lhZ_000001_r1").model_dump(mode="json"))
                assert first.status_code == 200, (first.status_code, first.text)
                assert first.json()["series_status"] == "active", first.text
                deciding = _report_1v1("ranked_lhZ_000002_r2").model_dump(mode="json")
                second = await client.post("/api/v1/matches", json=deciding)
                assert second.status_code == 200, (second.status_code, second.text)
                assert second.json()["series_status"] == "completed", second.text
                done, econ = await _look(schema)
                for ref in (first.json()["match_id"], second.json()["match_id"]):
                    assert _credited(done, str(ref), "1v1", [P1, P2]), done["credits"]
                assert len(done["credits"]) == 4, done["credits"]
                again = await client.post("/api/v1/matches", json=deciding)
                assert again.status_code == 200, (again.status_code, again.text)
                assert again.json()["series_status"] == "duplicate", again.text
                assert again.json()["match_id"] == second.json()["match_id"], again.text
            after, econ2 = await _look(schema)
            assert len(econ2["matches"]) == 2, econ2["matches"]
            assert after == done and econ2 == econ, (
                "Q-G: the resent deciding report wrote something")
    _run(_go())


# -- round 2: Gold Rush is passed each game's play gold by its caller ----------
#
# Findings 3 and 9. The oracle is the ledger AFTER the fact: the positive play
# rows the completion wrote for each player (xp, level, series or placement,
# achievement). The hook never reads them; the three callers pass the sum.

PLAY_REASONS = ("xp", "level_reward", "series_win", "series_loss", "team_xp",
                "team_series_win", "team_series_loss", "ffa_xp", "ffa_placement",
                "achievement")
GOLD_WEAR = {s: ("gold_rush", 0) for s in (P1, P2, P3, P4)}


async def _play_ledger(schema):
    conn = await harness.connect_bound(DSN, schema)
    try:
        rows = await conn.fetch(
            "SELECT p.steam_id, g.reason, g.amount FROM gold_transactions g "
            "  JOIN players p ON p.id = g.player_id WHERE g.amount > 0")
    finally:
        await conn.close()
    play, ach = {}, {}
    for r in rows:
        if r["reason"] in PLAY_REASONS:
            play[r["steam_id"]] = play.get(r["steam_id"], 0) + r["amount"]
        if r["reason"] == "achievement":
            ach[r["steam_id"]] = ach.get(r["steam_id"], 0) + r["amount"]
    return play, ach


@pytest.mark.parametrize("mode", MODES)
def test_pg_r2_gold_rush_counts_the_play_gold_each_path_paid(opened, monkeypatch, mode):
    """Through each real handler, with Gold Rush worn by every seat: each
    player's ladder moves by exactly the play gold the completion paid them
    -- achievement gold paid while recording the game included (1v1: a
    paid achievement granted beside the twins check; 2v2: one granted beside
    the rating achievements at the series' end). FFA pays no achievement in
    this game; its xp, placement and level gold are still counted."""
    _require_live_pg()

    if mode == "1v1":
        real_twins = main._check_twins_achievement

        async def _twins_plus(db, report, p1_id, p2_id):
            await real_twins(db, report, p1_id, p2_id)
            await main._grant_achievement_inline(db, p1_id, "twins")
        monkeypatch.setattr(main, "_check_twins_achievement", _twins_plus)
    elif mode == "2v2":
        real_rating = main._grant_rating_achievements

        async def _rating_plus(db, player_id, new_rating):
            await real_rating(db, player_id, new_rating)
            await main._grant_achievement_inline(db, player_id, "team_sweep")
        monkeypatch.setattr(main, "_grant_rating_achievements", _rating_plus)

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm, wear=GOLD_WEAR)
            before, _ = await _look(schema)
            refs, people, answers, lines = await _complete(mode, sm, ids, opened, "G" + mode[0])
            assert len(refs) == GAMES[mode], (refs, answers)
            assert not _dropped(lines, mode), lines
            after, _ = await _look(schema)
            play, ach = await _play_ledger(schema)
            for s in people:
                got = after["progress"][(s, "gold_rush")][0] - before["progress"][(s, "gold_rush")][0]
                assert got == play.get(s, 0) and got > 0, (mode, s, got, play)
            if mode != "ffa":
                assert ach and all(v > 0 for v in ach.values()), ach
                assert sum(ach.values()) <= sum(play.values())
    _run(_go())


def test_pg_r2_a_rolled_back_achievement_is_not_play_gold(opened):
    """The FFA achievement savepoint marks the note and restores it when the
    savepoint rolls back (main.py, the [FFA-ACH] handler): gold that was
    rolled back is not counted. Live: a real grant inside a savepoint that
    then fails leaves no ledger row and, restored, no note. NEGATIVE
    CONTROL: without the restore the note still carries the gold."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm, wear=GOLD_WEAR)
            async with sm() as db:
                mark = main._ladder_achievement_mark(db)
                try:
                    async with db.begin_nested():
                        assert await main._grant_achievement_inline(db, ids[P1], "twins")
                        await db.flush()
                        unrestored = main._ladder_achievement_gold(db, ids[P1])
                        raise RuntimeError("savepoint fails after the grant")
                except RuntimeError:
                    main._ladder_achievement_restore(db, mark)
                assert unrestored == main._achievement_gold("twins") > 0, unrestored
                assert main._ladder_achievement_gold(db, ids[P1]) == 0
                await db.commit()
            play, ach = await _play_ledger(schema)
            assert ach == {}, ach
    _run(_go())
    src = io.open(MAIN_PY, encoding="utf-8").read()
    i = src.index("[FFA-ACH] achievement evaluation failed")
    assert "_ladder_achievement_restore(db, _ffa_ach_mark)" in src[i - 200:i], (
        "the FFA achievement savepoint's handler does not restore the note")
    assert src.count("_ffa_ach_mark = _ladder_achievement_mark(db)") == 1


# -- Round 3 finding 1: late 1v1 play gold ------------------------------------
#
# submit_match's post-commit rating pass pays achievement gold (rating tier,
# Slayer, streak) after the game that completed the series was claimed. Each
# of the three must reach that game's Gold Rush count, once. The oracle is the
# ledger after the fact, as above. The case: P1 wins a two-game 1v1 series
# with Gold Rush worn from 0; the late source is forced to pay P1.

def _force_late(monkeypatch, source):
    if source == "rating":
        monkeypatch.setattr(main, "MASTER_RANK_THRESHOLD", 0.0)           # master_rank, 500
    elif source == "slayer":
        monkeypatch.setattr(main, "SLAYER_TARGETS", {P2: "regicide"})     # regicide, 1000
    elif source == "streak":
        async def _streak(db, steam_id):
            return 100                                                    # on_fire .. immortal
        monkeypatch.setattr(main, "get_ranked_streak", _streak)


async def _late_series(sm, opened, tag):
    ids = await _seed(sm, wear=GOLD_WEAR)
    refs, _people, answers, lines = await _complete("1v1", sm, ids, opened, tag)
    assert len(refs) == 2 and not _dropped(lines, "1v1"), (refs, answers)
    assert not [ln for ln in lines if "late" in ln and "dropped" in ln], lines
    return ids, refs, lines


@pytest.mark.parametrize("source", ["rating", "slayer", "streak"])
def test_pg_rd3_late_one_v_one_gold_reaches_gold_rush(opened, monkeypatch, source):
    """Each late source: P1's Gold Rush count equals every play gold row the
    ledger holds for P1, the late achievement gold included; the gold crosses
    the tier-2 threshold, so its rung is granted and auto-equipped; a credit
    keyed <game>#late-<source> on gold_rush records the supplement; replaying
    the supplement changes nothing. NEGATIVE CONTROL: the same series with no
    late payout stays under the threshold and grants nothing."""
    _require_live_pg()
    line = "gold_rush"
    tier2 = tl.rungs_at_tier(line, 2)[0]["sku"]

    async def _control():
        async with _case() as (schema, sm):
            await _late_series(sm, opened, "C" + source[0])
            after, _ = await _look(schema)
            play, ach = await _play_ledger(schema)
            return after, play, ach
    c_after, c_play, c_ach = _run(_control())
    assert c_ach.get(P1, 0) == 0, ("the control paid an achievement", c_ach)
    assert c_after["progress"][(P1, line)][0] == c_play[P1] < tl.threshold(line, 2), (
        "the control series alone reaches tier 2: the case cannot show the late gold",
        c_after["progress"][(P1, line)], c_play)
    assert (P1, tier2) not in c_after["rungs"]

    _force_late(monkeypatch, source)

    async def _go():
        async with _case() as (schema, sm):
            ids, refs, _lines = await _late_series(sm, opened, "L" + source[0])
            after, _ = await _look(schema)
            play, ach = await _play_ledger(schema)
            late = ach.get(P1, 0)
            assert late > 0, ("the forced late source paid P1 nothing", source, ach)
            games, tier = after["progress"][(P1, line)]
            assert games == play[P1], ("late gold missing from Gold Rush", source, games, play)
            assert games >= tl.threshold(line, 2) and tier == tl.tier_for_games(line, games)
            assert (P1, tier2) in after["rungs"], after["rungs"]
            assert after["worn"][P1] == tl.rungs_at_tier(line, tier)[0]["sku"], after["worn"]
            key = tl.late_reference(refs[1], source)
            assert (P1, key, line, "1v1") in after["credits"], after["credits"]
            # Replay of the supplement: claimed, so nothing moves.
            async with sm() as db:
                again = await tl.record_late_play_gold(
                    db, ids[P1], game_ref=refs[1], source=source, amount=late)
                await db.commit()
            replay, _ = await _look(schema)
            assert again == [] and replay["progress"] == after["progress"], (again, replay)
            assert replay["credits"] == after["credits"]
    _run(_go())


def test_pg_m6_slayer_and_streak_late_gold_share_the_one_commit(opened, monkeypatch):
    """Merge pass 6 (main e9a3f1e1 into the v1.41.0 lane). The lane grants
    Slayer and the streak tiers re-verified under the player locks and
    commits them ONCE; the slayer supplement is added without a commit and
    the streak supplement rides that one commit. Both sources forced in one
    series: each has its own late credit, and P1's Gold Rush count equals
    every play gold row the ledger holds for P1 -- so neither source's gold
    is dropped, counted twice, or filed under the other."""
    _require_live_pg()
    line = "gold_rush"
    _force_late(monkeypatch, "slayer")
    _force_late(monkeypatch, "streak")

    async def _go():
        async with _case() as (schema, sm):
            _ids, refs, _lines = await _late_series(sm, opened, "LB")
            after, _ = await _look(schema)
            play, ach = await _play_ledger(schema)
            assert ach.get(P1, 0) > 0, ach
            games, _tier = after["progress"][(P1, line)]
            assert games == play[P1], ("late gold miscounted", games, play)
            for source in ("slayer", "streak"):
                key = tl.late_reference(refs[1], source)
                assert (P1, key, line, "1v1") in after["credits"], (source, after["credits"])
    _run(_go())


def test_m6_the_rating_pass_and_its_gold_supplement_ride_the_reports_one_commit():
    """Merge pass 6, edit (c), re-read for this tree. The lane savepointed
    submit_match's rating pass under a handler that printed and carried on,
    and had that handler put the achievement-gold note back to the mark
    taken before the pass. The v1.41.0 candidate (0266237e) runs the pass
    INSIDE the report's transaction with no savepoint and no handler: a
    failure propagates and the report rolls back whole, note and all. So
    the mark is taken, the pass runs, the rating supplement is added from
    that mark, the slayer and streak supplements follow from their own
    marks, and the report's first commit after the pass carries all three.
    Nothing restores the note, because nothing continues past a failed
    pass; the helper that committed one block and restored the note on
    failure had no caller left and is gone. Whether a handler encloses the
    pass is asked of submit_match's syntax tree, not of the text between
    the pass and the commit: a try opened before the pass with its except
    after the commit would be invisible there."""
    src = io.open(MAIN_PY, encoding="utf-8").read()
    call = "await _apply_series_rating_pass(db, series, p1, p2)"
    assert src.count(call) == 1, src.count(call)
    i = src.index(call)
    assert "_ladder_late_mark = _ladder_achievement_mark(db)" in src[i - 400:i], src[i - 400:i]
    seg = src[i:src.index("await _commit_new_match(db)", i)]   # the report's commit (server-fix-1114)
    assert ("_ladder_add_late_gold(\n            db, match.id, _ladder_late_mark, "
            "_ladder_achievement_mark(db), \"rating\")") in seg[:400], seg[:400]
    assert seg.count("_ladder_add_late_gold(") == 3, seg.count("_ladder_add_late_gold(")
    for source in ("\"rating\")", "\"slayer\")", "\"streak\")"):
        assert seg.count(source) == 1, (source, seg.count(source))
    for absent in ("except", "begin_nested", "_ladder_achievement_restore("):
        assert absent not in seg, (absent, seg)
    fn = next(n for n in ast.parse(src).body
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "submit_match")
    line = src.count("\n", 0, i) + 1
    assert fn.lineno < line < fn.end_lineno, (fn.lineno, line, fn.end_lineno)
    enclosing = [t.lineno for t in ast.walk(fn)
                 if isinstance(t, ast.Try) and t.lineno <= line <= t.end_lineno]
    assert enclosing == [], ("a handler encloses the rating pass", enclosing)
    assert "Series Glicko update error" not in src
    assert "_ladder_commit_with_late_gold" not in src
    assert "_ladder_achievement_restore(db, _ladder_late_mark)" not in src


# -- client fold fix 1, H1: an advisory observation never stops a result ------

def _served(path):
    """The endpoint FastAPI registered for POST `path`: the route under
    main._report_obs_after_answer, which writes the REPORT-OBS line after the
    route answered (the module name stays the route body, which writes none)."""
    hits = [r.endpoint for r in main.app.routes
            if getattr(r, "path", None) == path and "POST" in (getattr(r, "methods", None) or ())]
    assert len(hits) == 1, (path, len(hits))
    return hits[0]


class _BodyRequest(_FakeRequest):
    """_FakeRequest plus the decoded body, as Request.json() returns it once
    FastAPI has parsed it: what main._log_not_recorded reads."""

    def __init__(self, body):
        super().__init__()
        self._body = body

    async def json(self):
        return self._body


@pytest.mark.parametrize("mode", ["2v2", "FFA"])
def test_pg_a_bad_observation_is_not_recorded_and_the_game_is_recorded(opened, hook_calls, mode):
    """H1 (client fold fix 1), through the real handler on the production
    schema: a report whose signed and required fields are valid while an
    observation carries a value outside its field's bound, a blob is no
    object, or a point field is overlong, is recorded as a report without
    them: the game row stands, each such column is NULL, every valid sibling
    is kept, the completion hook ran once, and the api logged one line naming
    the kind and the fields."""
    _require_live_pg()

    async def _go():
        async with _case() as (schema, sm):
            ids = await _seed(sm)
            if mode == "2v2":
                sid = await _team_series(sm, ids, "team_lhOBS")
                body = _report_2v2(sid, "team_lhOBS_000001_r1").model_dump(mode="json")
                body["t1b_telemetry"] = {"kills": 2001, "deaths": 3, "fps_timeline": "60,61"}
                body["t2a_telemetry"] = "not-an-object"
                body.update(point_timeline="1:0,2:0", point_times="9" * 513)
                report = schemas.TeamMatchReport.model_validate(body)
                fn, want = _served("/api/v1/team/matches"), "t1b_telemetry.kills, t2a_telemetry, point_times"
            else:
                lid = await _ffa_lobby(sm, ids)
                body = _report_ffa(lid, "ffa_lhOBS_r1", _ffa_game(), P1).model_dump(mode="json")
                body["players"][1]["telemetry"] = {"deaths": 2001, "death_times": "12.5,40",
                                                   "ping_avg": 40}
                body["players"][2]["telemetry"] = [1, 2]
                report = schemas.FfaMatchReport.model_validate(body)
                fn, want = _served("/api/v1/ffa/matches"), "players[1].telemetry.deaths, players[2].telemetry"
            async with sm() as db:
                answer, exc, lines = await _call(fn, report, _BodyRequest(body), db)
            assert exc is None and answer is not None, (answer, exc, lines)
            obs = [ln for ln in lines if ln.startswith("[REPORT-OBS]")]
            assert obs == [f"[REPORT-OBS] {mode} report: taken as not recorded: {want}"], obs
            assert len(hook_calls) == 1 and hook_calls[0][1] == str(answer.match_id), hook_calls
            conn = await harness.connect_bound(DSN, schema)
            try:
                if mode == "2v2":
                    row = await conn.fetchrow(
                        "SELECT point_timeline, point_times FROM team_matches WHERE id = $1",
                        answer.match_id)
                    assert (row["point_timeline"], row["point_times"]) == ("1:0,2:0", None), row
                    tel = {r["steam_id"]: r for r in await conn.fetch(
                        "SELECT p.steam_id, t.kills, t.deaths, t.fps_timeline "
                        "  FROM team_match_telemetry t JOIN players p ON p.id = t.player_id "
                        " WHERE t.match_id = $1", answer.match_id)}
                    assert set(tel) == {P2}, sorted(tel)
                    assert (tel[P2]["kills"], tel[P2]["deaths"], tel[P2]["fps_timeline"]) == (
                        None, 3, "60,61"), dict(tel[P2])
                else:
                    rows = {r["steam_id"]: r for r in await conn.fetch(
                        "SELECT p.steam_id, f.deaths, f.death_times, f.ping_avg, f.placement "
                        "  FROM ffa_match_players f JOIN players p ON p.id = f.player_id "
                        " WHERE f.match_id = $1", answer.match_id)}
                    assert set(rows) == {P1, P2, P3, P4}, sorted(rows)
                    assert (rows[P2]["deaths"], rows[P2]["death_times"], rows[P2]["ping_avg"]) == (
                        None, "12.5,40", 40), dict(rows[P2])
                    assert (rows[P3]["deaths"], rows[P3]["death_times"], rows[P3]["ping_avg"]) == (
                        None, None, None), dict(rows[P3])
                    assert rows[P1]["placement"] == 1, dict(rows[P1])
            finally:
                await conn.close()
    _run(_go())
