"""The build marker of the fair-play mends on /health (release train).

In the form of test_session_stats_build.py, with no database: both arms of health_check name _EVIDENCE_MENDS_BUILD
under the key evidence_mends_build, its value is 1, HealthResponse declares it as a required int, and the degraded
answer carries it. Nothing else that a probe can read tells this build from the one before it for certain: the key
`evidence_forget` moves with the data. Each mutant runs the same check on an edited text: one arm
without the keyword, either way round."""
import ast
import asyncio
from pathlib import Path

import pytest

import main
import schemas

KEY, CONST = "evidence_mends_build", "_EVIDENCE_MENDS_BUILD"
ARM = " %s=%s," % (KEY, CONST)
MAIN = Path(__file__).resolve().parents[1] / "api" / "main.py"


def _source():
    return MAIN.read_text(encoding="utf-8").replace("\r\n", "\n")


def _check_marker(src):
    tree = ast.parse(src)
    (health,) = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "health_check"]
    (tried,) = [n for n in ast.walk(health) if isinstance(n, ast.Try)]

    def named(nodes):
        return [ast.unparse(k.value) for n in nodes for k in ast.walk(n) if isinstance(k, ast.keyword) and k.arg == KEY]
    assert (named(tried.body), named(tried.handlers)) == ([CONST], [CONST]), "a health arm lacks the marker"
    values = [ast.unparse(n.value) for n in tree.body if isinstance(n, ast.Assign)
              and [ast.unparse(t) for t in n.targets] == [CONST]]
    assert values == ["1"], values


class _DownSession:
    async def execute(self, *a, **k):
        raise OSError("evidence_mends_build: the database is down")

    async def rollback(self):
        pass


def test_health_carries_the_marker_in_both_forms():
    _check_marker(_source())
    field = schemas.HealthResponse.model_fields[KEY]
    assert field.annotation is int and field.is_required()
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer[KEY] == main._EVIDENCE_MENDS_BUILD == 1


@pytest.mark.parametrize("cut", ("index", "rindex"))
def test_mutant_an_arm_without_the_marker_is_caught(cut):
    src = _source()
    assert src.count(ARM) == 2
    at = getattr(src, cut)(ARM)
    with pytest.raises(AssertionError, match="a health arm lacks the marker"):
        _check_marker(src[:at] + src[at + len(ARM):])
