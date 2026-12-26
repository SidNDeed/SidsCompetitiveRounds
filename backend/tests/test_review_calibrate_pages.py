"""The counting tool in short snapshots (DIAG-1219 Q4, steps 1, 2, 3, 5, 6).

The tool reads the anchor T0 in one short transaction, pins every later read
to it, reads each domain in keyset pages, ONE transaction per page, ended
before any game of the page is built or evaluated, sizes the pages by their
time, rebuilds the card windows at the card domain's end and reports the
anchor, the number of transactions and the longest one.

The fake session below answers the tool's statements from planted games and
honours a filter or a bound ONLY when the statement's text carries it, so a
statement that loses its filter or its bound returns what an unfiltered or
unbounded statement would. Every player id, game key and room is synthetic.
"""

import asyncio
import os
import sys
from datetime import timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_review_calibrate as base  # noqa: E402 -- the tool's own test kit (fakes, planted revision)
import review_calibrate as rc  # noqa: E402

NOW = base.NOW_AT
LATE = NOW + timedelta(hours=1)          # received after the anchor
RECEIVED_FILTER = "received_at <= CAST(:t0 AS timestamptz)"
LIMIT_CLAUSE = "LIMIT CAST(:n AS int)"


@pytest.fixture(scope="module")
def rs(tmp_path_factory):
    root, rev = base.build_planted(tmp_path_factory.mktemp("pages"))
    return rc.rr.load_dir(os.path.join(root, "rules-" + rev))


class World:
    """What every session of one walk shares: planted games per evidence
    table, the transaction depth, the statement log and the events."""

    def __init__(self, card=(), identity=(), combat=(), seat=()):
        self.games = {"card_evidence": list(card), "identity_clock_evidence": list(identity),
                      "combat_evidence": list(combat), "seat_evidence": list(seat)}
        self.open = 0
        self.log = []
        self.events = []
        self.handed = []                 # card row ids handed out by a row read


def game(key, received=base.ENDED, late_row=False):
    return {"k": key, "lo": base.LO, "hi": base.HI, "received": received, "late_row": late_row}


class PageSession(base.RecordingSession):
    """A session over a World: BEGIN on entry, ROLLBACK ends it."""

    def __init__(self, world):
        super().__init__()
        self.w = world

    async def __aenter__(self):
        self.w.open += 1
        self.w.log.append(("BEGIN", None))
        return self

    async def rollback(self):
        self.w.open -= 1
        self.w.log.append(("ROLLBACK", None))

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        self.w.log.append((sql, dict(params or {})))
        return base.FakeResult(self._answer(sql, params or {}))

    def _table(self, sql):
        """The evidence table the statement reads (the first one after a FROM)."""
        for part in sql.split(" FROM ")[1:]:
            name = part.split()[0]
            if name in self.w.games:
                return name
        raise AssertionError("no evidence table in: " + sql[:80])

    def _selected(self, sql, b, paged):
        games = self.w.games[self._table(sql)]
        # the candidates' own filter: the page's cand part, or the whole count statement
        if RECEIVED_FILTER in sql.split("), named AS", 1)[0]:
            games = [g for g in games if g["received"] <= b["t0"]]
        games = sorted(games, key=lambda g: (g["k"], g["lo"], g["hi"]))
        if paged and "ak" in b:
            after = (b["ak"], str(b["alo"]), str(b["ahi"]))
            games = [g for g in games if (g["k"], g["lo"], g["hi"]) > after]
        if paged and LIMIT_CLAUSE in sql:
            games = games[:b["n"]]
        return games

    def _answer(self, sql, b):
        if sql.startswith("SELECT count(*)") and "WITH" not in sql[:20]:
            return [{"n": len(self._selected(sql, b, False))}]
        if sql.startswith("WITH cand AS"):
            # a walk whose pages do not advance would read the same games for ever
            table = self._table(sql)
            pages = sum(1 for s, _b in self.w.log if s.startswith("WITH cand AS") and self._table(s) == table)
            assert pages <= len(self.w.games[table]) + 1, "pages repeat: %d pages of %s" % (pages, table)
            table = self._table(sql)
            mid = {"card_evidence": base.MATCH_C, "identity_clock_evidence": base.MATCH_I,
                   "combat_evidence": base.MATCH_B, "seat_evidence": base.MATCH_B}[table]
            return [{"k": g["k"], "lo": g["lo"], "hi": g["hi"], "mid": mid, "recent": True,
                     "tied": False, "voided": g.get("voided", False)} for g in self._selected(sql, b, True)]
        if "FROM card_evidence WHERE" in sql:
            g = next(g for g in self.w.games["card_evidence"] if g["k"] == b["k"])
            rows = [{"id": 1, "seat_player_id": base.LO, "other_player_id": base.HI,
                     "attach_key": base.ROOM_C, "payload": self.card_rec,
                     "pool_digest": self.dump["digest"], "conflict_at": None,
                     "received_at": g["received"], "gen": 1}]
            if g["late_row"]:
                rows.append(dict(rows[0], id=2, seat_player_id=base.HI, other_player_id=base.LO,
                                 received_at=LATE))
            if RECEIVED_FILTER in sql:
                rows = [r for r in rows if r["received_at"] <= b["t0"]]
            self.w.handed += [r["id"] for r in rows]
            return rows
        return super()._answer(sql, b)


def factory_of(world):
    return lambda: PageSession(world)


class Timer:
    """The page timer: each transaction asks it twice (start, end); the
    end answers start plus the next planted duration (2.0 s, inside the
    keep band, when none is planted)."""

    def __init__(self, durations=()):
        self.durations = list(durations)
        self.t = 1000.0
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.calls % 2 == 0:
            self.t += self.durations.pop(0) if self.durations else 2.0
        return self.t


def walk(rs, world, days=41, timer=None, monkeypatch=None):
    if timer is not None:
        monkeypatch.setattr(rc, "_calib_timer", timer, raising=False)
    return asyncio.run(rc.walk_db(rs, factory_of(world), days))


def three_domains():
    return World(card=[game(base.KEY_C)], identity=[game(base.KEY_I)], combat=[game(base.KEY_B)])


def selections(world, table):
    return [b for s, b in world.log if s.startswith("WITH cand AS") and
            s.split(" FROM ", 1)[1].split()[0] == table]


# -- step 2: no game is built or evaluated inside a transaction ---------------------------------

def test_no_game_is_built_or_evaluated_while_a_transaction_is_open(rs, monkeypatch):
    """Every evaluation (Tally.game) and every card view build happens with no
    transaction open: each page is rolled back before its games are handed on."""
    world = three_domains()
    game_fn, view_fn = rc.Tally.game, rc.cm.card_view

    def game_seen(tally, domain, payload):
        world.events.append(("evaluate", domain, world.open))
        return game_fn(tally, domain, payload)

    def view_seen(*a, **k):
        world.events.append(("build", "card", world.open))
        return view_fn(*a, **k)
    monkeypatch.setattr(rc.Tally, "game", game_seen)
    monkeypatch.setattr(rc.cm, "card_view", view_seen)
    tally = walk(rs, world)
    evaluated = [e for e in world.events if e[0] == "evaluate"]
    assert [e[1] for e in evaluated] == ["card", "identity", "combat"], world.events
    inside = [e for e in world.events if e[2] != 0]
    assert inside == [], "built or evaluated inside a transaction: %s" % inside
    assert [e for e in world.events if e[0] == "build"] == [("build", "card", 0)]
    assert {d: v["walked"] for d, v in tally.domains.items() if d != "seat"} == {
        "card": 1, "identity": 1, "combat": 1}
    assert world.open == 0 and world.log[-1] == ("ROLLBACK", None)


# -- step 1: one anchor; every read pinned to it -------------------------------------------------

def test_a_record_received_after_the_anchor_is_not_counted(rs):
    """Game G2's only record is received after T0: it is in no total and is not
    read. Game G1 has a second record received after T0: the row read never
    hands it out."""
    world = World(card=[game("calibpgQ7_g1", late_row=True), game("calibpgQ7_g2", received=LATE)])
    tally = walk(rs, world)
    assert tally.totals["card"] == 1, tally.totals
    assert tally.domains["card"] == {"walked": 1, "skipped": {}}, tally.domains["card"]
    assert world.handed == [1], world.handed
    anchors = [s for s, _b in world.log if s == rc._NOW_SQL]
    assert len(anchors) == 1
    pinned = [b for s, b in world.log if s.startswith(("WITH cand AS", "SELECT count(*)"))
              or "FROM card_evidence WHERE" in s]
    assert pinned and all(b.get("t0") == NOW for b in pinned), pinned
    assert all(b["cut"] == NOW - timedelta(days=41) for b in pinned if "cut" in b)


# -- step 2: keyset pages, each bounded ----------------------------------------------------------

def test_every_page_is_bounded_and_starts_after_the_last_key_of_the_one_before(rs, monkeypatch):
    """Seven card games, the first page size 3 and every page in the keep band:
    three pages of 3, 3 and 1, each bounded by its size, each after the last
    key of the page before, every game walked once."""
    monkeypatch.setattr(rc, "CALIB_PAGE_START", 3, raising=False)
    keys = ["calibpgQ7_%02d" % i for i in range(7)]
    world = World(card=[game(k) for k in reversed(keys)])
    tally = walk(rs, world, timer=Timer(), monkeypatch=monkeypatch)
    pages = selections(world, "card_evidence")
    assert [b.get("n") for b in pages] == [3, 3, 3], pages
    assert [b.get("ak") for b in pages] == [None, keys[2], keys[5]]
    got = [b for s, b in world.log if "FROM card_evidence WHERE" in s]
    assert [b["k"] for b in got] == keys
    assert tally.domains["card"]["walked"] == 7 and tally.totals["card"] == 7
    # one transaction per page: every page's selection opens its own
    begins = [i for i, (s, _b) in enumerate(world.log) if s == "BEGIN"]
    for b in pages:
        i = next(i for i, (s, bb) in enumerate(world.log) if bb is b)
        assert world.log[i - 1] == ("BEGIN", None), "a page shares a transaction"
    assert len(begins) == rc_snapshots(tally)


def rc_snapshots(tally):
    return getattr(tally, "snapshots", None)


def test_the_page_size_halves_over_five_seconds_doubles_under_one_and_stays_within_1_and_200(
        rs, monkeypatch):
    """Page durations 6, 2, 0.5, 0.5, 0.5, 0.5, 6 s: the size goes 50, 25 (halved),
    25 (kept), 50, 100, 200, 200 (doubled, held at 200), 100 (halved)."""
    n = 50 + 25 + 25 + 50 + 100 + 200 + 200
    world = World(card=[game("calibpgQ7_%04d" % i) for i in range(n)])
    timer = Timer([2.0] * 5 + [6.0, 2.0, 0.5, 0.5, 0.5, 0.5, 6.0])   # anchor, four totals, pages
    tally = walk(rs, world, timer=timer, monkeypatch=monkeypatch)
    assert [b.get("n") for b in selections(world, "card_evidence")] == [
        50, 25, 25, 50, 100, 200, 200, 100]
    assert tally.domains["card"]["walked"] == n


def test_the_page_size_never_falls_below_one(rs, monkeypatch):
    """Three games, the first page size 2, every page slow: pages of 2 and 1
    games, then a third page whose size is held at 1 (half of 1 is 0)."""
    monkeypatch.setattr(rc, "CALIB_PAGE_START", 2, raising=False)
    world = World(card=[game("calibpgQ7_%d" % i) for i in range(3)])
    timer = Timer([2.0] * 5 + [6.0, 6.0, 6.0])                    # anchor, four totals, pages
    tally = walk(rs, world, timer=timer, monkeypatch=monkeypatch)
    assert [b.get("n") for b in selections(world, "card_evidence")] == [2, 1, 1]
    assert tally.domains["card"]["walked"] == 3


# -- step 2: the statement timeout -----------------------------------------------------------------

def test_a_count_run_connects_with_a_ten_second_statement_and_idle_timeout(rs, monkeypatch):
    """The count run's connections carry statement_timeout and
    idle_in_transaction_session_timeout of 10 s, or the seconds left when
    fewer; the factory's own value stays the seconds left of the deadline."""
    seen = []

    class Eng:
        async def dispose(self):
            pass

    def factory(deadline_s, **k):
        seen.append((deadline_s, k.get("extra_settings")))
        return Eng(), (lambda: PageSession(World()))
    monkeypatch.setattr(rc, "calibrate_session_factory", factory)
    for left, ms in ((1200, "10000"), (4, "4000")):
        seen.clear()
        asyncio.run(rc._calibrate_run(rs, 5, rc.time.monotonic() + left - 0.5))
        (deadline_s, extra), = seen
        assert deadline_s == left
        assert extra == {"statement_timeout": ms, "idle_in_transaction_session_timeout": ms}, extra


# -- step 3: the card windows at the card domain's end ---------------------------------------------

def test_the_card_windows_are_built_at_the_card_domains_end_before_the_next_domain(rs):
    """A walk the deadline cuts inside the identity domain has already rebuilt
    and evaluated every card window."""
    items = base.window_items()
    items["identity"] = [("game", (base.id_pair(), base.regs(True)))] * 3
    fetch = base.FakeFetch(items)
    cut_at = len(items["card"]) + 2
    tally = asyncio.run(rc.calibrate_walk(rs, fetch, deadline_at=cut_at, clock=lambda: fetch.now))
    assert tally.cut == "deadline" and fetch.closed == ["card", "identity"]
    assert tally.windows_total == 4 and tally.windows == 4, (tally.windows, tally.windows_total)
    assert base.counts(tally)[base.ID_WIN][0] == 4
    head = rc.calibrate_render(tally)[0]
    assert "card windows evaluated 4 of 4" in head, head


# -- step 6: the report's new line -----------------------------------------------------------------

def test_the_report_states_the_anchor_the_number_of_snapshots_and_the_longest(rs, monkeypatch):
    """Anchor, four totals and four pages (one per domain; the seat domain's
    page is empty): nine transactions; the longest is the 3.5 s page; no
    identifier printed."""
    world = three_domains()
    timer = Timer([0.25, 0.5, 0.5, 0.5, 0.5, 3.5, 0.75, 0.75, 0.75])
    tally = walk(rs, world, timer=timer, monkeypatch=monkeypatch)
    lines = rc.calibrate_render(tally)
    assert lines[1] == "snapshots: anchor 2026-03-08T12:00:00Z, snapshots 9, longest 3.5 s", lines[:3]
    assert sum(1 for s, _b in world.log if s == "BEGIN") == 9
    out = "\n".join(lines)
    for ident in (base.KEY_C, base.KEY_I, base.KEY_B, base.ROOM_C, base.LO, base.HI, base.MATCH_C,
                  "QX7251", "f7a0", "fa0c"):
        assert ident not in out, ident


def test_a_cut_run_prints_the_snapshot_line_as_cut(rs):
    fetch = base.FakeFetch(base.planted_items())
    tally = asyncio.run(rc.calibrate_walk(rs, fetch, deadline_at=2, clock=lambda: fetch.now))
    lines = rc.calibrate_render(tally)
    assert lines[1] == "cut snapshots: anchor unknown, snapshots 0, longest 0.0 s", lines[:3]
