"""The two reads that say how many posts a rule set will make, against a real
PostgreSQL 16 and the worker's own passes.

fixtures/posts_to_come holds the reads as they are asked: read-1-count.sql, one
line for each number, and read-2-ten.sql, ten of the findings. The way here is
the way there. A set that posts has judged some games and its flags are posted.
Then its twin judges everything, the next set with every `post` false, and the
reads are asked. Then the next set itself is loaded, and what read 1 said is held
against the flags it makes and against the posted flags it makes due again.

FAULTS plants four faults in read 1. Each is asked beside the true read and must
give another number, or the case would not notice such a fault.

Every level, player and game is MADE UP. The players, the records and the steps
are those of test_gap_records_are_judged. The case prints lines that begin with
[POSTS].

Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1
(seat_evidence_pg.require_live_pg)."""

import asyncio
import collections
import json
import os
import re
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_evidence as cev  # noqa: E402
import card_measures as cm  # noqa: E402
import card_revision_kit as ck  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
import test_gap_records_are_judged as gap  # noqa: E402
import test_seat_evidence_live as sev  # noqa: E402
import test_team_attach_pg as tap  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

LEVEL = gap.LEVEL_B
ID_SILENT = "r0000f00a"                    # the seat gap rule a second time; it posts under no set
TRIGGER = "trg_flag_discord_evidence_revision"
LANES = ("seat", "card", "identity", "combat")
# the words that the reading tool refuses, wherever they stand, inside a name too
REFUSED = re.compile("DROP|TRUNCATE|DELETE|UPDATE|INSERT|ALTER|GRANT|REVOKE|CREATE|COPY", re.I)

NEW_ALL = "SELECT 'new-all ' || count(*) FROM f CROSS JOIN p WHERE f.posts AND f.flag_id IS NULL AND"
DAY_IS_LATER = " AND (m.ended_at + interval '120 seconds' > s.held OR z.completed_at > s.held)"
JUDGED = "g.evaluated_rev IS DISTINCT FROM p.t"
# name -> (the words, how often they stand there, what stands instead)
FAULTS = {
    "every rule posts": (NEW_ALL, 1, NEW_ALL.replace("f.posts AND ", "")),
    "a flag stands already": (NEW_ALL, 1, NEW_ALL.replace("f.flag_id IS NULL AND", "true AND")),
    "every posted day": (DAY_IS_LATER, 1, ""),
    "judged by any set": (JUDGED, len(LANES), "g.evaluated_rev IS NULL"),
}


def _read(name):
    with open(os.path.join(HERE, "fixtures", "posts_to_come", name), encoding="ascii") as f:
        return f.read()


def _filled(sql, word, posting):
    return sql.replace("<T3>", word).replace("<POSTING>", ",".join(posting))


def _planted(name):
    words, times, instead = FAULTS[name]
    sql = _read("read-1-count.sql")
    assert sql.count(words) == times and instead != words, name
    return sql.replace(words, instead)


def _said(lines) -> dict:
    """Read 1's lines as numbers. `control` and `end` hold several, each behind its name."""
    out = {}
    for line in lines:
        words = line.split(" ")
        if words[0] in ("control", "end"):
            out.update(zip(words[1::2], (int(n) for n in words[2::2])))
        else:
            out[" ".join(words[:-1])] = int(words[-1])
    assert "twin-letters" in out, lines                   # the read's last line
    return out


def _of(said, word) -> dict:
    """The numbers of one word by lane, without its sum."""
    return {k[len(word) + 1:]: n for k, n in said.items() if k.startswith(word + " ")}


def _lane(key, scope) -> str:
    for start, lane in (("card win ", "card-window"), ("card ", "card-game"), ("combat ", "combat"),
                        ("identity ", "identity")):
        if key.startswith(start):
            return lane
    return "seat-day" if scope == "sitting" else "seat-game"


def _doc(post):
    """The gap case's rules, the kit's rule over a card window and the silent
    rule. `post`: every flag rule but the silent one posts."""
    doc, card = gap._doc(LEVEL), ck.card_doc()
    doc["measure_params"].update({name: card["measure_params"][name] for name in (cm.WEIGHTS, cm.WINDOW)})
    doc["rules"] += [r for r in card["rules"] if r["id"] == ck.ID_WIN]
    doc["rules"] += [dict(r, id=ID_SILENT) for r in doc["rules"] if r["id"] == tk.ID_GAP]
    if post:
        since = (datetime.now(timezone.utc) - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for r in doc["rules"]:
            if r["effect"] == "flag" and r["id"] != ID_SILENT:
                r.update(post=True, post_since=since)
    return doc


def _cases():
    return [dict(c, fire=sorted(c["fire"] + [ID_SILENT])) if tk.ID_GAP in c["fire"] else c for c in gap._cases(LEVEL)]


async def _trigger_on(sm):
    """The trigger that empties a changed flag's post time, by migration 148's own
    statement: the schema's build has its function and not the trigger."""
    with open(os.path.join(HERE, "..", "sql", "148_cosmetic_placement_and_macro_evidence.sql"), encoding="utf-8") as f:
        (made,) = [s for s in lh._split_sql(f.read()) if "CREATE TRIGGER " + TRIGGER in s]
    async with sm() as db:
        raw = (await (await db.connection()).get_raw_connection()).driver_connection
        await raw.execute(made)
        assert await raw.fetchval("SELECT count(*) FROM pg_trigger WHERE tgrelid = to_regclass('flagged_matches') "
                                  "AND tgname = $1", TRIGGER) == 1


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    loop = asyncio.new_event_loop()
    cm_ = tap._case()
    sm, _snaps = loop.run_until_complete(cm_.__aenter__())
    try:
        loop.run_until_complete(gap._identity_on(sm))
        loop.run_until_complete(_trigger_on(sm))
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm)
    finally:
        loop.run_until_complete(cm_.__aexit__(None, None, None))
        loop.close()


@pytest.fixture(scope="module")
def sets(tmp_path_factory):
    """The set that posted before, the twin and the set that posts, in one store."""
    tmp = tmp_path_factory.mktemp("posts-review")
    out = {}
    for name, post in (("before", True), ("twin", False), ("posts", True)):
        store, out[name] = tk.build_revision(tmp, _doc(post), _cases(), name=name)
    assert len(set(out.values())) == 3, out
    rules = rr.load_dir(os.path.join(store, "rules-" + out["posts"])).rules
    posting = sorted(r.id for r in rules if r.effect == "flag" and r.post)
    assert ID_SILENT not in posting and {tk.ID_GAP, tk.ID_STEP, ck.ID_WIN} < set(posting)
    return types.SimpleNamespace(store=store, posting=posting, **out)


class Way(gap.Gap):
    """The gap case's run, with two more pairs of players and the reads. Its card
    records name a registered census, or no hand would be weighed and no card
    window would hold one. Its games are of a series without Same Cards, as in
    the card lane's own cases."""

    def __init__(self, live, sets, monkeypatch, capsys):
        super().__init__(live, sets, monkeypatch, capsys)
        self.more = ["10000000000098%02d" % (self.n * 4 + i) for i in range(4)]
        self.ids.update(self.run(sev._players(self.sm, *self.more)))
        self.pairs = [self.seats[2:], self.more[:2], self.more[2:]]          # each has a day with a step
        census, record = ck.fixture_census("full_game"), ck.fixture_record
        monkeypatch.setattr(ck, "fixture_record", lambda name: ck.on_census(record(name), census))

        async def begin():
            async with self.sm() as db:
                await cev.register_census(db, ck.census_dump(census.cards))
                series = await lh._insert(db, "ranked_series", {
                    "player1_id": self.ids[self.seats[0]], "player2_id": self.ids[self.seats[1]]})
                await db.execute(text("UPDATE ranked_series SET rules = CAST(:r AS jsonb) WHERE id = :i"),
                                 {"r": json.dumps({"ff": True, "sc": False}), "i": series["id"]})
                await db.commit()
                return series["id"]
        self.series = self.run(begin())

    def tell(self, case, words):
        with self.capsys.disabled():
            print("\n[POSTS] %s: %s" % (case, words), flush=True)

    def judged(self, rev):
        self.pointed("rules-" + rev)
        for _pass in range(2):
            self.worker(rev)

    def played(self, name, marks, **cols):
        self.store(name, marks=marks)
        self.match(name, series_id=self.series, **cols)

    def day_of(self, n):
        self.run(sev._step_sitting(self.sm, self.ids, *self.pairs[n], 2, "posts%d%d" % (self.n, n)))

    def ask(self, sql, word):
        """One read, as its text stands, in the driver and not in the api's session."""
        async def go():
            async with self.sm() as db:
                raw = (await (await db.connection()).get_raw_connection()).driver_connection
                return [dict(r) for r in await raw.fetch(_filled(sql, word, self.sets.posting))]
        return self.run(go())

    def count(self, word, sql=None):
        return _said([r["line"] for r in self.ask(sql or _read("read-1-count.sql"), word)])

    def flags(self) -> dict:
        """Every flag: (the lane of its finding, whether its post time is there)."""
        rows = self.w.rows("SELECT g.id, f.dedup_key, f.scope, g.discord_posted_at IS NOT NULL AS posted "
                           "FROM flagged_matches g LEFT JOIN seat_evidence_findings f ON f.flag_id = g.id")
        assert len({r["id"] for r in rows}) == len(rows) and all(r["dedup_key"] for r in rows), rows
        return {str(r["id"]): (_lane(r["dedup_key"], r["scope"]), r["posted"]) for r in rows}

    def all_posted(self):
        """The bot posts every flag. A day's post is dated an hour behind the
        day's last game, and the run that found the day with it."""
        self.w.do("UPDATE flagged_matches SET discord_posted_at = now() WHERE discord_posted_at IS NULL")
        days = self.w.rows("SELECT f.id, f.flag_id, max(m.ended_at) + interval '1 hour' AS at "
                           "FROM seat_evidence_findings f JOIN matches m "
                           "  ON least(m.player1_id, m.player2_id) = CAST(split_part(f.dedup_key, '|', 1) AS uuid) "
                           " AND greatest(m.player1_id, m.player2_id) = CAST(split_part(f.dedup_key, '|', 2) AS uuid) "
                           "WHERE f.scope = 'sitting' AND f.rule_id = :r AND f.flag_id IS NOT NULL "
                           "GROUP BY f.id, f.flag_id", r=tk.ID_STEP)
        for d in days:
            assert self.w.do("UPDATE flagged_matches SET discord_posted_at = :at WHERE id = :i",
                             at=d["at"], i=d["flag_id"]) == 1
            assert self.w.do("UPDATE seat_evidence_findings SET computed_at = :at WHERE id = :i",
                             at=d["at"], i=d["id"]) == 1
        return len(days)

    def later_games(self, n):
        """Two games more on the day of pair n, an hour behind the day's post."""
        a, b = self.pairs[n]
        at = self.w.one("SELECT max(ended_at) + interval '2 hours' FROM matches "
                        "WHERE player1_id = :a AND player2_id = :b",
                        a=self.ids[a], b=self.ids[b])
        for g in range(2):
            mid = self.run(sev._match(self.sm, self.ids, a, b, "ranked_posts%dl_00000%d_r8" % (self.n, g),
                                      duration_seconds=40, p1_obs_batches=400))
            assert self.w.do("UPDATE matches SET ended_at = :t, created_at = :t WHERE id = :i",
                             t=at + timedelta(minutes=g), i=mid) == 1


@pytest.mark.parametrize("name", ["read-1-count.sql", "read-2-ten.sql"])
def test_the_reading_tool_takes_each_read(name):
    """One statement that only reads, its blanks to be filled once each, and none
    of the words the tool refuses. The check itself sees such a word in a name."""
    sql = _read(name)
    assert REFUSED.findall(sql) == [], name
    assert REFUSED.findall(sql.replace("m.ended_at", "m.created_at")) != []
    assert sql.startswith("WITH ") and sql.count(";") == 1 and sql.rstrip().endswith(";") and "--" not in sql
    assert [sql.count(blank) for blank in ("<T3>", "<POSTING>", "'-infinity'")] == [1, 1, 1]


def test_the_reads_say_what_the_next_set_will_post(live, sets, monkeypatch, capsys):
    way = Way(live, sets, monkeypatch, capsys)

    # the set before: two games and two days, all flagged and all posted; one game waits for its match
    way.played("old", True)
    way.played("calm", False)
    way.store("waits", marks=True)
    way.day_of(0)
    way.day_of(1)
    way.judged(sets.before)
    assert {lane for lane, _posted in way.flags().values()} == {
        "seat-game", "seat-day", "card-game", "card-window", "identity", "combat"}
    assert way.all_posted() == 2
    was = way.flags()
    assert was and all(posted for _lane_, posted in was.values())

    # the twin is not in yet: the two games with a match wait for it in every lane, and nothing is of it
    early = way.count(sets.twin)
    assert _of(early, "still-to-judge") == dict.fromkeys(LANES, 2), early
    assert early["findings-of-the-twin"] == early["new-all"] == early["again-all"] == early["waiting-now"] == 0, early
    fault = _of(way.count(sets.twin, _planted("judged by any set")), "still-to-judge")
    assert fault == dict.fromkeys(LANES, 0), fault

    # what comes in between: games of today and of two days ago, more games of the first day, a third day
    way.played("fresh", True)
    way.played("quiet", False)
    way.played("far", True, minutes_ago=2 * 24 * 60 + 10)
    way.later_games(0)
    way.day_of(2)
    way.judged(sets.twin)
    assert way.flags() == was                                              # the twin posts nothing and moves no post

    said = way.count(sets.twin)
    way.tell("read 1", said)
    assert _of(said, "still-to-judge") == dict.fromkeys(LANES, 0), said
    assert said["of-rules-that-post"] > 0 and said["of-other-rules"] > 0, said
    assert said["findings-of-the-twin"] == said["of-rules-that-post"] + said["of-other-rules"], said
    assert said["posting-rules-named"] == len(sets.posting) and said["twin-letters"] == len(sets.twin) == 12, said
    assert said["new-all"] == sum(_of(said, "new").values()) and said["again-all"] == sum(_of(said, "again").values())
    assert said["waiting-now"] == 0, said

    # a wrong word for the twin: the control says so
    wrong = way.count("0" * 12)
    assert wrong["findings-of-the-twin"] == wrong["of-rules-that-post"] == wrong["of-other-rules"] == 0, wrong
    assert wrong["new-all"] == wrong["again-all"] == 0 and all(_of(wrong, "still-to-judge").values()), wrong

    # read 2: ten of the findings that read 1 counts, every lane among them
    ten = way.ask(_read("read-2-ten.sql"), sets.twin)
    unflagged = {r["id"] for r in way.w.rows(
        "SELECT id FROM seat_evidence_findings WHERE flag_id IS NULL AND rules_rev = :t "
        "AND rule_id = ANY(CAST(:r AS varchar[]))",
        t=sets.twin, r=sets.posting)}
    assert len(ten) == len({r["id"] for r in ten}) == min(10, said["new-all"]) and {r["id"] for r in ten} <= unflagged
    assert {r["lane"] for r in ten} == set(_of(said, "new"))

    planted = {name: way.count(sets.twin, _planted(name)) for name in FAULTS if name != "judged by any set"}

    # the set itself
    way.judged(sets.posts)
    now = way.flags()
    made = collections.Counter(lane for i, (lane, _posted) in now.items() if i not in was)
    due = collections.Counter(lane for i, (lane, posted) in now.items() if i in was and not posted)
    way.tell("made, due again", (dict(made), dict(due)))
    assert _of(said, "new") == dict(made) and said["new-all"] == sum(made.values())
    assert set(made) == {"seat-game", "seat-day", "card-game", "card-window", "identity", "combat"}
    # the first day has a later game and the second has none; for a card window the read is a ceiling
    assert due["seat-day"] == _of(said, "again")["seat-day"] == 1
    assert 0 < due["card-window"] <= _of(said, "again")["card-window"]
    assert set(due) == set(_of(said, "again")) == {"seat-day", "card-window"}
    left = way.count(sets.posts)
    assert left["waiting-now"] == sum(made.values()) + sum(due.values()) and left["new-all"] == 0, left

    # each planted fault gives another number than the flags do
    for name in ("every rule posts", "a flag stands already"):
        assert planted[name]["new-all"] > sum(made.values()), name
    assert _of(planted["every posted day"], "again")["seat-day"] == 2 != due["seat-day"]
