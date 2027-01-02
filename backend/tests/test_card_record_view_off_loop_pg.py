"""The admin read of a game's card records does not hold the event loop (card_evidence.admin_view), on PostgreSQL.

  DL1  another task has its turn while the view is computed;
  DL2  the answer is the view of the same records, computed here;
  DL3  a caller that does not ask for it gets the same answer without a thread: the staff page's game view
       (admin_cheat_page._cp_stepped) runs the function off the loop itself and lets it await its session alone.
Asked of the route (main.admin_card_evidence) and of the function."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import card_evidence as ce  # noqa: E402
import card_measures as cm  # noqa: E402
import card_revision_kit as k  # noqa: E402
import main  # noqa: E402
import test_card_evidence_live as base  # noqa: E402
from mail_watch_kit import loop_turns_during, mutant, red  # noqa: E402
from test_card_evidence_live import live  # noqa: E402,F401  (its fixture: the schema)


def view(live, mp, n, route=False):
    async def go():
        sm = live.sm
        a, b, key = "10000000000085%02d" % n, "10000000000086%02d" % n, "ranked_cardloop_%06d" % n
        ids = await base._players(sm, a, b)
        ra, rb, c = base._pair()
        await base._register(sm, k.census_dump(c.cards))
        await base._store(sm, ids, a, b, key, ra)
        await base._store(sm, ids, b, a, key, rb)
        mid = await base._match(sm, ids, a, b, key + "_r5")
        await ce.games_pass(sm, None)

        async def ask():
            async with sm() as db:
                if route:
                    return await main.admin_card_evidence(admin_steam_id=a, hmac_signature=None, match_id=mid,
                                                          stable_game_key=None, db=db)
                return await ce.admin_view(db, match_id=str(mid), off_loop=True)

        async def signed(*_a, **_k):
            return None
        mp.setattr(main, "_require_admin", signed)
        real, answers = cm.card_view, []

        def keeping(*args):
            answers.append(real(*args))
            return answers[-1]
        mp.setattr(cm, "card_view", keeping)
        out, seen = await loop_turns_during(mp, cm, "card_view", ask)
        mp.setattr(cm, "card_view", real)
        assert seen == [True], ("DL1", seen)
        (g,) = out["games"]
        assert len(answers) == 1 and len(g["records"]) == 2, ("DL2", len(answers), len(g["records"]))
        assert json.dumps(g["measures"], sort_keys=True) == json.dumps(ce._jsonable(answers[0]), sort_keys=True), "DL2"
        assert g["measures"]["game"]["b4.game.paired"] == 1, ("DL2", g["measures"]["game"])
    live.run(go())


def test_the_loop_has_its_turns(live, monkeypatch):
    view(live, monkeypatch, 1)


def test_on_the_loop_it_is_seen(live, monkeypatch):
    mutant(monkeypatch, ce, "admin_view", [("await asyncio.to_thread(cm.card_view, *args) if off_loop else ", "")])
    with red("DL1"):
        view(live, monkeypatch, 2)


def test_the_route_leaves_the_loop_free(live, monkeypatch):
    view(live, monkeypatch, 3, route=True)


def test_a_route_that_does_not_ask_for_it_is_seen(live, monkeypatch):
    mutant(monkeypatch, main, "admin_card_evidence", [(", off_loop=True)", ")")])
    with red("DL1"):
        view(live, monkeypatch, 4, route=True)


def test_a_caller_that_does_not_ask_awaits_its_session_alone(live, monkeypatch):
    async def go():
        sm = live.sm
        a, b, key = "1000000000008505", "1000000000008605", "ranked_cardloop_000005"
        ids = await base._players(sm, a, b)
        ra, rb, c = base._pair()
        await base._register(sm, k.census_dump(c.cards))
        await base._store(sm, ids, a, b, key, ra)
        await base._store(sm, ids, b, a, key, rb)
        mid = await base._match(sm, ids, a, b, key + "_r5")
        await ce.games_pass(sm, None)
        async with sm() as db:
            asked = await ce.admin_view(db, match_id=str(mid), off_loop=True)

        async def no_thread(*_a, **_k):
            raise RuntimeError("a lane view awaited something other than a statement of its session")
        monkeypatch.setattr(ce.asyncio, "to_thread", no_thread)
        async with sm() as db:
            alone = await ce.admin_view(db, match_id=str(mid))
        assert json.dumps(asked, sort_keys=True, default=str) == json.dumps(alone, sort_keys=True, default=str), "DL3"
        assert len(alone["games"]) == 1 and len(alone["games"][0]["records"]) == 2, "DL3"
    live.run(go())
