"""How long one full FFA game with ten players takes to judge, and how long it
keeps the event loop of the same process waiting while it runs in a thread.

Not a test: it prints numbers and holds none. No database. Every player sends
the store's own fixture record (a whole game's combat and card record), and all
made-up rules of test_team_pairs are listed. The time grows with the number of
listed rules, so read it per rule as well.

    python backend/tests/measure_team_pairs.py [runs]
"""

import asyncio
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import team_attach as ta  # noqa: E402
import team_evidence_fixtures as tef  # noqa: E402
import test_team_pairs as ttp  # noqa: E402

TICK_S = 0.005


def load(players):
    records = []
    for seat in players:
        others = [p for p in players if p != seat]
        for kind in ("card", "combat"):
            records.append({"kind": kind, "seat": seat, "others": others,
                            "rec": tef.record_for(kind, "ffa", len(others))})
    return {"mode": "ffa", "id": "measure", "game": {"players": players, "team": {}}, "records": records,
            "registry": {}, "signature": "", "late_over": False, "absent": {}, "pools_missing": []}


async def one(held, rs, entries):
    gaps, done = [], asyncio.Event()

    async def ticker():
        last = time.perf_counter()
        while not done.is_set():
            await asyncio.sleep(TICK_S)
            now = time.perf_counter()
            gaps.append(now - last - TICK_S)
            last = now
    task = asyncio.create_task(ticker())
    asked = [0]

    def stop():
        asked[0] += 1
        return False
    begin, cpu = time.perf_counter(), time.process_time()
    answers = await asyncio.to_thread(ta.judge_load, held, rs, entries, stop)
    wall, cpu = time.perf_counter() - begin, time.process_time() - cpu
    done.set()
    await task
    gaps.sort()
    return {"wall_s": round(wall, 3), "cpu_s": round(cpu, 3), "pairs": asked[0],
            "loop_wait_max_ms": round(1000 * gaps[-1], 1),
            "loop_wait_median_ms": round(1000 * gaps[len(gaps) // 2], 1),
            "failed": sum(f["word"] == "pair.failed" for a in answers.values() for f in a["faults"])}


def main(runs):
    rs = ttp.ruleset()
    entries = [dict(ttp.listed(r.id), most=0.6) for r in rs.rules]
    held = load(ttp.P[:10])
    print("rules listed:", len(entries))
    for _ in range(runs):
        print(asyncio.run(one(held, rs, entries)))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 5)
