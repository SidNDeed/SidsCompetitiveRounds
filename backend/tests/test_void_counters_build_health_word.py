"""VOID-COUNTERS-1's build discriminator: /health carries `void_counters_build`,
the module constant main._VOID_COUNTERS_BUILD (2: REVERSALS is in), on both health_check arms,
required by the schema. It names build identity only. The batch adds no
route, and what it changes (a void recounts stored values) is seen by no phase
of the release train, so the train can tell a refreshed box from a stale one
only by this key (learnings 780, 794). The form is ZERO-BYTE-1's
(test_query_text_build_health_word.py)."""
import ast
import asyncio

import pydantic
import pytest

import main
import schemas

KEY = "void_counters_build"
PAY_WORD = "reverses_void_pay"          # on /mod-version, for the client
CONST = "_VOID_COUNTERS_BUILD"


class _DownSession:
    """A session whose server is gone: every statement raises."""

    async def execute(self, *a, **k):
        raise OSError("void_counters_build: the database is down")

    async def rollback(self):
        pass


def _main_tree():
    with open(main.__file__, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def test_both_arms_carry_the_build_marker():
    """Both arms pass the constant and nothing else in main.py passes the
    key; the constant is bound once, to 2 (the train fails at once on a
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
    assert len(stores) == 1 and ast.unparse(binding.value) == "2", ast.unparse(binding)


def test_the_schema_requires_the_word_and_the_answer_carries_it():
    """HealthResponse declares it an int with no default, so an arm that left
    it out would raise rather than drop the key; the degraded answer, built
    for real, reads 2."""
    field = schemas.HealthResponse.model_fields.get(KEY)
    assert field is not None and field.annotation is int and field.is_required(), field
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer[KEY] == 2, answer
    answer.pop(KEY)
    with pytest.raises(pydantic.ValidationError):
        schemas.HealthResponse(**answer)


def test_the_version_answer_says_that_reverse_takes_a_voids_pay_back(monkeypatch):
    """/mod-version carries `reverses_void_pay` 1 as shipped: an int, not true
    (the client reads a number). With a build below 2 (R-051 alone) the key is
    gone, not 0, and nothing else of the answer moves."""
    answer = asyncio.run(main.get_mod_version())
    assert type(answer.get(PAY_WORD)) is int and answer[PAY_WORD] == 1, answer
    rest = {k: v for k, v in answer.items() if k != PAY_WORD}
    monkeypatch.setattr(main, CONST, 1)
    below = asyncio.run(main.get_mod_version())
    assert PAY_WORD not in below and below == rest, below
