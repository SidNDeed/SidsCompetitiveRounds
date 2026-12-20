"""ORDER-5Z stage 2, item 4 (builder Z2): the server and the page agree on the wire.

Each of the six answers is built by the REAL server function (build_overview, build_cheats, build_findings,
build_game, build_player, build_players) over lane a's stand-in session (test_admin_cheat_page_fix_a), with
made-up rules and rows that carry every new word of ORDER-5: rules_state, rules_rev, unreadable,
plugin.by_player, findings_total, players_marked_partial, about_this_player, judged_any, games_judged_any,
findings_all_time, findings_in_window. The answers go through FastAPI's own encoder and then to the page's
script in the html tests' node harness (test_admin_cheat_page_html._run_page). Every view renders with no
error, and the words the page shows for each new field are asserted once.

Made-up rules, plugin names and rows; the Steam ids are Sid's own test accounts."""
import datetime as dt

import pytest
from fastapi.encoders import jsonable_encoder

import admin_cheat_page as cp
import test_admin_cheat_page_fix_a as fa
import test_admin_cheat_page_html as th

NOW = fa.ENDED + dt.timedelta(hours=1)
FLAG = "1b2c3d4e-0000-4000-8000-0000000000aa"
IX = fa._ix_rule("seat", rid="r0e0e0e0e")
PLUG = fa._plug_rule(rid="r0f0f0f0f")
EXTRA_TOTAL = 7          # findings the totals count beyond the rows the lists read


class _WireWorld(fa._World):
    """lane a's world, plus the counting statements of the overview, the cheat list, the player and the
    flags, each answered by its own statement text."""

    def answer(self, sql, p):
        if "seat_evidence_findings" in sql and "rev" in p:
            # every finding statement filters by the loaded revision in SQL (none with no rule set loaded)
            kept, self.findings = self.findings, [r for r in self.findings if r["rules_rev"] == p["rev"]]
            try:
                return self._answer(sql, p)
            finally:
                self.findings = kept
        return self._answer(sql, p)

    def _answer(self, sql, p):
        day = NOW.date()
        if sql == cp.SWITCHES_SQL:
            return [{"key": cp.LANE_SWITCH["identity_clock"] + "_worker", "value": "1"},
                    {"key": cp.LANE_SWITCH["identity_clock"] + "_accept", "value": "1"}]
        if sql == cp.LAST_PASS_SQL:
            return [{"lane": "identity_clock", "at": NOW}]
        if sql == cp.DAYS_SQL:
            return [{"day": day, "games": 6, "j_seat": 1, "j_card": 0, "j_combat": 0, "j_identity_clock": 3,
                     "j_any": 4, "findings": 3, "flags": 1}]
        if sql == cp.HISTORY_SQL:
            return [{"n": 12, "revs": 2, "n_loaded": 9}]
        if sql == cp.COVERAGE_SQL:
            row = {"games_recent": 6, "games_all": 11, "judged_any_recent": 4, "judged_any_all": 8}
            for lane in cp.LANES:
                for k in ("one", "both", "judged"):
                    row["%s_%s_recent" % (lane, k)] = 3 if lane == "identity_clock" else 1
                    row["%s_%s_all" % (lane, k)] = 5 if lane == "identity_clock" else 2
            return [row]
        if sql == cp.JUDGED_SQL:
            return [{"lane": "games", "n": 40, "n_rev": 40}, {"lane": "any", "n": 33, "n_rev": 33},
                    {"lane": "sitting", "n": 0, "n_rev": 0}] + \
                [{"lane": lane, "n": 30 if lane == "identity_clock" else 5,
                  "n_rev": 30 if lane == "identity_clock" else 5} for lane in cp.LANES]
        if sql == cp.RULE_STATS_SQL:
            out = []
            for rule, n, g in ((IX, 5, 3), (PLUG, 1, 1)):
                out.append({"kind": "rule", "k": rule.id, "n": n, "games": g, "players": 2, "last_at": fa.ENDED})
            cheats = {}
            for rule, n, g in ((IX, 5, 3), (PLUG, 1, 1)):
                c = cheats.setdefault(cp.rule_cheat(rule), {"kind": "cheat", "k": cp.rule_cheat(rule), "n": 0,
                                                             "games": 0, "players": 0, "last_at": fa.ENDED})
                c["n"] += n
                c["games"] += g
            return out + list(cheats.values())
        if sql == cp.RULE_DAILY_SQL:
            return [{"rule_id": IX.id, "day": day, "n": 2}]
        if sql == cp.PLAYER_GAMES_SQL:
            return [{"lane": "games", "n": 14}, {"lane": "identity_clock", "n": 6}, {"lane": "seat", "n": 2},
                    {"lane": "any", "n": 7}]
        if sql == cp.PLAYER_FLAGS_SQL:
            return [{"id": FLAG, "match_id": fa.MID, "flag_reason": "made-up reason", "created_at": fa.ENDED,
                     "reviewed_at": None, "total": 3}]
        if sql == cp.GAME_FLAGS_SQL:
            return [{"id": FLAG, "flag_reason": "made-up reason", "created_at": fa.ENDED, "reviewed_at": None,
                     "total": 2}]
        if sql in (cp.GAME_FINDINGS_TOTAL_SQL, cp.PLAYER_FINDINGS_TOTAL_SQL):
            return [{"n": len(self.findings) + EXTRA_TOTAL}]
        if sql in (cp.PLUGIN_FINDINGS_SQL, cp.CHEATS_NAMED_SQL):
            # these two statements filter by rule id in SQL
            return [r for r in self.findings if r["rule_id"] in p["rules"]]
        return super().answer(sql, p)


def _world():
    rows = [fa._row(IX.id, {"items": [{"seat": 0, "n": 2}]}, id=703),                       # names Player A
            fa._row(PLUG.id, {"items": [{"seat": 0, "plugins": [fa.X]}, {"seat": 1, "plugins": [fa.Y]}]},
                    id=702),                                                                # each their own names
            fa._row(IX.id, "not json", id=701)]                                            # unreadable
    return _WireWorld(findings=rows, records=fa._recs_ab(), games=[fa.GAME_AB])


def _answers(monkeypatch, loaded=True):
    rs = fa._RS([IX, PLUG]) if loaded else None
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", rs, None) if loaded else ("absent", None, None))
    db = fa._DB(_world())
    run = fa._run
    out = {"overview": run(cp.build_overview(db, now=NOW)),
           "cheats": run(cp.build_cheats(db, 30, now=NOW)),
           "findings": run(cp.build_findings(db, fa._Req(), now=NOW)),
           "game": run(cp.build_game(db, fa._Req(match_id=fa.MID), fa.STEAM_A, now=NOW)),
           "player": run(cp.build_player(db, fa._Req(id=fa.STEAM_A), fa.STEAM_A, now=NOW)),
           "players": run(cp.build_players(db, fa._Req(), now=NOW))}
    return {k: jsonable_encoder(v) for k, v in out.items()}


def _routes(a):
    return [("/" + k, 200, v) for k, v in a.items()]


FRAGS = {"overview": "#t=tok", "cheats": "#t=tok&tab=cheats", "findings": "#t=tok&tab=findings",
         "game": "#t=tok&game=" + fa.MID, "player": "#t=tok&player=" + fa.STEAM_A, "players": "#t=tok&tab=players"}


@pytest.fixture
def views(monkeypatch):
    a = _answers(monkeypatch)
    got = {k: th._ok(th._run_page(th.page.CHEAT_PAGE_HTML, f, _routes(a))) for k, f in FRAGS.items()}
    return a, got


def test_z_wire_the_server_answers_carry_every_new_word(monkeypatch):
    a = _answers(monkeypatch)
    for k, v in a.items():
        assert (v["rules_state"], v["rules_rev"]) == ("loaded", "rev1"), k
    it = {f["id"]: f for f in a["findings"]["items"]}
    assert it[701]["unreadable"] is True and it[703]["unreadable"] is False
    assert {b["steam_id"]: b["names"] for b in it[702]["plugin"]["by_player"]} == \
        {fa.STEAM_A: [fa.X], fa.STEAM_B: [fa.Y]}
    assert a["game"]["findings_total"] == 3 + EXTRA_TOTAL
    assert a["player"]["findings_total"] == 3 + EXTRA_TOTAL
    ix = [c for ch in a["cheats"]["cheats"] for c in ch["checks"] if c["rule_id"] == IX.id][0]
    assert (ix["players_marked"], ix["players_marked_partial"]) == (1, True)
    assert [f["about_this_player"] for f in a["player"]["flags"]] == [None]
    assert a["overview"]["days"][0]["judged_any"] == 4 and a["overview"]["coverage"]["7"]["judged_any"] == 4
    assert a["player"]["games_judged_any"] == 7 and a["cheats"]["games_judged_any"] == 33
    assert (a["overview"]["findings_all_time"], a["overview"]["findings_in_window"]) == (9, 3)


def test_z_wire_every_view_renders_with_no_error(views):
    a, got = views
    for k, out in got.items():
        assert out["errors"] == [], (k, out["errors"])
        assert any(("/" + k) in c for c in out["calls"]), (k, out["calls"])
        assert out["view"].strip(), k
        for bad in ("Something went wrong", "could not be shown", "undefined", "NaN", "[object Object]"):
            assert bad not in out["view"], (k, bad, out["view"][:2000])


def test_z_wire_the_words_of_each_new_field(views):
    a, got = views
    ov, ch, fi, ga, pl = (got[k] for k in ("overview", "cheats", "findings", "game", "player"))
    # judged_any (overview days and coverage)
    tiles = {t[1].split(" (")[0]: t[0] for t in ov["tiles"]}
    assert tiles.get("games judged") == "4", ov["tiles"]
    assert any("4 judged in any kind of evidence" in h for r in ov["rows"] for h in r), ov["rows"]
    # findings_all_time and findings_in_window
    assert ov["view"].count("9 findings in all; 3 on games that ended in the last 30 days. "
                            "The rest are on games this range does not count, such as older games, games made "
                            "invalid and games no longer stored. A time range counts only ranked games that ended "
                            "in it and are still valid and stored.") == 1, ov["view"]
    # players_marked_partial
    assert "at least 1 different player" in ch["view"], ch["view"]
    # rules_rev: the cheat list and the findings are of one rule set, so the finding shows its check's rate
    assert "Seen in 3 of 30 judged games" in fi["view"], fi["view"]
    # unreadable
    assert fi["view"].count("This finding's stored details could not be read.") == 1, fi["view"]
    assert fi["view"].count("Its stored details could not be read, so it names nobody.") == 1, fi["view"]
    # plugin.by_player: each player's own names beside that player
    cell = [r for r in fi["rows"] if any(fa.X in c for c in r)][0][-1]
    assert cell.index("PlayerA") < cell.index(fa.X) < cell.index("PlayerB") < cell.index(fa.Y), cell
    # findings_total (game and player)
    assert "Showing 3 of 10 findings of this game." in ga["view"], ga["view"]
    assert "of 10 findings of this player's games." in pl["view"], pl["view"]
    # about_this_player (null from the server: the flags table names no subject)
    assert "Flags on games this player took part in" in pl["heads"], pl["heads"]
    # games_judged_any
    assert any(t[0] == "7" and t[1].startswith("games judged") for t in pl["tiles"]), pl["tiles"]


def test_z_wire_rules_state_absent_from_the_server_is_said_by_the_page(monkeypatch):
    a = _answers(monkeypatch, loaded=False)
    for k, v in a.items():
        assert (v["rules_state"], v["rules_rev"]) == ("absent", None), k
    for k in ("findings", "player"):
        out = th._ok(th._run_page(th.page.CHEAT_PAGE_HTML, FRAGS[k], _routes(a)))
        assert "No rule set is loaded" in out["view"], (k, out["view"])
