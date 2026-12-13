"""The /health word that says this box serves the automatic log upload.

`auto_log` is the release train's acceptance signal for the automatic
post-match log upload: auto_logs.AUTO_LOG_REVISION on a build that mounts
POST /api/v1/logs/auto; 0 on a build that imports the module but does not
mount the route; absent on a build from before the route. It reads 2 on this
build, AUTOLOG-BIN-1, and 1 on the build before it, the revival. The train
reads 1 as the OLD build, 2 as the NEW one, and anything else as neither.

The word is DERIVED from the routing table that answers requests, not written
down beside it (#342), so it is the route's own signal (#438/#443): a box that
reads the revision is a box whose app routes the upload.

One mutant per arm of health_check: that arm alone answers 1, as the build
before this one did, and the check turns red and names the arm. The control
per arm replaces the word beside it, seat_evidence, and stays green.
"""
import ast
import inspect
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

from test_player_cards_server import _run                        # noqa: E402
import auto_logs                                                 # noqa: E402
import main                                                      # noqa: E402
import schemas                                                   # noqa: E402

# The revision this build's two arms must read. The build before it reads 1.
BUILD = 2
ARMS = ("ok", "degraded")


class _Up:
    async def execute(self, *a, **k):
        return None


class _Down:
    async def execute(self, *a, **k):
        raise OSError("database unreachable")


def _health(check=main.health_check):
    """(connected answer, degraded answer) as the response model renders them."""
    return (_run(check(db=_Up())).model_dump(),
            _run(check(db=_Down())).model_dump())


def _word_problems(check=main.health_check):
    """Each arm of a health_check whose word is not this build's, named by the
    `status` of its own answer; empty when both arms read it."""
    return [f"{answer['status']} arm reads {answer['auto_log']}"
            for answer in _health(check) if answer["auto_log"] != BUILD]


def _with_word(arm, key, value):
    """A copy of health_check that passes the constant `value` for the keyword
    `key` in one arm ("ok": the try body, "degraded": its handlers). It is
    compiled over main's own names and without its decorator, so it registers
    no route and main keeps its own."""
    tree = ast.parse(inspect.getsource(main.health_check))
    (check,) = tree.body
    check.decorator_list = []
    (tried,) = [s for s in check.body if isinstance(s, ast.Try)]
    (word,) = [k for s in (tried.body if arm == "ok" else tried.handlers)
               for k in ast.walk(s) if isinstance(k, ast.keyword) and k.arg == key]
    word.value = ast.copy_location(ast.Constant(value), word.value)
    names = dict(vars(main))
    exec(compile(tree, main.__file__, "exec"), names)
    return names["health_check"]


def _is_upload(r):
    return (getattr(r, "path", None) == "/api/v1/logs/auto"
            and "POST" in (getattr(r, "methods", None) or ()))


def test_both_arms_read_this_builds_revision():
    """The build mark of AUTOLOG-BIN-1. The lane adds no route, so this word
    alone tells the train this build from the one before it."""
    assert auto_logs.AUTO_LOG_REVISION == BUILD
    assert _word_problems() == []


@pytest.mark.parametrize("arm", ARMS)
def test_an_arm_that_answers_the_build_before_turns_the_check_red(arm):
    """The mutant per arm: that arm alone answers 1, and the check names it."""
    assert _word_problems(_with_word(arm, "auto_log", 1)) == [f"{arm} arm reads 1"]


@pytest.mark.parametrize("arm", ARMS)
def test_control_the_word_beside_it_replaced_leaves_the_check_green(arm):
    """The control: the same replacement of seat_evidence, the next word of
    that arm, changes that arm's answer and leaves this check green."""
    check = _with_word(arm, "seat_evidence", 7)
    read = {answer["status"]: answer["seat_evidence"] for answer in _health(check)}
    assert sorted(read) == ["degraded", "ok"]
    assert [a for a in ARMS if read[a] == 7] == [arm], read
    assert _word_problems(check) == []


def test_the_word_reports_the_route_it_is_named_after(monkeypatch):
    """BOTH arms, and the reddening twin must differ.

    With the route mounted both arms read the revision; with the same app's
    routing table stripped of that one route both read 0. A word that read
    the revision either way would be a stamp, true on a box that does not
    serve the upload (#342).
    """
    assert sum(1 for r in main.app.routes if _is_upload(r)) == 1
    mounted_up, mounted_down = _health()

    stripped = [r for r in main.app.router.routes if not _is_upload(r)]
    assert len(stripped) == len(main.app.router.routes) - 1
    monkeypatch.setattr(main.app.router, "routes", stripped)
    gone_up, gone_down = _health()

    assert (mounted_up["status"], mounted_down["status"]) == ("ok", "degraded")
    assert mounted_up["auto_log"] == auto_logs.AUTO_LOG_REVISION
    assert mounted_down["auto_log"] == auto_logs.AUTO_LOG_REVISION
    assert gone_up["auto_log"] == 0
    assert gone_down["auto_log"] == 0


def test_the_word_needs_the_real_handler_not_just_the_path(monkeypatch):
    """A different endpoint at the same path and method is not the upload."""
    import fastapi.routing as fr

    async def _other():
        return {}

    swapped = []
    for r in main.app.router.routes:
        if _is_upload(r):
            swapped.append(fr.APIRoute("/api/v1/logs/auto", _other, methods=["POST"]))
        else:
            swapped.append(r)
    monkeypatch.setattr(main.app.router, "routes", swapped)
    up, down = _health()
    assert up["auto_log"] == 0 and down["auto_log"] == 0


def test_the_word_is_declared_on_the_response_model():
    """An undeclared keyword never reaches the response; the negative control
    is a name that is not declared and must be missing from the same dump."""
    assert "auto_log" in schemas.HealthResponse.model_fields
    assert schemas.HealthResponse.model_fields["auto_log"].is_required()
    up, _ = _health()
    assert "auto_log" in up
    assert "auto_log_not_a_field" not in up
    assert "auto_log_not_a_field" not in schemas.HealthResponse.model_fields


def test_the_word_is_read_by_nothing_else_in_the_api():
    """It exists only to be probed (#306): the helper is named once for its
    definition and once per health arm, and the revision is read only by it."""
    src = inspect.getsource(main)
    assert src.count("_auto_log_health_word") == 3
    # the helper's docstring and its return statement, nothing else
    assert src.count("AUTO_LOG_REVISION") == 2
    assert inspect.getsource(auto_logs).count("AUTO_LOG_REVISION") == 1
