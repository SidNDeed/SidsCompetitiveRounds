"""BAN-MAIL-1's /health word.

ban_mail_build: the module constant main._BAN_MAIL_BUILD (1), on both health_check arms, required by the
schema: release-train verification plumbing, build identity only (learnings 780, 794), equal on both roles.
The form is ALT-BAN-1's build test's (test_alt_ban_build_health_word.py)."""
import ast
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pydantic  # noqa: E402
import pytest  # noqa: E402

import main  # noqa: E402
import schemas  # noqa: E402
from test_alt_ban_build_health_word import _DownSession, _arms, _main_tree  # noqa: E402


def test_both_arms_carry_the_build_marker():
    tree = _main_tree()
    assert _arms(tree, "ban_mail_build") == (["_BAN_MAIL_BUILD"], ["_BAN_MAIL_BUILD"], 2)
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name)
              and n.id == "_BAN_MAIL_BUILD" and isinstance(n.ctx, ast.Store)]
    (binding,) = [n for n in tree.body if isinstance(n, ast.Assign)
                  and [ast.unparse(t) for t in n.targets] == ["_BAN_MAIL_BUILD"]]
    assert len(stores) == 1 and ast.unparse(binding.value) == "1", ast.unparse(binding)
    loads = [n for n in ast.walk(tree) if isinstance(n, ast.Name)
             and n.id == "_BAN_MAIL_BUILD" and isinstance(n.ctx, ast.Load)]
    assert len(loads) == 2, len(loads)          # the two arms and nothing else reads it (#306)


def test_the_schema_requires_the_word_and_the_answer_carries_it():
    field = schemas.HealthResponse.model_fields.get("ban_mail_build")
    assert field is not None and field.annotation is int and field.is_required(), field
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer["ban_mail_build"] == 1, answer
    answer.pop("ban_mail_build")
    with pytest.raises(pydantic.ValidationError):        # negative control: without the word, refused
        schemas.HealthResponse(**answer)
