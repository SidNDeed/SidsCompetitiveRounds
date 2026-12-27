"""The Cheats tab's play read (admin_cheat_play.py) through its route, against a real PostgreSQL 16.

The case, the made-up rules and the held clock are the tab's own (test_admin_cheat_tab_db.py). The
games here are made up and their sums are worked out by hand beside them. Player P, the read's
target, against opponent O (D1 is three days before the test's day, D2 one day before):

  G1 on D1, P first:   4 right-click blocks; 11 shots reached P, 3 absorbed; 2 presses refused; a whole
                       aim record: 2 volleys in 0..5 mrad, 4 in 20..35, 2 in 35..50, 2 of the 8 without
                       sight, gun spread 10 and 30; one hand of P's in P's own record, one in O's. An
                       older seat record of P's stands beside the newest, stored after it.
  G2 on D1, P second:  0 right-click blocks (O used 9); 5 shots reached P, 0 absorbed; no combat and no card
                       record. A second stable key names G2 too, but its record is of another room; a third
                       names it with G2's room, but its records are of P against a player who was not in G2.
  G3 on D2, P first:   blocks not recorded; no seat record; 0 presses refused; a combat record that lost
                       aim inputs (70 volleys that may not be added).
  G4 (invalidated), G5 (casual), both on D2: every kind of evidence, large numbers. Never counted.
  G0, sixty days ago:  one pick and a seat record. Only the pick is ever read, in `build.all_time`.

P was seen with the mod; G3's report names build 1.41.0, whose seat record never came ("lost"). One
player more per cause, each with one game: S_BARE (the mod never signed in), S_OLD (S_OLD's report
names 1.40.3), S_TOLD (the opponent sent the report, and a seat record that names S_TOLD's build,
1.40.3), S_GONE (records whose lists were removed), S_LOST (the seat record came, the other records
never did), S_SEEN (seen with the mod, no build on the game: no cause is proved), S_AUTH (the same,
known only by the mod's sign-in), S_WAIT (the report names 1.41.0, and all three records are stored and
not attached yet), S_PART (the same with the combat record alone; a seat record of S_PART against a player
who was not in the game names its room, and a card record of S_PART stands in another room).

Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1.
"""

import json
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import admin_cheat_play as pl
import aim_normal as an
import card_measures
import combat_evidence_fixtures as cf
import threading
from test_admin_cheat_page_db import (REV, OLD_REV, R_COMBAT, R_SIT, S_ADMIN, _RS, _norm_run, _norm_src,  # noqa: F401
                                      _sha, data, live)
from test_admin_cheat_tab_db import _sig, _tab, held  # noqa: F401 (held: the tab's fixture)

S_P, S_O, S_NONE, S_BARE = "1000000000009501", "1000000000009502", "1000000000009503", "1000000000009504"
S_OLD, S_GONE, S_LOST, S_SEEN = "1000000000009505", "1000000000009506", "1000000000009507", "1000000000009508"
S_AUTH, S_TOLD = "1000000000009509", "1000000000009510"
S_WAIT, S_PART = "1000000000009514", "1000000000009515"
S_BAND = ("1000000000009511", "1000000000009512", "1000000000009513")
MILLION = 1000000


class _Weighed(_RS):
    params = {card_measures.WEIGHTS: {"made_up_profile": {"common": 1, "uncommon": 1, "rare": 1}}}


def _combat(hist, no_sight=0, spr=(), refused=0, **lost):
    rec = cf.empty_record()
    for i, n in hist.items():
        rec["a1s"][i] = n
    rec["a1sum"][0] = [sum(hist.values()), 0, 0, no_sight]
    rec["gun_s"] = [cf.gun(pt=i, spr=s) for i, s in enumerate(spr)]
    rec["tot_s"] = cf.named_row("tot_s", volleys=sum(hist.values()))
    rec["b5_tot"] = cf.named_row("b5_tot", own_refused=refused, own_blocks=77, contacts=88)
    return cf.amend(rec, **lost) if lost else rec


def _hand(role, slots):
    """One dealt hand of the record's own (role 0) or of the other player (role 1)."""
    f = card_measures._hand_fields([0] * 18)
    f.update(w=role, wp=role, n=len(slots), sl=slots)
    return [f[k] for k in ("o", "k", "w", "wp", "an", "n", "sl", "sp_n", "sp", "pk", "pi", "ds", "src", "sq",
                           "vid", "gl", "gen", "hn")]


def _cards(*hands, cut=0):
    # pool index 0 is a common card, 1 an uncommon one, 2 a rare one
    return {"hd": [_hand(r, s) for r, s in hands], "cards": [[0, "Aa", 0], [1, "Bb", 1], [2, "Cc", 2]],
            "omit": {"hd": cut}, "inc": 0}


async def _seed(live):
    import main
    import test_title_ladder_hooks_live as lh
    sm, ids = live.sm, {}
    noon = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    d1, d2 = noon - timedelta(days=3), noon - timedelta(days=1)
    async with sm() as db:
        for s in (S_P, S_O, S_NONE, S_BARE, S_OLD, S_GONE, S_LOST, S_SEEN, S_AUTH, S_TOLD, S_WAIT, S_PART) + S_BAND:
            ids[s] = (await main.get_or_create_player(db, s, "Made-up " + s[-2:])).id
        for s in (S_P, S_O, S_OLD, S_GONE, S_LOST, S_SEEN, S_TOLD, S_WAIT, S_PART):
            await db.execute(text("UPDATE players SET mod_seen_at = now() WHERE id = :i"), {"i": ids[s]})
        await db.execute(text("UPDATE players SET steam_auth_seen_at = now() WHERE id = :i"), {"i": ids[S_AUTH]})
        await db.commit()
    p, o = ids[S_P], ids[S_O]
    lo, hi = sorted((p, o), key=str)
    out = types.SimpleNamespace(ids=ids, d1=d1.date(), d2=d2.date(), games={})
    async with sm() as db:
        async def match(name, at, first, second, blocks, ranked=True, invalid=False, ver=None):
            room = "plroom_%s_%s" % (name, uuid.uuid4().hex[:8])
            # lh._insert writes NOW() for a None it is given, so what a match may leave empty is set after it
            row = await lh._insert(db, "matches", {
                "player1_id": first, "player2_id": second, "photon_room_id": room, "is_ranked": ranked,
                "p1_rounds_won": 5, "p2_rounds_won": 3, "winner_id": first, "reported_by": first, "ended_at": at})
            await db.execute(text("UPDATE matches SET reporter_mod_version = :v, p1_blocks_activated = :b1, "
                                  "p2_blocks_activated = :b2 WHERE id = :i"),
                             {"v": ver, "b1": blocks[0], "b2": blocks[1], "i": row["id"]})
            if invalid:
                await db.execute(text("UPDATE matches SET invalidated_at = now() WHERE id = :i"), {"i": row["id"]})
            out.games[name] = (row["id"], room)
            return row["id"]

        async def record(lane, name, seat, other, payload, room=None, key=None, ver=None, purged=False, hours_ago=0,
                         attached=True):
            """One record of `lane`, attached to the game `name` as its lane's pass attaches it (`attached`), or as
            it stands before that pass."""
            mid, own_room = out.games[name]
            key, body = key or "pl" + lane[:2] + name, json.dumps(payload)
            extra = {"card": ("deal_profile", "made_up_profile"), "combat": ("consts_version", 1)}.get(lane)
            await db.execute(text(
                "INSERT INTO %s_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, payload, "
                "  payload_sha256%s) VALUES (:k, :r, :s, :o, CAST(:p AS jsonb), :h%s)"
                % (lane, ", " + extra[0] if extra else "", ", :x" if extra else "")),
                dict({"k": key, "r": room or own_room, "s": seat, "o": other, "p": body, "h": _sha(body)},
                     **({"x": extra[1]} if extra else {})))
            await db.execute(text(
                "UPDATE %s_evidence SET header_mod_version = :v, lists_purged_at = CASE WHEN CAST(:g AS boolean) "
                "THEN now() END, received_at = now() - make_interval(hours => CAST(:ago AS int)) "
                "WHERE stable_game_key = :k AND seat_player_id = :s" % lane),
                {"v": ver, "g": purged, "ago": hours_ago, "k": key, "s": seat})
            if not attached:
                return
            a, b = sorted((seat, other), key=str)
            await db.execute(text(
                "INSERT INTO %s (stable_game_key, pair_lo, pair_hi, match_id, processed_at, evaluated_rev) "
                "VALUES (:k, :lo, :hi, :m, now(), :rev) ON CONFLICT DO NOTHING"
                % ("seat_evidence_games" if lane == "seat" else lane + "_games")),
                {"k": key, "lo": a, "hi": b, "m": mid, "rev": REV})

        async def picks(name, player, *cards):
            for i, (card, rarity) in enumerate(cards):
                await db.execute(text(
                    "INSERT INTO match_cards (id, match_id, player_id, card_name, card_rarity, pick_order, round_number) "
                    "VALUES (:i, :m, :p, :c, :r, :n, 1)"),
                    {"i": uuid.uuid4(), "m": out.games[name][0], "p": player, "c": card, "r": rarity, "n": i})

        await match("g1", d1, p, o, (4, 9))
        await match("g2", d1 + timedelta(hours=1), o, p, (9, 0))
        await match("g3", d2, p, o, (None, 9), ver="1.41.0")
        await match("g4", d2, p, o, (500, 9), invalid=True)
        await match("g5", d2, p, o, (500, 9), ranked=False)
        await match("g0", noon - timedelta(days=60), p, o, (500, 9))
        await match("bare", d2, ids[S_BARE], ids[S_BAND[0]], (None, None))
        await match("old", d2, ids[S_OLD], ids[S_BAND[0]], (None, None), ver="1.40.3")
        await match("gone", d2, ids[S_GONE], ids[S_BAND[0]], (None, None), ver="1.41.0")
        await match("lost", d2, ids[S_BAND[0]], ids[S_LOST], (None, None))
        await match("seen", d2, ids[S_SEEN], ids[S_BAND[0]], (None, None))
        await match("auth", d2, ids[S_AUTH], ids[S_BAND[0]], (None, None))
        await match("told", d2, ids[S_BAND[0]], ids[S_TOLD], (None, None), ver="1.41.0")
        for name, s in (("wait", S_WAIT), ("part", S_PART)):
            await match(name, d2, ids[s], ids[S_BAND[0]], (None, None), ver="1.41.0")
            await record("combat", name, ids[s], ids[S_BAND[0]], _combat({3: 8}, refused=1), attached=False)
        await record("seat", "wait", ids[S_WAIT], ids[S_BAND[0]], {"imp": [3, 0, 3]}, attached=False)
        await record("card", "wait", ids[S_WAIT], ids[S_BAND[0]], _cards((0, [0, 1])), attached=False)
        await record("seat", "part", ids[S_PART], ids[S_BAND[1]], {"imp": [3, 0, 3]}, attached=False)
        await record("card", "part", ids[S_PART], ids[S_BAND[0]], _cards((0, [0, 1])), room="plroom_of_no_game",
                     attached=False)
        await record("seat", "told", ids[S_BAND[0]], ids[S_TOLD],
                     {"imp": [2, 0, 2], "other_build": "1.40.3|STANDALONE|abc"}, ver="1.41.0")
        gone = _combat({3: 8}, refused=1)
        del gone["gun_s"]
        await record("combat", "gone", ids[S_GONE], ids[S_BAND[0]], gone, ver="1.41.0", purged=True)
        await record("card", "gone", ids[S_GONE], ids[S_BAND[0]], {"omit": {"hd": 0}, "inc": 0}, ver="1.41.0", purged=True)
        await record("seat", "lost", ids[S_LOST], ids[S_BAND[0]], {"imp": [1, 0, 1]}, ver="1.41.0")

        await record("seat", "g1", p, o, {"imp": [11, 3, 8]})
        await record("seat", "g1", p, o, {"imp": [600, 600, 0]}, key="plseolder", hours_ago=1)
        await record("seat", "g1", o, p, {"imp": [700, 700, 0]})          # what reached O
        await record("seat", "g2", p, o, {"imp": [5, 0, 5]})
        await record("seat", "g2", p, o, {"imp": [900, 900, 0]}, room="plroom_of_another_game", key="plseother")
        stranger = ids[S_BAND[1]]
        await record("seat", "g2", p, stranger, {"imp": [800, 800, 0]}, key="plsestranger")
        await record("combat", "g2", p, stranger, _combat({15: 800}, refused=800), key="plcostranger")
        await record("card", "g2", p, stranger, _cards((0, [2] * 5), (1, [2] * 5)), key="plcastranger")
        await record("card", "g2", stranger, p, _cards((0, [2] * 5), (1, [2] * 5)), key="plcastranger")
        await record("combat", "g1", p, o, _combat({0: 2, 3: 4, 4: 2}, no_sight=2, spr=(10, 30), refused=2))
        await record("combat", "g1", o, p, _combat({15: 700}, no_sight=700, spr=(3000,), refused=700))
        await record("combat", "g3", p, o, _combat({3: 70}, refused=0, aim=1))
        # P's own record: P's hand of two commons, an uncommon, a rare and one slot it could not name; O's hand
        await record("card", "g1", p, o, _cards((0, [0, 0, 1, 2, -1]), (1, [2, 2, 2, 2, 2])))
        # O's record of the same game: O's own hand, and P's hand as O saw it, with the list cut
        await record("card", "g1", o, p, _cards((0, [2, 2, 2, 2, 2]), (1, [1, 1]), cut=3))
        for name in ("g4", "g5"):
            await record("seat", name, p, o, {"imp": [500, 500, 0]})
            await record("combat", name, p, o, _combat({15: 500}, refused=500))
            await record("card", name, p, o, _cards((0, [2] * 5)))
            await picks(name, p, ("Mayhem", "Rare"))
        await picks("g1", p, ("Huge", "Common"), ("Teleport", "Rare"))
        await picks("g1", o, ("Mayhem", "Rare"))
        await picks("g2", p, ("Huge", "Uncommon"))
        await picks("g0", p, ("Mayhem", "Rare"))
        await record("seat", "g0", p, o, {"imp": [400, 400, 0]})

        async def luck(player, day, source, coverage, rev, games, hands, slots, notrun, obs, exp, var):
            row = dict(s=player, d=day, src=source, cov=coverage, rev=rev, g=games, h=hands, sl=slots, nr=notrun)
            row.update({"o%d" % i: v for i, v in enumerate(obs)})
            row.update({"e%d" % i: v for i, v in enumerate(exp)})
            row.update({"v%d" % i: v for i, v in enumerate(var)})
            await db.execute(text(
                "INSERT INTO card_player_daily (subject_player_id, day, source, coverage, deal_profile, rules_rev, "
                "  games, hands, slots, notrun_hands, obs_common, obs_uncommon, obs_rare, exp_common, exp_uncommon, "
                "  exp_rare, var_common, var_uncommon, var_rare) VALUES (:s, :d, :src, :cov, 'made_up_profile', :rev, "
                "  :g, :h, :sl, :nr, :o0, :o1, :o2, :e0, :e1, :e2, :v0, :v1, :v2)"), row)
        # self, two days: 1 + 2 games, 2 + 3 hands, 10 + 15 cards, 1 + 0 hands not weighed;
        #   common 6 + 9 = 15 seen of 6.5 + 9.25 = 15.75; uncommon 3 + 4 = 7 of 2.5 + 4.25 = 6.75;
        #   rare 1 + 2 = 3 of 1 + 1.5 = 2.5; variances 2 + 3 = 5, 1.5 + 2.5 = 4, 0.75 + 1.25 = 2
        await luck(p, out.d1, "self", "one", REV, 1, 2, 10, 1, (6, 3, 1), (6500000, 2500000, MILLION),
                   (2 * MILLION, 1500000, 750000))
        await luck(p, out.d2, "self", "paired", REV, 2, 3, 15, 0, (9, 4, 2), (9250000, 4250000, 1500000),
                   (3 * MILLION, 2500000, 1250000))
        # the opponent's record of P's hands: one day
        await luck(p, out.d1, "meas", "one", REV, 1, 1, 5, 0, (5, 0, 0), (3 * MILLION, MILLION, MILLION),
                   (MILLION, 800000, 800000))
        # never counted: another rule set's sums, a day outside the window, the other player
        big = (90, 90, 90), (90 * MILLION,) * 3, (90 * MILLION,) * 3
        await luck(p, out.d1, "self", "one", OLD_REV, 9, 90, 270, 9, *big)
        await luck(p, out.d1 - timedelta(days=20), "self", "one", REV, 9, 90, 270, 9, *big)
        await luck(o, out.d1, "self", "one", REV, 9, 90, 270, 9, *big)

        async def aim_day(player, day, hist, source="self", cv=1):
            h = [hist.get(i, 0) for i in range(16)]
            await db.execute(text(
                "INSERT INTO combat_player_daily (subject_player_id, utc_day, source, consts_version, games, sums) "
                "VALUES (:s, :d, :src, :cv, 1, CAST(:j AS jsonb))"),
                {"s": player, "d": day, "src": source, "cv": cv, "j": json.dumps({"a1s": h})})
        # three players' middles: 2.5; 27.5; 58.3 over two days (1 in 0..5, 3 in 50..75)
        await aim_day(ids[S_BAND[0]], out.d1, {0: 2})
        await aim_day(ids[S_BAND[1]], out.d1, {3: 700})
        await aim_day(ids[S_BAND[2]], out.d1, {0: 1})
        await aim_day(ids[S_BAND[2]], out.d2, {5: 3})
        # never read: the other seat's measure, another version, a day outside the sixty
        await aim_day(ids[S_BAND[0]], out.d1, {15: 900}, source="meas")
        await aim_day(ids[S_BAND[0]], out.d2, {15: 900}, cv=2)
        await aim_day(ids[S_BAND[0]], out.d1 - timedelta(days=70), {15: 900})

        async def finding(name, scope, domain, dedup, rule, items, rev=REV):
            await db.execute(text(
                "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, details, "
                "  computed_at, changed_at) VALUES (:sc, :dom, :dk, :r, :rev, :m, CAST(:d AS jsonb), now(), now())"),
                {"sc": scope, "dom": domain, "dk": dedup, "r": rule, "rev": rev, "m": out.games[name][0],
                 "d": json.dumps({"items": items})})
        await finding("g1", "game", "combat", "combat plk1|%s|%s" % (lo, hi), R_COMBAT, [{"ms": 3}])
        await finding("g3", "game", "combat", "combat plk3|%s|%s" % (lo, hi), R_COMBAT, [{"ms": 3}])
        await finding("g3", "game", "combat", "combat plkold|%s|%s" % (lo, hi), R_COMBAT, [{"ms": 3}], rev=OLD_REV)
        # a check about O alone (its subject is O)
        await finding("g2", "sitting", "seat", "%s|%s|%s" % (lo, hi, out.d1.isoformat()), R_SIT,
                      [{"subject_is_lo": lo == o, "r": 0.61, "o": 0.32}])
        await db.commit()
    return out


@pytest.fixture(scope="module")
def play(live):
    return live.run(_seed(live))


@pytest.fixture
def weighed(held, monkeypatch):
    """The made-up rule set with a weight family, three players of one volley (one shot) enough for a band, and no band held."""
    monkeypatch.setitem(held.state, "rules", ("loaded", _Weighed(), None))
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 3)
    monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 1)
    monkeypatch.setattr(pl, "PL_USUAL_MIN_FACED", 1)
    monkeypatch.setattr(pl, "PL_ONE_LEAST", dict.fromkeys(pl.PL_ONE_LEAST, 1))
    monkeypatch.setattr(an, "_AN_CACHE", {})
    return held


def _play(case, steam=S_P, days="7"):
    st, body, _raw = case.run(_tab("play", steam_id=steam, days=days))
    assert st == 200, body
    return body


def test_blocking_sums_and_days(weighed, play):
    b = _play(weighed)
    assert (b["games_played"], b["games_read"], b["games_capped"]) == (3, 3, False)       # G1, G2, G3
    # used 4 (G1) + 0 (G2) over 2 games; faced 11 + 5, absorbed 3 + 0 over 2; refused 2 (G1) + 0 (G3) over 2
    assert b["blocking"]["total"] == {
        "games_played": 3, "used_state": "ok", "used": 4, "used_games": 2,
        "shots_state": "ok", "faced": 16, "absorbed": 3, "shots_games": 2,
        "refused_state": "ok", "refused": 2, "refused_games": 2,
        "used_reason": None, "shots_reason": None, "refused_reason": None}
    rows = {r.pop("day"): r for r in b["blocking"]["daily"]}
    assert len(rows) == 7 and list(rows) == sorted(rows)
    assert rows[play.d1.isoformat()] == {
        "games_played": 2, "used_state": "ok", "used": 4, "used_games": 2,
        "shots_state": "ok", "faced": 16, "absorbed": 3, "shots_games": 2,
        "refused_state": "ok", "refused": 2, "refused_games": 1,
        "used_reason": None, "shots_reason": None, "refused_reason": None}
    # D2 holds G3 alone: two measures not recorded, the third measured and zero
    assert rows[play.d2.isoformat()] == {
        "games_played": 1, "used_state": "missing", "used": None, "used_games": 0,
        "shots_state": "missing", "faced": None, "absorbed": None, "shots_games": 0,
        "refused_state": "none", "refused": 0, "refused_games": 1,
        "used_reason": "not_recorded", "shots_reason": "not_recorded", "refused_reason": None,
        "used_why": "lost", "shots_why": "lost"}


def _usual_rows(live, now):
    async def go():
        async with live.sm() as db:
            return [dict(r) for r in await pl._pl_usual_rows(db, now)]
    return live.run(go())


def test_the_usual_share_of_blocks_over_the_players(weighed, live, play):
    now = pl._pl_cp._cp_now()
    rows = _usual_rows(live, now)
    (found,) = [r for r in rows if r["p"] is None]              # how many games the reading found
    rows = [r for r in rows if r["p"] is not None]
    assert int(found["faced"]) >= len({r["p"] for r in rows}) / 2
    seen = {}                                   # one row per player and game
    for r in rows:
        n = seen.get(r["p"], (0, 0))
        seen[r["p"]] = (n[0] + int(r["faced"]), n[1] + int(r["absorbed"]))
    # P: G1's newest record 11 / 3 (its older one, 600, is not read) and G2 5 / 0; the records of another room
    # (900), against a player who was not in G2 (800), of G4 and G5 (500 each) and of G0, sixty days ago (400),
    # are not read. O: what reached O in G1. One game each for the player of `told` and for S_LOST.
    want = {S_P: (16, 3), S_O: (700, 700), S_BAND[0]: (2, 0), S_LOST: (1, 0)}
    assert {s: seen.get(str(i)) for s, i in play.ids.items() if str(i) in seen} == want
    # the read carries the range over those rows (the data set may hold more players: the rule is the pure test's)
    u = _play(weighed)["blocking"]["usual"]
    assert u == pl.pl_usual(rows) and (u["state"], u["min_faced"], u["days"]) == ("ok", 1, 60) and u["players"] >= 4


LEASTS = (1, 99, 100, 101, 199, 200, 201)


def _in_a_transaction(live, go):
    """go(db) in one session whose rows are never committed."""
    async def run():
        async with live.sm() as db:
            try:
                return await go(db)
            finally:
                await db.rollback()
    return live.run(run())


def _same_players(rows_of, count, monkeypatch, module, name):
    """For each least number, the players the statement answers and those the module's own test keeps of all."""
    async def go(db):
        monkeypatch.setattr(module, name, 1)
        every = {r["p"]: count(r) for r in await rows_of(db)}
        for least in LEASTS:
            monkeypatch.setattr(module, name, least)
            assert {r["p"] for r in await rows_of(db)} == {p for p, n in every.items() if n >= least}, least
        return every
    return go


def test_the_usual_share_asks_for_the_least_shots_after_all_games_are_added(weighed, live, play, monkeypatch):
    import test_title_ladder_hooks_live as lh
    now, want = pl._pl_cp._cp_now(), {S_OLD: 99, S_GONE: 100, S_LOST: 199, S_SEEN: 200}     # S_LOST: 198 and its seed's 1

    async def game(db, room, faced):
        (a, na), (b, nb) = faced
        ia, ib = play.ids[a], play.ids[b]
        row = await lh._insert(db, "matches", {
            "player1_id": ia, "player2_id": ib, "photon_room_id": room, "is_ranked": True, "p1_rounds_won": 5,
            "p2_rounds_won": 3, "winner_id": ia, "reported_by": ia, "ended_at": now - timedelta(days=20)})
        for seat, other, n in ((ia, ib, na), (ib, ia, nb)):
            body = json.dumps({"imp": [n, 0, n]})
            await db.execute(text(
                "INSERT INTO seat_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, payload, "
                "payload_sha256) VALUES (:k, :r, :s, :o, CAST(:p AS jsonb), :h)"),
                {"k": "k" + room, "r": room, "s": seat, "o": other, "p": body, "h": _sha(body)})
        lo, hi = sorted((ia, ib), key=str)
        await db.execute(text(
            "INSERT INTO seat_evidence_games (stable_game_key, pair_lo, pair_hi, match_id, processed_at) "
            "VALUES (:k, :lo, :hi, :m, now())"), {"k": "k" + room, "lo": lo, "hi": hi, "m": row["id"]})

    async def go(db):
        await game(db, "plleast1", ((S_OLD, 99), (S_GONE, 60)))
        await game(db, "plleast2", ((S_SEEN, 200), (S_LOST, 198)))
        await game(db, "plleast3", ((S_GONE, 40), (S_BAND[1], 0)))
        rows, every = [r for r in await pl._pl_usual_rows(db, now) if r["p"] is not None], {}
        for r in rows:                                          # one row per player and game: S_GONE has two
            every[r["p"]] = every.get(r["p"], 0) + int(r["faced"])
        assert {s: every[str(play.ids[s])] for s in want} == want and every[str(play.ids[S_BAND[1]])] == 0
        for least in LEASTS:
            monkeypatch.setattr(pl, "PL_USUAL_MIN_FACED", least)
            assert pl.pl_usual(rows)["players"] == sum(1 for n in every.values() if n >= least), least
    _in_a_transaction(live, go)


def test_the_statement_of_the_aim_band_keeps_the_players_its_test_keeps(weighed, live, play, monkeypatch):
    today, want = datetime.now(timezone.utc).date(), {S_OLD: 99, S_GONE: 100, S_LOST: 199, S_SEEN: 200}

    async def rows_of(db):
        return await an._an_rows(db, an.AN_SQL, {"an_cv": 7, "an_today": today, "an_days": an.AN_DAYS,
                                                 "an_least": max(1, an.AN_MIN_VOLLEYS), "an_lim": 100})

    async def go(db):
        async def day(steam, back, hist):
            await db.execute(text(
                "INSERT INTO combat_player_daily (subject_player_id, utc_day, source, consts_version, games, sums) "
                "VALUES (:s, :d, 'self', 7, 1, CAST(:j AS jsonb))"),
                {"s": play.ids[steam], "d": today - timedelta(days=back), "j": json.dumps({"a1s": hist})})
        await day(S_OLD, 1, [99] + [0] * 15)
        # over two days and the first and the last bin; a stored list that is short counts its missing bins as 0
        await day(S_GONE, 1, [30] + [0] * 14 + [30])
        await day(S_GONE, 2, [0, 40])
        await day(S_LOST, 1, [199])
        await day(S_SEEN, 1, [0] * 15 + [200])
        await day(S_SEEN, 2, [])
        await day(S_AUTH, 1, [0] * 16)
        every = await _same_players(rows_of, lambda r: sum(int(n or 0) for n in r["h"]), monkeypatch, an,
                                    "AN_MIN_VOLLEYS")(db)
        assert every == {str(play.ids[s]): n for s, n in want.items()}
        # and the band counts the same ones: at 100 all but the player of 99 volleys
        monkeypatch.setattr(an, "AN_MIN_VOLLEYS", 100)
        monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
        b = await an.aim_normal(db, 7, today)
        assert (b["players"], b["players_capped"]) == (3, False)
        monkeypatch.setattr(an, "_AN_CACHE", {})
        monkeypatch.setattr(an, "AN_PLAYERS_MAX", 2)
        b = await an.aim_normal(db, 7, today)
        assert (b["players"], b["players_capped"]) == (2, True)
    _in_a_transaction(live, go)


def test_the_work_over_the_records_leaves_the_loop_free(weighed, play, monkeypatch):
    seen, loop = {}, []
    for name in ("pl_causes", "pl_aim", "pl_blocking", "pl_offers"):
        def noted(*a, _name=name, _real=getattr(pl, name), **k):
            seen[_name] = threading.get_ident()
            return _real(*a, **k)
        monkeypatch.setattr(pl, name, noted)
    counts, real_counts = {}, pl._pl_counts

    def counted(raw, width):
        counts.setdefault(width, set()).add(threading.get_ident())
        return real_counts(raw, width)
    monkeypatch.setattr(pl, "_pl_counts", counted)
    real_luck = pl._pl_luck

    async def luck(*a):
        loop.append(threading.get_ident())
        return await real_luck(*a)
    monkeypatch.setattr(pl, "_pl_luck", luck)
    _play(weighed)
    assert sorted(seen) == ["pl_aim", "pl_blocking", "pl_causes", "pl_offers"] and len(loop) == 1
    assert loop[0] not in seen.values()
    # the two decodings that have no function of their own: the shots (three counts) and the refused presses
    assert {3, pl.PL_B5_WIDTH} <= set(counts) and loop[0] not in set().union(*counts.values())


def test_a_player_no_shot_is_recorded_for_is_held_against_no_range(weighed, play):
    b = _play(weighed, steam=S_BARE)
    u = b["blocking"]["usual"]
    assert (u["state"], u["reason"], u["players"], u["p50_share"]) == ("missing", "not_recorded", None, None)
    # the ranges over single games are read for the list of games, and for a player without a game not at all
    assert b["games_usual"]["block_share"]["state"] == "ok"
    n = len(weighed.stmts)
    pl._pl_an._AN_CACHE.clear()
    b = _play(weighed, steam=S_NONE)
    assert (b["games"], b["games_cut"], b["games_usual"]) == ([], False, None)
    assert _norm_src(pl.PL_USUAL_SQL) not in {_norm_run(s) for s in weighed.stmts[n:]}


def test_a_window_of_one_day_holds_no_game_of_an_earlier_day(weighed, play):
    b = _play(weighed, days="1")
    assert b["games_played"] == 0 and len(b["blocking"]["daily"]) == 1
    assert b["build"]["window"]["state"] == "missing" and b["build"]["all_time"]["state"] == "ok"


def test_more_games_than_the_read_takes_are_said(weighed, play, monkeypatch):
    monkeypatch.setattr(pl, "PL_GAMES_MAX", 1)
    b = _play(weighed)
    assert (b["games_played"], b["games_read"], b["games_capped"]) == (3, 1, True)
    assert b["blocking"]["total"]["games_played"] == 1 and b["blocking"]["total"]["used"] is None     # G3, the newest


def test_aim_sums_and_the_band_of_the_others(weighed, play):
    a = _play(weighed)["aim"]
    assert a["hist"] == [2, 0, 0, 4, 2] + [0] * 11 and a["edges_mrad"] == list(an.AN_EDGES)
    assert (a["state"], a["volleys"], a["no_sight"], a["no_sight_share"]) == ("ok", 8, 2, 0.25)
    # the 4th of 8: 20 + 15 * 2/4; the 6.4th: 35 + 15 * 0.4/2 (test_admin_cheat_play.py)
    assert (a["middle_mrad"], a["bound80_mrad"]) == (27.5, 38.0)
    assert (a["gun_spread_mrad"], a["gun_points"]) == (10, 2)                 # the lower middle of 10 and 30
    assert (a["games_played"], a["games_recorded"], a["games_partial"], a["games_other_version"]) == (3, 1, 1, 0)
    # middles 2.5, 27.5, 58.3: 2.5 + 0.2 * 25; 27.5; 27.5 + 0.8 * 30.8
    n = a["aim_normal"]
    assert (n["state"], n["players"], n["consts_version"]) == ("ok", 3, 1)
    assert (n["p10_mrad"], n["p50_mrad"], n["p90_mrad"]) == (7.5, 27.5, 52.1)


def test_the_band_by_its_own_statement_runner_is_the_same(weighed, play):
    async def alone():
        async with weighed.sm() as db:
            return await an.aim_normal(db, 1, datetime.now(timezone.utc).date())
    assert weighed.run(alone()) == _play(weighed)["aim"]["aim_normal"]


def test_luck_keeps_the_two_seats_records_apart(weighed, play):
    l = _play(weighed)["luck"]
    s, o = l["self"], l["other"]
    assert (l["state"], s["state"], o["state"]) == ("ok", "ok", "ok")
    assert (s["games"], s["hands"], s["slots"], s["hands_not_run"]) == (3, 5, 25, 1)
    assert [(r["rarity"], r["observed"], r["expected"], r["variance"]) for r in s["rarities"]] == [
        ("common", 15, 15.75, 5.0), ("uncommon", 7, 6.75, 4.0), ("rare", 3, 2.5, 2.0)]
    assert (o["games"], o["hands"], o["slots"], o["hands_not_run"]) == (1, 1, 5, 0)
    assert [(r["observed"], r["expected"], r["variance"]) for r in o["rarities"]] == [
        (5, 3.0, 1.0), (0, 1.0, 0.8), (0, 1.0, 0.8)]


@pytest.mark.parametrize("rules, reason", [
    (("loaded", _RS(), None), "no_weights"),
    (("absent", None, "no rule set"), "rules_absent"),
    (("invalid", None, "made up"), "rules_refused")])
def test_luck_without_weights_is_missing_with_its_reason(weighed, play, monkeypatch, rules, reason):
    monkeypatch.setitem(weighed.state, "rules", rules)
    l = _play(weighed)["luck"]
    assert (l["state"], l["reason"]) == ("missing", reason)
    for seat in ("self", "other"):
        assert (l[seat]["state"], l[seat]["reason"], l[seat]["hands"], l[seat]["rarities"]) == (
            "missing", reason, None, [])


def test_offers_against_taken(weighed, play):
    o = _play(weighed)["offers_vs_taken"]
    # P's own record of G1: one hand of 0 0 1 2 and an unnamed slot; the report's picks of G1, never G2's
    s = o["self"]
    assert (s["shown_state"], s["shown_games"], s["shown_games_partial"], s["hands"], s["cards_shown"]) == (
        "ok", 1, 0, 1, 5)
    assert (s["taken_state"], s["taken_games"], s["cards_taken"]) == ("ok", 1, 2)
    assert [(r["rarity"], r["shown"], r["taken"]) for r in s["rarities"]] == [
        ("common", 2, 1), ("uncommon", 1, 0), ("rare", 1, 1), ("unknown", 1, 0)]
    # O's record of the same game: P's hand of two uncommons, from a list that was cut
    t = o["other"]
    assert (t["shown_games"], t["shown_games_partial"], t["hands"], t["cards_shown"]) == (1, 1, 1, 2)
    assert [r["shown"] for r in t["rarities"]] == [0, 2, 0, 0]


def test_build_counts_the_window_and_all_time(weighed, play):
    b = _play(weighed)["build"]
    # the window: Huge twice (Health), Teleport once (Shield); all time adds G0's Mayhem (Bounce)
    at = b["buckets"].index
    want = [0] * len(b["buckets"])
    want[at("Health")], want[at("Shield")] = 2, 1
    assert (b["window"]["state"], b["window"]["total_picks"], b["window"]["counts"]) == ("ok", 3, want)
    want[at("Bounce")] = 1
    assert (b["all_time"]["state"], b["all_time"]["total_picks"], b["all_time"]["counts"]) == ("ok", 4, want)


@pytest.mark.parametrize("cap, window, all_time", [
    (1, (2, True), (2, True)),              # Huge alone: Teleport of the window is left out
    (2, (3, False), (3, True)),             # Mayhem is left out: the window is whole, the older games are not
    (3, (3, False), (4, False))])
def test_a_cut_of_the_card_names_takes_older_cards_and_is_said(weighed, play, monkeypatch, cap, window, all_time):
    # three names: Huge and Teleport of the window, and G0's Mayhem, sixty days ago, which stands before Teleport
    # in the alphabet and has as many picks
    monkeypatch.setattr(pl, "PL_CARD_NAMES_MAX", cap)
    b = _play(weighed)["build"]
    assert (b["window"]["total_picks"], b["window"]["partial"]) == window
    assert (b["all_time"]["total_picks"], b["all_time"]["partial"]) == all_time


def test_findings_per_day_leave_out_what_names_the_other_player(weighed, play):
    f = _play(weighed)["findings_daily"]
    assert len(f["days"]) == 30 and f["state"] == "ok" and f["games_judged"] == 3
    (c,) = f["checks"]                              # R_SIT's finding is about O
    assert c["rule_id"] == R_COMBAT and f["findings"] == 2 and f["partial"] is False
    assert (f["own_builds_partial"], f["sitting_checks_cut"]) == (False, 0)
    assert {d: n for d, n in zip(f["days"], c["daily"]) if n} == {play.d1.isoformat(): 1, play.d2.isoformat(): 1}
    # control: O's own read counts it
    o = _play(weighed, steam=S_O)["findings_daily"]
    assert {c["rule_id"]: sum(c["daily"]) for c in o["checks"]} == {R_COMBAT: 2, R_SIT: 1}


def _whys(body):
    b, a, l, o = body["blocking"]["total"], body["aim"], body["luck"], body["offers_vs_taken"]
    return {"used": b.get("used_why"), "shots": b.get("shots_why"), "refused": b.get("refused_why"),
            "aim": a.get("why"), "gun": a.get("gun_why"), "luck": l.get("why"), "luck_self": l["self"].get("why"),
            "shown_self": o["self"].get("shown_why")}


@pytest.mark.parametrize("steam, want", [
    (S_BARE, dict.fromkeys(("used", "shots", "refused", "aim", "gun", "luck", "luck_self", "shown_self"), "nomod")),
    # 1.40.3 sends the report's counters, and none of the three records; no record shows that the player fired
    (S_OLD, dict(dict.fromkeys(("shots", "refused", "aim", "gun", "luck", "luck_self", "shown_self"), "old"), used=None)),
    # the same, with the build from the opponent's seat record; the report's own 1.41.0 is the opponent's
    (S_TOLD, dict(dict.fromkeys(("shots", "refused", "aim", "gun", "luck", "luck_self", "shown_self"), "old"), used=None)),
    # the lists alone are removed: the histogram (8 volleys) and the refused presses still stand, the seat record never came
    (S_GONE, {"used": "lost", "shots": "lost", "refused": None, "aim": None, "gun": "gone", "luck": "gone",
              "luck_self": "gone", "shown_self": "gone"}),
    # the player's seat record came: a build that sends it sends the others. No record shows that the player fired
    (S_LOST, dict(dict.fromkeys(("refused", "aim", "gun", "luck", "luck_self", "shown_self"), "lost"), used=None, shots=None)),
    # all three records are stored and wait for their passes; of S_PART only the combat record is
    (S_WAIT, dict.fromkeys(("used", "shots", "refused", "aim", "gun", "luck", "luck_self", "shown_self"))),
    (S_PART, dict(dict.fromkeys(("shots", "luck", "luck_self", "shown_self"), "lost"),
                  used=None, refused=None, aim=None, gun=None)),
    (S_AUTH, dict.fromkeys(("used", "shots", "refused", "aim", "gun", "luck", "luck_self", "shown_self"))),
    (S_SEEN, dict.fromkeys(("used", "shots", "refused", "aim", "gun", "luck", "luck_self", "shown_self"))),
    (S_NONE, dict.fromkeys(("used", "shots", "refused", "aim", "gun", "luck", "luck_self", "shown_self")))])
def test_each_missing_part_names_its_cause_from_the_stored_columns(weighed, play, steam, want):
    assert _whys(_play(weighed, steam=steam)) == want


def test_the_game_read_calls_no_stored_record_lost_either(weighed, play):
    def whys(name):
        st, body, _raw = weighed.run(_tab("game", match_id=str(play.games[name][0])))
        assert st == 200, body
        return [(x["blocks"].get("shots_why"), x["blocks"].get("refused_why"), x["aim"].get("why"))
                for x in body["play"]["players"]]
    # the opponent, of whom nothing is stored: the mod never signed in
    assert whys("wait") == [(None, None, None), ("nomod",) * 3]
    assert whys("part") == [("lost", None, None), ("nomod",) * 3]


def test_the_other_seats_cause_is_that_seats_own(weighed, play):
    # S_OLD's opponent was never seen with the mod
    o = _play(weighed, steam=S_OLD)
    assert (o["offers_vs_taken"]["other"]["shown_why"], o["luck"]["other"]["why"]) == ("nomod", "nomod")


# the counts of games, records and players behind a measure: true whether or not there is evidence
BASES = {"games_played", "games_read", "used_games", "shots_games", "refused_games", "games_recorded",
         "games_partial", "games_other_version", "gun_points", "shown_games", "shown_games_partial", "taken_games",
         "games_judged", "sitting_checks_cut"}


def _walk(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, path + (i,))
    else:
        yield path, node


@pytest.mark.parametrize("steam, played", [(S_NONE, 0), (S_BARE, 1)])
def test_a_player_with_no_evidence_is_missing_everywhere_and_never_zero(weighed, play, steam, played):
    b = _play(weighed, steam=steam)
    assert b["games_played"] == played
    parts = {k: b[k] for k in ("blocking", "aim", "luck", "offers_vs_taken", "build")}
    if not played:                                  # a ranked game is itself what the sitting checks cover
        parts["findings_daily"] = b["findings_daily"]
    parts["aim"] = {k: v for k, v in b["aim"].items() if k != "edges_mrad"}
    leaves = list(_walk(parts))
    states = [(p, v) for p, v in leaves if str(p[-1]).endswith("state")]
    assert len(states) > 20 and [x for x in states if x[1] != "missing"] == []
    seen = dict(leaves)                             # every missing state names its condition
    assert [p for p, _v in states if not seen[p[:-1] + (p[-1][:-len("state")] + "reason",)]] == []
    zeros = [(p, v) for p, v in leaves if v == 0 and not isinstance(v, bool) and p[-1] not in BASES]
    assert zeros == []
    # control: the same walk over P, who has evidence, does find other states
    other = [v for p, v in _walk(_play(weighed)["blocking"]) if str(p[-1]).endswith("state")]
    assert {"ok", "none", "missing"} <= set(other)


def _rows_written(case):
    async def go():
        async with case.sm() as db:
            return [dict(r) for r in (await db.execute(text(
                "SELECT admin_steam_id, action, target_steam_id, target_match_id, details FROM admin_actions "
                "ORDER BY created_at, id"))).mappings().all()]
    return case.run(go())


def test_the_play_read_refuses_what_the_player_read_refuses_in_the_same_words(weighed, play):
    import httpx
    import main

    def ask(read, **q):
        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
                r = await c.get("/api/v1/admin/cheat-tab/" + read, params=dict(q, steam_id=S_P, days="7"),
                                headers={"X-Mod-Version": main.LATEST_MOD_VERSION})
                return r.status_code, r.json(), r.headers.get("Cache-Control")
        return weighed.run(go())

    def signed(read, steam, action=None):
        return {"admin_steam_id": steam, "hmac_signature": _sig(steam, action or "cheat_tab_" + read, S_P)}
    before = _rows_written(weighed)
    cases = {"unsigned": lambda r: {"admin_steam_id": S_ADMIN},
             "a player who is no admin": lambda r: signed(r, S_O),
             "an id on no roster and of no player": lambda r: signed(r, "1000000000009599"),
             "another read's signature": lambda r: signed(r, S_ADMIN, "cheat_tab_overview"),
             "no caller named": lambda r: {}}
    answers = {}
    for name, q in cases.items():
        got, want = ask("play", **q("play")), ask("player", **q("player"))
        assert got == want, name
        answers[name] = got[0]
    assert answers == {"unsigned": 403, "a player who is no admin": 403, "an id on no roster and of no player": 403,
                       "another read's signature": 403, "no caller named": 422}
    # each read takes its own action word and not the other's
    assert ask("play", **signed("play", S_ADMIN, "cheat_tab_player"))[0] == 403
    assert ask("player", **signed("player", S_ADMIN, "cheat_tab_play"))[0] == 403
    assert _rows_written(weighed) == before                                   # no refusal leaves a row
    assert ask("play", **signed("play", S_ADMIN))[0] == 200                   # control: signed, it answers


def test_the_play_read_leaves_the_row_the_player_read_leaves(weighed, play):
    def last(read, **q):
        n = len(_rows_written(weighed))
        st, _b, _raw = weighed.run(_tab(read, **q))
        rows = _rows_written(weighed)
        assert len(rows) == n + 1
        row = rows[-1]
        row["details"] = json.loads(row["details"]) if isinstance(row["details"], str) else dict(row["details"])
        assert row["details"].pop("shape") == read
        return st, row
    assert last("play", steam_id=S_P, days="7") == last("player", steam_id=S_P, days="7")
    # a refused argument leaves its row too, and both reads answer the same 400; so does a player there is not
    assert last("play", steam_id=S_P, days="2") == last("player", steam_id=S_P, days="2")
    assert last("play", steam_id="1000000000009599") == last("player", steam_id="1000000000009599")


def test_every_statement_of_the_two_modules_was_executed(weighed, play):
    _play(weighed)
    ran = {_norm_run(s) for s in weighed.stmts}
    mine = {n: v for m in (pl, an) for n, v in vars(m).items() if n.endswith("_SQL")}
    assert len(mine) == 14, sorted(mine)
    assert [n for n, s in mine.items() if _norm_src(s) not in ran] == []
