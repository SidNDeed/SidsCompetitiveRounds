"""The reading of a game's combat records does not hold the event loop (combat_evidence.evaluate_game), on PostgreSQL.

  CL1  another task has its turn while the records are read;
  CL2  what the game keeps is what the reading says: the faults of each seat, no `derive`;
  CL3  a reading that raises is kept as `derive` beside the faults before it, and the game stays open."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import combat_evidence as ce  # noqa: E402
import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import test_combat_evidence_live as base  # noqa: E402
from mail_watch_kit import loop_turns_during, mutant, red  # noqa: E402
from test_combat_evidence_live import live, revs, signing  # noqa: E402,F401  (its fixtures: the schema, a revision, the key)

pytestmark = pytest.mark.usefixtures("signing")


async def game(sm, n):
    """Two filed records of one ranked game: (its key, the two seats' player ids, the two records)."""
    a, b, key = base.seat(60 + n), base.seat(80 + n), "ranked_cevloop_%06d" % n
    ids = await base._players(sm, a, b)
    await base._match(sm, ids, a, b, key + "_r8")
    for s, body in zip((a, b), base._pair_bodies(a, b, key)):
        assert (await base._post(sm, body, await base._session(sm, s)))[0] == 200
    return key, (ids[a], ids[b]), fx.a24_pair()


async def kept(sm, key):
    (g,) = await base._rows(sm, base.GAMES_SQL, k=key)
    return g, ce._jsonv(g["record_faults"])


def read(live, revs, mp, n):
    async def go():
        key, seats, recs = await game(live.sm, n)
        _stats, seen = await loop_turns_during(mp, cm, "section_faults", lambda: ce.games_pass(live.sm, revs.shadow))
        assert seen and seen[0], ("CL1", seen)
        g, faults = await kept(live.sm, key)
        want = {str(s): {"own_gun": cm.rebuild_faults(r, "s"), "other_gun": cm.rebuild_faults(r, "o"),
                         "sections": cm.section_faults(r)} for s, r in zip(seats, recs)}
        assert faults == want and g["evaluated_rev"] == revs.shadow.ruleset.rev, ("CL2", faults)
    live.run(go())


def test_the_loop_has_its_turns(live, revs, monkeypatch):
    read(live, revs, monkeypatch, 1)


def test_on_the_loop_it_is_seen(live, revs, monkeypatch):
    mutant(monkeypatch, ce, "evaluate_game", [("await asyncio.to_thread(_read_records, rs, records)",
                                               "_read_records(rs, records)")])
    with red("CL1"):
        read(live, revs, monkeypatch, 2)


def raised(live, revs, mp, n):
    real = cm.section_faults
    calls = []

    def second_one_breaks(rec):
        calls.append(1)
        if len(calls) == 2:
            raise KeyError("planted")
        return real(rec)

    async def go():
        await ce.games_pass(live.sm, revs.shadow)        # a game the case before left open is closed first
        key, seats, _recs = await game(live.sm, n)
        mp.setattr(cm, "section_faults", second_one_breaks)
        await ce.games_pass(live.sm, revs.shadow)
        mp.setattr(cm, "section_faults", real)
        g, faults = await kept(live.sm, key)
        assert faults.get("derive") == "KeyError" and len(set(faults) & {str(s) for s in seats}) == 1, ("CL3", faults)
        assert g["finalized_at"] is None and g["evaluated_rev"] is None, ("CL3", dict(g))
    live.run(go())


def test_a_reading_that_raises_is_kept(live, revs, monkeypatch):
    raised(live, revs, monkeypatch, 3)


def test_a_lost_fault_is_seen(live, revs, monkeypatch):
    mutant(monkeypatch, ce, "evaluate_game", [("faults.update(read)", "pass")])
    with red("CL3"):
        raised(live, revs, monkeypatch, 4)
