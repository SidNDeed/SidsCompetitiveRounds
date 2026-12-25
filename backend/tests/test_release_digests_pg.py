"""The release digest step against the api's own admin routes, live.

Through `main.app` (its whole middleware chain: the rate limiter, the
maintenance and version gates, the replica write gate, then each route's admin
check and insert) with the session dependency pointed at a throwaway schema
holding `admin_users` and `player_bans` (both built from the model: the
routes' admin check, _require_admin through _is_admin, reads player_bans
since bans part 2a) and the two registries (their CREATE TABLE statements
read verbatim from migrations 368 and 372):

  P1  a run registers the release row and the 17 game-file rows a fixture DLL
      and a fixture install produce, and each stored row holds exactly what
      the client would report: the lower-case variant, the 12-character
      commit, the DLL's SHA-256, each file's SHA-256 under its client file id;
  P2  a second run with the same inputs inserts nothing, says so, and leaves
      every row, registered_at included, as it was;
  P3  a run signed with a secret the server does not hold, or by a steam id
      that is not an admin, is refused at its first row (exit 1) and inserts
      nothing: the routes' admin check is live, not stubbed;
  P4  the --emit-sql file, applied to a fresh schema as one script, holds the
      same rows as the api path, and applied again inserts nothing;
  P7  a roster admin under an active ban is refused 403 "Not an admin" at its
      first row and inserts nothing; with the ban lifted the same admin
      registers every row.

RELEASE_DIGESTS_TEST_PG_DSN names a database whose name carries
`release_digests` (the module creates and drops schemas there), written
postgresql:// or postgresql+asyncpg://; RELEASE_DIGESTS_TEST_PG_OPTOUT=1 waives
the live cases deliberately. Unset and not waived, every live case FAILS: a
skipped live case reports exit 0 for coverage that did not run.
"""

import asyncio
import hashlib
import io
import os
import re
import sys
import uuid
from contextlib import redirect_stdout
from urllib.parse import urlsplit

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import register_release_digests as rrd  # noqa: E402
import release_digests_fixture as fx  # noqa: E402
import release_module_id_pg as rmi  # noqa: E402

DSN_VAR = "RELEASE_DIGESTS_TEST_PG_DSN"
OPTOUT_VAR = "RELEASE_DIGESTS_TEST_PG_OPTOUT"
DSN = os.environ.get(DSN_VAR) or ""
OPTOUT = str(os.environ.get(OPTOUT_VAR) or "").strip().lower() in {"1", "true", "yes", "on"}
SQL_DIR = os.path.join(HERE, "..", "sql")
REGISTRIES = (("368_seat_evidence.sql", "mod_release_digests"),
              ("372_identity_clock_evidence.sql", "game_file_digests"))
RELEASE_COLS = "version, variant, commit_sha, dll_sha256, source, module_id, file_length"
GAME_COLS = "file_id, game_version, sha256"


def require_pg():
    if DSN:
        name = urlsplit(DSN).path.lstrip("/")
        if "release_digests" not in name:
            pytest.fail("%s points at %r; this module creates and drops schemas there" % (DSN_VAR, name))
        return
    if OPTOUT:
        pytest.skip("%s is set: the live registration cases are deliberately not run" % OPTOUT_VAR)
    pytest.fail("%s is not set, so no registration ran against the api's routes and a database; "
                "set it, or %s=1 to waive the coverage deliberately" % (DSN_VAR, OPTOUT_VAR))


def _sa_url():
    return re.sub(r"^postgresql(\+asyncpg)?://", "postgresql+asyncpg://", DSN)


def _ddl():
    import models
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateTable
    out = [str(CreateTable(t.__table__).compile(dialect=postgresql.dialect()))
           for t in (models.AdminUser, models.PlayerBan)]
    for fname, table in REGISTRIES:
        with open(os.path.join(SQL_DIR, fname), encoding="utf-8") as f:
            found = re.findall(r"CREATE TABLE IF NOT EXISTS %s \(.*?\n\);" % table, f.read(), re.S)
        assert len(found) == 1, (fname, table)
        out.append(found[0])
    out.append(rmi.block())
    return out


def _steam_id():
    """A generated 17-digit id (no fixed literal)."""
    return "9" + str(uuid.uuid4().int)[:16]


class Rig:
    """Throwaway schemas, an engine for the app with its search_path pinned to
    the first, and the app as the step's transport."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.schemas = []
        self.secret = "rd-" + uuid.uuid4().hex

    def run(self, coro):
        return self.loop.run_until_complete(coro)

    async def new_schema(self):
        from sqlalchemy import text
        name = "rd_%s" % uuid.uuid4().hex[:12]
        self.schemas.append(name)
        async with self.seed.connect() as conn:
            await conn.execute(text('CREATE SCHEMA "%s"' % name))
            await conn.execute(text('SET search_path TO "%s"' % name))
            for stmt in _ddl():
                await conn.execute(text(stmt))
            await conn.commit()
        return name

    async def up(self):
        from sqlalchemy.ext.asyncio import create_async_engine
        self.seed = create_async_engine(_sa_url())
        self.name = await self.new_schema()
        self.engine = create_async_engine(_sa_url(), connect_args={"server_settings": {"search_path": self.name}})

    async def down(self):
        from sqlalchemy import text
        try:
            await self.engine.dispose()
            async with self.seed.connect() as conn:
                for name in self.schemas:
                    await conn.execute(text('DROP SCHEMA IF EXISTS "%s" CASCADE' % name))
                await conn.commit()
        finally:
            await self.seed.dispose()

    async def db(self):
        from sqlalchemy.ext.asyncio import AsyncSession
        async with AsyncSession(self.engine, expire_on_commit=False) as s:
            yield s

    async def fetch(self, sql, schema=None):
        from sqlalchemy import text
        async with self.seed.connect() as conn:
            await conn.execute(text('SET search_path TO "%s"' % (schema or self.name)))
            rows = (await conn.execute(text(sql))).all()
            await conn.rollback()
        return [tuple(r) for r in rows]

    def registries(self, schema=None, stamped=False):
        extra = ", registered_at" if stamped else ""
        return (self.run(self.fetch("SELECT %s%s FROM mod_release_digests ORDER BY 1, 2, 3, 4"
                                    % (RELEASE_COLS, extra), schema)),
                self.run(self.fetch("SELECT %s%s FROM game_file_digests ORDER BY 1, 2, 3"
                                    % (GAME_COLS, extra), schema)))

    async def add_admin(self, steam_id):
        from sqlalchemy import text
        async with self.seed.connect() as conn:
            await conn.execute(text('SET search_path TO "%s"' % self.name))
            await conn.execute(text("INSERT INTO admin_users (steam_id, granted_at) VALUES (:s, now())"),
                               {"s": steam_id})
            await conn.commit()

    async def add_ban(self, steam_id, by):
        """An active ban on steam_id (open, ending in an hour), written by the admin `by`."""
        from sqlalchemy import text
        async with self.seed.connect() as conn:
            await conn.execute(text('SET search_path TO "%s"' % self.name))
            await conn.execute(text("INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, "
                                    "expires_at) VALUES (gen_random_uuid(), :s, 'rig ban', :b, now(), "
                                    "now() + make_interval(hours => 1))"), {"s": steam_id, "b": by})
            await conn.commit()

    async def lift_bans(self, steam_id, by):
        """Every open ban on steam_id closed now, as the unban route closes one."""
        from sqlalchemy import text
        async with self.seed.connect() as conn:
            await conn.execute(text('SET search_path TO "%s"' % self.name))
            await conn.execute(text("UPDATE player_bans SET unbanned_at = now(), unbanned_by_steam_id = :b "
                                    "WHERE steam_id = :s AND unbanned_at IS NULL"), {"s": steam_id, "b": by})
            await conn.commit()

    async def script(self, sql, schema):
        """A migration file sent whole, as psql -f sends it: one simple-protocol call."""
        import asyncpg
        conn = await asyncpg.connect(re.sub(r"^postgresql\+asyncpg://", "postgresql://", DSN),
                                     server_settings={"search_path": schema})
        try:
            return await conn.execute(sql)
        finally:
            await conn.close()

    def transport(self, url, headers):
        import httpx
        import main

        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                         base_url="http://t") as c:
                r = await c.post(url, headers=headers)
            return r.status_code, r.text

        return self.run(go())


@pytest.fixture()
def rig(monkeypatch):
    require_pg()
    import database
    import main
    r = Rig()
    r.run(r.up())
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", r.secret)
    monkeypatch.setitem(main.app.dependency_overrides, database.get_db, r.db)
    try:
        yield r
    finally:
        r.run(r.down())
        r.loop.close()


@pytest.fixture()
def release(tmp_path):
    root, expected = fx.make_install(str(tmp_path / "lib"))
    data = fx.build_assembly(version="1.41.0")
    dll = tmp_path / "CompetitiveRounds.dll"
    dll.write_bytes(data)
    rows = ([("1.41.0", "standalone", fx.FULL_SHA[:12], hashlib.sha256(data).hexdigest(), "release",
              fx.MODULE_ID, len(data))],
            [(fid, "steam." + fx.BUILD_ID, sha) for fid, (_name, sha) in sorted(expected.items())])
    argv = ["--dll", str(dll), "--version", "1.41.0", "--variant", "standalone", "--commit", fx.FULL_SHA,
            "--game-root", root]
    return argv, rows


def _run(argv, environ, transport=None):
    out = io.StringIO()
    with redirect_stdout(out):
        code = rrd.main(argv, environ=environ, transport=transport)
    return code, out.getvalue()


def test_p1_p2_registers_every_row_then_a_rerun_inserts_nothing(rig, release):
    argv, expected = release
    admin = _steam_id()
    rig.run(rig.add_admin(admin))
    env = {"ADMIN_HMAC_SECRET": rig.secret, "SCR_API_BASE": "http://t"}
    code, out = _run(argv + ["--admin", admin], env, rig.transport)
    assert code == rrd.EXIT_OK, out
    assert "DONE     18 rows: 18 inserted, 0 already registered." in out
    assert rig.registries() == expected
    before = rig.registries(stamped=True)
    code, out = _run(argv + ["--admin", admin], env, rig.transport)
    assert code == rrd.EXIT_OK, out
    assert "DONE     18 rows: nothing inserted, every row was already registered." in out
    assert out.count("(already registered)") == 18
    assert rig.registries(stamped=True) == before


def test_p3_an_unverified_signature_or_a_non_admin_inserts_nothing(rig, release):
    argv, _expected = release
    admin = _steam_id()
    rig.run(rig.add_admin(admin))
    calls = []

    def counted(url, headers):
        calls.append(url)
        return rig.transport(url, headers)

    code, out = _run(argv + ["--admin", admin],
                     {"ADMIN_HMAC_SECRET": rig.secret + "x", "SCR_API_BASE": "http://t"}, counted)
    assert code == rrd.EXIT_SERVER and len(calls) == 1, out
    assert "HTTP 403" in out and "Bad admin signature" in out
    code, out = _run(argv + ["--admin", _steam_id()],
                     {"ADMIN_HMAC_SECRET": rig.secret, "SCR_API_BASE": "http://t"}, counted)
    assert code == rrd.EXIT_SERVER and len(calls) == 2, out
    assert "HTTP 403" in out and "Not an admin" in out
    assert rig.registries() == ([], [])


def test_p7_a_banned_roster_admin_is_refused_and_registers_once_the_ban_is_lifted(rig, release):
    """On the rig's own database: the admin is on the roster and under an active ban, so _is_admin refuses
    and the first row is answered 403 "Not an admin" with nothing inserted; the ban lifted, the same admin
    and the same inputs register every row (the control inside the test)."""
    argv, expected = release
    admin, banner = _steam_id(), _steam_id()
    rig.run(rig.add_admin(admin))
    rig.run(rig.add_admin(banner))
    rig.run(rig.add_ban(admin, banner))
    env = {"ADMIN_HMAC_SECRET": rig.secret, "SCR_API_BASE": "http://t"}
    calls = []

    def counted(url, headers):
        calls.append(url)
        return rig.transport(url, headers)

    code, out = _run(argv + ["--admin", admin], env, counted)
    assert code == rrd.EXIT_SERVER and len(calls) == 1, out
    assert "HTTP 403" in out and "Not an admin" in out, out
    assert rig.registries() == ([], [])
    rig.run(rig.lift_bans(admin, banner))
    code, out = _run(argv + ["--admin", admin], env, counted)
    assert code == rrd.EXIT_OK, out
    assert "DONE     18 rows: 18 inserted, 0 already registered." in out
    assert rig.registries() == expected


def test_p4_the_emitted_migration_holds_the_api_rows_and_reruns_to_nothing(rig, release, tmp_path):
    argv, expected = release
    admin = _steam_id()
    rig.run(rig.add_admin(admin))
    code, out = _run(argv + ["--admin", admin],
                     {"ADMIN_HMAC_SECRET": rig.secret, "SCR_API_BASE": "http://t"}, rig.transport)
    assert code == rrd.EXIT_OK, out
    path = tmp_path / "fixture_release_digests.sql"
    code, out = _run(argv + ["--emit-sql", str(path)], {})
    assert code == rrd.EXIT_OK, out
    sql = path.read_text(encoding="ascii")
    fresh = rig.run(rig.new_schema())
    assert rig.run(rig.script(sql, fresh)) == "COMMIT"
    assert rig.registries(fresh) == expected == rig.registries()
    before = rig.registries(fresh, stamped=True)
    assert rig.run(rig.script(sql, fresh)) == "COMMIT"
    assert rig.registries(fresh, stamped=True) == before


def test_p8_a_release_that_stands_without_its_module_id_is_given_it_once(rig, release, tmp_path):
    """Both ways to register: the api and the emitted file fill a release registered before the columns, a second run
    changes nothing, and a module id that stands is never written over."""
    argv, expected = release
    admin = _steam_id()
    rig.run(rig.add_admin(admin))
    env = {"ADMIN_HMAC_SECRET": rig.secret, "SCR_API_BASE": "http://t"}

    def by_api():
        return _run(argv + ["--admin", admin], env, rig.transport)

    def stands(module_id, length):
        rig.run(rig.script("UPDATE mod_release_digests SET module_id = %s, file_length = %s;" % (module_id, length),
                           rig.name))
    code, out = by_api()
    assert code == rrd.EXIT_OK and rig.registries() == expected, out
    stands("NULL", "NULL")
    assert rig.registries()[0] == [expected[0][0][:5] + (None, None)]
    code, out = by_api()
    assert code == rrd.EXIT_OK and "18 rows: 0 inserted, 17 already registered, 1 given its module id." in out, out
    assert rig.registries() == expected
    code, out = by_api()
    assert code == rrd.EXIT_OK and "nothing inserted, every row was already registered." in out, out
    path = tmp_path / "fixture_release_digests.sql"
    code, out = _run(argv + ["--emit-sql", str(path)], {})
    assert code == rrd.EXIT_OK, out
    sql = path.read_text(encoding="ascii")
    stands("NULL", "NULL")
    assert rig.run(rig.script(sql, rig.name)) == "COMMIT" and rig.registries() == expected
    another = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
    stands("'%s'" % another, 5)
    kept = [expected[0][0][:5] + (another, 5)]
    code, out = by_api()
    assert code == rrd.EXIT_SERVER and "DIFFERS  release " in out and rig.registries()[0] == kept, out
    with pytest.raises(Exception) as raised:                          # the emitted file says it too
        rig.run(rig.script(sql, rig.name))
    assert "1 release row(s) and 0 game-file row(s) did not land" in str(raised.value)
    assert "or a release stands with another module id or length" in str(raised.value)
    assert rig.registries()[0] == kept


def test_p10_a_release_step_from_before_the_two_fields_still_registers(rig, release):
    """It signs version|variant|commit|digest and sends neither field. The two fields beside that signature are refused."""
    import hmac
    import json
    from urllib.parse import urlencode
    _argv, expected = release
    admin = _steam_id()
    rig.run(rig.add_admin(admin))
    version, variant, commit, sha = expected[0][0][:4]
    signature = hmac.new(rig.secret.encode(), ("admin:%s:release_digest:%s|%s|%s|%s" % (
        admin, version, variant, commit, sha)).encode(), hashlib.sha256).hexdigest()

    def post(**more):
        q = dict(admin_steam_id=admin, hmac_signature=signature, version=version, variant=variant, commit=commit,
                 dll_sha256=sha, **more)
        return rig.transport("http://t" + rrd.RELEASE_ROUTE + "?" + urlencode(q), {"X-Mod-Version": version})
    assert post(module_id=fx.MODULE_ID, dll_length=5)[0] == 403 and rig.registries() == ([], [])
    status, body = post()
    assert (status, json.loads(body)) == (200, {"status": "registered"})
    assert rig.registries()[0] == [expected[0][0][:5] + (None, None)]


def test_p9_the_two_columns_stand_together_and_go_with_the_rollback(rig, release):
    argv, _expected = release
    rig.run(rig.script("INSERT INTO mod_release_digests (version, dll_sha256) VALUES ('1.0', repeat('a', 64));", rig.name))
    for half in ("module_id = 'x'", "file_length = 5"):
        with pytest.raises(Exception) as raised:
            rig.run(rig.script("UPDATE mod_release_digests SET %s;" % half, rig.name))
        assert "mod_release_digests_module_id_ck" in str(raised.value)
    columns = ("SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema() "
               "AND table_name = 'mod_release_digests'")
    assert rig.run(rig.fetch(columns)) == [(8,)]
    for _turn in range(2):
        assert rig.run(rig.script(rmi.read(rmi.ROLLBACK_NAME), rig.name)) == "COMMIT"
        assert rig.run(rig.fetch(columns)) == [(6,)]
    for _turn in range(2):
        assert rig.run(rig.script(rmi.read(), rig.name)) == "COMMIT"
        assert rig.run(rig.fetch(columns)) == [(8,)]
    assert rig.run(rig.fetch("SELECT version, module_id, file_length FROM mod_release_digests")) == [("1.0", None, None)]


def test_p5_the_post_check_block_raises_when_its_rows_are_absent(rig, release, tmp_path):
    """The emitted file's DO block is a guard that should never fire after its own inserts (both primary keys are
    the whole tuple); run alone against a schema holding none of the rows it must raise, and nothing commits."""
    argv, _expected = release
    path = tmp_path / "fixture_release_digests.sql"
    code, out = _run(argv + ["--emit-sql", str(path)], {})
    assert code == rrd.EXIT_OK, out
    sql = path.read_text(encoding="ascii")
    block = re.search(r"DO \$\$.*?END \$\$;", sql, re.S).group(0)
    fresh = rig.run(rig.new_schema())
    with pytest.raises(Exception) as raised:
        rig.run(rig.script("BEGIN;\n" + block + "\nCOMMIT;\n", fresh))
    assert "did not land" in str(raised.value) and "1 release row(s) and 17 game-file row(s)" in str(raised.value)
    assert rig.registries(fresh) == ([], [])


def test_p6_the_post_check_block_names_the_one_tuple_that_is_missing(rig, release, tmp_path):
    """The whole file lands its rows (NOTICE); one game-file row is then deleted; the DO block alone must raise
    naming 0 release rows and 1 game-file row, and leave the remaining rows as they were."""
    argv, expected = release
    path = tmp_path / "fixture_release_digests.sql"
    code, out = _run(argv + ["--emit-sql", str(path)], {})
    assert code == rrd.EXIT_OK, out
    sql = path.read_text(encoding="ascii")
    block = re.search(r"DO \$\$.*?END \$\$;", sql, re.S).group(0)
    fresh = rig.run(rig.new_schema())
    rig.run(rig.script(sql, fresh))
    full = rig.registries(fresh)
    assert len(full[0]) == 1 and len(full[1]) == 17
    rig.run(rig.script("DELETE FROM game_file_digests WHERE file_id = (SELECT min(file_id) FROM game_file_digests);", fresh))
    assert len(rig.registries(fresh)[1]) == 16
    with pytest.raises(Exception) as raised:
        rig.run(rig.script("BEGIN;\n" + block + "\nCOMMIT;\n", fresh))
    assert "did not land" in str(raised.value) and "0 release row(s) and 1 game-file row(s)" in str(raised.value)
    after = rig.registries(fresh)
    assert after[0] == full[0] and len(after[1]) == 16
