"""An advisory observation never stops a result (client fold fix 1, H1).

Every report kind that carries a telemetry blob (the 2v2 report's four seat
blobs, the 1v2 report's three, the FFA entry's inline telemetry) takes a value
that fails its own field's declaration (wrong type, outside its bound, over its
length, not finite) in any field of a blob, a blob that is not an object, and
the 2v2 and 1v2 reports' point_timeline and point_times, as "not recorded"
(None) and validates the report exactly as one without that field. Every
signed or required field keeps its declaration and its 422. Numbers stand under
schemas.null_scalars_over_bound, streams under _sample_stream_ceiling, the rest
(a blob that is no object, death_times) under NotRecordedWhenInvalid.

The cases are generated from the models' own field lists, so a blob field or a
seat blob added later without a rule turns the census red, and its bad-value
cases with it. The route half (the game recorded, the
column NULL) runs on PostgreSQL in test_title_ladder_hooks_live.py (2v2, FFA)
and test_ovt_abandoned_horizon.py (1v2).
"""
import ast
import asyncio
import contextlib
import hashlib
import hmac
import inspect
import io
import json
import math
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

import main
import schemas

BLOB = schemas.TeamPlayerTelemetry
POINT_FIELDS = ("point_timeline", "point_times")
REPORTS = {"2v2": schemas.TeamMatchReport, "1v2": schemas.OvtMatchReport,
           "FFA": schemas.FfaMatchReport}
MAIN_PY = Path(main.__file__)

S = ["7656119000000%04d" % i for i in range(1, 5)]


def _pd(steam):
    return {"steam_id": steam, "display_name": "obs" + steam[-2:]}


def _base(kind):
    """A minimal valid body of each report kind."""
    if kind == "2v2":
        return {"series_id": "s-obs", "t1a": _pd(S[0]), "t1b": _pd(S[1]), "t2a": _pd(S[2]),
                "t2b": _pd(S[3]), "t1_rounds_won": 5, "t2_rounds_won": 2, "winner_team": 1,
                "photon_room_id": "team_obs_000001_r1", "reported_by_steam_id": S[0]}
    if kind == "1v2":
        return {"series_id": "s-obs", "solo": _pd(S[0]), "duo_a": _pd(S[1]),
                "duo_b": _pd(S[2]), "solo_rounds_won": 4, "duo_rounds_won": 2,
                "winner_side": 1, "photon_room_id": "ovt_obs_000001_r1",
                "reported_by_steam_id": S[0]}
    return {"lobby_id": "l-obs", "winner_steam_id": S[0], "reported_by_steam_id": S[0],
            "photon_room_id": "ffa_obs_r1",
            "players": [{"steam_id": s, "slot": i, "rounds_won": 3 - i, "points_total": 6 - 2 * i}
                        for i, s in enumerate(S[:3])]}


def _names_blob(annotation):
    """True when `annotation` names the blob model anywhere."""
    return annotation is BLOB or any(_names_blob(a) for a in getattr(annotation, "__args__", ()))


def _blob_fields(model):
    """The fields of `model` whose type names the blob model."""
    return [n for n, i in model.model_fields.items() if _names_blob(i.annotation)]


def _slots():
    """(kind, path) of every blob a report kind carries: a top-level seat
    field, or players[i].telemetry for the FFA entry."""
    out = []
    for kind, model in REPORTS.items():
        for name in _blob_fields(model):
            out.append((kind, (name,)))
    for name in _blob_fields(schemas.FfaPlayerEntry):
        out.extend([("FFA", ("players", 0, name)), ("FFA", ("players", 2, name))])
    return out


def _put(body, path, value):
    at = body
    for step in path[:-1]:
        at = at[step]
    at[path[-1]] = value


def _get(obj, path):
    for step in path:
        obj = obj[step] if isinstance(step, int) else getattr(obj, step)
    return obj


def _decl(info):
    """(python type, ge, le, max_length) from the field's own declaration."""
    ge = le = ml = None
    for m in info.metadata:
        ge = getattr(m, "ge", ge)
        le = getattr(m, "le", le)
        ml = getattr(m, "max_length", ml)
    base = [a for a in (info.annotation.__args__ if hasattr(info.annotation, "__args__")
                        else (info.annotation,)) if a is not type(None)]
    return base[0], ge, le, ml


def _bad_values(info):
    """(label, value) of every kind of bad value the field's declaration
    refuses: wrong type, below, above, overlong, not finite."""
    typ, ge, le, ml = _decl(info)
    out = []
    if typ in (int, float):
        out += [("wrong_type", "not-a-number"), ("wrong_type_list", [1])]
        if ge is not None:
            out.append(("below", ge - 1))
        if le is not None:
            out.append(("above", le + 1))
        out += [("not_finite_nan", float("nan")), ("not_finite_inf", float("inf"))]
    elif typ is str:
        out += [("wrong_type", 5), ("wrong_type_object", {"a": 1})]
        if ml is not None:
            out.append(("overlong", "1" * (ml + 1)))
    else:
        raise AssertionError(f"no bad values for {typ}")
    return out


def _at_bound_values(info, name):
    typ, ge, le, ml = _decl(info)
    if typ is int:
        return [v for v in (ge, le) if v is not None] or [0]
    if typ is float:
        return [float(v) for v in (ge, le) if v is not None] or [0.0]
    # a stream of exactly max_length characters, in the field's own parts per token
    one, last = ("1:1", "1:11") if schemas.sample_field_arity(name) == 2 else ("1", "11")
    full = (one + ",") * ((ml - len(last)) // (len(one) + 1)) + last
    assert len(full) == ml, (name, len(full))
    return [full]


BLOB_CASES = [(kind, path, field, label, value)
              for kind, path in _slots()
              for field, info in BLOB.model_fields.items()
              for label, value in _bad_values(info)]
POINT_CASES = [(kind, field, label, value)
               for kind in ("2v2", "1v2")
               for field in POINT_FIELDS
               for label, value in _bad_values(REPORTS[kind].model_fields[field])]


def _id(case):
    kind, path, field, label = case[:4]
    return "-".join([kind, ".".join(map(str, path)), field, label])


# ── the rule, per kind, slot, field and bad value ─────────────────────────────

def _dotted(path):
    """("players", 2, "telemetry") -> "players[2].telemetry"."""
    out = ""
    for step in path:
        out += f"[{step}]" if isinstance(step, int) else (f".{step}" if out else step)
    return out


@pytest.mark.parametrize("case", BLOB_CASES, ids=[_id(c) for c in BLOB_CASES])
def test_a_bad_blob_value_is_not_recorded_and_the_report_validates(case):
    kind, path, field, _label, value = case
    other = "fps_timeline" if field != "fps_timeline" else "ping_timeline"
    body = _base(kind)
    _put(body, path, {field: value, other: "60,61"})
    report = REPORTS[kind].model_validate(body)
    blob = _get(report, path)
    assert blob is not None, "the blob was dropped for one bad field"
    assert getattr(blob, field) is None
    assert getattr(blob, other) == "60,61", "a valid sibling field was lost"
    names = schemas.not_recorded_fields(report, body)
    assert names == [_dotted(path) + "." + field], names


@pytest.mark.parametrize("kind,path", _slots(), ids=["%s-%s" % (k, ".".join(map(str, p)))
                                                       for k, p in _slots()])
@pytest.mark.parametrize("value", ["blob", 5, [1, 2], True], ids=["str", "int", "list", "bool"])
def test_a_blob_that_is_not_an_object_is_not_recorded(kind, path, value):
    body = _base(kind)
    _put(body, path, value)
    report = REPORTS[kind].model_validate(body)
    assert _get(report, path) is None
    assert schemas.not_recorded_fields(report, body) == [_dotted(path)]


def test_a_valid_report_names_nothing():
    for kind, path in _slots():
        body = _base(kind)
        _put(body, path, {"kills": 2000, "death_times": "1" * 512, "active_seconds": 0})
        assert schemas.not_recorded_fields(REPORTS[kind].model_validate(body), body) == []


@pytest.mark.parametrize("case", POINT_CASES, ids=["%s-%s-%s" % c[:3] for c in POINT_CASES])
def test_a_bad_point_field_is_not_recorded_and_the_report_validates(case):
    kind, field, _label, value = case
    body = _base(kind)
    body[field] = value
    other, good = ("point_times", "12") if field == "point_timeline" else ("point_timeline", "1:0")
    body[other] = good
    report = REPORTS[kind].model_validate(body)
    assert getattr(report, field) is None and getattr(report, other) == good
    assert schemas.not_recorded_fields(report, body) == [field]


@pytest.mark.parametrize("kind,path", _slots(), ids=["%s-%s" % (k, ".".join(map(str, p)))
                                                       for k, p in _slots()])
def test_a_value_at_its_bound_is_kept_as_today(kind, path):
    for field, info in BLOB.model_fields.items():
        for value in _at_bound_values(info, field):
            body = _base(kind)
            _put(body, path, {field: value})
            blob = _get(REPORTS[kind].model_validate(body), path)
            assert getattr(blob, field) == value, (field, value)
    for kind2 in ("2v2", "1v2"):
        for field in POINT_FIELDS:
            [value] = _at_bound_values(REPORTS[kind2].model_fields[field], field)
            body = _base(kind2)
            body[field] = value
            assert getattr(REPORTS[kind2].model_validate(body), field) == value


def test_a_number_sent_as_text_is_not_recorded_and_a_whole_float_is_read():
    body = _base("2v2")
    body["t1a_telemetry"] = {"kills": "7", "active_seconds": 3, "ping_avg": 20.0}
    blob = schemas.TeamMatchReport.model_validate(body).t1a_telemetry
    assert (blob.kills, blob.active_seconds, blob.ping_avg) == (None, 3.0, 20)
    assert schemas.not_recorded_fields(schemas.TeamMatchReport.model_validate(body), body) == ["t1a_telemetry.kills"]


def test_the_strict_json_reader_refuses_a_wrong_observation_in_a_held_body():
    """main._qdig_strict_model reads a held body through held_report_strict.
    The body is the server's own dump, so no rule of intake had work left: a
    value its field refuses there was not written by the server, blob or not.
    A time stays readable from its string form."""
    body = _base("2v2")
    body["started_at"] = "2026-11-20T00:00:00Z"
    body["t1a_telemetry"] = {"deaths": 3, "death_times": "12.5,40"}
    rep = schemas.held_report_strict(schemas.TeamMatchReport, json.dumps(body))
    assert rep.started_at is not None
    assert (rep.t1a_telemetry.deaths, rep.t1a_telemetry.death_times) == (3, "12.5,40")
    for wrong in ({"t1a_telemetry": {"kills": 2001}}, {"t1a_telemetry": {"kills": "7"}},
                  {"t1a_telemetry": {"death_times": 5}}, {"t1a_telemetry": "blob"},
                  {"point_times": "1" * 513}, {"t1_rounds_won": "5"}):
        with pytest.raises(ValidationError):
            schemas.held_report_strict(schemas.TeamMatchReport, json.dumps(dict(body, **wrong)))


# ── controls: every signed or required field keeps its 422 ───────────────────

CONTROLS = [
    ("2v2", ("t1_rounds_won",), 11), ("2v2", ("winner_team",), 3),
    ("2v2", ("reported_by_steam_id",), "9" * 21), ("2v2", ("t1a", "steam_id"), "9" * 21),
    ("2v2", ("series_id",), None), ("2v2", ("photon_room_id",), "r" * 65),
    ("1v2", ("solo_rounds_won",), -1), ("1v2", ("winner_side",), 0),
    ("1v2", ("reported_by_steam_id",), None), ("1v2", ("duo_b", "steam_id"), 5),
    ("FFA", ("players", 0, "kills"), 2001), ("FFA", ("players", 1, "rounds_won"), 21),
    ("FFA", ("players", 2, "steam_id"), "9" * 21), ("FFA", ("winner_steam_id",), None),
    ("FFA", ("players",), []),
]


@pytest.mark.parametrize("kind,path,value", CONTROLS,
                         ids=["%s-%s" % (k, ".".join(map(str, p))) for k, p, _v in CONTROLS])
@pytest.mark.parametrize("beside", [False, True], ids=["alone", "beside_a_bad_observation"])
def test_a_signed_or_required_field_out_of_its_bound_is_still_refused(kind, path, value, beside):
    """The signed or required field answers 422 and the refusal names that
    field alone; beside a bad observation in the kind's first blob, which the
    rule takes as not recorded, too. (The "alone" half is the control: green
    with or without the rule.)"""
    body = _base(kind)
    if beside:
        first = next(p for k, p in _slots() if k == kind)
        _put(body, first, {"kills": 9999})
    if value is None:
        at = body
        for step in path[:-1]:
            at = at[step]
        del at[path[-1]]
    else:
        _put(body, path, value)
    with pytest.raises(ValidationError) as exc:
        REPORTS[kind].model_validate(body)
    locs = [e["loc"] for e in exc.value.errors()]
    assert locs and all(loc[:len(path)] == path for loc in locs), locs


def test_the_signature_reads_the_same_canonical_with_a_bad_observation(monkeypatch):
    """The 2v2 canonical: a report whose observation was taken as not
    recorded verifies under its signature; a changed signed field does not."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "obs-test-key")
    body = _base("2v2")
    msg = (f"{S[0]}:{S[1]}:{S[2]}:{S[3]}:5:2:true:{S[0]}:team_obs_000001_r1:1:s-obs")
    body["hmac_signature"] = hmac.new(b"obs-test-key", msg.encode(), hashlib.sha256).hexdigest()
    body["t2b_telemetry"] = {"kills": -5, "death_times": "9" * 600}
    with contextlib.redirect_stdout(io.StringIO()):
        assert main._verify_team_hmac(schemas.TeamMatchReport.model_validate(body))
        body["t2_rounds_won"] = 3
        assert not main._verify_team_hmac(schemas.TeamMatchReport.model_validate(body))


# ── the census, from the models' own field lists ──────────────────────────────

def _schema_models():
    return [c for _n, c in inspect.getmembers(schemas, inspect.isclass)
            if issubclass(c, BaseModel) and c.__module__ == schemas.__name__]


def _rules_of(model, name, streams):
    """The rules the field stands under, by name."""
    return [rule for rule, there in (
        ("number", name in schemas.advisory_numeric_fields(model)), ("stream", name in streams),
        ("declaration", schemas.carries_not_recorded_rule(model.model_fields[name]))) if there]


def test_census_every_blob_field_stands_under_exactly_one_rule():
    ruled = {n: _rules_of(BLOB, n, schemas.TEAM_SAMPLE_FIELDS) for n in BLOB.model_fields}
    assert not {n: r for n, r in ruled.items() if len(r) != 1}, ruled
    for kind in ("2v2", "1v2"):
        for n in POINT_FIELDS:
            assert _rules_of(REPORTS[kind], n, schemas.POINT_SAMPLE_FIELDS) == ["stream"], (kind, n)
    assert len(BLOB.model_fields) >= 17, sorted(BLOB.model_fields)


def test_census_every_blob_and_death_times_carry_the_declaration_rule_and_nothing_else_does():
    want = {
        "TeamPlayerTelemetry": {"death_times"},
        "TeamMatchReport": {"t1a_telemetry", "t1b_telemetry", "t2a_telemetry", "t2b_telemetry"},
        "OvtMatchReport": {"solo_telemetry", "duo_a_telemetry", "duo_b_telemetry"},
        "FfaPlayerEntry": {"telemetry"},
    }
    got, blob_typed = {}, {}
    for model in _schema_models():
        ruled = {n for n, i in model.model_fields.items() if schemas.carries_not_recorded_rule(i)}
        if ruled:
            got[model.__name__] = ruled
        if model is not BLOB and _blob_fields(model):
            blob_typed[model.__name__] = set(_blob_fields(model))
    assert got == want, got
    for name, fields in blob_typed.items():
        assert fields <= got.get(name, set()), (name, fields)
    assert {k for k, _p in _slots()} == set(REPORTS), _slots()


# ── R4: one log line per request, kind and names, never a value ──────────────

class _Req:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


def _log(kind, report, request):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        asyncio.run(main._log_not_recorded(kind, report, request))
    return buf.getvalue().splitlines()


def test_the_api_logs_one_line_naming_the_kind_and_the_fields_never_a_value():
    body = _base("FFA")
    body["players"][1]["telemetry"] = {"kills": 123456, "death_times": "x" * 777, "ping_avg": 9}
    report = schemas.FfaMatchReport.model_validate(body)
    lines = _log("FFA", report, _Req(body))
    assert lines == ["[REPORT-OBS] FFA report: taken as not recorded: "
                     "players[1].telemetry.kills, players[1].telemetry.death_times"], lines
    assert "123456" not in lines[0] and "xxx" not in lines[0]
    body = _base("2v2")
    body.update(t1b_telemetry="oops", point_timeline=7)
    lines = _log("2v2", schemas.TeamMatchReport.model_validate(body), _Req(body))
    assert lines == ["[REPORT-OBS] 2v2 report: taken as not recorded: "
                     "t1b_telemetry, point_timeline"], lines


def test_no_line_without_a_drop_or_without_a_request():
    body = _base("1v2")
    body["solo_telemetry"] = {"kills": 2000}
    report = schemas.OvtMatchReport.model_validate(body)
    assert _log("1v2", report, _Req(body)) == []
    body["solo_telemetry"] = {"kills": 2001}
    report = schemas.OvtMatchReport.model_validate(body)
    assert _log("1v2", report, None) == []
    assert len(_log("1v2", report, _Req(body))) == 1


def _own_nodes(fn):
    """The nodes of `fn`'s own body, not those of a function nested in it."""
    todo = list(fn.body)
    while todo:
        n = todo.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            todo.extend(ast.iter_child_nodes(n))


def _obs_calls(tree):
    """(innermost enclosing function, call) of every call of _log_not_recorded."""
    return [(fn.name, n) for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
            for n in _own_nodes(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id == "_log_not_recorded"]


def _carries_rule(annotation, seen=None):
    """True when `annotation` is, or holds, a schemas model with a field under
    schemas.NotRecordedWhenInvalid (a seat blob, death_times)."""
    seen = set() if seen is None else seen
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation in seen:
            return False
        seen.add(annotation)
        return any(schemas.carries_not_recorded_rule(i) or _carries_rule(i.annotation, seen)
                   for i in annotation.model_fields.values())
    return any(_carries_rule(a, seen) for a in getattr(annotation, "__args__", ()))


def _report_obs_routes(app):
    """{path: endpoint} of every POST route whose parameters take a model that carries the rule."""
    from fastapi.routing import APIRoute
    out = {}
    for r in app.routes:
        if isinstance(r, APIRoute) and "POST" in r.methods and any(
                _carries_rule(p.annotation) for p in inspect.signature(r.endpoint).parameters.values()):
            out[r.path] = r.endpoint
    return out


def _construction_problems(app, tree):
    out = []
    routes = _report_obs_routes(app)
    want = {"/api/v1/team/matches": "2v2", "/api/v1/ovt/matches": "1v2", "/api/v1/ffa/matches": "FFA"}
    if set(routes) != set(want):
        out.append("report routes taking a blob: %s" % sorted(routes))
    for path, endpoint in sorted(routes.items()):
        kind = getattr(endpoint, "report_obs_kind", None)
        if kind is None or (path in want and kind != want[path]):
            out.append("%s is served without _report_obs_after_answer(%r)" % (path, want.get(path)))
    calls = _obs_calls(tree)
    if [(f, ast.unparse(c)) for f, c in calls] != [
            ("answered", "_log_not_recorded(kind, given.get('report'), given.get('request'))")]:
        out.append("_log_not_recorded is called outside the decorator's answered: %s"
                   % [(f, ast.unparse(c)) for f, c in calls])
    deco = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_report_obs_after_answer"), None)
    answered = next((n for n in ast.walk(deco) if isinstance(n, ast.AsyncFunctionDef)), None) if deco else None
    if answered is None:
        out.append("no _report_obs_after_answer")
    else:
        first = answered.body[0]
        if not (isinstance(first, ast.Assign) and ast.unparse(first) == "answer = await route(*args, **kwargs)"):
            out.append("answered does not await the route before anything else")
        guard = answered.body[1] if len(answered.body) > 1 else None
        if not isinstance(guard, ast.Try) or [ast.unparse(h.type) for h in guard.handlers] != ["Exception"] \
                or any(isinstance(h, ast.Try) for h in ast.walk(first)):
            out.append("the line is not written inside one guard after the answer")
    return out


def test_the_line_is_written_only_after_the_route_has_answered_by_construction():
    assert _construction_problems(main.app, ast.parse(MAIN_PY.read_text(encoding="utf-8"))) == []


def _mutated_tree(old, new):
    text = MAIN_PY.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    return ast.parse(text.replace(old, new))


def test_the_construction_test_reds_on_a_call_back_inside_a_route_body():
    tree = _mutated_tree('        raise HTTPException(403, "Invalid team match signature")\n',
                         '        raise HTTPException(403, "Invalid team match signature")\n'
                         '    await _log_not_recorded("2v2", report, request)\n')
    assert any("outside the decorator" in p for p in _construction_problems(main.app, tree))


def test_the_construction_test_reds_on_a_line_written_before_the_route_runs():
    tree = _mutated_tree("            answer = await route(*args, **kwargs)\n",
                         "            await _log_not_recorded(kind, args[0] if args else None, None)\n"
                         "            answer = await route(*args, **kwargs)\n")
    assert any("before anything else" in p or "outside the decorator" in p
               for p in _construction_problems(main.app, tree))


def test_the_construction_test_reds_on_a_route_taking_a_blob_without_the_decorator(monkeypatch):
    from fastapi import FastAPI
    app = FastAPI()
    for r in main.app.routes:
        app.router.routes.append(r)

    @app.post("/api/v1/obs-probe")
    async def probe(report: schemas.TeamMatchReport):  # noqa: ARG001
        return {}

    @app.post("/api/v1/obs-probe-carried")
    @main._report_obs_after_answer("2v2")
    async def probe_carried(report: schemas.TeamMatchReport):  # noqa: ARG001
        return {}

    probs = _construction_problems(app, ast.parse(MAIN_PY.read_text(encoding="utf-8")))
    assert any(p.startswith("/api/v1/obs-probe is served without") for p in probs), probs
    # control: the same route under the decorator is named by the census and not refused
    assert {"/api/v1/obs-probe", "/api/v1/obs-probe-carried"} <= set(_report_obs_routes(app))
    assert not any(p.startswith("/api/v1/obs-probe-carried is served without") for p in probs), probs


_PATHS = {"2v2": "/api/v1/team/matches", "1v2": "/api/v1/ovt/matches", "FFA": "/api/v1/ffa/matches"}


def _endpoint(kind):
    """What FastAPI calls for the route: the registered endpoint."""
    return _report_obs_routes(main.app)[_PATHS[kind]]


def test_the_decorator_keeps_the_signature_fastapi_reads():
    for name, kind in (("submit_team_match", "2v2"), ("submit_ovt_match", "1v2"), ("submit_ffa_match", "FFA")):
        fn = _endpoint(kind)
        assert fn.report_obs_kind == kind
        assert list(inspect.signature(fn).parameters) == ["report", "request", "db"], name
        assert inspect.iscoroutinefunction(fn), name
        # the module name stays the route body (_keep_route_body): readers of its compiled code
        # and direct callers see the body
        assert getattr(main, name) is fn.__wrapped__ and not hasattr(getattr(main, name), "report_obs_kind"), name


# ── the line only for a request the route answered without refusing (R2-M2) ──

from fastapi import HTTPException  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

_ROUTES = {"2v2": ("submit_team_match", "_verify_team_hmac", "_settle_team_report"),
           "1v2": ("submit_ovt_match", "_verify_ovt_hmac", "_settle_ovt_report"),
           "FFA": ("submit_ffa_match", "_verify_ffa_hmac", None)}
_REFUSED_OBS = {"2v2": ("t1a_telemetry", "t1a_telemetry.kills"),
                "1v2": ("solo_telemetry", "solo_telemetry.kills"),
                "FFA": (None, "players[1].telemetry.kills")}
SERIES = "00000000-0000-4000-8000-0000000000a1"
LOBBY = "00000000-0000-4000-8000-0000000000f1"


class _Rows:
    def __init__(self, rows=(), mapping=None):
        self._rows, self._mapping = list(rows), mapping

    def all(self):
        return self._rows

    def mappings(self):
        return self

    def scalars(self):
        return self

    def first(self):
        return self._mapping


# main's ban gates (8cc3c800 and be9f5759 of 18 Nov and their followers, joined at ecc5ab00) run before the stage a
# node drives: the shared identity lock, one statement per steam id, then the ban read. The world answers them as
# main writes them now (lock taken, no active ban) without taking a queued result, so the queued rows reach the
# statements the stages were written for. test_the_world_answers_main_s_gate_statements_as_they_stand holds the text.
_GATE_STATEMENTS = ("SELECT pg_advisory_xact_lock(", "SELECT pg_advisory_xact_lock_shared(",
                    "SELECT pb.steam_id, pb.reason FROM player_bans pb ")
_OBS_MUTANT = False     # set by test_each_join_node_reaches_its_stage_and_bites alone
_REACHED = []           # the world's stand-ins that ran in the last _drive
_CURRENT = [None]       # the kind test_the_world_answers_main_s_gate_statements_as_they_stand drives


class _Db:
    """A session stand-in: each execute answers the next queued result; a ban gate's statement answers empty."""

    def __init__(self, *results):
        self.results, self.info, self.gates = list(results), {}, 0

    async def execute(self, statement=None, *_a, **_k):
        if str(statement).startswith(_GATE_STATEMENTS):
            self.gates += 1
            return _Rows()
        return self.results.pop(0) if self.results else _Rows()


class _NoDeadline:
    def __init__(self, _db):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False


class _PRow:
    def __init__(self, steam):
        self.steam_id, self.id = steam, "id-" + steam


def _route_body(kind, stage):
    body = _base(kind)
    field, _name = _REFUSED_OBS[kind]
    if kind == "FFA":
        body["lobby_id"] = "not-a-uuid" if stage == "refused_400" else LOBBY
        body["players"][1]["telemetry"] = {"kills": 2001}
    else:
        body[field] = {"kills": 2001}
        if stage != "refused_in_settle":
            body["series_id"] = SERIES
    body["hmac_signature"] = "0" * 64
    return body


def _drive(monkeypatch, kind, stage="settled", *, session_ok=True, sig_ok=True, window_status=202):
    """Calls the route as FastAPI does (by name, through its decorator) with
    the checks before `stage` stubbed to pass. Stages: settled (the settle body
    answers), window (the window receive answers 202), duplicate (2v2/1v2: the
    settle body answers its duplicate answer; FFA: the replay echo answers),
    refused_in_settle (2v2/1v2: the real settle body's first refusal, 400),
    refused_in_window (2v2/1v2: the real window receive's 404), refused_400,
    refused_404, refused_403_later (FFA: the real 400 lobby_id parse, the real
    404 players lookup, the real 403 after the lobby lock). Returns
    (outcome, REPORT-OBS lines)."""
    route, verify, settle = _ROUTES[kind]
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "obs-route-key")
    _REACHED.clear()
    ctx = {}

    async def _mutant_line():
        # the mutant of test_each_join_node_reaches_its_stage_and_bites: the stage writes the line itself
        if _OBS_MUTANT:
            await main._log_not_recorded(kind, ctx["report"], ctx["request"])

    import soft_check_standin

    def _session_judge(*_a, **_k):
        if not session_ok:
            raise HTTPException(401, "Steam session required")

    # the shared stand-in records every keyword the route passes (the ban census's form)
    session = soft_check_standin.SoftCheckStandIn(behave=_session_judge)

    async def nothing(*_a, **_k):
        return None

    async def answer(value):
        return value

    monkeypatch.setattr(main, "_check_steam_session", session)
    monkeypatch.setattr(main, "_ffa_settle_due_windows_for_report", nothing)
    if sig_ok:
        monkeypatch.setattr(main, verify, lambda _r: "v2")
    db = _Db()
    if kind != "FFA":
        if stage in ("settled", "duplicate"):
            reply = {"settled": kind} if stage == "settled" else {"settled": kind, "message": "Already recorded"}
            monkeypatch.setattr(main, "_report_window_receive", lambda *_a, **_k: answer(None))
            monkeypatch.setattr(main, settle, lambda *_a, **_k: answer(reply))
        elif stage == "window":
            monkeypatch.setattr(main, "_report_window_receive",
                                lambda *_a, **_k: answer(JSONResponse(status_code=window_status, content={"status": "journaled"})))
        elif stage == "refused_in_window":
            room = _base(kind)["photon_room_id"].rsplit("_", 2)[0]
            series = {"hold_v2": True, "hold_room": room, "photon_room_id": room,
                      "t1a_id": 1, "t1b_id": 2, "t2a_id": 3, "t2b_id": 4, "solo_id": 1, "duo_a_id": 2, "duo_b_id": 3}
            db = _Db(_Rows(mapping=series))
            monkeypatch.setattr(main._match_hold, "database_deadline", _NoDeadline)

            async def guard(*_a, **_k):
                _REACHED.append("window identities")
                await _mutant_line()
                return {}

            monkeypatch.setattr(main._match_hold, "_guard_identities", guard)
        # refused_in_settle: the real window receive (None for a series id that does not parse)
        # and the real settle body, whose first statement refuses it with 400.
    else:
        players = [_PRow(s) for s in S[:3]]
        lobby = {"member_ids": ["m1", "m2", "m3"], "status": "active"}

        async def no_subject(_db, **kw):
            if stage == "refused_403_later" and "affected_player_ids" in kw:
                _REACHED.append("lobby subject")
                await _mutant_line()
                raise HTTPException(403, "service account in the lobby")

        async def echo(*_a, **_k):
            _REACHED.append("replay echo")
            await _mutant_line()
            return {"replay": True}

        monkeypatch.setattr(main, "_assert_no_service_subject", no_subject)
        if stage == "refused_404":
            db = _Db(_Rows([]))
        elif stage in ("refused_403_later", "duplicate"):
            db = _Db(_Rows(players), _Rows(players))
            monkeypatch.setattr(main, "_ffa_lock_lobby_slot", lambda *_a, **_k: answer((lobby, 1)))
            monkeypatch.setattr(main, "_ffa_replay_echo", echo)
    body = _route_body(kind, stage)
    report = REPORTS[kind].model_validate(body)
    ctx["report"], ctx["request"] = report, _Req(body)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            got = asyncio.run(_endpoint(kind)(report=report, request=ctx["request"], db=db))
            outcome = ("answer", getattr(got, "status_code", got))
        except HTTPException as ex:
            outcome = ("refused", ex.status_code, ex.detail)
    # the three report routes are no exits: no session check of theirs lets a banned account through
    assert not any(kw.get("banned_ok") is True for kw in session.keywords()), session.keywords()
    return outcome, [ln for ln in buf.getvalue().splitlines() if ln.startswith("[REPORT-OBS]")]


def _one(kind):
    return [f"[REPORT-OBS] {kind} report: taken as not recorded: {_REFUSED_OBS[kind][1]}"]


@pytest.mark.parametrize("refusal", ["no_session", "bad_signature"])
@pytest.mark.parametrize("kind", sorted(_ROUTES))
def test_a_refused_request_writes_no_line_and_keeps_its_refusal(monkeypatch, kind, refusal):
    outcome, lines = _drive(monkeypatch, kind, session_ok=refusal != "no_session", sig_ok=False)
    want = (401, "Steam session required") if refusal == "no_session" else (403, _BAD_SIGNATURE[kind])
    # the refusal's OWN detail, not its status alone: no node is green on another stage's refusal
    assert outcome[:2] == ("refused", want[0]) and outcome[2] == want[1], outcome
    assert lines == [], lines


_BAD_SIGNATURE = {"2v2": "Invalid team match signature", "1v2": "Invalid 1v2 match signature",
                  "FFA": "Invalid FFA match signature"}
# A stage whose refusal's detail another stage also raises (the window receive's 404 and the settle body's
# player lookup both say "One or more players not registered") also proves the world's stand-in of that stage ran.
_STAGE_SEEN = {"refused_in_window": "window identities", "refused_403_later": "lobby subject"}

_LATER = [("2v2", "refused_in_settle", 400, "Invalid series_id format"),
          ("2v2", "refused_in_window", 404, "One or more players not registered"),
          ("1v2", "refused_in_settle", 400, "Invalid series_id format"),
          ("1v2", "refused_in_window", 404, "One or more players not registered"),
          ("FFA", "refused_400", 400, "Invalid lobby_id format"),
          ("FFA", "refused_404", 404, "One or more players not registered"),
          ("FFA", "refused_403_later", 403, "service account in the lobby")]


@pytest.mark.parametrize("kind,stage,status,detail", _LATER, ids=["%s-%s" % c[:2] for c in _LATER])
def test_a_later_refusal_writes_no_line_and_keeps_its_refusal(monkeypatch, kind, stage, status, detail):
    outcome, lines = _drive(monkeypatch, kind, stage)
    assert outcome[:2] == ("refused", status) and detail in str(outcome[2]), outcome
    assert stage not in _STAGE_SEEN or _STAGE_SEEN[stage] in _REACHED, (stage, _REACHED)
    assert lines == [], lines


@pytest.mark.parametrize("kind", ["2v2", "1v2"])
def test_a_settled_answer_writes_exactly_one_line(monkeypatch, kind):
    outcome, lines = _drive(monkeypatch, kind, "settled")
    assert outcome == ("answer", {"settled": kind}), outcome
    assert lines == _one(kind), lines


@pytest.mark.parametrize("kind", ["2v2", "1v2"])
def test_an_accepted_window_answer_writes_exactly_one_line(monkeypatch, kind):
    outcome, lines = _drive(monkeypatch, kind, "window")
    assert outcome == ("answer", 202), outcome
    assert lines == _one(kind), lines


@pytest.mark.parametrize("kind", sorted(_ROUTES))
def test_a_duplicate_answer_writes_exactly_one_line(monkeypatch, kind):
    """A duplicate answer is an answer the route returned without refusing:
    it writes the line once, like a settled one."""
    outcome, lines = _drive(monkeypatch, kind, "duplicate")
    assert outcome[0] == "answer", outcome
    assert kind != "FFA" or (outcome[1] == {"replay": True} and "replay echo" in _REACHED), (outcome, _REACHED)
    assert lines == _one(kind), lines


def test_a_returned_answer_of_status_400_or_above_writes_no_line(monkeypatch):
    """None of the three routes returns one today (each refusal is raised; the
    window receive returns 202 or the settle body's answer); the rule holds for
    one added later."""
    for status, want in ((399, 1), (400, 0), (503, 0)):
        outcome, lines = _drive(monkeypatch, "2v2", "window", window_status=status)
        assert outcome == ("answer", status) and len(lines) == want, (status, outcome, lines)


def test_a_direct_call_with_no_request_writes_no_line(monkeypatch):
    """The FFA journal settlement calls the route by position with request None."""
    route, verify, _settle = _ROUTES["FFA"]
    _drive(monkeypatch, "FFA", "duplicate")    # installs the stubs
    body = _route_body("FFA", "duplicate")
    report = REPORTS["FFA"].model_validate(body)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = asyncio.run(main.submit_ffa_match(report, None, _Db(_Rows([_PRow(s) for s in S[:3]]),
                                                                  _Rows([_PRow(s) for s in S[:3]]))))
    assert got == {"replay": True}
    assert "[REPORT-OBS]" not in buf.getvalue()


def _later(kind, stage):
    return next(c for c in _LATER if c[:2] == (kind, stage))


# The four nodes the join turned red (main's ban gates took the world's queued rows), each with ONE mutant: the
# stage's stand-in writes the observation line itself, which is the route writing it where the node says none is
# written, or a second one where it says exactly one.
_JOIN_NODES = {
    "2v2-refused_in_window": lambda mp: test_a_later_refusal_writes_no_line_and_keeps_its_refusal(
        mp, *_later("2v2", "refused_in_window")),
    "FFA-refused_403_later": lambda mp: test_a_later_refusal_writes_no_line_and_keeps_its_refusal(
        mp, *_later("FFA", "refused_403_later")),
    "FFA-duplicate": lambda mp: test_a_duplicate_answer_writes_exactly_one_line(mp, "FFA"),
    "FFA-direct_call": test_a_direct_call_with_no_request_writes_no_line,
}


@pytest.mark.parametrize("node", sorted(_JOIN_NODES))
def test_each_join_node_reaches_its_stage_and_bites(monkeypatch, node):
    """Control: the node as the world stands, green. Mutant: red, at the observation line."""
    _JOIN_NODES[node](monkeypatch)
    monkeypatch.setitem(globals(), "_OBS_MUTANT", True)
    with pytest.raises(AssertionError) as red:
        _JOIN_NODES[node](monkeypatch)
    assert "[REPORT-OBS]" in str(red.value), str(red.value)[:400]


def test_the_world_answers_main_s_gate_statements_as_they_stand():
    """The world answers main's ban gate statements by their text (_GATE_STATEMENTS): each stands in the two gate
    functions' source, and the world's answer reached the routes (a gate statement was answered on each kind)."""
    src = inspect.getsource(main._ban_gate_any_or_raise) + inspect.getsource(main._ban_lock_and_gate)
    for prefix in _GATE_STATEMENTS:
        assert prefix in src, prefix
    seen = {}
    real = _Db.execute

    async def counting(self, statement=None, *a, **k):
        if str(statement).startswith(_GATE_STATEMENTS):
            seen[_CURRENT[0]] = seen.get(_CURRENT[0], 0) + 1
        return await real(self, statement, *a, **k)

    for kind, stage in (("2v2", "refused_in_window"), ("1v2", "refused_in_window"), ("FFA", "duplicate")):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(_Db, "execute", counting)
            _CURRENT[0] = kind
            _drive(mp, kind, stage)
    assert sorted(seen) == ["1v2", "2v2", "FFA"] and all(v >= 1 for v in seen.values()), seen


@pytest.mark.parametrize("kind", sorted(_ROUTES))
def test_the_helper_is_total_a_failing_name_walk_changes_no_answer(monkeypatch, kind):
    as_is, _lines = _drive(monkeypatch, kind, "duplicate")

    def walk_fails(*_a, **_k):
        raise RuntimeError("name walk failed")

    monkeypatch.setattr(main, "_schema_not_recorded_fields", walk_fails)
    failing, lines = _drive(monkeypatch, kind, "duplicate")
    assert failing == as_is, (failing, as_is)
    assert lines == [], lines
