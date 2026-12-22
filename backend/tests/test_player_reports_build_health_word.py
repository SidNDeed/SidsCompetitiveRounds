"""Landing 2's build marker: /health carries `player_reports_build`, the module
constant main._PLAYER_REPORTS_BUILD (1), on both health_check arms, required
by the schema. It names build identity only: a constant equal on both roles,
so the release train can tell a refreshed box from a stale one by one key, on
either box and through the edge (learnings 780, 794, 1186). The form is that
of test_ban_sweep_build_health_word.py; the last test holds the live signal
that the marker's comment in main.py names."""
import ast
import asyncio

import pydantic
import pytest
from fastapi.testclient import TestClient

import main
import read_gate_testkit as K
import schemas

KEY = "player_reports_build"
CONST = "_PLAYER_REPORTS_BUILD"
SIGNAL = "/api/v1/admin/player-reports"


class _DownSession:
    """A session whose server is gone: every statement raises."""

    async def execute(self, *a, **k):
        raise OSError("player_reports_build: the database is down")

    async def rollback(self):
        pass


def _main_tree():
    with open(main.__file__, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def test_both_arms_carry_the_build_marker():
    """Both arms pass the constant and nothing else in main.py passes the
    key; the constant is bound once, to 1 (the train fails at once on a
    falsy word)."""
    tree = _main_tree()
    (health,) = [n for n in ast.walk(tree)
                 if isinstance(n, ast.AsyncFunctionDef) and n.name == "health_check"]
    (tried,) = [n for n in ast.walk(health) if isinstance(n, ast.Try)]
    connected = [ast.unparse(k.value) for s in tried.body for k in ast.walk(s)
                 if isinstance(k, ast.keyword) and k.arg == KEY]
    degraded = [ast.unparse(k.value) for h in tried.handlers for k in ast.walk(h)
                if isinstance(k, ast.keyword) and k.arg == KEY]
    assert (connected, degraded) == ([CONST], [CONST])
    everywhere = [k for k in ast.walk(tree)
                  if isinstance(k, ast.keyword) and k.arg == KEY]
    assert len(everywhere) == 2, len(everywhere)
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name)
              and n.id == CONST and isinstance(n.ctx, ast.Store)]
    (binding,) = [n for n in tree.body if isinstance(n, ast.Assign)
                  and [ast.unparse(t) for t in n.targets] == [CONST]]
    assert len(stores) == 1 and ast.unparse(binding.value) == "1", ast.unparse(binding)


def test_the_schema_requires_the_word_and_the_answer_carries_it():
    """HealthResponse declares it an int with no default, so an arm that left
    it out would raise rather than drop the key; the degraded answer, built
    for real, reads 1."""
    field = schemas.HealthResponse.model_fields.get(KEY)
    assert field is not None and field.annotation is int and field.is_required(), field
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer[KEY] == 1, answer
    answer.pop(KEY)
    with pytest.raises(pydantic.ValidationError):
        schemas.HealthResponse(**answer)


class _NoStatement:
    """A request session that counts what it is asked and answers nothing."""

    def __init__(self):
        self.sent = 0

    async def execute(self, *a, **k):
        self.sent += 1
        raise AssertionError("the live signal reached a statement")


def test_the_live_signal_beside_the_marker(monkeypatch):
    """GET /api/v1/admin/player-reports?admin_steam_id=x with a served version
    answers 403 "Not an admin" and sends no statement, in every stage of the
    read gate. The control is the build before this one: the same app without
    that one route answers the same request 404."""
    db = _NoStatement()

    async def _db():
        yield db
    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, _db)

    def ask(mode):
        with K.gate_env(monkeypatch, mode=mode):
            r = TestClient(main.app, raise_server_exceptions=False).get(
                SIGNAL, params={"admin_steam_id": "x"}, headers=K.headers())
        return r.status_code, r.json()

    for mode in ("off", "log", "enforce", None):
        assert (ask(mode), db.sent) == ((403, {"detail": "Not an admin"}), 0), mode
    kept = [r for r in main.app.router.routes if getattr(r, "path", None) != SIGNAL]
    assert len(kept) == len(main.app.router.routes) - 1, "the list is one route"
    monkeypatch.setattr(main.app.router, "routes", kept)
    assert (ask("log"), db.sent) == ((404, {"detail": "Not Found"}), 0)
