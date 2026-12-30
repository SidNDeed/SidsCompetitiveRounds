"""PAGE-2, no database: our own test builds beside the open findings, the head's numbers, the sentence about earlier
rule sets, the cap of a sitting check's games, the measures table, and the work that runs off the event loop.

The stand-in session is lane A's (test_admin_cheat_page_fix_a), with the statements of own_builds.py answered from
made-up seat records. Rules, build ids, players and levels are MADE UP. The same reads on PostgreSQL:
test_admin_cheat_page_own_db.py."""
import asyncio
import collections
import datetime as dt
import hashlib
import hmac
import json
import threading

import pytest

import admin_cheat_page as cp
import admin_cheat_play as pl
import admin_cheat_tab as tab
import cp_active
import own_builds as ob
import test_admin_cheat_page_fix_a as fa

A1, A2 = "1000000000009501", "1000000000009502"            # A1: on the admin roster in every case
OURS, OTHER, RELEASED = "a" * 64, "b" * 64, "c" * 64       # made-up build ids
BUILD, PLAIN = "r0ab00001", "r0ab00002"
NOW = fa.ENDED + dt.timedelta(hours=1)


def _build_rule(rid=BUILD, when="ic.seat.build_registered"):
    return fa._Rule(id=rid, when=fa._cmp(when, "eq", 0), show=[("seat", fa._m("ic.seat.index"))])


def _plain_rule(rid=PLAIN):
    return fa._ix_rule("seat", rid=rid)


def _mid(n):
    return "1b2c3d4e-0000-4000-8000-%012d" % n


def _finding(fid, rule_id, game, details=None, **over):
    """Finding `fid` of the made-up game number `game`, whose stable key and room are its own."""
    return fa._row(rule_id, details or {"items": [{"seat": 0, "n": 1}]}, id=fid,
                   dk="identity k%d|%s|%s" % (game, fa.PA, fa.PB), match_id=_mid(game), room="room%d" % game,
                   s1=A1, s2=A2, **over)


COMMIT = "0123456789ab"                                    # made up, as long as a record holds it
A_WORDS, B_WORDS = "build aaaaaaaa, commit 012345678", "build bbbbbbbb, commit 012345678"


def _rec(game, seat, sha, registered=False, on_roster=False, commit=COMMIT, released=False, as_beta=False,
         version="1.41.0", stated=False):
    """`registered`: under the words the record states; `released` and `as_beta`: as a release or a beta, under
    whatever words. `stated`: the version and commit are a release's."""
    return {"k": "k%d" % game, "room": "room%d" % game, "seat": seat, "sha": sha, "registered": registered,
            "on_roster": on_roster, "build_commit": commit, "released": released, "build_version": version,
            "in_register": registered or released or as_beta, "release_stated": stated}


class _World(fa._World):
    """Lane A's world with seat records and the table own_test_builds; every finding statement that names :own
    leaves those ids out, as its text says."""
    seen_by = {fa.PA: A1, fa.PB: A2}
    released = frozenset()                                 # builds registered as a release: no read says "listed" of them
    told = ()                                              # the rows of the list itself, as its statement gives them

    def __init__(self, findings=(), seats=(), listed=(), table=True, **kw):
        super().__init__(findings=findings, **kw)
        self.seats, self.listed, self.table, self.sent = list(seats), set(listed), table, []

    def answer(self, sql, p):
        self.sent.append((sql, p))
        if sql == ob.OB_TABLE_SQL:
            return [{"t": self.table}]
        if sql == ob.ob_scan_sql(cp.WINDOW_GAME):
            return sorted((f for f in self.findings if f["rule_id"] in p["rules"] and f["ended_at"] >= p["since"]),
                          key=lambda f: -f["id"])[:p["lim"]]
        if sql == ob.OB_FINDING_SQL:
            return [f for f in self.findings if f["id"] == p["id"] and f["rules_rev"] == p["rev"]]
        if sql == ob.OB_RECORDS_SQL:
            assert all({lo, hi} == {fa.PA, fa.PB} for lo, hi in zip(p["los"], p["his"]))
            return [dict(r, fid=fid) for fid, k, room in zip(p["fids"], p["keys"], p["rooms"])
                    for r in self.seats if (r["k"], r["room"]) == (k, room)]
        if sql == ob.OB_LISTED_SQL:
            return [{"sha": s} for s in p["shas"] if s in self.listed and s not in self.released]
        if sql == ob.OB_BETA_SQL:
            return [{"game": _mid(n), "steam_id": self.seen_by[r["seat"]]} for n in range(1, 9) if _mid(n) in p["ids"]
                    for r in self.seats if r["k"] == "k%d" % n and r["sha"] in self.listed]
        if sql == ob.OB_BETA_TEAM_SQL:
            return [{"game": g, "steam_id": A1} for g in p["ids"]]
        if sql == ob.OB_RELEASED_SQL:
            return [{"r": p["sha"] in self.released}]
        if sql == ob.OB_BUILDS_SQL:
            return list(self.told)
        if sql == ob.OB_ADD_SQL:
            new = [s for s in p["shas"] if s not in self.listed]
            self.listed |= set(new)
            return [{"sha": s} for s in new]
        if sql == ob.OB_REMOVE_SQL:
            gone = [s for s in p["shas"] if s in self.listed]
            self.listed -= set(gone)
            return [{"sha": s} for s in gone]
        if sql == cp.RULE_STATS_SQL:
            return self._stats(p)
        if sql == cp.RULE_DAILY_SQL:
            out = {}
            for f in self.findings:
                key = (f["rule_id"], (f["ended_at"] + dt.timedelta(minutes=p["off"])).date())
                r = out.setdefault(key, {"rule_id": key[0], "day": key[1], "n": 0, "n_own": 0})
                r["n_own" if f["id"] in p["own"] else "n"] += 1
            return list(out.values())
        if sql == cp.CHEATS_NAMED_SQL:
            return [f for f in self.findings if f["rule_id"] in p["rules"]]
        if sql == cp.DAYS_SQL:
            return [{"day": NOW.date(), "games": 9, "j_all": 8, "findings": len(self.findings)}]
        if sql == cp.HISTORY_SQL:
            return [{"n": 412, "n_flagged": 7, "revs": 3, "n_loaded": len(self.findings)}]
        if "NOT (f.id = ANY(CAST(:own AS bigint[])))" in sql:
            kept, self.findings = self.findings, [f for f in self.findings if f["id"] not in p["own"]]
            try:
                return super().answer(sql, p)
            finally:
                self.findings = kept
        return super().answer(sql, p)

    def _stats(self, p):
        cheat = dict(zip(p["dcrids"], p["dccheats"]))
        out = {}
        for f in self.findings:
            for kind, k in (("rule", f["rule_id"]), ("cheat", cheat.get(f["rule_id"], "unlabelled"))):
                r = out.setdefault((kind, k), {"kind": kind, "k": k, "n": 0, "games": 0, "players": 2, "n_in": 0,
                                               "last_at": fa.ENDED, "n_own": 0, "open": set()})
                r["n"] += 1
                if f["id"] in p["own"]:
                    r["n_own"] += 1
                else:
                    r["open"].add(f["match_id"])
        return [dict(r, games_open=len(r["open"])) for r in out.values()]

    def ran(self, sql):
        return [p for s, p in self.sent if s == sql]


@pytest.fixture
def loaded(monkeypatch):
    def use(*rules):
        cp_active.use(monkeypatch, lambda: ("loaded", fa._RS(list(rules)), None))
    return use


def _three_games(**kw):
    """Game 1: our build on an admin's account, the opponent on a released one. Game 2: the same build on another
    account, against a build nobody listed (the last record). Game 1 also has a finding of another check, and game 3 a
    build nobody listed."""
    return _World(
        findings=[_finding(1, BUILD, 1), _finding(2, PLAIN, 1), _finding(3, BUILD, 2), _finding(4, BUILD, 3)],
        seats=[_rec(1, fa.PA, OURS, on_roster=True), _rec(1, fa.PB, RELEASED, registered=True),
               _rec(2, fa.PA, OURS), _rec(3, fa.PA, OTHER, on_roster=True), _rec(2, fa.PB, OTHER)],
        listed=[OURS], **kw)


# -- which finding is about our own test build -------------------------------------------------------------------

@pytest.mark.parametrize("recs,state", [
    ([_rec(1, "A", OURS, on_roster=True)], "own"),
    ([_rec(1, "A", OURS, on_roster=True), _rec(1, "B", RELEASED, registered=True)], "own"),
    ([_rec(1, "A", OURS, on_roster=True), _rec(1, "B", OURS, on_roster=True)], "own"),
    ([_rec(1, "A", OURS)], "own"),                                                           # on every account
    ([_rec(1, "A", OURS), _rec(1, "B", RELEASED, registered=True)], "own"),
    ([_rec(1, "A", OURS, on_roster=True), _rec(1, "B", OURS)], "own"),
    ([_rec(1, "A", OURS), _rec(1, "B", OTHER, on_roster=True)], "listed"),
    ([_rec(1, "A", OURS, on_roster=True), _rec(1, "B", OTHER)], "listed"),                   # a second build
    ([_rec(1, "A", OURS, on_roster=True), _rec(1, "B", None)], "listed"),
    ([_rec(1, "A", OTHER, on_roster=True)], "unlisted"),
    ([_rec(1, "A", None, on_roster=True)], "unknown"),
    ([], "unknown"),
])
def test_the_state_of_a_finding_from_its_games_records(recs, state):
    assert ob.ob_state_of(recs, {OURS}) == state


def test_the_words_of_the_states():
    assert [ob.ob_block(s)["words"] for s in ("own", "listed", "unlisted", "unknown")] == \
        ["beta version", "a beta version, beside a build that is not known", None, None]


def test_only_an_unregistered_build_of_an_admins_account_can_be_marked():
    recs = [_rec(1, "A", OURS, on_roster=True), _rec(1, "B", OTHER)]
    assert ob.ob_markable(recs) == [OURS]
    assert ob.ob_markable([_rec(1, "A", RELEASED, registered=True, on_roster=True)]) == []
    assert ob.ob_markable([_rec(1, "A", None, on_roster=True)]) == []
    # registered as a release under another version, variant or commit than the record states
    assert ob.ob_markable([_rec(1, "A", OURS, on_roster=True, released=True)]) == []


@pytest.mark.parametrize("recs,words", [
    ([_rec(1, "A", OTHER, on_roster=True), _rec(1, "B", RELEASED, registered=True)], B_WORDS),   # not on the list yet
    ([_rec(1, "A", OURS)], A_WORDS),                                                         # listed, on any account
    ([_rec(1, "A", OTHER)], None),                                                           # another player's own
    ([_rec(1, "A", RELEASED, registered=True, on_roster=True)], None),
    ([_rec(1, "A", OTHER, on_roster=True), _rec(1, "B", OURS)], A_WORDS + " and " + B_WORDS),
    ([_rec(1, "A", OURS), _rec(1, "B", OURS)], A_WORDS),                                      # one build is said once
    ([_rec(1, "A", OTHER, on_roster=True, commit=None)], "build bbbbbbbb"),
    ([_rec(1, "A", None, on_roster=True)], None),
    ([], None),
])
def test_only_the_builds_that_are_ours_are_named_by_their_first_digits(recs, words):
    assert ob.ob_id_words(recs, {OURS}) == words


def test_a_check_on_unreleased_builds_is_known_by_what_its_test_reads():
    both = ("any", [fa._cmp("ic.seat.build_registered", "eq", 0), fa._cmp("ic.seat.gdig_not_ok")])
    beside = ("all", [fa._cmp("seat.build_registered", "eq", 0), fa._cmp("seat.build_version", "ne", 0)])
    assert cp.is_build_rule(_build_rule()) and cp.is_build_rule(_build_rule(when="seat.build_registered"))
    assert cp.is_build_rule(fa._Rule(id=BUILD, scope="game", when=beside))
    assert not cp.is_build_rule(fa._Rule(id=BUILD, when=both))                # it is about more than the build
    assert not cp.is_build_rule(_build_rule(when="ic.seat.build_source"))     # it does not ask whether it is registered
    assert not cp.is_build_rule(_plain_rule()) and not cp.is_build_rule(None)
    assert not cp.is_build_rule(fa._sitting())


# -- how a file that is no registered release came to be, as its record states it ------------------------------------

STATED = "This is what a player's game stated. It is no proof."
EITHER = "one of the two players"


def _elsewhere(who='"PlayerA"'):
    return ("The game of %s states version 1.41.0 and a module id that is not that release's: a file that we do not know. "
            "It can be a build of ours that is neither registered nor on the list, a build made elsewhere, or a file to "
            "which a tool gave a new id." % who)


def _changed(length_words, who='"PlayerA"'):
    return ("The game of %s states the module id of release 1.41.0 and another file, %s: changed after the build."
            % (who, length_words))


def _stated(sha=OTHER, length=1000, same="1.41.0", known=True, player="PlayerA", on_roster=False, **register):
    """A record of `player` that states a module id: `same` is the release that has it, `known` whether every release of
    the stated version has one. `register`: what the register says of its file (_rec)."""
    return dict(_rec(1, fa.PA, sha, on_roster=on_roster, **register), module_id="made-up",
                file_length=str(length), same_version=same, same_length="1000" if same else None, release_known=known,
                player=player)


@pytest.mark.parametrize("recs,said", [
    ([_stated(length=1512)], [_changed("512 bytes longer")]),
    ([_stated(length=999)], [_changed("1 byte shorter")]),
    ([_stated()], [_changed("of the same length")]),
    ([_stated(same=None)], [_elsewhere()]),
    ([_stated(same=None, player="PlayerB"), _stated("d" * 64, same=None)], [_elsewhere(), _elsewhere('"PlayerB"')]),
    ([_stated(same=None, player=None), _stated("d" * 64, same=None, player=None)], [_elsewhere(EITHER)]),   # said once
    ([_stated(same=None), _stated("d" * 64)], [_changed("of the same length"), _elsewhere()]),
    ([_stated(player="x" * 65)], [_changed("of the same length", '"%s"' % ("x" * 64))]),
    ([_stated(released=True)], None),                           # a release's own file, stated with another version
    ([_stated(as_beta=True)], None),                            # and a registered beta's
    ([_stated(on_roster=True)], None),                          # an admin's account: id_words names it as ours
    ([_stated(same=None, known=False)], None),                                          # no release to compare with
    ([_stated(same=None, known=None)], None),
    ([dict(_stated(), module_id=None)], None),                                          # an older client's record
    ([_rec(1, fa.PA, OTHER)], None),
    ([_stated(registered=True)], None),
    ([_stated(OURS)], None),                                                            # marked as a beta version
    ([dict(_stated(), sha=None)], None),
])
def test_how_an_unregistered_file_came_to_be_is_said_as_stated_and_never_as_proof(recs, said):
    assert ob.ob_file_words(recs, {OURS}) == (" ".join([*said, STATED]) if said else None)
    block = ob.ob_blocks([dict(r, fid=7) for r in recs], {OURS}, True)[7]
    plain = ob.ob_blocks([dict(r, fid=7, module_id=None) for r in recs], {OURS}, True)[7]
    assert block["file_words"] == ob.ob_file_words(recs, {OURS})
    assert dict(block, file_words=None) == plain                 # nothing else of the block rests on what is stated
    assert ob.OB_NAME_MAX == cp.CP_NAME_MAX


def test_the_record_query_opens_a_payload_at_most_once():
    """And not at all for a file in the register, or while no release has a module id."""
    sql = ob.OB_RECORDS_SQL
    before, opened, after = sql.partition("THEN e.payload->'dll_id' END AS di")
    when = before.rpartition("CASE WHEN ")[2]
    assert opened and sql.count("payload") == 1 and "\nSELECT e.fid," in after
    assert "rel AS MATERIALIZED (" in before and "rec AS MATERIALIZED (" in before
    assert "EXISTS (SELECT 1 FROM rel WHERE rel.mid IS NOT NULL)" in when
    assert "AND e.dll_sha256 NOT IN (SELECT k.dll_sha256 FROM mod_release_digests k)" in when


def test_the_list_carries_the_words_of_a_changed_file(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    world.seats[3] = dict(_stated(length=1512), k="k3", room="room3", seat=fa.PA)
    build = {it["id"]: it["build"] for it in _findings(world)["items"]}
    assert build[4]["file_words"] == _changed("512 bytes longer") + " " + STATED and build[3]["file_words"] is None


# -- /findings ---------------------------------------------------------------------------------------------------

def _findings(world, **q):
    return fa._run(cp.build_findings(fa._DB(world), fa._Req(**q), now=NOW))


def test_the_list_leaves_our_own_builds_out_and_says_how_many(loaded):
    loaded(_build_rule(), _plain_rule())
    body = _findings(_three_games())
    assert sorted(it["id"] for it in body["items"]) == [2, 3, 4]
    assert body["own_builds"] == {"ready": True, "checks": 1, "findings": 1, "partial": False, "shown": False,
                                  "words": "1 finding says only that a beta version was played; "
                                           "it is not in this list.",
                                  "beta_games_least": True,
                                  "beta_games": 2,          # game 1, and game 2 against a build nobody listed
                                  "beta_games_words": "At least 2 ranked 1v1 games with a finding in this window were "
                                                      "played on beta versions from our list."}
    build = {it["id"]: it["build"] for it in body["items"]}
    assert build[2] is None                                                   # another finding of the same game
    assert build[3] == {"state": "listed", "words": "a beta version, beside a build that is not known",
                        "can_mark": False, "can_unmark": True, "id_words": A_WORDS, "file_words": None}
    assert build[4] == {"state": "unlisted", "words": None, "can_mark": True, "can_unmark": False,
                        "id_words": B_WORDS, "file_words": None}
    assert OURS not in json.dumps(body, default=str) and OTHER not in json.dumps(body, default=str)


def test_a_marked_build_is_left_out_on_an_account_that_is_no_admins(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    world.seats.pop()                                             # game 2 without the build nobody listed
    body = _findings(world)
    assert sorted(it["id"] for it in body["items"]) == [2, 4] and body["own_builds"]["findings"] == 2
    assert body["own_builds"]["words"] == \
        "2 findings say only that a beta version was played; they are not in this list."
    body = _findings(world, own_builds="1")
    assert body["own_builds"]["words"] == \
        "2 findings say only that a beta version was played; this list does not leave them out."
    it = {i["id"]: i for i in body["items"]}[3]
    assert it["build"] == {"state": "own", "words": "beta version", "can_mark": False, "can_unmark": True,
                           "id_words": A_WORDS, "file_words": None}


SECOND = "r0ab00003"                                       # a second check on unreleased builds


def _one_game_twice(listed):
    """One game with a finding of each of the two checks on unreleased builds."""
    return _World(findings=[_finding(1, BUILD, 1), _finding(5, SECOND, 1)], seats=[_rec(1, fa.PA, OURS)],
                  listed=listed)


@pytest.mark.parametrize("q", [{}, {"own_builds": "1"}, {"rule": PLAIN}, {"flags_only": "1"}])
@pytest.mark.parametrize("world,n,words", [
    (_three_games, 2,
     "At least 2 ranked 1v1 games with a finding in this window were played on beta versions from our list."),
    (lambda: _one_game_twice([OURS]), 1,
     "At least 1 ranked 1v1 game with a finding in this window was played on a beta version from our list."),
    (lambda: _one_game_twice([]), 0, None)], ids=["two", "one game with two findings", "none"])
def test_the_games_played_on_beta_versions_are_counted_whatever_is_listed(loaded, world, n, words, q):
    loaded(_build_rule(), _build_rule(SECOND), _plain_rule())
    own = _findings(world(), **q)["own_builds"]
    assert (own["beta_games"], own["beta_games_words"]) == (n, words)


def test_a_beta_game_without_a_finding_is_not_in_the_number(loaded):
    """The sentence says so. A third game on our build, which no check found, moves neither."""
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    before = _findings(world)["own_builds"]
    world.seats += [_rec(7, fa.PA, OURS), _rec(7, fa.PB, RELEASED, registered=True)]
    after = _findings(world)["own_builds"]
    assert after == before and before["beta_games"] == 2 and " with a finding " in before["beta_games_words"]
    world.findings.append(_finding(7, BUILD, 7))                               # control: once it has one, it is counted
    assert _findings(world)["own_builds"]["beta_games"] == 3


def _look(games, partial=False, pid=None):
    """own_look's answer for one finding in each of these games, all of our own builds."""
    rows = [{"id": i, "match_id": m} for i, m in enumerate(games)]
    return {"ready": True, "checks": 1, "partial": partial, "rows": rows, "ids": [r["id"] for r in rows],
            "beta": rows, "pid": pid}


@pytest.mark.parametrize("pid,whose,by", [(None, "", ""), (fa.PA, " of this player", ", by either player")])
@pytest.mark.parametrize("partial", [False, True])
def test_the_sentence_about_the_games_always_says_a_lower_bound(pid, whose, by, partial):
    one, two, none = ([cp.own_block(_look(games, partial, pid), "beside")["beta_games_words"]] for games in (
        ["m1"], ["m1", "m2"], []))
    assert one == ["At least 1 ranked 1v1 game%s with a finding in this window was played on a beta version from our list%s."
                   % (whose, by)]
    assert two == ["At least 2 ranked 1v1 games%s with a finding in this window were played on beta versions from our list%s."
                   % (whose, by)]
    assert none == [None]


@pytest.mark.parametrize("pid", [None, fa.PA])
@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("games", [[], ["m1"], ["m1", "m2"]])
def test_the_number_of_games_is_marked_as_a_lower_bound_at_nought_too(pid, partial, games):
    said = cp.own_block(_look(games, partial, pid), "beside")
    assert (said["beta_games"], said["beta_games_least"]) == (len(games), True)


@pytest.mark.parametrize("words", ["beside", "shown", "left_out", "hidden"])
def test_the_number_of_findings_is_a_lower_bound_only_when_the_look_was_cut(words):
    for games in (["m1"], ["m1", "m2"]):
        whole = cp.own_block(_look(games), words)["words"]
        assert whole.startswith("%d finding" % len(games))        # control: a whole look says its number
        assert cp.own_block(_look(games, True), words)["words"] == "At least " + whole
    assert cp.own_block(_look([], True), words)["words"] is None


def test_the_filter_shows_them_with_their_words_and_their_own_time_and_reason(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    body = _findings(world, own_builds="1")
    it = {i["id"]: i for i in body["items"]}
    assert set(it) == {1, 2, 3, 4} and world.ran(cp.FINDINGS_SQL)[0]["own"] == []
    assert (it[1]["build"]["state"], it[1]["build"]["words"]) == ("own", "beta version")
    assert body["own_builds"]["shown"] is True and body["own_builds"]["findings"] == 1
    assert body["own_builds"]["words"] == \
        "1 finding says only that a beta version was played; this list does not leave it out."
    assert it[1]["found_at"] == cp._ae._iso(fa.ENDED) and it[1]["check"]["rule_id"] == BUILD and it[1]["sentence"]


@pytest.mark.parametrize("q,n", [({}, 1), ({"rule": BUILD}, 1), ({"rule": PLAIN}, 0), ({"flags_only": "1"}, 0),
                                 ({"cheat": "aimbot"}, 0), ({"cheat": "unlabelled"}, 1)])
def test_the_count_beside_the_list_takes_the_requests_other_filters(loaded, q, n):
    loaded(_build_rule(), _plain_rule())
    assert _findings(_three_games(), **q)["own_builds"]["findings"] == n


@pytest.mark.parametrize("raw", ["2", "x", "-1"])
def test_another_value_of_the_filter_is_400(loaded, raw):
    loaded(_build_rule())
    world = _three_games()
    with pytest.raises(cp._CpHTTPException) as e:
        _findings(world, own_builds=raw)
    assert (e.value.status_code, e.value.detail) == (400, "bad_argument (own_builds)") and world.sent == []


def test_before_the_table_every_finding_is_open(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games(table=False)
    body = _findings(world)
    assert {i["id"] for i in body["items"]} == {1, 2, 3, 4}
    assert body["own_builds"] == {"ready": False, "checks": 1, "findings": 0, "partial": False, "shown": False,
                                  "words": None, "beta_games": 0, "beta_games_least": True, "beta_games_words": None}
    assert not world.ran(ob.OB_LISTED_SQL)
    assert {i["build"]["can_mark"] for i in body["items"] if i["build"]} == {False}


def test_with_no_check_on_builds_no_statement_about_them_is_sent(loaded):
    """None that looks for findings about them. The mark on the listed finding's game has its own look."""
    loaded(_plain_rule())
    world = _World(findings=[_finding(2, PLAIN, 1)], listed=[OURS])
    body = _findings(world)
    assert body["own_builds"] == {"ready": None, "checks": 0, "findings": 0, "partial": False, "shown": False,
                                  "words": None, "beta_games": 0, "beta_games_least": True, "beta_games_words": None}
    asks = (ob.ob_scan_sql(cp.WINDOW_GAME), ob.OB_RECORDS_SQL, ob.OB_LISTED_SQL)
    assert not [s for s, _p in world.sent if s in asks]


def test_a_look_cut_at_its_bound_says_so(loaded, monkeypatch):
    loaded(_build_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 2)
    own = _findings(_three_games())["own_builds"]
    assert own["partial"] is True and own["beta_games"] == 1
    assert own["beta_games_words"] == \
        "At least 1 ranked 1v1 game with a finding in this window was played on a beta version from our list."
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 3)
    assert _findings(_three_games())["own_builds"]["partial"] is False


# -- the mark on every finding of a game that was played on a beta version ---------------------------------------------

BY_A = {"who": "player", "words": "beta version, run by PlayerA", "steam_ids": [A1]}


def _marks(items):
    return {it["id"]: it["beta"] for it in items}


def test_every_finding_of_a_beta_game_says_who_ran_it(loaded):
    """Finding 2 is of another check; finding 4's build is on no list. One statement for the whole page."""
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    body = _findings(world, own_builds="1")
    assert _marks(body["items"]) == {1: BY_A, 2: BY_A, 3: BY_A, 4: None} and body["beta_ready"] is True
    assert [p["ids"] for p in world.ran(ob.OB_BETA_SQL)] == [[_mid(1), _mid(2), _mid(3)]]


@pytest.mark.parametrize("marked,ran,who,words", [
    ((True, False), {A1}, "player", "PlayerA"),
    ((True, False), {A2}, "other", A2),                                       # without a name: the Steam id
    ((False, True), {A1}, "other", "PlayerA"),
    ((True, False), {A1, A2}, "both", "PlayerA and " + A2),
    ((True, True), {A1, A2}, "both", "PlayerA and " + A2),
    ((None, None), {A1}, "player", "PlayerA"),                                # it marks nobody: the first one listed
    ((None, None), {A2}, "other", A2),
])
def test_who_ran_it_is_told_by_the_findings_marks(marked, ran, who, words):
    players = [{"steam_id": s, "name": n, "marked": m} for s, n, m in zip((A1, A2), ("PlayerA", None), marked)]
    assert ob.ob_beta_block(players, ran) == {"who": who, "words": "beta version, run by " + words,
                                              "steam_ids": sorted(ran)}
    assert ob.ob_beta_block(players, {"1000000000009599"}) is None and ob.ob_beta_block([], ran) is None


def test_three_names_are_one_list():
    players = [{"steam_id": s, "name": "Player" + s, "marked": s == "A"} for s in "ABCD"]
    assert ob.ob_beta_block(players, set("ABD")) == {
        "who": "both", "words": "beta version, run by PlayerA, PlayerB and PlayerD", "steam_ids": ["A", "B", "D"]}


def test_a_look_that_fails_marks_nothing_and_says_so(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()

    def broken(sql, p):
        if sql == ob.OB_BETA_SQL:
            raise RuntimeError("made up")
        return _World.answer(world, sql, p)
    world.answer = broken
    body = _findings(world)
    assert _marks(body["items"]) == {2: None, 3: None, 4: None} and body["beta_ready"] is False
    assert body["own_builds"]["ready"] is True and body["own_builds"]["findings"] == 1       # the rest stands
    body = _findings(_three_games(table=False))
    assert set(_marks(body["items"]).values()) == {None} and body["beta_ready"] is False
    assert _findings(_World())["beta_ready"] is True                                         # nothing to look for


def test_the_findings_of_2v2_and_ffa_are_marked_on_both_pages(loaded, monkeypatch):
    loaded(_plain_rule())

    async def one(*_a, **_k):
        return {"items": [{"game": {"game_id": "g1"}, "beta": None,
                           "players": [{"steam_id": A1, "name": "PlayerA", "marked": True}]}], "total": 1}
    monkeypatch.setattr(cp, "mode_findings", one)
    for body in (_findings(_three_games()),
                 fa._run(cp.build_player(fa._DB(_three_games()), fa._Req(id=A1), A1, now=NOW))):
        (it,) = body["mode_findings"]["items"]
        assert it["beta"] == BY_A and body["beta_ready"] is True


# -- the counts ----------------------------------------------------------------------------------------------------

def _cheats(world, days=7):
    return fa._run(cp.build_cheats(fa._DB(world), days, now=NOW))


def test_the_cheat_list_counts_them_beside_the_open_findings(loaded):
    loaded(_build_rule(), _plain_rule())
    body = _cheats(_three_games())
    (c,) = [c for c in body["cheats"] if c["key"] == "unlabelled"]
    assert (c["findings"], c["open_findings"], c["own_build_findings"], c["open_games"]) == (4, 3, 1, 3)
    d = {x["rule_id"]: x for x in c["checks"]}
    assert (d[BUILD]["times_fired"], d[BUILD]["open_findings"], d[BUILD]["own_build_findings"]) == (3, 2, 1)
    assert (d[PLAIN]["open_findings"], d[PLAIN]["own_build_findings"], d[PLAIN]["games_cut"]) == (1, 0, False)
    assert body["own_builds"]["words"] == \
        "1 finding says only that a beta version was played; the open counts leave it out."
    assert (body["sitting_checks_cut"], body["games_judged_all"]) == (0, 0)


def _days_of(world, days=7):
    """(the answer over `days` days, the check on builds' `daily` and `daily_own`): 30 days, the oldest first."""
    body = _cheats(world, days)
    (d,) = [x for c in body["cheats"] for x in c["checks"] if x["rule_id"] == BUILD]
    assert len(d["daily"]) == len(d["daily_own"]) == 30
    return body, d["daily"], d["daily_own"]


def _older(world, *fids):
    for f in world.findings:
        if f["id"] in fids:
            f["ended_at"] = fa.ENDED - dt.timedelta(days=20)
    return world


def test_a_marked_build_leaves_the_days_that_are_older_than_the_window_too(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _older(_three_games(), 1, 4)                          # 20 days ago: our build's finding and an open one
    body, daily, own = _days_of(world)
    assert (daily[9], own[9], daily[29], own[29]) == (1, 1, 1, 0) and (sum(daily), sum(own)) == (2, 1)
    assert body["own_builds"] == {"ready": True, "checks": 1, "findings": 0, "partial": False, "words": None,
                                  "beta_games_least": True,
                                  "beta_games": 1,          # game 2; game 1 is older than the window
                                  "beta_games_words": "At least 1 ranked 1v1 game with a finding in this window was "
                                                      "played on a beta version from our list."}
    assert body["daily_own_partial"] is False and len(world.ran(ob.ob_scan_sql(cp.WINDOW_GAME))) == 1
    assert world.ran(cp.RULE_STATS_SQL)[0]["own"] == []           # the window's counts take the window's findings


def test_days_that_were_cut_say_so_and_leave_the_window_whole(loaded, monkeypatch):
    loaded(_build_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 1)
    body, daily, own = _days_of(_older(_three_games(), 3, 4))     # two older games, judged after the window's one
    assert body["daily_own_partial"] is True
    assert (body["own_builds"]["findings"], body["own_builds"]["partial"]) == (1, False)
    # the days take the 30 days' own look, which held one finding, the newest judged (an open one)
    assert (daily[29], own[29], daily[9], own[9]) == (1, 0, 2, 0)


@pytest.mark.parametrize("scan", [1, 2, 3])
def test_the_days_of_a_check_are_the_same_whatever_window_is_asked_for(loaded, monkeypatch, scan):
    loaded(_build_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", scan)
    got = [_days_of(_older(_three_games(), 3, 4), days) for days in (1, 7, 30)]
    assert [g[1:] for g in got] == [got[2][1:]] * 3
    assert {g[0]["daily_own_partial"] for g in got} == {scan < 3}
    # the window's own count stays the window's: our finding stands inside every window
    assert [g[0]["own_builds"]["findings"] for g in got] == [1, 1, int(scan == 3)]


class _PlayWorld(_World):
    def answer(self, sql, p):
        if sql == cp.PLAYER_GAMES_SQL:
            self.sent.append((sql, p))
            return [{"lane": "games", "n": 9}, {"lane": "all", "n": self.judged}]
        if "array_agg(x.id" in sql:
            return [{"ids": [_mid(i) for i in range(4)]}]
        return super().answer(sql, p)


def _by_day(rules, judged=8):
    world = _three_games()
    world.__class__, world.judged = _PlayWorld, judged
    rs = fa._RS(list(rules)) if rules else None
    return fa._run(pl._pl_findings_daily(fa._DB(world), fa.PA, A1, "loaded" if rules else "absent", rs, NOW))


@pytest.mark.parametrize("scan,partial,findings", [(1, True, 1), (2, True, 1), (3, False, 2)])
def test_the_play_reads_days_say_when_the_look_for_our_own_builds_was_cut(loaded, monkeypatch, scan, partial, findings):
    loaded(_build_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", scan)
    f = _by_day([_build_rule()])
    assert (f["own_builds_partial"], f["partial"], f["findings"]) == (partial, partial, findings)


def test_the_play_read_says_how_many_findings_it_leaves_out(loaded):
    loaded(_build_rule())
    f = _by_day([_build_rule()])
    assert (f["findings"], f["own_build_findings"], f["own_build_words"]) == (
        2, 1, "1 finding says only that a beta version was played; it is not counted here.")
    f = _by_day([_plain_rule()])
    assert (f["own_build_findings"], f["own_build_words"]) == (0, None)


def test_a_cut_look_alone_makes_the_days_a_part(loaded, monkeypatch):
    """Three own findings, a look of two: one finding is left for the days, and no other cut would say so."""
    loaded(_build_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 2)
    world = _World(findings=[_finding(i, BUILD, i) for i in (3, 2, 1)], seats=[_rec(i, fa.PA, OURS) for i in (1, 2, 3)],
                   listed=[OURS])
    world.__class__, world.judged = _PlayWorld, 8
    f = fa._run(pl._pl_findings_daily(fa._DB(world), fa.PA, A1, "loaded", fa._RS([_build_rule()]), NOW))
    assert (f["findings"], f["own_builds_partial"], f["partial"], f["findings_cut"]) == (1, True, True, False)


@pytest.mark.parametrize("scan,state,reason,findings,partial", [
    (1, "missing", "findings_cut", None, True), (2, "none", None, 0, False)])
def test_no_finding_counted_beside_findings_left_out_is_missing_and_not_zero(loaded, monkeypatch, scan, state, reason,
                                                                             findings, partial):
    """Two findings of a check that is not loaded: with a read of one, the other may be of any check."""
    loaded(_build_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", scan)
    world = _World(findings=[_finding(5, PLAIN, 1), _finding(4, PLAIN, 2)])
    world.__class__, world.judged = _PlayWorld, 8
    f = fa._run(pl._pl_findings_daily(fa._DB(world), fa.PA, A1, "loaded", fa._RS([_build_rule()]), NOW))
    assert (f["state"], f["reason"], f["findings"], f["partial"]) == (state, reason, findings, partial)
    assert (f["games_judged"], f["checks"], f["own_builds_partial"], f["findings_cut"]) == (8, [], False, partial)


@pytest.mark.parametrize("cap,cut", [(3, 1), (4, 0)])
@pytest.mark.parametrize("judged,state,reason", [(8, "ok", None), (0, "missing", "not_judged")])
def test_the_play_reads_days_say_which_sitting_checks_games_were_cut(loaded, monkeypatch, cap, cut, judged, state, reason):
    rules = [_plain_rule(), fa._Rule(id="r0b0b0b0b", scope="sitting", sitting=cp_active.sit_spec())]
    loaded(*rules)
    monkeypatch.setitem(cp.BOUNDS, "SITTING_GAMES", cap)
    f = _by_day(rules, judged)
    assert (f["state"], f["reason"], f["sitting_checks_cut"]) == (state, reason, cut)


def test_the_days_have_one_shape_whatever_their_state(loaded):
    loaded(_plain_rule())
    ok, unjudged, none = _by_day([_plain_rule()]), _by_day([_plain_rule()], 0), _by_day([])
    assert set(ok) == set(unjudged) == set(none) and none["reason"] == "rules_absent"
    assert [(none[k], unjudged[k]) for k in ("own_builds_partial", "findings_cut", "sitting_checks_cut")] == [
        (False, False), (False, False), (0, 0)]


def test_a_players_checks_beyond_those_listed_are_counted(loaded, monkeypatch):
    ids = ["r0ab0001%d" % i for i in range(3)]
    loaded(*[_build_rule(i) for i in ids])
    monkeypatch.setattr(cp, "BY_CHECK_MAX", 2)
    world = _named_world(False)
    world.findings = [fa._row(rid, {"items": [{"seat": 0}]}, id=9 - n, s1=A1, s2=A2) for n, rid in enumerate(ids)]
    body = fa._run(cp.build_players(fa._DB(world), fa._Req(), now=NOW))
    assert [(p["steam_id"], len(p["by_check"]), p["by_check_total"]) for p in body["players"]
            if p["by_check_total"]] == [(A1, 2, 3)]


@pytest.mark.parametrize("kw", [dict(table=False), dict(unmarked=True)])
def test_the_days_without_a_marked_build_hold_every_finding(loaded, kw):
    loaded(_build_rule(), _plain_rule())
    world = _three_games(table=kw.get("table", True))
    if kw.get("unmarked"):
        world.listed = set()
    body, daily, own = _days_of(world)
    assert (daily, own, body["daily_own_partial"]) == ([0] * 29 + [3], [0] * 30, False)


def _named_world(own):
    """One game whose finding names its first player by the identity records."""
    return _World(findings=[fa._row(BUILD, {"items": [{"seat": 0}]}, id=9, s1=A1, s2=A2)], records=fa._recs_ab(),
                  games=[fa.GAME_AB], listed=[OURS] if own else [],
                  seats=[{"k": fa.KEY, "room": fa.ROOM, "seat": fa.PA, "sha": OURS, "registered": False,
                          "on_roster": True}])


@pytest.mark.parametrize("own,named", [(False, 1), (True, 0)])
def test_the_named_players_are_those_of_open_findings(loaded, own, named):
    loaded(_build_rule())
    (c,) = [c for c in _cheats(_named_world(own))["cheats"] if c["key"] == "unlabelled"]
    (d,) = c["checks"]
    assert (c["players_named"], d["players_named"], d["players_marked"]) == (named, named, 1)
    assert (c["players_named_partial"], d["players_named_partial"]) == (False, False)


def test_the_count_fields_of_a_game_note_are_null(loaded):
    note = _plain_rule()
    note.effect = "note"
    loaded(note)
    (d,) = [x for c in _cheats(_World())["cheats"] for x in c["checks"]]
    assert [d[k] for k in ("open_findings", "open_games", "own_build_findings", "players_named",
                           "players_named_partial", "daily", "daily_own")] == [None] * 7


def test_the_players_list_and_the_player_view_leave_them_out(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    body = fa._run(cp.build_players(fa._DB(world), fa._Req(), now=NOW))
    for p in body["players"]:                 # the row's two other counts of findings leave them out as `findings` does
        assert sum(c["findings"] for c in p["open_by_cheat"]) == p["findings"], p
    assert {p["steam_id"]: p["findings"] for p in body["players"]} == {A1: 3, A2: 3}
    assert body["own_builds"]["words"] == \
        "1 finding says only that a beta version was played; it is not counted here."
    assert world.ran(cp.PLAYERS_SQL)[0]["own"] == [1]
    one = fa._run(cp.build_player(fa._DB(world), fa._Req(id=A1), A1, now=NOW))
    assert {i["id"] for i in one["findings"]} == {2, 3, 4} and one["findings_total"] == 3
    assert one["own_builds"]["findings"] == 1 and world.ran(cp.PLAYER_FINDINGS_TOTAL_SQL)[0]["own"] == [1]
    assert one["own_builds"]["beta_games_words"] == (
        "At least 2 ranked 1v1 games of this player with a finding in this window were played on beta versions from our "
        "list, by either player.")
    assert _marks(one["findings"]) == {2: BY_A, 3: BY_A, 4: None} and one["beta_ready"] is True
    assert world.ran(ob.ob_scan_sql(cp.WINDOW_GAME))[-1]["pid"] == fa.PA


# -- the files of one player's own records -------------------------------------------------------------------------

THIRD, FOURTH = "d" * 64, "e" * 64


def _file_world(**kw):
    """Player A: one file in games 1 and 2, another in game 3, a beta version of the list in game 4, a released one in
    game 5. Their opponent states a file of their own in game 5. The findings of games 1 and 2 are the newest."""
    world = _World(
        findings=[_finding(6 - g, BUILD, g) for g in (1, 2, 3, 4, 5)],
        seats=[_rec(1, fa.PA, OTHER, stated=True), _rec(1, fa.PB, RELEASED, registered=True),
               _rec(2, fa.PA, OTHER, stated=True), _rec(3, fa.PA, THIRD, version="1.42.0"), _rec(4, fa.PA, OURS),
               _rec(5, fa.PA, RELEASED, registered=True), _rec(5, fa.PB, FOURTH)],
        listed=[OURS], **kw)
    world.findings[0]["ended_at"] = fa.ENDED - dt.timedelta(days=5)
    return world


def _player(world, now=NOW):
    return fa._run(cp.build_player(fa._DB(world), fa._Req(id=A1), A1, now=now))


def test_two_files_of_a_players_own_records_are_two(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _file_world()
    body = _player(world)
    assert body["build_files"] == {
        "files": 2, "games": 3, "release_files": 1, "partial": False, "plugin_games": None, "plugin_games_own": None,
        "plugin_games_other": None, "first_day": "2026-12-13", "last_day": "2026-12-18",
        "words": "In 3 games with a finding about the build, this player's own records state 2 different files, none of "
                 "them a registered build, 13 Dec to 18 Dec. Stated versions: 1.41.0, 1.42.0. For 1 of them the stated "
                 "version and commit are those of a release, registered with another file."}
    assert not [s for s in (OTHER, THIRD, FOURTH) if s[:8] in json.dumps(body, default=str)]
    assert len(world.ran(ob.OB_RECORDS_SQL)) == 2                  # the look's and the listed findings', as before


def test_one_file_all_month_is_one(loaded):
    loaded(_build_rule())
    world = _file_world()
    world.seats[3] = _rec(3, fa.PA, OTHER, stated=True)
    got = _player(world)["build_files"]
    assert (got["files"], got["games"], got["release_files"]) == (1, 3, 1)
    assert got["words"] == ("In 3 games with a finding about the build, this player's own records state 1 file that is "
                            "not a registered build, 13 Dec to 18 Dec. Stated version: 1.41.0. The stated version and "
                            "commit are those of a release, registered with another file.")


def test_the_days_of_the_files_go_by_the_readers_clock(loaded):
    loaded(_build_rule())
    world = _file_world()
    for f in world.findings:
        f["ended_at"] = fa.ENDED - dt.timedelta(hours=9)                      # 01:00 UTC on 18 December
    west = NOW.astimezone(dt.timezone(-dt.timedelta(hours=8)))
    utc, behind = _player(world)["build_files"], _player(world, west)["build_files"]
    assert (utc["first_day"], utc["last_day"]) == ("2026-12-18", "2026-12-18") and ", 18 Dec. Stated" in utc["words"]
    assert (behind["first_day"], behind["last_day"]) == ("2026-12-17", "2026-12-17")
    assert ", 17 Dec. Stated" in behind["words"]


def test_the_games_that_also_have_a_plugin_finding_stand_beside_the_files(loaded, monkeypatch):
    plug = fa._plug_rule()
    loaded(_build_rule(), plug)
    world = _file_world(records=[
        {"id": g, "k": "k%d" % g, "seat": seat, "other": other, "room": "room%d" % g, "payload": None}
        for g, seat, other in ((1, fa.PA, fa.PB), (2, fa.PB, fa.PA))],
        games=[dict(fa.GAME_AB, k="k%d" % g, n=1, mid=_mid(g)) for g in (1, 2)])

    def numbers():
        got = _player(world)["build_files"]
        return [got[k] for k in ("games", "plugin_games", "plugin_games_own", "plugin_games_other")], got["words"]
    said, words = numbers()
    assert said == [3, 0, 0, 0] and " None of these games also has a finding about loaded plug-ins. Stated" in words
    # in games 1 to 3, and in game 5, which has no such file; the one record of game 1 is the player's own, that of
    # game 2 the other player's, and of game 3 there is none
    world.findings += [_finding(10 + g, plug.id, g, {"items": [{"seat": 0, "plugins": [fa.X]}]}) for g in (1, 2, 3, 5)]
    said, words = numbers()
    assert said == [3, 3, 1, 1]
    assert (" 3 of these games also have a finding about loaded plug-ins, 1 of them from this player's own record and "
            "1 from the other player's record. Stated versions") in words
    # seven of the player's eight findings are read, and all five about builds: only the plug-in part is "at least"
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 7)
    said, words = numbers()
    assert said == [3, 3, 1, 1] and words.startswith("In 3 games ")
    assert " At least 3 of these games also have a finding about loaded plug-ins, 1 of them from " in words


def test_names_of_both_records_are_the_players_own_and_an_unknown_record_is_nobodys():
    def of(*who):
        fact = {"check": {"rule_id": "r1"}, "game": {"match_id": "m"},
                "plugin": {"by_player": [{"steam_id": s, "names": [fa.X]} for s in who]}}
        got = cp.plug_games(A1, [fact], {"r1": fa._plug_rule("r1")})
        return [len(got[k]) for k in ("found", "own", "other")]
    assert (of(A1, A2), of(A2), of(None), of()) == ([1, 1, 0], [1, 0, 1], [1, 0, 0], [1, 0, 0])


@pytest.mark.parametrize("args,words", [
    ((0, 0, 0, 1, False), " This game does not have a finding about loaded plug-ins."),
    ((0, 0, 0, 9, True), ""),
    ((1, 1, 0, 1, False), " This game also has a finding about loaded plug-ins, from this player's own record."),
    ((1, 0, 0, 9, False), " 1 of these games also has a finding about loaded plug-ins, not shown to be from this "
                          "player's own record."),
    ((7, 7, 0, 9, True), " At least 7 of these games also have a finding about loaded plug-ins, each from this player's "
                         "own record."),
    ((7, 0, 7, 9, False), " 7 of these games also have a finding about loaded plug-ins, each from the other player's "
                          "record."),
    ((7, 0, 2, 9, False), " 7 of these games also have a finding about loaded plug-ins, 2 of them from the other "
                          "player's record.")])
def test_the_sentence_about_the_plugin_findings(args, words):
    assert cp.plug_words(*args) == words


def test_files_of_a_look_that_was_cut_are_at_least(loaded, monkeypatch):
    loaded(_build_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 2)
    got = _player(_file_world())["build_files"]
    assert (got["partial"], got["files"], got["games"], got["first_day"], got["last_day"]) == (True, 1, 2, None, None)
    assert got["words"].startswith("In at least 2 games with a finding about the build, this player's own records state "
                                   "at least 1 file that is not a registered build. Stated version: 1.41.0.")


# a build of each kind, and what its record and the register say of it
KINDS = {"neither": {}, "marked as a beta": {}, "registered as stated": {"registered": True},
         "a release under another name": {"released": True}, "a beta under another name": {"as_beta": True},
         "a release that is marked too": {"released": True}}


@pytest.mark.parametrize("kind", KINDS)
def test_only_a_file_that_is_no_release_and_no_beta_is_spoken_of(loaded, kind):
    """The sentence says "not a registered build": that is untrue of a file that is registered under another version,
    variant or commit than its record states, and a build marked as a beta version has words of its own."""
    loaded(_build_rule())
    world = _World(findings=[_finding(1, BUILD, 1)], seats=[_rec(1, fa.PA, OTHER, **KINDS[kind])],
                   listed=[OTHER] if "marked" in kind else [])
    world.released = {OTHER} if "a release" in kind else frozenset()
    got = _player(world)["build_files"]
    assert (got and got["words"]) == (None if kind != "neither" else (
        "In 1 game with a finding about the build, this player's own records state 1 file that is not a registered "
        "build, 18 Dec. Stated version: 1.41.0."))


@pytest.mark.parametrize("change", ["no table", "no check on builds", "only ours, released ones and the opponent's"])
def test_no_file_to_speak_of_says_nothing(loaded, change):
    loaded(_plain_rule() if change == "no check on builds" else _build_rule())
    world = _file_world(table=change != "no table")
    if change.startswith("only"):
        world.seats = world.seats[4:]
    body = _player(world)
    assert "build_files" in body and body["build_files"] is None


def test_a_file_is_a_releases_only_when_each_of_its_records_says_so():
    def release(*stated):
        recs = [dict(_rec(g, "A", OTHER, stated=e), fid=g) for g, e in enumerate(stated)]
        return [f["release"] for f in ob.ob_player_files(recs, set(), "A")]
    assert (release(True, True), release(False, True), release(True, False)) == ([True], [False], [False])


@pytest.mark.parametrize("args,words", [
    ((1, 1, 0, [], NOW.date(), NOW.date(), False),
     "In 1 game with a finding about the build, this player's own records state 1 file that is not a registered build, "
     "18 Dec."),
    ((2, 9, 2, ["1", "2", "3", "4", "5"], None, None, True),
     "In at least 9 games with a finding about the build, this player's own records state at least 2 different files, "
     "none of them a registered build. Stated versions: 1, 2, 3 and 2 more. For each of them the stated version and "
     "commit are those of a release, registered with another file.")])
def test_the_sentence_about_the_files(args, words):
    assert cp.build_files_words(*args) == words


# -- /findings by player and day -----------------------------------------------------------------------------------

DAY = dt.timedelta(days=1)


def _fact(fid, game, *names, back=0, hours=0, found=None, rule=PLAIN):
    """(what the counts know of finding `fid`, its row): game number `game`, which ended `back` days and `hours` hours
    before ENDED; `names`: whom it names."""
    row = _finding(fid, rule, game, ended_at=fa.ENDED - back * DAY - dt.timedelta(hours=hours),
                   first_found_at=found or fa.ENDED - back * DAY)
    return {"about_state": "named" if names else "unknown", "game": {"match_id": row["match_id"]}, "plugin": None,
            "players": [{"steam_id": s, "marked": (s in names) if names else None} for s in (A1, A2)]}, row


def _grouped(pairs, now=NOW):
    return cp.list_groups([f for f, _r in pairs], [r for _f, r in pairs], now)


def _short(groups):
    return [(g["day"].day, g["who"], g["named"], [r["id"] for r in g["rows"]], len(g["unnamed"])) for g in groups]


def test_two_checks_that_alternate_are_one_player_day():
    """Ten games a day over two days, each with a finding of one of two checks or of both: two rows, however found."""
    pairs = [_fact(100 - g, g, A1, back=g // 10, hours=g % 10, rule=(BUILD, PLAIN)[g % 2]) for g in range(20)]
    pairs += [_fact(200, 3, A1, hours=3, rule=BUILD)]
    pairs.sort(key=lambda p: p[1]["id"] % 7)
    got = _short(_grouped(pairs))
    assert [(day, who, len(ids)) for day, who, _named, ids, _n in got] == [(18, (A1,), 11), (17, (A1,), 10)]
    assert got[0][3][:5] == [100, 99, 98, 200, 97]                      # by the end of the game, a game's together


def test_a_finding_stands_with_whom_it_names_or_with_its_games_one_named_player():
    got = _short(_grouped([
        _fact(1, 1, A1), _fact(2, 1),                                         # nobody named, but the game names A1
        _fact(3, 2, A1, hours=1), _fact(4, 2, A2, hours=1), _fact(5, 2, hours=1),            # the game names both
        _fact(6, 3, hours=2), _fact(7, 4, A1, A2, hours=3)]))
    assert got == [(18, (A1,), True, [2, 1, 3], 1), (18, (A1, A2), False, [5, 6], 0), (18, (A2,), True, [4], 0),
                   (18, (A1, A2), True, [7], 0)]


def test_names_from_the_other_players_record_are_not_put_under_the_named_player():
    def listed(fid, *steams):
        fact, row = _fact(fid, 1, rule=BUILD)
        by = [{"steam_id": s, "names": [fa.X]} for s in steams]
        return dict(fact, plugin={"names": [fa.X], "by_player": by}), row
    # 2: the other player's record; 3: the named player's; 4: a record that is not known; 5: both records
    groups = _grouped([_fact(1, 1, A1), listed(2, A2), listed(3, A1), listed(4), listed(5, A1, A2)])
    assert _short(groups) == [(18, (A1,), True, [3, 1], 1), (18, (A1, A2), False, [5, 4, 2], 0)]
    checks = [[(c["findings"], c["unnamed"]) for c in cp.group_item(g, {}, {}, NOW)["checks"]] for g in groups]
    assert checks == [[(1, 1), (1, 0)], [(3, 0)]]                   # BUILD's name nobody, PLAIN's names A


def test_a_finding_about_a_whole_day_does_not_say_whom_its_game_names():
    day = _fact(1, 1, A1)
    day[1]["scope"] = "sitting"
    assert _short(_grouped([day, _fact(2, 1)])) == [(18, (A1,), True, [1], 0), (18, (A1, A2), False, [2], 0)]


def test_the_list_by_day_knows_only_the_findings_the_filters_let_through(loaded):
    """With a filter the finding that names a player may not be among those read: the other one of its game then stands
    with the pair, and not with that player."""
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    _findings(world, by_day="1", rule=BUILD, flags_only="1")
    asked = world.ran(cp.FINDINGS_SQL)[0]
    assert (asked["rules"], asked["flags_only"]) == ([BUILD], True)
    pairs = [_fact(1, 1, A1), _fact(2, 1, rule=BUILD)]
    assert _short(_grouped(pairs)) == [(18, (A1,), True, [2, 1], 1)]
    assert _short(_grouped(pairs[1:])) == [(18, (A1, A2), False, [2], 0)]


def test_a_group_that_went_over_the_pages_edge_shows_in_the_count_of_the_newer_ones():
    first = [_fact(1, 1, A1), _fact(2, 2, A2, hours=1)]
    page, more, newer = cp.groups_page(_grouped(first), None, 1, 200)
    assert ([g["who"] for g in page], more, newer) == ([(A1,)], True, 0)
    before = page[-1]["at"]
    page, more, newer = cp.groups_page(_grouped(first), before, 1, 200)
    assert ([g["who"] for g in page], more, newer) == ([(A2,)], False, 1)
    # a later game of the second player is judged between the two reads: one group was shown, two are not before it
    assert cp.groups_page(_grouped(first + [_fact(3, 3, A2, hours=-0.5)]), before, 1, 200) == ([], False, 2)


def test_a_group_never_ends_with_its_page():
    pairs = [_fact(100 * d + g, 100 * d + g, A1, back=d, hours=g) for d in range(4) for g in range(5)]
    pairs += [_fact(999, 100, A2, back=1)]                                    # the other player of day 1's last game
    groups = _grouped(pairs)
    pages, before = [], None
    while True:
        page, more, newer = cp.groups_page(groups, before, 2, 200)
        assert newer == sum(len(p) for p in pages)
        pages.append([(g["day"].day, g["who"], len(g["rows"])) for g in page])
        if not more:
            break
        before = page[-1]["at"]
    assert pages == [[(18, (A1,), 5), (17, (A1,), 5), (17, (A2,), 1)], [(16, (A1,), 5), (15, (A1,), 5)]]
    # 5 findings, 5 and 1 of one moment, 5, 5: a page may hold exactly its cap
    assert [len(cp.groups_page(groups, None, 25, cap)[0]) for cap in (3, 11, 12, 16, 200)] == [1, 3, 3, 4, 5]
    assert cp.groups_page([], None, 25, 200) == ([], False, 0)


def test_a_finding_found_late_goes_to_its_old_day_and_is_counted():
    pairs = [_fact(1, 1, A1), _fact(2, 2, A1, back=1, found=fa.ENDED), _fact(3, 3, A1, back=2, found=fa.ENDED - DAY),
             _fact(4, 4, A1, back=6, found=fa.ENDED), _fact(5, 5, A1, back=6, found=fa.ENDED - 2 * DAY),
             # ended at 23:30 on 16 December, found an hour later: another day, but not late
             _fact(6, 6, A1, back=2, hours=-13.5, found=fa.ENDED - DAY - dt.timedelta(hours=9.5))]
    groups = _grouped(pairs)
    assert cp.late_block(groups, NOW) == {
        "findings": 2, "days": ["2026-12-16", "2026-12-12"],
        "words": "2 findings were found since yesterday for games of earlier days: 16 Dec, 12 Dec."}
    assert [cp.group_item(g, {}, {}, NOW)["late"] for g in groups] == [0, 0, 1, 1]
    assert cp.late_block(groups, NOW, True)["words"].startswith("At least 2 findings were found since yesterday ")
    assert cp.late_block(groups[:1], NOW, True) == {"findings": 0, "days": [], "words": None}


def test_a_group_is_of_the_day_of_the_readers_clock():
    pairs = [_fact(1, 1, A1), _fact(2, 2, A1, hours=9)]                       # 10:00 and 01:00 UTC on 18 December
    west = NOW.astimezone(dt.timezone(-dt.timedelta(hours=8)))
    assert [g[0] for g in _short(_grouped(pairs))] == [18]
    assert [g[0] for g in _short(_grouped(pairs, west))] == [18, 17]


def test_the_list_by_player_and_day(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games(records=[{"id": g, "k": "k%d" % g, "seat": fa.PA, "other": fa.PB, "room": "room%d" % g,
                                   "payload": None} for g in (1, 2, 3)],
                         games=[dict(fa.GAME_AB, k="k%d" % g, n=1, mid=_mid(g)) for g in (1, 2, 3)])
    _older(world, 4)
    body = _findings(world, by_day="1", limit="1")
    assert world.ran(cp.FINDINGS_SQL)[0]["lim"] == cp.BOUNDS["SITTING_SCAN"] + 1
    (g,) = body["groups"]
    checks = g.pop("checks")
    assert [(c["cheat"], c["findings"], c["unnamed"]) for c in checks] == [("unlabelled", 1, 0)] * 2
    assert all(set(c) == {"label", "title", "cheat", "cheat_name", "findings", "unnamed"} for c in checks)
    assert g == {"day": "2026-12-18", "named": True, "players": [{"steam_id": A1, "name": "PlayerA"}], "games": 2,
                 "findings": 2, "unnamed": 0, "late": 0,
                 "list": [{"match_id": _mid(2), "finding_ids": [3]}, {"match_id": _mid(1), "finding_ids": [2]}]}
    assert [i["id"] for i in body["items"]] == [3, 2] and body["items"][0]["build"]["can_unmark"] is True
    assert (body["groups_total"], body["groups_partial"], body["own_builds"]["findings"]) == (2, False, 1)
    assert (body["groups_newer"], body["findings_read"]) == (0, 3)
    older = _findings(world, by_day="1", limit="1", before=str(body["next_before"]))
    assert [i["id"] for i in older["items"]] == [4] and older["next_before"] is None
    assert (older["groups_newer"], older["findings_read"]) == (1, 3)
    assert [p["before"] for p in world.ran(cp.FINDINGS_SQL)] == [None, None]           # the cursor is no finding's id
    assert older["found_late"] == body["found_late"] and "mode_findings" in body and "mode_findings" not in older


def test_without_the_argument_the_list_is_as_it_was(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    body = _findings(world, limit="2")
    assert not {"groups", "groups_total", "groups_partial", "groups_newer", "findings_read",
                "found_late"} & set(body)
    assert [i["id"] for i in body["items"]] == [2, 3] and body["next_before"] == 3
    assert world.ran(cp.FINDINGS_SQL)[0]["lim"] == 3


def test_a_list_by_day_that_was_not_read_to_its_end_says_so(loaded, monkeypatch):
    loaded(_plain_rule())
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 1)
    body = _findings(_three_games(), by_day="1")
    assert body["groups_partial"] is True and len(body["items"]) == 1


def test_a_game_shows_everything_with_its_words(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _World(findings=[_finding(1, BUILD, 1), _finding(2, PLAIN, 1)], listed=[OURS],
                   seats=[_rec(1, fa.PA, OURS, on_roster=True)])
    body = fa._run(cp.build_game(fa._DB(world), fa._Req(match_id=fa.MID), A1, now=NOW))
    assert {i["id"]: (i["build"] or {}).get("state") for i in body["both"]} == {1: "own", 2: None}
    assert _marks(body["both"]) == {1: BY_A, 2: BY_A} and body["beta_ready"] is True
    # the short time of the mark's look does not stay on the statements that follow
    assert world.sent[-1] == (cp.MODE_LIMIT_SQL, {"ms": str(cp.CP_STATEMENT_TIMEOUT_MS)})


# -- the overview ----------------------------------------------------------------------------------------------------

def test_the_head_splits_the_findings(loaded):
    loaded(_build_rule(), _plain_rule())
    body = fa._run(cp.build_overview(fa._DB(_three_games()), now=NOW))
    assert body["head"]["7"] == {"days": 7, "games_checked": 8, "findings": 4, "own_build_findings": 1,
                                 "open_findings": 3, "line": "Last 7 days: 8 games checked, 3 findings; 1 more says "
                                                             "only that a beta version was played."}
    assert body["days"][0]["own_build_findings"] == 1 and body["days"][0]["findings"] == 4
    assert body["findings_in_window"] == 4                          # what the released tab reads is as it was
    assert body["history"] == {"findings": 412, "rule_sets": 3, "flagged": 7,
                               "words": "412 stored findings are from earlier rule sets and are in no list "
                                        "here; 7 of them raised a flag."}


def _told(note=None, day="2026-01-05", tool=False, name=None):
    return {"note": note, "day": day, "by_tool": tool, "by_name": name}


def _overview_own(world):
    return fa._run(cp.build_overview(fa._DB(world), now=NOW))["own_builds"]


def test_the_overview_tells_the_builds_of_the_list_and_who_put_them_there(loaded):
    """Under the old keys, which are what they were. The rows' own order is the statement's."""
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    world.told = [_told("commit " + "0123456789" * 4, tool=True), _told("made-up note", "2026-01-04", name="Made-up admin"),
                  _told(day="2026-01-03"), _told(day="2026-01-02", name="n" * 65)]
    own = _overview_own(world)
    assert own["builds"] == [{"commit": "012345678", "day": "2026-01-05", "by": "the drop tool"},
                             {"commit": None, "day": "2026-01-04", "by": "Made-up admin"},
                             {"commit": None, "day": "2026-01-03", "by": None},
                             {"commit": None, "day": "2026-01-02", "by": "n" * 64}]
    assert world.ran(ob.OB_BUILDS_SQL) == [{"tool": "drop-tool", "lim": 20}]
    assert "0123456789" not in json.dumps(own) and "made-up note" not in json.dumps(own)
    listed = _findings(world)["own_builds"]                                    # control: the block of another read
    assert set(own) - {"builds"} == set(listed) - {"shown"} and "builds" not in listed


@pytest.mark.parametrize("note,commit", [
    ("commit " + "a" * 40, "a" * 9), ("commit " + "a" * 41, None), ("commit " + "a" * 9, None), ("commit " + "A" * 40, None),
    ("a" * 40, None), ("my commit " + "a" * 40, None), ("commit " + "a" * 40 + "\n", None), ("", None), (None, None)])
def test_only_the_drop_tools_own_note_is_read_as_a_commit(note, commit):
    async def run(sql, _binds):
        return [{"t": True}] if sql == ob.OB_TABLE_SQL else [_told(note)]
    assert fa._run(ob.ob_builds(run)) == [{"commit": commit, "day": "2026-01-05", "by": None}]


def test_an_empty_list_is_no_list_that_is_not_there(loaded):
    """[] says that no build is on it; null, that there is no list yet. With no check on builds loaded it is told, too."""
    for rule in (_build_rule(), _plain_rule()):
        loaded(rule)
        assert _overview_own(_three_games())["builds"] == []
        world = _three_games(table=False)
        assert _overview_own(world)["builds"] is None and not world.ran(ob.OB_BUILDS_SQL)


def test_each_window_of_the_head_sums_its_own_days():
    rows = [{"games_judged_all": 1, "findings": 1, "own_build_findings": 0}] * 30
    rows[3] = {"games_judged_all": 10, "findings": 5, "own_build_findings": 5}
    head = cp.head_windows(rows)
    assert {k: (v["games_checked"], v["findings"], v["open_findings"]) for k, v in head.items()} == \
        {"1": (1, 1, 1), "7": (16, 11, 6), "30": (39, 34, 29)}
    assert head["1"]["line"] == "Today (UTC): 1 game checked, 1 finding."
    assert head["7"]["line"] == \
        "Last 7 days: 16 games checked, 6 findings; 5 more say only that a beta version was played."


@pytest.mark.parametrize("n,flagged,loaded_,words", [
    (0, 0, True, None), (1, 1, True, "1 stored finding is from an earlier rule set and is in no list here; it raised a flag."),
    (5, 2, False, "5 stored findings are in no list here: no rule set is loaded; 2 of them raised a flag.")])
def test_the_sentence_about_earlier_rule_sets_has_its_number_or_is_not_sent(n, flagged, loaded_, words):
    assert cp.history_words(n, flagged, loaded_) == words


# -- the bounds and the speed --------------------------------------------------------------------------------------

@pytest.mark.parametrize("games,kept,cut", [(3, 3, set()), (4, 3, {"r0b0b0b0b"})])
def test_a_sitting_checks_games_are_capped_and_the_cut_is_said(monkeypatch, games, kept, cut):
    monkeypatch.setitem(cp.BOUNDS, "SITTING_GAMES", 3)
    rule = fa._Rule(id="r0b0b0b0b", scope="sitting", sitting=cp_active.sit_spec())
    sent = []

    async def rows(db, sql, binds=None):
        sent.append(sql)
        return [{"ids": [_mid(i) for i in range(games)]}]
    monkeypatch.setattr(cp, "_cp_rows", rows)
    got = set()
    out = fa._run(cp.sitting_base(None, {rule.id: rule}, NOW, NOW, cut=got))
    assert (len(out["rjm"]), got) == (kept, cut) and out["rjm"] == [_mid(i) for i in range(kept)]
    assert sent[0].count("ORDER BY m.ended_at DESC, m.id LIMIT 4") == 1


# -- the days of the reader's own clock --------------------------------------------------------------------------------

LATE = dt.datetime(2026, 12, 21, 6, 31, tzinfo=dt.timezone.utc)            # 22:31 on the 20th, eight hours behind
HERE = dt.datetime(2026, 12, 21, 1, tzinfo=dt.timezone(dt.timedelta(hours=-8)))
THERE = HERE.astimezone(dt.timezone.utc)                                   # the same moment by the UTC clock


def _late_world(cls=_World):
    world = _World(findings=[_finding(1, BUILD, 1, ended_at=LATE), _finding(2, PLAIN, 2, ended_at=LATE)],
                   seats=[_rec(1, fa.PA, OURS, on_roster=True)], listed=[OURS])
    world.__class__, world.judged = cls, 8
    return world


def test_a_window_begins_at_midnight_of_the_reads_clock():
    assert cp._since(7, HERE) == dt.datetime(2026, 12, 15, 8, tzinfo=dt.timezone.utc)
    assert cp._since(7, THERE) == dt.datetime(2026, 12, 15, tzinfo=dt.timezone.utc)
    assert [d.isoformat() for d in cp._day_list(2, HERE)] == ["2026-12-21", "2026-12-20"]
    assert [cp.cp_day(LATE, n).day for n in (HERE, THERE, None)] == [20, 21, 21]
    assert (cp.cp_offset(HERE), cp.cp_offset(THERE)) == (-480, 0)


@pytest.mark.parametrize("now,at,off", [(HERE, 28, -480), (THERE, 29, 0)])
def test_a_finding_stands_on_the_day_its_row_shows(loaded, now, at, off):
    """The cheats read, the players' list, the overview and the play read put one finding on one day."""
    loaded(_build_rule(), _plain_rule())
    body = fa._run(cp.build_cheats(fa._DB(_late_world()), 7, now=now))
    d = {x["rule_id"]: x for c in body["cheats"] for x in c["checks"]}
    assert (d[PLAIN]["daily"][at], sum(d[PLAIN]["daily"])) == (d[BUILD]["daily_own"][at], 1) == (1, 1)
    people = fa._run(cp.build_players(fa._DB(_late_world()), fa._Req(days="30"), now=now))
    assert people["day_list"][at] == cp.cp_day(LATE, now).isoformat()
    assert {p["daily"][at] for p in people["players"]} == {1}
    head = fa._run(cp.build_overview(fa._DB(_late_world()), now=now))
    assert [r["own_build_findings"] for r in head["days"][:2]] == ([0, 1] if off else [1, 0])
    f = fa._run(pl._pl_findings_daily(fa._DB(_late_world(_PlayWorld)), fa.PA, A1, "loaded",
                                      fa._RS([_build_rule(), _plain_rule()]), now))
    assert [c["daily"][at] for c in f["checks"]] == [1]
    assert {b["utc_offset_min"] for b in (body, people, head)} == {off}


def test_the_heads_line_says_utc_only_of_utc_days(loaded):
    loaded(_plain_rule())
    lines = [fa._run(cp.build_overview(fa._DB(_late_world()), now=n))["head"]["1"]["line"] for n in (HERE, THERE)]
    assert [x.split(":")[0] for x in lines] == ["Today", "Today (UTC)"]


def test_the_days_of_a_plugin_go_by_the_reads_clock():
    item = {"id": 1, "game": {"match_id": "g1", "ended_at": LATE.isoformat()}, "players": [{"steam_id": A1}],
            "plugin": {"by_player": [{"steam_id": A1, "names": [fa.X]}]}}
    assert [cp.player_plugins(A1, [item], n)[0]["last_day"] for n in (HERE, THERE, None)] == [
        "2026-12-20", "2026-12-21", "2026-12-21"]


def test_what_is_stored_per_utc_day_is_read_by_utc_days(loaded, monkeypatch):
    """The play read's draws are sums per UTC day: they take the UTC days, its games the reader's."""
    loaded(_plain_rule())
    asked = []

    async def luck(db, pid, state, rs, days, *a):
        asked.append(days)
    monkeypatch.setattr(pl, "_pl_luck", luck)
    night = dt.datetime(2026, 12, 20, 20, tzinfo=HERE.tzinfo)              # 04:00 UTC on the 21st
    world = _late_world()
    body = fa._run(pl.build_play(fa._DB(world), {"id": A1, "days": 7}, now=night))
    assert [d.isoformat() for d in (asked[0][0], asked[0][-1])] == ["2026-12-14", "2026-12-21"]
    (binds,) = world.ran(pl.PL_GAMES_SQL)
    assert (binds["off"], binds["since"].isoformat()) == (-480, "2026-12-14T00:00:00-08:00")
    assert (body["findings_daily"]["days"][-1], body["utc_offset_min"]) == ("2026-12-20", -480)


@pytest.mark.parametrize("n_days,minutes,hour,first,last", [
    (1, -480, 20, "2026-12-20", "2026-12-21"), (1, -480, 10, "2026-12-20", "2026-12-20"),
    (1, 660, 20, "2026-12-19", "2026-12-20"), (1, 660, 9, "2026-12-19", "2026-12-19"),
    (7, 0, 20, "2026-12-14", "2026-12-20")])
def test_the_draws_are_of_every_utc_day_the_window_touches(loaded, monkeypatch, n_days, minutes, hour, first, last):
    """In the evening behind UTC the window began on the UTC day before: its draws are in the answer too."""
    loaded(_plain_rule())
    asked = []

    async def luck(db, pid, state, rs, days, *a):
        asked.append([d.isoformat() for d in days])
    monkeypatch.setattr(pl, "_pl_luck", luck)
    now = dt.datetime(2026, 12, 20, hour, tzinfo=dt.timezone(dt.timedelta(minutes=minutes)))
    fa._run(pl.build_play(fa._DB(_World()), {"id": A1, "days": n_days}, now=now))
    assert (asked[0][0], asked[0][-1]) == (first, last)


class _StoredWorld(_World):
    """One game of the player, with the shots their own record holds."""

    def answer(self, sql, p):
        if sql == pl.PL_GAMES_SQL:
            return [{"id": _mid(1), "ended_at": LATE, "day": cp.cp_day(LATE, HERE), "used": 3, "bullets": 9, "hit": 2,
                     "ping": 40, "ver": "1.41.2", "opponent": "Made-up", "total": 1}]
        if sql == pl.PL_SHOTS_SQL:
            return [{"match_id": _mid(1), "own": True, "imp": "[6, 0, 6]", "told": None}]
        return super().answer(sql, p)


def test_what_is_held_for_every_reader_is_read_by_the_utc_clock(loaded, monkeypatch):
    """The aim band's last day and the clock of the two usual ranges, for a reader whose day is still the 20th."""
    loaded(_plain_rule())
    asked = {}

    def keep(name, at):
        async def read(*a, **kw):
            asked[name] = a[at]
            return {}
        return read
    monkeypatch.setattr(pl, "_pl_luck", keep("luck", 1))
    monkeypatch.setattr(pl, "pl_aim", lambda *a: {"consts_version": 1})
    monkeypatch.setattr(pl._pl_an, "aim_normal", keep("band", 2))
    monkeypatch.setattr(pl, "pl_usual_blocks", keep("blocks", 1))
    monkeypatch.setattr(pl, "pl_games_usual", keep("games", 1))
    night = dt.datetime(2026, 12, 20, 22, 45, tzinfo=HERE.tzinfo)          # 06:45 UTC on the 21st
    fa._run(pl.build_play(fa._DB(_late_world(_StoredWorld)), {"id": A1, "days": 7}, now=night))
    assert asked["band"] == dt.date(2026, 12, 21)
    assert [(asked[k], asked[k].utcoffset()) for k in ("blocks", "games")] == [(night, dt.timedelta(0))] * 2


def test_a_note_that_is_a_finding_of_its_own_has_its_days(loaded):
    """The day rule's note is in the count of findings, so it is in the days; it is still no counted check."""
    note = fa._Rule(id="r0b0b0b0b", scope="sitting", sitting=cp_active.sit_spec(), effect="note")
    loaded(note)
    (d,) = [x for c in _cheats(_World(findings=[_finding(5, note.id, 1)]))["cheats"] for x in c["checks"]]
    assert (d["counted"], d["open_findings"], d["daily"], d["daily_own"]) == (False, 1, [0] * 29 + [1], [0] * 30)


def _walk(name):
    """measure_info as a walk of the whole list: the form it had."""
    if name in cp.SIDE_WORDS:
        return cp.SIDE_WORDS[name], cp.SIDE_UNITS.get(name, "count")
    best = None
    for prefix, words, unit in cp.MEASURES:
        if name == prefix:
            return words, unit
        if name.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, words, unit)
    return (best[1], best[2]) if best else (None, None)


def test_the_measures_table_answers_as_a_walk_of_the_list():
    import review_measures as rm
    names = {p for p, _w, _u in cp.MEASURES} | set(rm.REGISTRY) | set(cp.SIDE_WORDS)
    names |= {n + x for n in list(names) for x in ("z", ".z")} | {n[:-1] for n in names if n} | {"", "made.up"}
    assert len(names) > 1000
    wrong = [n for n in names if cp.measure_info(n) != _walk(n)]
    assert wrong == []


def test_the_labels_are_read_once_a_request(loaded):
    loaded(_build_rule(), _plain_rule())
    for build in (lambda db: cp.build_cheats(db, 7, now=NOW),
                  lambda db: cp.build_player(db, fa._Req(id=A1), A1, now=NOW)):
        world = _three_games()
        fa._run(build(fa._DB(world)))
        assert len(world.ran(cp.RULE_CHEAT_TABLE_SQL)) == 1


def test_words_are_made_for_the_shown_findings_only_and_the_counts_read_all(loaded, monkeypatch):
    loaded(_plain_rule())
    monkeypatch.setitem(cp.BOUNDS, "PLAYER_FINDINGS", 2)
    made, real = [], cp.finding_item
    monkeypatch.setattr(cp, "finding_item", lambda row, *a, **k: made.append(row["id"]) or real(row, *a, **k))
    world = _World(findings=[_finding(i, PLAIN, i) for i in (5, 4, 3, 2, 1)])
    body = fa._run(cp.build_player(fa._DB(world), fa._Req(id=A1), A1, now=NOW))
    assert made == [5, 4] and [i["id"] for i in body["findings"]] == [5, 4]
    assert body["games_unnamed"] == 5 and body["findings_capped"] is True
    assert sum(c["findings"] for c in body["by_cheat"]) == 5
    made.clear()
    _cheats(world)
    assert made == []


@pytest.mark.parametrize("details", [{"items": [{"seat": 0, "n": 2}]}, "not json", {"items": []},
                                     {"items": [{"seat": 0, "plugins": [fa.X]}, {"seat": 1, "plugins": [fa.Y]}]}])
def test_the_facts_of_a_finding_equal_its_items_own_fields(details):
    rule = fa._plug_rule()
    row = fa._row(rule.id, details)
    orders = {501: [fa.PA, fa.PB]}
    it = cp.finding_item(row, {rule.id: rule}, None, orders=orders, declared={rule.id: "aimbot"})
    got = cp.finding_facts(row, {rule.id: rule}, orders=orders, declared={rule.id: "aimbot"})
    assert got == {"id": it["id"], "about_state": it["about_state"], "players": it["players"], "game": it["game"],
                   "plugin": it["plugin"], "check": {k: it["check"][k] for k in ("rule_id", "cheat")}}


READS = {"overview": ("plugin_rows", lambda db: cp.build_overview(db, now=NOW)),
         "cheats": ("finding_facts", lambda db: cp.build_cheats(db, 7, now=NOW)),
         "findings": ("finding_item", lambda db: cp.build_findings(db, fa._Req(), now=NOW)),
         "player": ("finding_facts", lambda db: cp.build_player(db, fa._Req(id=A1), A1, now=NOW)),
         "player-items": ("finding_item", lambda db: cp.build_player(db, fa._Req(id=A1), A1, now=NOW)),
         "players": ("about_of", lambda db: cp.build_players(db, fa._Req(), now=NOW)),
         "game": ("finding_item", lambda db: cp.build_game(db, fa._Req(match_id=fa.MID), A1, now=NOW))}


@pytest.mark.parametrize("read", sorted(READS))
def test_another_request_is_answered_while_a_large_read_is_worked_on(loaded, monkeypatch, read):
    """The read's work over its rows stops at its first finding until the other request has been answered. On the
    event loop the other request could not run, the wait would end by its limit, and `answered` would be False."""
    name, build = READS[read]
    loaded(_plain_rule(), fa._plug_rule())
    started, other, answered = threading.Event(), threading.Event(), []
    real = getattr(cp, name)

    def held(*a, **k):
        if not started.is_set():
            started.set()
            answered.append(other.wait(3))
        return real(*a, **k)
    monkeypatch.setattr(cp, name, held)
    names = {"items": [{"seat": 0, "plugins": [fa.X]}]}
    world = _World(findings=[_finding(i, "r0f0f0f0f", i, names) for i in range(40, 0, -1)])

    async def second():
        while not started.is_set():
            await asyncio.sleep(0.001)
        other.set()

    async def both():
        await asyncio.wait_for(asyncio.gather(build(fa._DB(world)), second()), 30)
    fa._run(both())
    assert answered == [True]


def test_the_answers_encoding_leaves_the_loop_free(monkeypatch):
    seen = []
    real = tab._ct_encoded
    monkeypatch.setattr(tab, "_ct_encoded", lambda body: seen.append(threading.get_ident()) or real(body))
    r = fa._run(tab._ct_answer(object(), {"made_up": 1}))
    assert r.body == b'{"made_up":1}' and seen and seen != [threading.get_ident()]


# -- the action: "this is our own test build", and the way back ----------------------------------------------------

SECRET = "made-up-tab-secret"
PATH = "/api/v1/admin/cheat-tab/own-build"


class _ActionDb(fa._DB):
    """The stand-in session of the action: what it wrote and how its transaction ended."""

    def __init__(self, world):
        super().__init__(world)
        self.info, self.logged = {}, []

    async def execute(self, clause, params=None):
        if "INSERT INTO admin_actions" in str(clause):
            self.log.append("LOG ROW")
            self.logged.append(params)
            return fa._Res([])
        if str(clause).startswith("SET LOCAL"):
            return fa._Res([])
        return await super().execute(clause, params)


@pytest.fixture
def door(monkeypatch, loaded):
    import database
    import main
    loaded(_build_rule(), _plain_rule())

    async def roster(d, sid):
        return sid == A1

    async def banned(d, sid):
        return None
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", SECRET)
    monkeypatch.setattr(main, "_is_admin_roster", roster)
    monkeypatch.setattr(main, "_is_banned", banned)
    # the rate buckets are the process's own; each test starts with empty ones
    monkeypatch.setattr(main, "_RL_BUCKETS", collections.defaultdict(collections.deque))
    monkeypatch.setattr(main, "_RL_MOTION_LATCH", {})

    def start(world):
        db = _ActionDb(world)

        async def _get_db():
            yield db
        monkeypatch.setitem(main.app.dependency_overrides, database.get_db, _get_db)
        return db
    return start


def _press(finding_id="4", own="1", steam=A1, action="cheat_tab_own_build", target=None, **extra):
    import httpx
    import main
    target = "%s:%s" % (finding_id, own) if target is None else target
    sig = hmac.new(SECRET.encode(), f"admin:{steam}:{action}:{target}".encode(), hashlib.sha256).hexdigest()
    q = dict(extra, finding_id=finding_id, own=own, admin_steam_id=steam, hmac_signature=sig)

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
            return await c.post(PATH, params=q, headers={"X-Mod-Version": main.LATEST_MOD_VERSION})
    return fa._run(go())


def test_marking_a_finding_lists_its_admins_build_and_writes_one_log_row(door):
    world = _three_games()
    world.seats.append(_rec(3, fa.PB, "d" * 64))                 # the other account's build: never put on the list
    db = door(world)
    r = _press("4", "1", note="made-up note")
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "listed", "finding_id": 4, "own": 1,
                        "build": {"state": "listed", "words": "a beta version, beside a build that is not known",
                                  "can_mark": False, "can_unmark": True, "id_words": B_WORDS, "file_words": None}}
    assert world.ran(ob.OB_ADD_SQL) == [{"shas": [OTHER], "note": "made-up note", "by": A1}]
    assert db.log == ["LOG ROW", "COMMIT"] and r.headers.get("Cache-Control") == "no-store"
    (row,) = db.logged
    assert (row["a"], row["act"], row["aff"], row["r"]) == (A1, "own_test_build", [], "made-up note")
    assert json.loads(row["d"]) == {"op": "add", "finding": 4, "builds": 1, "digests": [OTHER]}
    assert OTHER not in r.text and "dddddddd" not in r.text and "made-up note" not in r.text


@pytest.mark.parametrize("finding_id,own,op", [("4", "1", "add"), ("1", "0", "remove")])
@pytest.mark.parametrize("sent,kept", [(dict(note="  made-up note "), "made-up note"), (dict(note="  "), None), ({}, None)])
def test_the_note_stands_as_the_reason_in_the_moderator_log_both_ways(door, finding_id, own, op, sent, kept):
    db = door(_three_games())
    r = _press(finding_id, own, **sent)
    assert r.status_code == 200 and "made-up note" not in r.text, r.text
    (row,) = db.logged
    assert row["r"] == kept and json.loads(row["d"]) == {"op": op, "finding": int(finding_id), "builds": 1,
                                                         "digests": [OTHER if op == "add" else OURS]}


def test_pressing_again_changes_nothing_and_writes_no_row(door):
    world = _three_games()
    db = door(world)
    r = _press("1", "1")
    assert (r.status_code, r.json()["status"], r.json()["build"]["state"]) == (200, "already_listed", "own")
    assert db.log == ["ROLLBACK"] and world.listed == {OURS}


def test_a_build_registered_as_a_release_cannot_be_marked(door):
    """Its record states another commit than the register, so the check found it: the finding stays a full one."""
    world = _three_games()
    world.seats[3] = _rec(3, fa.PA, OTHER, on_roster=True, released=True)
    db = door(world)
    r = _press("4", "1")
    assert (r.status_code, r.json()["detail"]) == (409, "no_admin_build"), r.text
    assert not world.ran(ob.OB_ADD_SQL) and db.logged == [] and world.listed == {OURS}


def test_a_build_marked_before_its_release_can_be_taken_off(door):
    """No read says that it is on the list; the row is there all the same, and the way back takes it."""
    world = _three_games()
    world.seats[0], world.released = _rec(1, fa.PA, OURS, on_roster=True, released=True), {OURS}
    db = door(world)
    r = _press("1", "0")
    assert (r.status_code, r.json()["status"]) == (200, "removed"), r.text
    assert {k: r.json()["build"][k] for k in ("state", "words", "can_mark", "can_unmark")} == \
        {"state": "unlisted", "words": None, "can_mark": False, "can_unmark": False}
    assert world.listed == set() and json.loads(db.logged[0]["d"])["digests"] == [OURS]


def test_the_way_back(door):
    world = _three_games()
    db = door(world)
    r = _press("1", "0")
    assert r.json() == {"status": "removed", "finding_id": 1, "own": 0,
                        "build": {"state": "unlisted", "words": None, "can_mark": True, "can_unmark": False,
                                  "id_words": A_WORDS, "file_words": None}}
    assert world.listed == set() and db.log == ["LOG ROW", "COMMIT"]
    assert json.loads(db.logged[0]["d"]) == {"op": "remove", "finding": 1, "builds": 1, "digests": [OURS]}
    r = _press("1", "0")
    assert r.json()["status"] == "not_listed" and db.log == ["LOG ROW", "COMMIT", "ROLLBACK"]


@pytest.mark.parametrize("sent,status,detail", [
    (dict(steam=A2), 403, "Not an admin"),
    (dict(action="cheat_tab_findings"), 403, "Bad admin signature"),
    (dict(target="4:0"), 403, "Bad admin signature"),                      # signed for the way back
    (dict(target="3:1"), 403, "Bad admin signature"),                      # signed for another finding
    (dict(finding_id="0"), 400, "bad_argument (finding_id)"),
    (dict(finding_id="4x"), 400, "bad_argument (finding_id)"),
    (dict(finding_id="9223372036854775808"), 400, "bad_argument (finding_id)"),
    (dict(own="2"), 400, "bad_argument (own)"),
    (dict(note="n" * 121), 400, "bad_argument (note)"),
    (dict(note="a\nb"), 400, "bad_argument (note)"),
    (dict(finding_id="77"), 404, "not_found"),
    (dict(finding_id="2"), 409, "not_a_build_check"),
    (dict(finding_id="3"), 409, "no_admin_build"),
])
def test_a_refused_press_changes_nothing(door, sent, status, detail):
    world = _three_games()
    db = door(world)
    r = _press(**sent)
    assert (r.status_code, r.json()["detail"]) == (status, detail), r.text
    assert not world.ran(ob.OB_ADD_SQL) and not world.ran(ob.OB_REMOVE_SQL)
    assert db.logged == [] and "COMMIT" not in db.log and r.headers.get("Cache-Control") == "no-store"
    if status in (400, 403):
        assert not world.ran(ob.OB_FINDING_SQL)


def test_before_the_table_the_action_is_503(door):
    world = _three_games(table=False)
    db = door(world)
    r = _press("4", "1")
    assert (r.status_code, r.json()["detail"]) == (503, "own_builds_unavailable")
    assert not world.ran(ob.OB_ADD_SQL) and db.logged == []


# -- the drop tool's route: a build is marked before anybody can take it -------------------------------------------

BETA_PATH, KEY, DEV_COMMIT = "/api/v1/internal/beta-build", "made-up-internal-key", "0123456789" * 4


def _drop(build, key=KEY):
    import httpx
    import main

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as c:
            return await c.post(BETA_PATH, params={"build": build},
                                headers={} if key is None else {"X-Internal-Key": key})
    return fa._run(go())


@pytest.fixture
def drop_door(door, monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    return door


def test_a_dropped_build_is_listed_once_with_one_log_row(drop_door):
    import modlog
    world = _three_games()
    db = drop_door(world)
    r = _drop(OTHER + ":" + DEV_COMMIT)
    assert (r.status_code, r.text) == (200, '{"status":"marked"}')              # the very bytes the wrapper compares
    assert world.ran(ob.OB_ADD_SQL) == [{"shas": [OTHER], "note": "commit " + DEV_COMMIT, "by": "drop-tool"}]
    (row,) = db.logged
    assert (row["a"], row["act"], row["aff"]) == (modlog.ACTOR_INTERNAL_KEY, "own_test_build", [])
    assert json.loads(row["d"]) == {"op": "add", "by": "drop tool", "commit": DEV_COMMIT, "builds": 1,
                                    "digests": [OTHER]}
    assert db.log == ["LOG ROW", "COMMIT"]
    r = _drop(OTHER + ":" + DEV_COMMIT)
    assert (r.status_code, r.text) == (200, '{"status":"already_marked"}')
    assert db.log == ["LOG ROW", "COMMIT", "ROLLBACK"] and len(db.logged) == 1


@pytest.mark.parametrize("build", [
    "b" * 63 + ":" + DEV_COMMIT, "b" * 65 + ":" + DEV_COMMIT, "B" * 64 + ":" + DEV_COMMIT, OTHER + ":" + DEV_COMMIT[:9],
    OTHER + ":" + "A" * 40, OTHER + ":" + DEV_COMMIT + ":", OTHER + ":" + DEV_COMMIT + "\n", OTHER])
def test_a_build_of_another_form_is_refused_before_any_statement(drop_door, build):
    world = _three_games()
    db = drop_door(world)
    r = _drop(build)
    assert (r.status_code, r.json()["detail"]) == (422, "beta_build_form"), r.text
    assert world.sent == [] and db.logged == []


@pytest.mark.parametrize("env,key", [(KEY, None), (KEY, ""), (KEY, "another"), ("", ""), ("", None), (None, "")])
def test_the_handler_itself_requires_the_internal_key(monkeypatch, env, key):
    """Called without the app: over HTTP main's rate_limit_gate answers first, so there this test would pass with the
    handler's own check taken out."""
    monkeypatch.delenv("API_SECRET_KEY", raising=False)
    if env is not None:
        monkeypatch.setenv("API_SECRET_KEY", env)
    world = _three_games()
    db = _ActionDb(world)
    with pytest.raises(tab._CtHTTPException) as e:
        fa._run(tab.cheat_tab_beta_build(build=OTHER + ":" + DEV_COMMIT, x_internal_key=key, db=db))
    assert e.value.status_code == 403 and world.sent == [] and db.logged == []


def test_the_drop_tools_route_takes_no_admin_argument():
    """No signature can stand in for the key: the handler has nowhere to take one from."""
    import inspect
    assert set(inspect.signature(tab.cheat_tab_beta_build).parameters) == {"build", "x_internal_key", "db"}


def test_a_registered_release_is_never_put_on_the_list(drop_door):
    world = _three_games()
    world.released = {OTHER}
    db = drop_door(world)
    r = _drop(OTHER + ":" + DEV_COMMIT)
    assert (r.status_code, r.text) == (200, '{"status":"release"}')
    assert not world.ran(ob.OB_ADD_SQL) and db.logged == [] and "COMMIT" not in db.log


def test_before_the_table_the_drop_is_503(drop_door):
    world = _three_games(table=False)
    db = drop_door(world)
    r = _drop(OTHER + ":" + DEV_COMMIT)
    assert (r.status_code, r.json()["detail"]) == (503, "own_builds_unavailable")
    assert not world.ran(ob.OB_ADD_SQL) and db.logged == []


def test_a_log_row_that_cannot_be_written_leaves_nothing_committed(drop_door, monkeypatch):
    import main
    db = drop_door(_three_games())

    async def broken(*a, **k):
        raise RuntimeError("made up")
    monkeypatch.setattr(main, "_modlog_write", broken)
    with pytest.raises(RuntimeError):
        fa._run(tab.cheat_tab_beta_build(build=OTHER + ":" + DEV_COMMIT, x_internal_key=KEY, db=db))
    assert "COMMIT" not in db.log


def test_the_log_says_that_the_drop_tool_marked_it():
    import modlog
    said = {"op": "add", "by": "drop tool", "commit": DEV_COMMIT, "builds": 1, "digests": [OTHER]}
    assert modlog._sentence("own_test_build", said) == \
        "Added a build to the list of beta versions (by the drop tool, commit 012345678)."
    assert modlog._sentence("own_test_build", dict(said, commit=7)) == "Added a build to the list of beta versions."


def test_a_read_of_the_cheats_page_is_a_read_in_the_moderator_log():
    import admin_overview
    import modlog
    for word, label, said in ((cp.CP_AUDIT_ACTION, "Cheats page read", "Read the Cheats page."),
                              ("cheat_page_read", "Cheats web page read", "Read the Cheats web page.")):
        assert word in modlog.READ_ACTIONS and modlog.label(word) == label
        assert modlog._sentence(word, {"shape": "game", "match": "aaaaaaaaaaaa"}) == said
        assert admin_overview.group_of(word) is None


def test_the_moderator_log_says_it_in_words():
    import modlog
    assert modlog.ACTIONS["own_test_build"] == "Beta version"
    assert modlog._sentence("own_test_build", {"op": "add", "finding": 4}) == \
        "Added a build to the list of beta versions (finding 4)."
    assert modlog._sentence("own_test_build", {"op": "remove", "finding": 4}) == \
        "Removed a build from the list of beta versions (finding 4)."
