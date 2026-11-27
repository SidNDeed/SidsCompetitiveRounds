"""BAN-MAIL-1 step 2: the read gate's BAN class.

The two GET ban routes (GET /api/v1/ban/me, GET /api/v1/ban/appeal) are read
by a banned account, which holds no session (a ban ends the account's
sessions): the gate must never refuse them for want of a read credential, in
any stage, and the never-loaded stage must not answer them 503. The handler's
own ban session check (main._ban_caller) decides. In log and enforce the
gate counts them by presence only: "ban_token" when X-Ban-Token rides along,
"other" otherwise; it reads no value of that header.

Each case runs a scratch GET route at the real template through the real
route class (read_gate_testkit.scratch_route), placed ahead of the real
route of that template (_scratch_first) so the stand-in answers and the
case reads the gate alone. Negative control: the same scratch handler at a
PUBLIC template is refused 401 under enforce.
"""
import contextlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import read_gate_testkit as K  # noqa: E402
import main  # noqa: E402
import read_gate  # noqa: E402

BAN_GETS = ("/api/v1/ban/me", "/api/v1/ban/appeal")


@contextlib.contextmanager
def _scratch_first(app, path):
    """read_gate_testkit.scratch_route, its route moved to the front of the
    route table: the two ban GETs are real routes since BAN-MAIL-1's steps 4
    and 6, and the first route of a template answers. The kit removes the
    scratch route by identity afterwards."""
    with K.scratch_route(app, path) as calls:
        routes = app.router.routes
        mine = routes[-1]
        assert getattr(mine, "path", None) == path
        routes.remove(mine)
        routes.insert(0, mine)
        yield calls


def _pass_branches():
    """The class tuples of read_gate()'s `if cls in (A, B, ...):` branches that end in a bare return (the
    branch that admits). Every `if` whose test names `cls` and whose body ends in a return of no value or of
    None is read: one testing `cls` in another form (==, a set, a named tuple, an attribute element) fails,
    naming it (FIX2 section 4). Each tuple element is a Name of read_gate."""
    import ast
    import inspect
    import textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(read_gate.read_gate)))
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.If) and node.body and isinstance(node.body[-1], ast.Return)
                and (node.body[-1].value is None or (isinstance(node.body[-1].value, ast.Constant)
                                                     and node.body[-1].value.value is None))):
            continue
        if not any(isinstance(n, ast.Name) and n.id == "cls" for n in ast.walk(node.test)):
            continue
        t = node.test
        ok = (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == "cls"
              and len(t.ops) == 1 and isinstance(t.ops[0], ast.In) and isinstance(t.comparators[0], ast.Tuple)
              and all(isinstance(e, ast.Name) for e in t.comparators[0].elts)
              and node.body[-1].value is None)
        assert ok, ("_pass_branches: an admitting branch tests cls in a form this reader does not know",
                    ast.unparse(t))
        out.append([getattr(read_gate, e.id) for e in t.comparators[0].elts])
    return out


def test_the_two_templates_are_class_ban_and_ungated():
    assert set(read_gate.BAN) == set(BAN_GETS)
    for t in BAN_GETS:
        assert read_gate.route_class(t) == read_gate.C_BAN, t
    assert read_gate.C_BAN in read_gate.UNGATED_CLASSES
    # the pass itself: the one branch of read_gate() that admits the ban class without reading the stage's
    # refusal; the
    # tuples UNGATED_CLASSES (the advert) and _UNKNOWN_EXEMPT (read by no function) do not decide it
    # every admitting branch is read (FIX2 section 4: the reader no longer drops a tuple of two, which hid
    # (OPEN, WRITE_ON_GET)); the ban class stands in exactly one of them
    passes = _pass_branches()
    assert len(passes) >= 1 and [read_gate.C_BAN in p for p in passes].count(True) == 1, passes
    assert read_gate.C_BAN not in read_gate._NO_OPERATOR_VERSION_EXEMPTION
    # no other named list holds them
    for name in ("OPEN", "WRITE_ON_GET", "ADMIN_SIGNED", "PORTAL", "INTERNAL_NAMED", "BOT_ONLY", "PLAYER", "PROBE"):
        assert not set(getattr(read_gate, name)) & set(BAN_GETS), name


@pytest.mark.parametrize("stage", ["off", "log", "enforce"])
@pytest.mark.parametrize("template", BAN_GETS)
def test_the_gate_passes_a_ban_get_in_every_stage(monkeypatch, stage, template):
    """With no credential and with an X-Ban-Token, the handler runs in each stage, and the census shows WHY: in
    log and enforce the two asks are counted by the ban class's presence words ('other', 'ban_token'), never
    refused (a route of another class is counted by its credential words, and refused in enforce); in off the
    gate counts nothing for any class, so off shows only that the handler runs. The stage never loaded is the
    next test."""
    with K.gate_env(monkeypatch, mode=stage):
        with _scratch_first(main.app, template) as calls:
            client = TestClient(main.app, raise_server_exceptions=False)
            for extra in ({}, {"X-Ban-Token": "a-ban-token"}):
                r = client.get(template, headers=K.headers(**extra))
                assert r.status_code == 200, (stage, extra, r.status_code, r.text)
            assert len(calls) == 2
        got = sorted((r["class"], r["refused"], r["count"]) for r in K.census_rows(route=template))
    assert got == ([] if stage == "off" else [("ban_token", False, 1), ("other", False, 1)]), (stage, got)


def test_the_never_loaded_stage_does_not_answer_503(monkeypatch):
    with K.gate_env(monkeypatch, mode="log") as (stub, _clock):
        stub.fail.add("mode")
        with _scratch_first(main.app, BAN_GETS[0]) as calls:
            client = TestClient(main.app, raise_server_exceptions=False)
            r = client.get(BAN_GETS[0], headers=K.headers())
            assert r.status_code == 200, r.text
            assert calls == [1]
        with K.scratch_route(main.app, "/api/v1/zz-ban-mail-public-scratch"):
            client = TestClient(main.app, raise_server_exceptions=False)
            r = client.get("/api/v1/zz-ban-mail-public-scratch", headers=K.headers())
            assert r.status_code == 503, (r.status_code, r.text)   # negative control: a PUBLIC route


@pytest.mark.parametrize("stage", ["log", "enforce"])
def test_counted_by_presence_only(monkeypatch, stage):
    with K.gate_env(monkeypatch, mode=stage):
        with _scratch_first(main.app, BAN_GETS[1]):
            client = TestClient(main.app, raise_server_exceptions=False)
            assert client.get(BAN_GETS[1], headers=K.headers(**{"X-Ban-Token": "x"})).status_code == 200
            assert client.get(BAN_GETS[1], headers=K.headers()).status_code == 200
        rows = K.census_rows(route=BAN_GETS[1])
        got = sorted((r["class"], r["refused"], r["count"]) for r in rows)
        assert got == [("ban_token", False, 1), ("other", False, 1)], rows


def test_negative_control_a_public_template_is_refused_under_enforce(monkeypatch):
    with K.gate_env(monkeypatch, mode="enforce"):
        with K.scratch_route(main.app, "/api/v1/zz-ban-mail-public-scratch") as calls:
            client = TestClient(main.app, raise_server_exceptions=False)
            r = client.get("/api/v1/zz-ban-mail-public-scratch", headers=K.headers(**{"X-Ban-Token": "x"}))
            assert r.status_code == 401 and calls == [], (r.status_code, r.text)
