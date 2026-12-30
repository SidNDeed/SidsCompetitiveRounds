"""Ranked 2v2 and FFA in the Cheats tab against a real PostgreSQL 16: made-up games are judged by the real pass of
team_attach and read through the tab's own build functions.

The schema, the games, the records and the rules are test_team_attach_pg's (the combat evidence build, then 440 and
the migration of the pair lane). Everything is MADE UP. Live cases FAIL rather than skip unless
SEAT_EVIDENCE_TEST_PG_OPTOUT=1 (seat_evidence_pg.require_live_pg). MUTANTS holds, for each rule of a statement, the
text without it; the check must then fail by its own assertion.
"""

import asyncio
import inspect
import json
import os
import sys

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import admin_cheat_team as tm  # noqa: E402
import cheat_page_direct as direct  # noqa: E402
import cp_active  # noqa: E402
import main  # noqa: E402
import test_team_attach_pg as tap  # noqa: E402
import test_team_pairs as ttp  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_team_attach_pg import live  # noqa: E402,F401

ADMIN = "1000000000009398"
KEYS_2V2 = {"A": "tm_x_120000", "B": "tm_x_120001", "C": "tm_x_120002", "D": "tm_x_120003"}
RID = {"2v2": "ranked_2v2", "ffa": "ffa"}


class Tab(tap.World):
    """The made-up world with an admin, and the reads of the tab over it."""

    def __init__(self, live, mp):
        super().__init__(live)
        self.mp = mp
        self.rs.rules = [r for r in self.rs.rules if r.id in (ttp.AIM, ttp.DUP)]
        for r in self.rs.rules:
            r.sitting, r.post, r.post_since, r.line, r.raw = None, False, None, None, {}
        self.loaded = ("loaded", self.rs, None)
        cp_active.use(mp, lambda: self.loaded)
        self.run(self._admin())

    async def _admin(self):
        async with self.sm() as db:
            await main.get_or_create_player(db, ADMIN, "Made-up admin")
            if not (await db.execute(text("SELECT 1 FROM admin_users WHERE steam_id = :s"), {"s": ADMIN})).first():
                await lh._insert(db, "admin_users", {"steam_id": ADMIN})
            await db.commit()

    def get(self, read, **params):
        status, body = self.run(direct.call(self.sm, read, ADMIN, **params))
        assert status == 200, (read, body)
        return body

    def played(self, mode="ffa", n=7, **over):
        """A judged game in which one finding names B (ffa) or C (2v2)."""
        if mode == "ffa":
            g = self.game("ffa", "ffa_x_r%d" % n, **over)
            self.combat("ffa", "ffa_x_%06d" % n, tap.HIT)
        else:
            g = self.game("2v2", "tm_x_120000_r3", **over)
            self.combat("2v2", KEYS_2V2, {("A", "C"), ("B", "C")})
            self.do("UPDATE team_evidence SET payload = jsonb_set(payload, '{s,t0}', '7000')")
        self.listed(ttp.AIM, mode=mode)
        self.attach()
        self.judge()
        return g

    def words(self, body, mode="ffa"):
        (m,) = [m for m in body["team_games"]["modes"] if m["mode"] == RID[mode]]
        return {w["word"]: w["games"] for w in m["by_word"]}

    def answered(self, *names):
        """The players the stored judging answered about, set by hand."""
        self.do("UPDATE team_evidence_games SET judged = jsonb_set(judged, '{combat,answered}', CAST(:v AS jsonb))",
                v=json.dumps(sorted(self.ids[n] for n in names)))


# -- one judged game in every read ---------------------------------------------------------------------------------

def _everywhere(w, mode, marked):
    g = w.played(mode)
    steam = tap.STEAM[marked]
    for body in (w.get("findings"), w.get("player", id=steam)):
        got = body["mode_findings"]
        assert got is not None and (len(got["items"]), got["total"]) == (1, 1)
        it = got["items"][0]
        assert (it["scope"], it["mode"], it["game"]["game_id"], it["unreadable"]) == ("mode_pair", RID[mode], g, False)
        assert [p["steam_id"] for p in it["players"] if p["marked"]] == [steam]
        assert len(it["pair"]["witnesses"]) == 2 and body["team_games"]["state"] == "ok"
    over = w.get("overview")
    assert w.words(over, mode) == {"finding": 1} and ": 1 finding in" in over["judging"]["summary"]
    assert [m["judged"] for m in over["modes"] if m["mode"] == RID[mode]] == [True]
    assert [(p["steam_id"], p["findings"], p["games"], p["days"])
            for p in w.get("players")["mode_players"]["players"]] == [(steam, 1, 1, 0)]
    for word in (g.replace("-", ""), g.replace("-", "")[:12]):
        status, body = w.run(direct.call(w.sm, "game", ADMIN, match_id=word))
        assert status == 200, body
        assert (body["game"]["match_id"], body["game"]["game_id"], body["game"]["mode"]) == (None, g, RID[mode])
        assert body["mode_findings"]["total"] == 1 and body["team_game"]["word"] == "finding" and "play" not in body
        assert [q["steam_id"] for q in body["team_game"]["players"]
                if any(k["word"] == "finding" for k in q["checks"])] == [steam]


def check_an_ffa_finding_is_in_every_read(w):
    _everywhere(w, "ffa", "B")


def check_a_2v2_finding_is_in_every_read(w):
    _everywhere(w, "2v2", "C")


def check_a_player_filter_holds(w):
    w.played()
    assert w.get("findings", player=tap.STEAM["D"])["mode_findings"]["total"] == 1       # a player of the game
    assert w.get("findings", player=tap.STEAM["E"])["mode_findings"]["total"] == 0


# -- what does not count -------------------------------------------------------------------------------------------

def check_an_unknown_id_is_not_found(w):
    for raw in ("0123456789abcdef0123456789abcdef", "0123456789ab"):
        assert w.run(direct.call(w.sm, "game", ADMIN, match_id=raw)) == (404, {"detail": "not_found"})


def check_a_game_sat_out_is_not_the_players(w):
    """E was a seat of the lobby and sat the game out: neither the list nor the counts call it a game of E."""
    w.played(who="ABCDE", absent="E")
    body = w.get("player", id=tap.STEAM["E"])
    assert body["mode_findings"] == {"items": [], "total": 0} and w.words(body) == {}
    assert w.get("findings", player=tap.STEAM["E"])["mode_findings"]["total"] == 0
    assert w.get("player", id=tap.STEAM["D"])["mode_findings"]["total"] == 1


def _gone(w, mode, sql, word="invalid"):
    g = w.played(mode)
    w.do(sql)
    assert w.get("findings")["mode_findings"] == {"items": [], "total": 0}
    over = w.get("overview")
    assert all((m["games"], m["records"]) == (0, []) for m in over["team_games"]["modes"])
    assert w.get("players")["mode_players"]["players"] == []
    body = w.get("game", match_id=g.replace("-", ""))
    assert (body["mode_findings"], body["team_game"]["word"]) == (None, word)


def check_an_invalid_ffa_game_is_nowhere(w):
    _gone(w, "ffa", "UPDATE ffa_matches SET invalidated_at = now()")


def check_a_game_of_an_invalid_lobby_is_nowhere(w):
    _gone(w, "ffa", "UPDATE ffa_lobbies SET invalidated_at = now()")


def check_an_unranked_game_is_nowhere(w):
    _gone(w, "ffa", "UPDATE ffa_matches SET is_ranked = false", "not_ranked")


def check_an_invalid_2v2_game_is_nowhere(w):
    _gone(w, "2v2", "UPDATE team_matches SET invalidated_at = now()")


def check_a_game_of_an_invalid_series_is_nowhere(w):
    _gone(w, "2v2", "UPDATE team_series SET invalidated_at = now()")


# -- the word of a game --------------------------------------------------------------------------------------------

NO_FINDING = "DELETE FROM seat_evidence_findings"
UNJUDGED = "UPDATE team_evidence_games SET evaluated_rev = NULL, judged = NULL"


def _emptied_and_put_back(w):
    """The worker judges under an empty list, then the list is there again."""
    w.do("DELETE FROM rule_pair")
    w.judge()
    w.listed(ttp.AIM)


# (what stands, the word, whom the stored judging answered about, what is done to the judged game)
CASES = [
    ("nobody could be answered about", "no_answer", "", []),
    ("not stored whom", "answer_not_known", "A",
     ["UPDATE team_evidence_games SET judged = judged #- '{combat,answered}'"]),
    ("other records", "judge_again", "A", ["UPDATE team_evidence_games SET signature = 'made up'"]),
    ("another list", "judge_again", "A", [lambda w: w.listed(ttp.AIM, ttp.DUP)]),
    ("a list that was away", "judge_again", "A", [_emptied_and_put_back]),
    ("other code", "judge_again", "A", [
        "UPDATE team_evidence_games SET evaluated_rev = replace(evaluated_rev, '|', '|0')"]),
    ("stopped", "put_off", "A", ["UPDATE team_evidence_games SET judged = '{\"put_off\": \"made_up\"}'"]),
    ("another revision", "older_rule_set", "A", ["UPDATE team_evidence_games SET evaluated_rev = 'older|a|b'"]),
    ("tied, not judged", "waiting", "A", [UNJUDGED]),
    ("not visited yet", "waiting", "A", [UNJUDGED, "UPDATE team_evidence_games SET states = NULL",
                                         "DELETE FROM team_evidence"]),
    ("visited, nothing tied", "no_record", "A", [UNJUDGED, "DELETE FROM team_evidence"]),
    ("no list", "no_rule_listed", "A", ["DELETE FROM rule_pair"]),
    ("no row", "not_looked_at", "A", ["DELETE FROM team_evidence_games"]),
]


def check_each_word_of_a_game(w):
    for what, word, names, steps in CASES:
        w.run(w._start())
        g = w.played()
        w.answered(*names)
        for step in [NO_FINDING] + steps:
            w.do(step) if isinstance(step, str) else step(w)
        assert w.words(w.get("overview")) == {word: 1}, what
        assert w.get("game", match_id=g.replace("-", ""))["team_game"]["word"] == word, what
    w.loaded = ("absent", None, "made up")
    g = w.game("ffa", "ffa_x_r8")
    w.do("INSERT INTO team_evidence_games (mode, game_id, record_key, ended_at) "
         "VALUES ('ffa', CAST(:g AS uuid), 'ffa_x_000008', now())", g=g)
    assert w.words(w.get("overview")) == {"not_looked_at": 1, "no_rule_set": 1}


def check_no_finding_is_said_of_an_answer_alone(w):
    w.played()
    w.do(NO_FINDING)
    w.answered("A")
    assert w.words(w.get("overview")) == {"no_finding": 1}
    assert w.words(w.get("player", id=tap.STEAM["A"])) == {"no_finding": 1}
    assert w.words(w.get("player", id=tap.STEAM["D"])) == {"no_answer": 1}


def check_a_failed_check_is_never_no_finding(w):
    """The judging raised on a pair of A; D was answered about: neither the game nor A is said to be without a finding.
    One that stands is said all the same."""
    w.played()
    w.answered("A", "D")
    w.do("UPDATE team_evidence_games SET judged = jsonb_set(judged, '{combat,raised}', CAST(:v AS jsonb))",
         v=json.dumps([w.ids["A"]]))
    assert w.words(w.get("overview")) == {"finding": 1}
    w.do(NO_FINDING)
    assert w.words(w.get("overview")) == {"no_answer": 1}
    assert [w.words(w.get("player", id=tap.STEAM[n])) for n in "AD"] == [{"no_answer": 1}, {"no_finding": 1}]


def check_the_worker_stores_whom_it_answered_about(w):
    g = w.played()
    who = w.row(g)["judged"]["combat"].get("answered")
    assert who and w.ids["B"] in who and who == sorted(who) and set(who) <= set(w.ids.values())


def check_a_finding_stands_before_the_next_judging(w):
    """The records changed since; the finding is still listed, so the count may not say that the game waits."""
    w.played()
    w.do("UPDATE team_evidence_games SET signature = 'made up'")
    assert w.words(w.get("overview")) == {"finding": 1}


def check_the_words_of_one_player_are_about_that_player(w):
    w.played(who="ABCDE", absent="E")
    w.answered("A", "B")
    said = {n: w.words(w.get("player", id=tap.STEAM[n])) for n in "ABDEF"}
    assert said == {"A": {"no_finding": 1}, "B": {"finding": 1}, "D": {"no_answer": 1}, "E": {}, "F": {}}


def check_the_records_are_counted_by_kind_and_by_player(w):
    w.game("ffa", "ffa_x_r7")
    w.combat("ffa", "ffa_x_000007", tap.HIT, send="AC")
    w.attach()

    def combat(body):
        (m,) = [m for m in body["team_games"]["modes"] if m["mode"] == "ffa"]
        (r,) = [r for r in m["records"] if r["kind"] == "combat"]
        return r["given"], sum(x["records"] for x in r["not_read"])
    assert combat(w.get("overview")) == (2, 2)
    assert combat(w.get("player", id=tap.STEAM["A"])) == (1, 0)
    assert combat(w.get("player", id=tap.STEAM["B"])) == (0, 1)


def check_the_games_a_named_player_played(w):
    w.played()
    w.game("ffa", "ffa_x_r8", absent="B")                      # B sat this one out
    w.game("2v2", "tm_y_120000_r1", who="ACBD")
    (p,) = w.get("players")["mode_players"]["players"]
    assert [(m["mode"], m["games_played"]) for m in p["by_mode"]] == [("ranked_2v2", 1), ("ffa", 1)]


# -- before the migration ------------------------------------------------------------------------------------------

def check_a_server_without_the_tables_answers_all_the_same(w):
    g = w.game("ffa", "ffa_x_r7")

    async def go():
        async with w.sm() as db:
            try:
                await db.execute(text("DROP TABLE team_evidence_games"))
                await db.execute(text("DROP TABLE rule_pair"))
                teams = await tm.tm_look(db, w.rs)
                assert teams == {"state": "not_ready", "listed": {}, "ev": None}
                return (await cp.mode_findings(db, w.rs, cp._since(30, w.now), w.now, {}, teams=teams),
                        await tm.tm_games(db, teams, w.rs, cp._since(30, w.now), w.now),
                        await tm.tm_players(db, teams, w.rs, cp._since(30, w.now), w.now, {}, 50),
                        await tm.tm_game(db, g.replace("-", ""), w.now))
            finally:
                await db.rollback()
    found, games, players, game = w.run(go())
    assert found == {"items": [], "total": 0} and games["modes"] is None
    assert (players["state"], players["players"]) == ("not_ready", None)
    assert (game["team_game"]["state"], game["mode_findings"], len(game["team_game"]["players"])) == (
        "not_ready", None, 4)


# -- what cannot be read -------------------------------------------------------------------------------------------

def _held(w, table, work):
    """What `work` answers while another session holds the whole table, and each piece of a read has one second."""
    w.mp.setattr(cp, "CP_MODE_MS", 1000)

    async def go():
        async with w.sm() as holder:
            await holder.execute(text("LOCK TABLE %s IN ACCESS EXCLUSIVE MODE" % table))
            try:
                return await asyncio.wait_for(work(), 30)
            finally:
                await holder.rollback()
    return w.run(go())


def check_a_game_whose_judging_cannot_be_read_is_still_answered(w):
    g = w.played()
    raw = g.replace("-", "")
    for table in ("team_evidence_games", "seat_evidence_findings"):
        status, body = _held(w, table, lambda: direct.call(w.sm, "game", ADMIN, match_id=raw))
        assert status == 200, (table, body)
        t = body["team_game"]
        assert (t["state"], t["words"], t["word"], t["word_words"], body["mode_findings"]) == (
            "unread", "This could not be read this time.", None, None, None), table
        assert body["game"]["game_id"] == g
        assert [p["steam_id"] for p in t["players"]] == [tap.STEAM[n] for n in "ABCD"]
        assert [(p["checks"], p["records"]) for p in t["players"]] == [([], [])] * 4
        assert (t["near"], t["looked_at"], t["judged_at"]) == ([], None, None)
    assert w.get("game", match_id=raw)["team_game"]["word"] == "finding"


def check_the_reads_own_limit_stands_after_the_judging(w):
    raw = w.played().replace("-", "")

    async def go():
        async with w.sm() as db:
            await cp.begin_snapshot(db)
            state = (await tm.tm_game(db, raw, w.now))["team_game"]["state"]
            return state, (await db.execute(text("SELECT current_setting('statement_timeout')"))).scalar()
    assert w.run(go()) == ("ok", "5s")
    assert _held(w, "team_evidence_games", go) == ("unread", "5s")


# -- the index of each read ----------------------------------------------------------------------------------------

UUID0 = "00000000-0000-0000-0000-000000000001"
PLANS = {
    "one_game_by_code": ("TM_BY_CODE_SQL", {"v": "0123456789ab"}, ("team_matches", "ffa_matches")),
    "one_game_by_id": ("TM_BY_ID_SQL", {"v": UUID0}, ("team_matches", "ffa_matches")),
    "findings_of_a_game": ("TM_GAME_FINDINGS_SQL", {"rev": "x", "keys": ["pair x"], "lim": 5},
                           ("seat_evidence_findings",)),
    "word_of_a_game": ("TM_WORD_SQL", {"rev": "x", "ev": "x", "listed": ["ffa"], "pid": None, "mode": "ffa",
                                       "g": UUID0},
                       ("team_evidence", "team_evidence_games", "seat_evidence_findings")),
    "games_played": ("TM_PLAYED_SQL", {"ids": [UUID0], "since": None, "now": None},
                     ("team_matches", "ffa_match_players", "ffa_matches")),
}


@pytest.mark.parametrize("name", sorted(PLANS))
def test_a_read_has_an_index_for_each_large_table(live, monkeypatch, name):  # noqa: F811
    """With whole-table reads made dear, none is left: an index serves the statement's own condition."""
    statement, binds, tables = PLANS[name]
    w = Tab(live, monkeypatch)
    binds = {k: w.now if k in ("since", "now") else v for k, v in binds.items()}

    async def plan():
        async with w.sm() as db:
            await db.execute(text("SET LOCAL enable_seqscan = off"))
            return "\n".join(r[0] for r in (await db.execute(text("EXPLAIN " + getattr(tm, statement)), binds)).all())
    got = w.run(plan())
    print("\n" + name + "\n" + got)
    for t in tables:
        assert "Seq Scan on %s " % t not in got, t


CHECKS = {n[6:]: f for n, f in list(globals().items()) if n.startswith("check_")}


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_the_read_holds(live, monkeypatch, name):  # noqa: F811
    CHECKS[name](Tab(live, monkeypatch))


def test_a_beta_build_is_read_from_the_seat_records_tied_to_a_game(live, monkeypatch):  # noqa: F811
    """A's is on the list and D's is registered as a beta. B's record is of another kind, and C's of no tied game."""
    import own_builds as ob
    w, ours, beta = Tab(live, monkeypatch), "a" * 64, "b" * 64
    g = w.game("ffa", "ffa_x_r7")
    for key, seat, kind, sha in (("ffa_x_000007", "A", "seat", ours), ("ffa_x_000007", "D", "seat", beta),
                                 ("ffa_x_000007", "B", "card", ours), ("ffa_x_000008", "C", "seat", ours)):
        w.record("ffa", key, seat, ["E"], kind=kind, payload={"s": {"dll": [sha, "ok"]}})
    w.do("UPDATE team_evidence SET match_table = 'ffa_matches', match_id = CAST(:g AS uuid) "
         " WHERE evidence_key = 'ffa_x_000007'", g=g)

    async def look():
        async with w.sm() as db:
            async def run(sql, binds):
                return await cp._cp_rows(db, sql, binds)
            return await ob.ob_beta(run, [], [g])
    w.do("DROP TABLE IF EXISTS own_test_builds")                       # 485 made it with the schema
    assert w.run(look()) is None                                       # before the table
    w.do("CREATE TABLE own_test_builds (dll_sha256 VARCHAR(64) PRIMARY KEY)")
    try:
        w.do("INSERT INTO own_test_builds VALUES (:s)", s=ours)
        assert w.run(look()) == {g: {tap.STEAM["A"]}}
        w.do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) "
             "VALUES ('1.1', 'STANDALONE', 'abc', :s, 'beta')", s=beta)
        assert w.run(look()) == {g: {tap.STEAM["A"], tap.STEAM["D"]}}
    finally:
        w.do("DROP TABLE own_test_builds")
        w.do("DELETE FROM mod_release_digests WHERE source = 'beta'")


@pytest.mark.parametrize("first", ["marked", "registered"])
def test_a_release_is_no_beta_build_in_a_2v2_or_ffa_game(live, monkeypatch, first):  # noqa: F811
    """A's build is on the list, B's too and registered as a release, C's is registered as a beta, D's is neither."""
    import own_builds as ob
    w = Tab(live, monkeypatch)
    shas = {n: d * 64 for n, d in zip("ABCD", "1234")}
    g = w.game("ffa", "ffa_x_r7")
    for n, sha in shas.items():
        w.record("ffa", "ffa_x_000007", n, ["E"], kind="seat", payload={"s": {"dll": [sha, "ok"]}})
    w.do("UPDATE team_evidence SET match_table = 'ffa_matches', match_id = CAST(:g AS uuid) "
         " WHERE evidence_key = 'ffa_x_000007'", g=g)

    async def look():
        async with w.sm() as db:
            async def run(sql, binds):
                return await cp._cp_rows(db, sql, binds)
            return await ob.ob_beta(run, [], [g])

    def mark():
        w.do("INSERT INTO own_test_builds VALUES (:a), (:b)", a=shas["A"], b=shas["B"])

    def register():
        w.do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) "
             "VALUES ('9.1', 'STANDALONE', 'abc', :s, 'release')", s=shas["B"])
    w.do("DROP TABLE IF EXISTS own_test_builds")                       # 485 made it with the schema
    w.do("CREATE TABLE own_test_builds (dll_sha256 VARCHAR(64) PRIMARY KEY)")
    try:
        w.do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) "
             "VALUES ('9.1', 'STANDALONE', 'abc', :s, 'beta')", s=shas["C"])
        for step in (mark, register) if first == "marked" else (register, mark):
            step()
        assert w.run(look()) == {g: {tap.STEAM["A"], tap.STEAM["C"]}}
    finally:
        w.do("DROP TABLE own_test_builds")
        w.do("DELETE FROM mod_release_digests WHERE version = '9.1'")


@pytest.mark.parametrize("mode", ("2v2", "ffa"))
def test_the_bots_feed_marks_a_2v2_or_ffa_flag_and_never_for_a_release(live, monkeypatch, mode):  # noqa: F811
    """Two games, each with one flag about C. In the first A ran a build of the list, in the second B ran one that is
    on the list and registered as a release. The feed's own route is asked."""
    w, shas, names = Tab(live, monkeypatch), {"A": "1" * 64, "B": "2" * 64}, {}
    column, table = {"2v2": ("team_match_id", "team_matches"), "ffa": ("ffa_match_id", "ffa_matches")}[mode]
    keys = {"2v2": {"A": "tm_x_120000", "B": "tm_x_121000"}, "ffa": {"A": "ffa_x_000007", "B": "ffa_x_000008"}}[mode]
    for n, key in keys.items():
        g = w.game(mode, key + "_r1")
        names[g] = n
        rid = w.record(mode, key, n, ["E"], kind="seat", payload={"s": {"dll": [shas[n], "ok"]}})
        w.do("UPDATE team_evidence SET match_table = :t, match_id = CAST(:g AS uuid) WHERE id = :i",
             t=table, g=g, i=rid)
        w.do("INSERT INTO flagged_matches (id, " + column + ", player_steam_ids, flag_reason, flag_details, "
             "  created_at, auto_invalidated, restoration_required, discord_evidence_revision) "
             "VALUES (gen_random_uuid(), CAST(:g AS uuid), :s, 'review', CAST(:d AS jsonb), now(), false, false, 1)",
             g=g, s=[tap.STEAM["C"]], d=json.dumps({"line": "made-up line"}))
    monkeypatch.setenv("API_SECRET_KEY", "made-up")

    async def feed():
        async with w.sm() as db:
            return (await main.get_recent_flags(since_id=None, limit=50, modes=1, x_internal_key="made-up",
                                                db=db))["flags"]

    def lines():
        return {names[f["game_id"]]: (main._sev._jsonv(f["flag_details"])["line"], f.get("beta_words"))
                for f in w.run(feed())}
    plain = ("made-up line", None)
    w.do("DROP TABLE IF EXISTS own_test_builds")                       # 485 made it with the schema
    assert lines() == {"A": plain, "B": plain}                         # before the table: as they came
    w.do("CREATE TABLE own_test_builds (dll_sha256 VARCHAR(64) PRIMARY KEY)")
    try:
        w.do("INSERT INTO own_test_builds VALUES (:a), (:b)", a=shas["A"], b=shas["B"])
        w.do("INSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256, source) "
             "VALUES ('9.2', 'STANDALONE', 'abc', :s, 'release')", s=shas["B"])
        assert lines() == {"A": ("made-up line", "Beta version, run by Made-up A"), "B": plain}
    finally:
        w.do("DROP TABLE own_test_builds")
        w.do("DELETE FROM mod_release_digests WHERE version = '9.2'")


WORD = ("TM_COUNTS_SQL", "TM_WORD_SQL")
COUNT = ("TM_COUNTS_SQL",)
# (name, module, its statements, the text there, the text without the rule, the check)
MUTANTS = [
    ("day-alone", cp, ("MODE_FINDINGS_SQL",), "f.scope IN ('sitting', 'game')", "f.scope = 'sitting'",
     "an_ffa_finding_is_in_every_read"),
    ("void-game", tm, ("TM_COUNTS_SQL", "TM_RECORDS_SQL"), "m.invalidated_at IS NULL AND l.", "l.",
     "an_invalid_ffa_game_is_nowhere"),
    ("void-lobby", tm, ("TM_COUNTS_SQL", "TM_RECORDS_SQL"), " AND l.invalidated_at IS NULL", "",
     "a_game_of_an_invalid_lobby_is_nowhere"),
    ("void-2v2", tm, ("TM_COUNTS_SQL", "TM_RECORDS_SQL"), "m.invalidated_at IS NULL AND s.", "s.",
     "an_invalid_2v2_game_is_nowhere"),
    ("void-series", tm, ("TM_COUNTS_SQL", "TM_RECORDS_SQL"), " AND s.invalidated_at IS NULL", "",
     "a_game_of_an_invalid_series_is_nowhere"),
    ("unranked", tm, ("TM_COUNTS_SQL", "TM_RECORDS_SQL"), "m.is_ranked IS TRUE AND m.invalidated_at IS NULL AND l.",
     "m.invalidated_at IS NULL AND l.", "an_unranked_game_is_nowhere"),
    ("absent-game", tm, COUNT, " AND NOT x.absent", "", "the_words_of_one_player_are_about_that_player"),
    ("any-ones-finding", tm, COUNT, "split_part(f.dedup_key, '|', 4) = CAST(CAST(:pid AS uuid) AS text)", "true",
     "the_words_of_one_player_are_about_that_player"),
    ("finding-last", tm, WORD, "WHEN fnd.game_id IS NOT NULL THEN 'finding'", "WHEN false THEN 'finding'",
     "a_finding_stands_before_the_next_judging"),
    ("sat-out-listed", cp, ("MODE_FINDINGS_SQL",), "AND NOT x.absent", "AND true",
     "a_game_sat_out_is_not_the_players"),
    ("changed-unsaid", tm, WORD, "WHEN e.judged_signature IS DISTINCT FROM e.signature", "WHEN false",
     "each_word_of_a_game"),
    ("by-revision-alone", tm, WORD, "WHEN e.evaluated_rev = CAST(:ev AS varchar)",
     "WHEN split_part(e.evaluated_rev, '|', 1) = CAST(:rev AS varchar)", "each_word_of_a_game"),
    ("list-change-unsaid", tm, WORD,
     "AND split_part(e.evaluated_rev, '|', 1) = CAST(:rev AS varchar) THEN 'judge_again'",
     "AND false THEN 'judge_again'", "each_word_of_a_game"),
    ("older-unsaid", tm, WORD, "WHEN split_part(e.evaluated_rev, '|', 1) <> CAST(:rev AS varchar)", "WHEN false",
     "each_word_of_a_game"),
    ("not-visited-is-no-record", tm, WORD, "WHEN e.states IS NULL", "WHEN false", "each_word_of_a_game"),
    ("no-answer-hidden", tm, WORD, "THEN 'no_answer'", "THEN 'no_finding'", "each_word_of_a_game"),
    ("failed-check-hidden", tm, WORD, "AND NOT (CASE", "AND NOT (false AND CASE",
     "a_failed_check_is_never_no_finding"),
    ("not-stored-hidden", tm, WORD, "ELSE 'answer_not_known'", "ELSE 'no_answer'", "each_word_of_a_game"),
    ("no-record-hidden", tm, WORD, "THEN 'no_record'", "THEN 'waiting'", "each_word_of_a_game"),
    ("every-record", tm, ("TM_RECORDS_SQL",), "p.player = CAST(CAST(:pid AS uuid) AS text)", "true",
     "the_records_are_counted_by_kind_and_by_player"),
    ("absent-played", tm, ("TM_PLAYED_SQL",), " AND NOT x.absent", "", "the_games_a_named_player_played"),
    ("tables-assumed", tm, ("TM_READY_SQL",),
     "to_regclass('team_evidence_games') IS NOT NULL AND to_regclass('rule_pair') IS NOT NULL", "true",
     "a_server_without_the_tables_answers_all_the_same"),
]


@pytest.mark.parametrize("name,mod,statements,old,new,check", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_mutant_is_caught(live, monkeypatch, name, mod, statements, old, new, check):  # noqa: F811
    CHECKS[check](Tab(live, monkeypatch))                              # green on the module itself
    for s in statements:
        sql = getattr(mod, s)
        assert sql.count(old) == 1, "the mutant's text is not in %s exactly once" % s
        monkeypatch.setattr(mod, s, sql.replace(old, new))
    with pytest.raises(AssertionError):
        CHECKS[check](Tab(live, monkeypatch))


CODE = [
    # the game read without its second look, for a game of 2v2 or FFA
    ("no-second-look", cp, "build_game", "if exc.status_code != 404:", "if True:", "an_ffa_finding_is_in_every_read"),
    ("answered-unstored", tap.ta, "judged_line", '"answered":', '"made_up":',
     "the_worker_stores_whom_it_answered_about"),
    ("judging-under-the-pages-limit", tm, "tm_game", "await _tm_cp._mode_apart(db, judging)", "await judging(read)",
     "a_game_whose_judging_cannot_be_read_is_still_answered"),
    ("unread-is-not-judged", tm, "tm_game", 'if teams["state"] == "unread":', "if False:",
     "a_game_whose_judging_cannot_be_read_is_still_answered"),
    ("short-limit-stays", tm, "tm_game", "await own_limit()\n        if got is None:", "if got is None:",
     "the_reads_own_limit_stands_after_the_judging"),
]


@pytest.mark.parametrize("name,mod,where,old,new,check", CODE, ids=[m[0] for m in CODE])
def test_a_mutant_of_the_code_is_caught(live, monkeypatch, name, mod, where, old, new, check):  # noqa: F811
    source = inspect.getsource(getattr(mod, where))
    assert source.count(old) == 1, "the mutant's text is not there exactly once"
    made = {}
    exec(compile(source.replace(old, new), "<mutant>", "exec", dont_inherit=True), mod.__dict__, made)
    monkeypatch.setattr(mod, where, made[where])
    with pytest.raises(AssertionError):
        CHECKS[check](Tab(live, monkeypatch))
