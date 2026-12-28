"""Four players queue for 2v2 (three for 1v2), each with a client of its own,
against PostgreSQL: every one of them is told exactly one room, and it is the
same room for the group.

What runs is the application itself: the join, poll and ready routes, called by
all clients at the same time, each request with its own session and its own
database connection. One process, one event loop, as in production.

  rhythm   the released client: a poll every 3 s from an offset of its own, and
           Ready up to a second after it was told of the match
  at-once  every client polls again as soon as it was answered, so that the
           requests that form a match meet each other in the database

Four and three clients are one group; eight and six are two groups that form
beside each other from one queue.

Wanted in every forming: no answer of 500 (team_queue_poll ends the request
when its own read does not find the three others), one series and one room for
each player, the same room, series and roster for its whole group, one live
seat each, and no queue row left with a series and without a room. An answer of
503 (the queue is busy, ask again) is allowed, as the client asks again; it is
counted.

Every player asks from an address of its own, in every round another one, as
players at home do: a join is on the api's list of 20 requests in 10 seconds
for each address (main._RL_SENSITIVE), and the case runs through that gate as
it is live.

FOUR_POLLERS_ROUNDS is the number of rounds of each case. Needs CF_TEST_PG_DSN,
as test_match_hold_pg does. All ids are invented.
"""

import asyncio
import collections
import contextlib
import itertools
import os
import random
import sys
import time

import httpx
import pytest
from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
import test_match_hold_pg as hold_test  # noqa: E402
import test_match_hold_wiring_pg as wiring  # noqa: E402

ROUNDS = int(os.environ.get("FOUR_POLLERS_ROUNDS", "5"))
POLL_S = 3.0                       # TEAM_QUEUE_POLL_INTERVAL of the released client
GIVE_UP_S = {"rhythm": 60.0, "at-once": 45.0}
BAD_ROUNDS = 3                     # a case ends after so many bad rounds
HOMES = itertools.count(1)         # one address a player and round, none twice in a process

Mode = collections.namedtuple("Mode", "size queue series seats lease")
MODES = {
    "team": Mode(4, "team_queue", "team_series", ("t1a_id", "t1b_id", "t2a_id", "t2b_id"), "team"),
    "ovt": Mode(3, "ovt_queue", "ovt_series", ("solo_id", "duo_a_id", "duo_b_id"), "ovt"),
}


def home():
    n = next(HOMES)
    return "10.%d.%d.%d" % (n >> 16 & 255, n >> 8 & 255, n & 255)


class Client:
    """One player's game: join, poll, Ready, room."""

    def __init__(self, http, mode, pid, steam, pace, rnd, refused):
        self.http, self.mode, self.pid, self.steam = http, mode, str(pid), steam
        self.first = rnd.uniform(0, POLL_S) if pace == "rhythm" else 0.0
        self.every = POLL_S if pace == "rhythm" else 0.01
        self.think = rnd.uniform(0, 1.0) if pace == "rhythm" else 0.0
        self.give_up = GIVE_UP_S[pace]
        self.refused = refused
        self.series, self.rooms, self.answer, self.took = set(), set(), None, None
        self.ready_at = self.room_at = None

    async def ask(self, method, what, **kw):
        """The body of a 200; every other answer is counted and is None, as
        the client leaves it and asks again."""
        r = await self.http.request(method, "/api/v1/%s/queue/%s" % (self.mode, what),
                                    headers={"X-Mod-Version": wiring.VERSION,
                                             "X-Session-Token": "tok:" + self.steam}, **kw)
        if r.status_code == 200:
            return r.json()
        self.refused[(what.split("/")[0], r.status_code, r.text[:90])] += 1
        return None

    async def poll(self):
        body = await self.ask("GET", "poll/" + self.steam) or {}
        if body.get("series_id"):
            self.series.add(body["series_id"])
        if body.get("room_name"):
            self.rooms.add(body["room_name"])
        return body

    async def play(self, go):
        await go.wait()
        t0 = time.monotonic()
        while await self.ask("POST", "join", json={"steam_id": self.steam}) is None:
            if time.monotonic() - t0 > self.give_up:
                return
            await asyncio.sleep(self.every)
        await asyncio.sleep(self.first)
        ready = False
        while time.monotonic() - t0 < self.give_up:
            body = await self.poll()
            if body.get("status") == "ready_join":
                self.answer, self.room_at = body, time.monotonic()
                self.took = self.room_at - t0
                await asyncio.sleep(self.every)
                await self.poll()              # the room stays the same
                return
            if body.get("status") == "matched" and not ready:
                await asyncio.sleep(self.think)
                said = await self.ask("POST", "ready", params={"steam_id": self.steam})
                ready = bool(said) and said.get("status") == "ok"
                self.ready_at = time.monotonic() if ready else None
            await asyncio.sleep(self.every)

    def told(self):
        """(side one, side two) of the answer, as sets of Steam ids."""
        a = self.answer
        if self.mode == "ovt":
            return {a["solo"]["steam_id"]}, {d["steam_id"] for d in a["duo"]}
        mine = {self.steam} | {m["steam_id"] for m in a["teammates"]}
        other = {m["steam_id"] for m in a["opponents"]}
        return (mine, other) if a["team_assigned"] == 1 else (other, mine)


def after_the_last_ready(clients):
    """For each group: seconds from its last Ready to the moment its last
    member knew the room."""
    groups = collections.defaultdict(list)
    for c in clients:
        if c.answer is not None and c.ready_at is not None:
            groups[c.answer["series_id"]].append(c)
    return [max(c.room_at for c in g) - max(c.ready_at for c in g) for g in groups.values()]


async def judge(conn, mode, clients):
    """Everything that is not as wanted after one round, in words."""
    m, bad = MODES[mode], []
    steam = {c.pid: c.steam for c in clients}
    ids = [c.pid for c in clients]
    rows = await conn.fetch("SELECT * FROM %s WHERE %s = ANY($1::uuid[])" % (m.series, m.seats[0]), ids)
    if len(rows) * m.size != len(clients):
        bad.append("%d series for %d players" % (len(rows), len(clients)))
    of = {str(r[s]): r for r in rows for s in m.seats}
    if len(of) != len(rows) * m.size:
        bad.append("a player sits in two series")
    split = 2 if mode == "team" else 1
    for c in clients:
        r = of.get(c.pid)
        if c.answer is None or r is None:
            bad.append("no room for a player in %.0f s (series %s)" % (c.give_up, r and r["status"]))
            continue
        if c.series != {str(r["id"])} or c.rooms != {r["photon_room_id"]}:
            bad.append("told %d series and %d rooms, not its one" % (len(c.series), len(c.rooms)))
        seats = [steam.get(str(r[s])) for s in m.seats]
        if c.told() != (set(seats[:split]), set(seats[split:])):
            bad.append("told another roster than the stored one")
    if len({r["photon_room_id"] for r in rows}) != len(rows) or any(r["status"] != "active" for r in rows):
        bad.append("rooms or states of the series: %s" % [(r["status"], bool(r["photon_room_id"])) for r in rows])
    room = "q.room_name" if mode == "team" else "s.photon_room_id"
    left = await conn.fetch(
        "SELECT q.status, %s AS room FROM %s q LEFT JOIN %s s ON s.id = q.series_id"
        " WHERE q.player_id = ANY($1::uuid[])" % (room, m.queue, m.series), ids)
    if len(left) != len(clients) or any(q["room"] is None for q in left):
        bad.append("queue rows: %s" % collections.Counter((q["status"], q["room"] is not None) for q in left))
    seats = await conn.fetchval(
        "SELECT count(*) FROM queue_leases l WHERE l.mode = $2 AND l.player_id = ANY($1::uuid[])"
        "   AND l.expires_at > clock_timestamp() AND l.group_id = ANY($3::uuid[])",
        ids, m.lease, [r["id"] for r in rows])
    if seats != len(clients):
        bad.append("%d live seats for %d players" % (seats, len(clients)))
    return bad


class Connections:
    """How many database connections were in use at the same moment."""

    def __init__(self, engine):
        self.now = self.most = 0
        event.listen(engine.sync_engine, "checkout", self._out)
        event.listen(engine.sync_engine, "checkin", self._in)

    def _out(self, *_a):
        self.now += 1
        self.most = max(self.most, self.now)

    def _in(self, *_a):
        self.now -= 1


@pytest.mark.parametrize("pace", ["rhythm", "at-once"])
@pytest.mark.parametrize("mode,players", [("team", 4), ("team", 8), ("ovt", 3), ("ovt", 6)])
def test_each_player_is_told_one_room_and_its_group_the_same(monkeypatch, capsys, mode, players, pace):
    cf_pg.require_live_pg()
    monkeypatch.setattr(main, "_check_steam_session", hold_test._fake_session)
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", wiring.SECRET)
    refused, bad, took, waited = collections.Counter(), [], [], []
    size, formed = MODES[mode].size, [0]
    lived, asked, address_of = set(), set(), main._rl_client_address

    def address_at_the_gate(request):
        address = address_of(request)
        asked.add(address)
        return address

    # read where the gate asks for it: its own table forgets an address after a minute
    monkeypatch.setattr(main, "_rl_client_address", address_at_the_gate)

    async def inside():
        async with cf_pg.case("pollers") as (c, sm):
            async def _db():
                async with sm() as s:
                    yield s
            monkeypatch.setitem(main.app.dependency_overrides, database.get_db, _db)
            monkeypatch.setattr(database, "async_session", sm)
            used = Connections(sm.kw["bind"])
            rounds = 0
            for n in range(ROUNDS):
                rnd = random.Random("%s %s %s %s" % (mode, players, pace, n))
                seeded = await hold_test.seed_players(c.conn, players)
                # raise_app_exceptions=False: an error inside a route is the 500 a client gets
                async with contextlib.AsyncExitStack() as open_clients:
                    clients = []
                    for pid, steam in seeded:
                        address = home()
                        lived.add(address)
                        http = await open_clients.enter_async_context(httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=main.app, raise_app_exceptions=False,
                                                          client=(address, 40000)),
                            base_url="http://w", timeout=120))
                        clients.append(Client(http, mode, pid, steam, pace, rnd, refused))
                    go = asyncio.Event()
                    tasks = [asyncio.ensure_future(k.play(go)) for k in clients]
                    go.set()
                    await asyncio.gather(*tasks)
                rounds += 1
                found = await judge(c.conn, mode, clients)
                took.extend(k.took for k in clients if k.took is not None)
                waited.extend(after_the_last_ready(clients))
                formed[0] += len(clients) // size if not found else 0
                if found:
                    bad.append((n, found))
                    if len(bad) >= BAD_ROUNDS:
                        break
                    # what a bad round leaves would sit in the next round's queue
                    await c.conn.execute("DELETE FROM %s" % MODES[mode].queue)
                    await c.conn.execute("DELETE FROM queue_leases")
            return rounds, used.most

    rounds, most = asyncio.run(inside())
    errors = sum(k for (_what, status, _t), k in refused.items() if status != 503)
    with capsys.disabled():
        print("\nFOUR-POLLERS mode=%s players=%d pace=%s rounds=%d tried=%d whole=%d bad_rounds=%d errors=%d "
              "busy_503=%d connections_at_once=%d longest_from_join=%.1fs longest_from_last_ready=%.1fs" % (
                  mode, players, pace, rounds, rounds * players // size, formed[0], len(bad), errors,
                  sum(refused.values()) - errors, most, max(took, default=0.0),
                  max(waited, default=0.0)))
        for key, k in refused.most_common():
            print("FOUR-POLLERS   refused %d times: %s" % (k, key))
    assert errors == 0, ("an answer that is neither 200 nor 503", refused)
    assert bad == [], ("rounds that did not end as wanted", bad[:3])
    assert lived <= asked, ("the gate never saw these players under their own address", lived - asked)
    if pace == "at-once":
        assert most >= size, ("the requests did not meet in the database", most)
