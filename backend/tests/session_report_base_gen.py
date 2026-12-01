"""SESSION-STATS-1, RULING-16 F-C: the generator of report_base_bodies.json,
the answer bodies of GET /api/v1/report without the `stats` word, made once
by the lane's base commit's own code:

    python -I backend/tests/session_report_base_gen.py <base checkout> <out.json>

The tip's test (test_session_stats_route.py,
test_a1_without_the_word_every_answer_form_is_the_base_commits_own_body)
builds the planted input from its own tree with planted_world() and holds
it equal to the file's by input_digest(). A lane that changes the plain
body regenerates the file in the same commit and says so in its message.
"""
import hashlib
import importlib.util
import json
import random
import subprocess
import sys
import uuid
from pathlib import Path

PLANT_SEED = 16016
GENERATOR = "backend/tests/session_report_base_gen.py"
FORMS = (
    ("CALLER series=SERIES", "CALLER", {"series": "SERIES"}),
    ("CALLER match=M1", "CALLER", {"match": "M1"}),
    ("CALLER session=SESSION", "CALLER", {"session": "SESSION"}),
    ("CALLER sitting=M1", "CALLER", {"sitting": "M1"}),
    ("CALLER sitting=C1", "CALLER", {"sitting": "C1"}),
    ("CALLER sitting=TM1", "CALLER", {"sitting": "TM1"}),
    ("CALLER sitting=FFA1", "CALLER", {"sitting": "FFA1"}),
    ("CALLER lobby=FFA1", "CALLER", {"lobby": "FFA1"}),
    ("CALLER match=TM1", "CALLER", {"match": "TM1"}),
    ("OPP series=SERIES", "OPP", {"series": "SERIES"}),
    ("BROADCAST sitting=M1 viewer=CALLER", "BROADCAST", {"sitting": "M1", "viewer": "CALLER"}),
)
_IDENTITIES = ("CALLER", "OPP", "OTHER", "XSTEAM", "YSTEAM", "GHOST", "NOBODY", "BROADCAST")
_TABLES = ("watched", "matches", "players", "cards", "ffa_cards", "gold", "rating_history", "team_matches",
           "team_tele", "ffa_match", "ffa_players", "series_row", "team_series_row")


def _boot(tree):
    tests = Path(tree) / "backend" / "tests"
    spec = importlib.util.spec_from_file_location("_r16_conftest", tests / "conftest.py")
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


def _world_module(tree, name):
    path = Path(tree) / "backend" / "tests" / "test_session_report.py"
    spec = importlib.util.spec_from_file_location(name, path)
    world = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(world)
    return world


def planted_world(tree):
    """<tree>'s test_session_report.py as a fresh module, uuid4 drawn from
    PLANT_SEED, its players named "Planted 1", "Planted 2", ..."""
    rng = random.Random(PLANT_SEED)
    real = uuid.uuid4
    uuid.uuid4 = lambda: uuid.UUID(int=rng.getrandbits(128), version=4)
    try:
        world = _world_module(tree, "_r16_planted_world")
    finally:
        uuid.uuid4 = real
    for i, p in enumerate(world.PLAYERS):
        p["display_name"] = "Planted %d" % (i + 1)
    return world


def input_digest(world):
    """sha256 over the world's tables, its identities and the forms."""
    db = world.FakeDb()
    blob = {"tables": {t: getattr(db, t) for t in _TABLES},
            "identities": {n: getattr(world, n) for n in _IDENTITIES},
            "forms": [[name, getattr(world, who), {k: getattr(world, v) for k, v in sel.items()}]
                      for name, who, sel in FORMS]}
    return hashlib.sha256(json.dumps(blob, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def answer_bodies(world):
    """[(form, JSONResponse(jsonable_encoder(answer)).body)] with the strict
    session passing for the world's identities."""
    import main
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    ok_ids = {getattr(world, n) for n in _IDENTITIES}

    async def _ok(request, steam_id, db):
        return steam_id in ok_ids
    real = main._strict_steam_session_ok
    main._strict_steam_session_ok = _ok
    try:
        out = []
        for name, who, sel in FORMS:
            env = world._call(world.FakeDb(), getattr(world, who), **{k: getattr(world, v) for k, v in sel.items()})
            out.append((name, JSONResponse(content=jsonable_encoder(env)).body))
        return out
    finally:
        main._strict_steam_session_ok = real


def main_(tree, out_path):
    tree = str(Path(tree).resolve())
    commit = subprocess.run(["git", "-C", tree, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    _boot(tree)
    _world_module(tree, "_r16_first_load")   # its imports load unseeded, as under pytest at the tip
    world = planted_world(tree)
    import main
    assert Path(main.__file__).resolve().is_relative_to(Path(tree)), "the route is not the checkout's own"
    assert Path(world.__file__).resolve().is_relative_to(Path(tree)), "the world is not the checkout's own"
    bodies = answer_bodies(world)
    doc = {"head": {"base_commit": commit, "generator": GENERATOR, "plant_seed": PLANT_SEED,
                    "planted_input": "backend/tests/test_session_report.py's world with uuid4 drawn from "
                                     "plant_seed and its players named Planted 1..6; the strict session "
                                     "passing for its identities; the forms",
                    "input_sha256": input_digest(world), "forms": [n for n, _, _ in FORMS]},
           "bodies": [{"form": n, "bytes": len(b), "body": b.decode("utf-8")} for n, b in bodies]}
    Path(out_path).write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print("wrote %s: base %s, %d bodies, input %s" % (out_path, commit, len(bodies), doc["head"]["input_sha256"]))


if __name__ == "__main__":
    main_(sys.argv[1], sys.argv[2])
