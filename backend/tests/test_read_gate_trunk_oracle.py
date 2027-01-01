"""Verified reads, bar BV-A: with the stage off, every request the released
clients v1.40.3, v1.41.0 and v1.41.1 send answers byte for byte as TRUNK
answers it. The live server's version floor is 1.41.0, so the last two are the
clients that people play with; v1.40.3's list is kept beside them.

The oracle is trunk itself: the lane's merge base with `main` (override with
READ_GATE_ORACLE_BASE) is exported with `git archive` and its app is served
in a separate process beside the lane's, each on its own case schema built by
the same procedure and seeded with the same rows (read_gate_pg_harness.Lane).
The request list is the tag's own, derived and proved exhaustive by
read_gate_1403_requests. A third process runs TRUNK again on a third schema:
the control.

What made trunk's own answers vary run to run is FROZEN identically on all
three sides (round 2 finding M1): the app module's clock (the boards'
`last_updated`) and its `secrets.choice` (the link code), by the runner, at
one instant chosen per test run; and the opponent's last-seen anchor, seeded
at a fixed instant. So every answer the control reproduces is compared
exactly: status, every header, every body byte. Two values still move
(NOISE). One is computed by the DATABASE clock, which no process can freeze:
the h2h card's `profile/last_seen_s`, the whole seconds from the seeded anchor
to the database's now(); on every side it must be an integer inside the window
the request was in flight (the runner's t0..t1 measured from the same anchor).
The other is `rev` of /alerts/active, which starts at the second in which the
process first reads the alerts (see _alerts_revision). A response that varies in
any undeclared path, or a declared value outside its window, is a problem.

No stage row exists in any schema, so the lane runs in `off`.
"""
from __future__ import annotations

import ast
import base64
import inspect
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import datetime, timedelta, timezone

import pytest

import read_gate_1403_requests as Q
import read_gate_1411_requests as R
import read_gate_pg_harness as PG
import read_gate_testkit as K

HERE = os.path.dirname(os.path.abspath(__file__))
WORKTREE = os.path.normpath(os.path.join(HERE, "..", ".."))
RUNNER = os.path.join(HERE, "read_gate_oracle_runner.py")
ME = "76561190000004371"           # synthetic
ME2 = "76561190000004372"          # synthetic
UUID = "00000000-0000-4000-8000-000000000001"
SESSION = "vr-oracle-session-token-0001"
CALLS_AT_TAG = 255                  # the tag never changes
SITES_1410, REQUESTS_1410 = 306, 648     # read_gate_1411_requests, v1.41.0's source: neither does this one
# The opponent's last_seen and presence_seen_at, seeded at this fixed instant,
# so h2h's last_seen_s = floor(database now - ANCHOR).
ANCHOR = datetime(2026, 1, 1, tzinfo=timezone.utc)
SLACK_S = 2                         # same host clock; whole-second floor
BUILD_SLACK_S = 60                  # a build-time stamp is one the database clock took after the
                                    # lane's open() began, minus this much clock drift
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()   # to_char(.., 'Mon') is English
PIN_AT = ANCHOR + timedelta(hours=12)    # the build-time shop stamps land here (see _pin_build_clock)


def _seconds_since_anchor(value, result) -> bool:
    """profile/last_seen_s: an int (not a bool) inside the request's own
    flight window, measured from ANCHOR."""
    if not isinstance(value, int) or isinstance(value, bool):
        return False
    lo = math.floor(result["t0"] - ANCHOR.timestamp()) - SLACK_S
    hi = math.ceil(result["t1"] - ANCHOR.timestamp()) + SLACK_S
    return lo <= value <= hi


def _alerts_revision(value, result) -> bool:
    """rev of /alerts/active: an int (not a bool), and the second in which this
    process first read the alerts: from the start of this replay (result["from"],
    set by _replay) to the moment of the answer. Or 1, and that only in an
    answer with no notice: what main says for an empty table up to the landing
    of 1 January 2027; once main has that landing, the 1 goes out of here."""
    if not isinstance(value, int) or isinstance(value, bool):
        return False
    if value == 1:
        return _decode(result).get("alerts") == []
    return result["from"] <= value <= math.ceil(result["t1"])


# The ONLY fields whose value may differ between two runs of the same tree:
# (method, url prefix, JSON path, validator).
# The released clients read rev as a whole number and compare it with the one of
# the presence ping for "is it another one", never for its size. Each row of this
# table stands for one route and one key.
NOISE = [
    ("GET", "/api/v1/h2h/", "/profile/last_seen_s", _seconds_since_anchor),
    ("GET", "/api/v1/alerts/active", "/rev", _alerts_revision),
]

# Lists whose order among ADJACENT rows sharing a key the trunk never fixed:
# (method, url path, JSON path of the list, run key, tiebreak). Every side's
# list has each run of adjacent rows with an equal run key put in tiebreak
# order before anything is compared; nothing else in the answer moves.
#
# /shop/items ordered by price alone until the lane that added `, id`
# (lesson 1062's file, shop-order-1410): PostgreSQL answers equal prices in
# whatever order its sort leaves the heap's rows. The build alone lays the
# heap out the same every time; _pin_build_clock's UPDATEs then write each
# pinned row's new version wherever its page has room, which depends on what
# pruning had reclaimed, so trunk's own base and control disagreed at
# /items/1 and /items/10 (/items/12 and /13 in another run) from the day the
# pin landed. From that lane on, trunk answers each pool's ties in id order,
# so settling changes nothing on a side unless a joined run (below) is out of
# id order across the pool boundary; the current fixture has none. Only
# ADJACENT runs are settled, and EVERY adjacent run is: the owned achievement
# rows the route appends after the catalogue are settled like the catalogue's,
# and a run is not split where the catalogue ends, because no field of an
# answered row names its pool (the rows carry id, sku, kind, name, price,
# owned, ...; catalogue rows can be owned too). So appended rows whose price
# equals the last catalogue price join the catalogue's run and are sorted with
# it ([5, 9] + [7] at one price becomes [5, 7, 9]); appended rows at another
# price are sorted among themselves and keep their place between the price
# runs around them; a row moved to another price is still a difference.
TIES = [
    ("GET", "/api/v1/shop/items", "/items", "price", "id"),
]

# Answers a landing changes ON PURPOSE, where trunk's answer is deterministic:
# (method, the URL's exact path with the query left out, JSON path, trunk's
# value, the lane's value, reason). The values are the bytes on the wire,
# written out here; the oracle never imports the product's own table. compare()
# accepts a lane answer that differs from trunk's only when the statuses are
# equal, the headers are equal but for a content-length that matches each
# side's own body, the paths that differ are exactly the paths declared here for
# that request, and each holds the row's trunk value on trunk and the row's lane
# value on the lane. intended_closing() names every row that describes nothing:
# each row is USED (trunk old, lane new: before the landing) or SETTLED (both
# hold the lane's value: trunk caught up after the landing). A SETTLED row may
# be removed. A key that trunk's answer does not carry at all has NO_KEY as
# trunk's value; everything else holds for it too. The row names an exact URL,
# so also the requests of it that are refused: an answer without the key on both
# sides says nothing for or against such a row, and a row for which every
# request answers so describes nothing.
NO_KEY = object()                   # no value of a JSON body is this one
INTENDED = [
    ("GET", "/api/v1/queue/poll/" + ME, "/my_ready", NO_KEY, None,
     "The 1v1 queue poll says whether this player is ready, and null where there is no match to be "
     "ready for, as here: the player is in no queue. The lane's tests: test_two_short_1v1.py. The "
     "released clients (v1.40.3 and v1.41.0) read no such key in the 1v1 poll."),
    ("GET", "/api/v1/admin/quarantine", "/detail",
     "Not an admin",
     "This action needs an admin account and a valid admin signature; nothing was changed.",
     "The held-report apply lane answers every refusal of the quarantine surface with one of its "
     "own plain sentences: admin_list_quarantine catches _require_admin's refusal and answers the "
     "same status with the admin sentence. The lane's test that holds the list route's refusal: "
     "test_qapply_pg.py::test_m2_malformed_input_to_each_route_answers_its_table_sentence "
     "(403 with qapply_texts.tsv's admin sentence). The released client (v1.40.3 and v1.41.0, "
     "ApiClient.FetchAdminQuarantine) puts a refused answer's body into AdminQuarantineError and "
     "shows it; no client code at either tag matches the old text."),
    ("GET", "/api/v1/team/queue/count", "/in_lobbies", NO_KEY, 0,
     "The 2v2 count carries, beside the players who search, the players who sit in an open hosted lobby "
     "without a password: none here. The lane's test: test_team_queue_count_pg.py. The released clients "
     "(v1.40.3, v1.41.0 and v1.41.1, ApiClient.UpdateTeamQueueCount) read `searching` alone."),
]

# The row of v1.40.3's replay alone, beside INTENDED's. The replay of the clients from v1.41.0 on asks this route
# with the kind "1" (a value of the running game gets a synthetic one there), both sides refuse that with a 400,
# and a row for which every request answers without the key describes nothing.
INTENDED_1403 = [
    ("GET", "/api/v1/tournaments/current", "/my_noshow_ask", NO_KEY, None,
     "The tournament answer carries the caller's own open question after an unplayed match, and null where "
     "there is none, as here: no tournament stands. The lane's tests: test_tournament_noshow_ask_pg.py. The "
     "released clients (v1.40.3 and v1.41.0) read no such key."),
]

# The rows of the clients from v1.41.0 on, beside INTENDED's: an answer that
# depends on the version which asks. A row that is SETTLED goes out of both
# tables before a landing declares a new row for the same URL: compare() asks
# that the paths which differ are exactly the declared ones. So went
# depends on the version which asks. A row that is SETTLED goes out of both
# tables before a landing declares a new row for the same URL: compare() asks
# that the paths which differ are exactly the declared ones. So went
# /mod-version's rows of the landing of 30 December, and from INTENDED the row
# /reverses_void_pay of the landing before this one on 31 December.
# The list of the open reads is the wire's own, written out: the landing
# before this one added no read to it.
OPEN_GETS = """
    /api/v1/admin/actions /api/v1/admin/admins /api/v1/admin/alerts/list /api/v1/admin/banned-users
    /api/v1/admin/bans/ended /api/v1/admin/bans/links /api/v1/admin/card-evidence /api/v1/admin/cheat-tab/cheats
    /api/v1/admin/cheat-tab/findings /api/v1/admin/cheat-tab/game /api/v1/admin/cheat-tab/overview
    /api/v1/admin/cheat-tab/play /api/v1/admin/cheat-tab/player /api/v1/admin/cheat-tab/players
    /api/v1/admin/combat-evidence /api/v1/admin/cosmetic-frames /api/v1/admin/cosmetic-release-candidates
    /api/v1/admin/cosmetic-submissions /api/v1/admin/flagged-matches /api/v1/admin/i18n/grants/list
    /api/v1/admin/identity-clock-evidence /api/v1/admin/maintenance/status /api/v1/admin/missing-discord-usernames
    /api/v1/admin/moderation-cases /api/v1/admin/modlog /api/v1/admin/operators /api/v1/admin/overview
    /api/v1/admin/pc/trades /api/v1/admin/player-file /api/v1/admin/player-reports
    /api/v1/admin/player-reports/{report_id}/log /api/v1/admin/quarantine /api/v1/admin/quarantine/triage
    /api/v1/admin/quarantine/triage/{mode}/{group_id} /api/v1/admin/read-census /api/v1/admin/recent-series
    /api/v1/admin/seat-evidence /api/v1/alerts/active /api/v1/ban/appeal /api/v1/ban/me /api/v1/broadcast/target
    /api/v1/bug-reports /api/v1/bug-reports/{report_id} /api/v1/bug-reports/{report_id}/log
    /api/v1/chat/moderate/mutes /api/v1/chat/moderate/spam-patterns /api/v1/ffa/queue/poll/{steam_id}
    /api/v1/ffa/readmit/offer /api/v1/health /api/v1/i18n/approved /api/v1/i18n/contributors /api/v1/i18n/grants/mine
    /api/v1/i18n/history /api/v1/i18n/keys /api/v1/i18n/pack/{locale} /api/v1/i18n/progress /api/v1/i18n/proposals
    /api/v1/internal/channel-posts/pending /api/v1/internal/chat/lockdown-state /api/v1/internal/chat/mod-actions
    /api/v1/internal/chat/since /api/v1/internal/evidence-report/game/{code} /api/v1/internal/evidence-report/pair
    /api/v1/internal/evidence-report/player/{steam_id} /api/v1/internal/evidence-report/series/{code}
    /api/v1/internal/janitor-selftest /api/v1/internal/lfp-pings /api/v1/internal/linked-players
    /api/v1/internal/modlog /api/v1/internal/pc/binder /api/v1/internal/pc/binder/{owner_ref}/page/{page}/{locale}.png
    /api/v1/internal/pc/card /api/v1/internal/pc/collection /api/v1/internal/pc/events/pending
    /api/v1/internal/pc/face/back /api/v1/internal/pc/face/preview/{player_ref}/{locale}
    /api/v1/internal/pc/face/print/{print_id}/{locale} /api/v1/internal/pc/lease/{lease_id}
    /api/v1/internal/pc/motion/preview/{player_ref}/{locale}.gif /api/v1/internal/pc/packs
    /api/v1/internal/pc/packs/{pack_id}/strip/{locale}.png /api/v1/internal/pending-dms
    /api/v1/internal/pending-dms/{dm_id}/cancelled /api/v1/internal/quarantine/digest /api/v1/internal/recent-bans
    /api/v1/internal/recent-flags /api/v1/internal/stream-posts/pending /api/v1/internal/tournament-notices
    /api/v1/match/hold/mine /api/v1/mod-version /api/v1/music/ratings/mine /api/v1/ovt/lobby/resolve
    /api/v1/ovt/lobby/state /api/v1/ovt/queue/poll/{steam_id} /api/v1/pc/face/preview /api/v1/pc/packs/result
    /api/v1/presence/ping /api/v1/queue/poll/{steam_id} /api/v1/release-notes/full/{locale}
    /api/v1/release-notes/{locale} /api/v1/releases/recent /api/v1/series/active /api/v1/team/lobby/resolve
    /api/v1/team/lobby/state /api/v1/team/queue/poll/{steam_id} /api/v1/team/series/{series_id}/state
    /api/v1/tournaments/internal/watch /api/v1/tournaments/players/{steam_id}/penalty /translate
""".split()
INTENDED_1410 = [
    ("GET", "/api/v1/mod-version", "/read_gate_open",
     OPEN_GETS, sorted(OPEN_GETS + ["/api/v1/internal/tournaments/noshow-asks/outbox"]),
     "The bot reads the open questions of a match that nobody played (the tournament batch). An internal read "
     "needs the bot's key and no session, so the list of such reads names it; no released client asks for it. "
     "The lane's test: test_client_open_set.py."),
]

# Headers a landing sets ON PURPOSE on an answer that is trunk's in every other
# byte: (method, the URL's exact path with the query left out, the header's name
# as the replay records it, trunk's value or None where trunk sends none, the
# lane's value, reason). compare() accepts a lane answer that differs from
# trunk's deterministic one here only when the statuses and the bodies are equal
# and the headers differ in exactly the headers declared for that request, each
# holding the row's trunk value on trunk and the row's lane value on the lane.
# A row here and a row of INTENDED never combine for one answer.
# intended_headers_closing() holds each row to USED or SETTLED, as
# intended_closing() holds INTENDED's. A SETTLED row may be removed.
INTENDED_HEADERS = [
    ("GET", "/api/v1/team/all-series-paged", "cache-control", None, "no-store, private",
     "The paged 2v2 history answers by a request header (X-Reads-Not-Recorded), so the report "
     "mends tell every cache to keep no answer of it, in every mode of the read gate. The lane's "
     "test: test_history_answer_no_store.py::test_no_cache_keeps_a_page_of_the_2v2_history."),
]


# -- exhaustiveness ----------------------------------------------------------

def test_1403_request_list_is_exhaustive():
    calls, residue = Q.extract(WORKTREE)
    assert residue["unresolved_sites"] == [], residue["unresolved_sites"]
    assert residue["orphan_lines"] == [], residue["orphan_lines"]
    assert residue["unmatched_non_api"] == [], residue["unmatched_non_api"]
    assert residue["constructors"] == {"UnityWebRequest.Get(": 7, "UnityWebRequest.Delete(": 1,
                                       "newUnityWebRequest(": 3}, residue["constructors"]
    assert len(calls) == CALLS_AT_TAG, len(calls)
    sent = set()
    for c in calls:
        assert c["method"] in ("GET", "POST", "PUT", "DELETE"), c
        for url in Q.concrete_urls(c["expr"], ME, ME2, UUID):
            assert url.startswith("/api/v1/") and "{" not in url and " " not in url, (c, url)
            sent.add(url)
    # The calls that glue a whole query to the path keep their path.
    for path, query in Q.WHOLE_QUERY.items():
        assert path + query.replace("{ME}", ME) in sent, path
    # A declared difference names a path that the client really asks for; the
    # replay says the same, behind its three runs.
    paths = {url.split("?")[0] for url in sent}
    assert {row[1] for row in INTENDED + INTENDED_1403 + INTENDED_HEADERS} <= paths


def test_exhaustiveness_controls():
    """(a) an /api/v1 literal no request consumes, and (b) a request whose URL
    resolves to nothing, are each reported."""
    src = Q.tag_sources(WORKTREE)
    lines = list(src["plugin/ApiClient.cs"])
    lines.append("        private static void ZzOrphan() { string zz = $\"{baseUrl}/api/v1/zz-orphan\"; }")
    lines.append("        private static void ZzUnresolved() { Plugin.Instance.StartCoroutine("
                 "GetRequest(zzNowhere, (ok, r) => { })); }")
    _, residue = Q.extract(WORKTREE, dict(src, **{"plugin/ApiClient.cs": lines}))
    assert any("zz-orphan" in o[2] for o in residue["orphan_lines"]), residue["orphan_lines"]
    assert any("zzNowhere" in u[2] for u in residue["unresolved_sites"]), residue["unresolved_sites"]


@pytest.fixture(scope="module")
def harvest():
    return R.Harvest(R.sources(WORKTREE))


def test_1411_request_list_is_exhaustive(harvest):
    assert harvest.residue == {"unresolved": [], "orphans": [], "glued": [], "path_values": [],
                               "constructors": 16, "unused_rows": []}, harvest.residue
    asked = R.request_list(harvest, "1.41.1", ME, ME2, UUID, SESSION)
    assert (len(harvest.calls), len(asked)) == (SITES_1410, REQUESTS_1410), (len(harvest.calls), len(asked))
    for req in asked:
        assert re.fullmatch(r"/api/v1/[^\s{}?]+(\?[^\s{}?]*)?", req["url"]), req
        assert "//" not in req["url"], req
        assert req["headers"].get("X-Mod-Version", "1.41.1") == "1.41.1", req
    paths = {req["url"].split("?")[0] for req in asked}
    assert {row[1] for row in INTENDED + INTENDED_1410 + INTENDED_HEADERS} <= paths
    # Every path that v1.40.3 asked is still asked.
    before = {req["url"].split("?")[0] for req in Q.request_list(WORKTREE, ME, ME2, UUID, SESSION)}
    assert before - paths == set(), before - paths


def _asked(harvest, version):
    """The list without its places in the source and without the version it names."""
    return [dict(req, site=None, headers={k: v for k, v in req["headers"].items() if k != "X-Mod-Version"})
            for req in R.request_list(harvest, version, ME, ME2, UUID, SESSION)]


def test_1411_list_against_its_own_source(harvest):
    """v1.41.0's source with SINCE_1410 gives v1.41.1's own list. A clone
    without the released commit has nothing to compare, as release_commits
    says of the tags."""
    held = subprocess.run(["git", "-C", WORKTREE, "cat-file", "-e", R.RELEASED_1411 + "^{commit}"],
                          capture_output=True).returncode == 0
    if held:
        own = R.Harvest(R.sources(WORKTREE, R.RELEASED_1411))
        assert _asked(own, "1.41.0") == _asked(harvest, "1.41.1")
    assert _asked(harvest, "1.41.0") != _asked(harvest, "1.41.1")
    for path, (old, new) in R.SINCE_1410.items():
        path = path.replace("{UUID}", UUID)
        for version, words in (("1.41.0", old), ("1.41.1", new)):
            hits = [r["url"] for r in _asked(harvest, version) if r["url"].split("?")[0] == path]
            assert hits and all(words in url for url in hits), (version, hits)


def test_1411_exhaustiveness_controls():
    """What each closure is for, on a source of its own."""
    def residue(body):
        return R.Harvest({"ApiClient": "class ApiClient {\n" + body + "\n}"}).residue
    ask = 'private static void Zz(string who, string q) { Run(GetRequest(%s, cb)); }'
    clean = residue(ask % '$"{baseUrl}/api/v1/zz/{Escape(who)}?q={q}"')
    assert not (clean["unresolved"] or clean["orphans"] or clean["glued"]), clean
    assert residue(ask % "zzNowhere")["unresolved"]
    assert residue('const string ZZ = "/api/v1/zz-orphan";')["orphans"]
    assert residue(ask % '$"{baseUrl}/api/v1/zz{q}"')["glued"]
    assert residue(ask % '$"{baseUrl}/api/v1/zz/{word}"')["path_values"]
    # A local's own text is used, not a value by its name.
    local = ('private static void Zz(string sid) { string q = sid != null ? $"?steam_id={Escape(sid)}" : "";'
             ' Run(GetRequest($"{baseUrl}/api/v1/zz{q}", cb)); }')
    h = R.Harvest({"ApiClient": "class ApiClient {\n" + local + "\n}"})
    assert [c["urls"] for c in h.calls] == [["/api/v1/zz?steam_id={ME}"]] and not h.residue["glued"], h.calls


# -- the oracle --------------------------------------------------------------

def _base_sha() -> str:
    pinned = os.environ.get("READ_GATE_ORACLE_BASE", "").strip()
    if pinned:
        return pinned
    return subprocess.run(["git", "-C", WORKTREE, "merge-base", "HEAD", "main"], capture_output=True,
                          text=True, check=True).stdout.strip()


def _export(sha: str, dest: str) -> str:
    blob = subprocess.run(["git", "-C", WORKTREE, "archive", "--format=tar", sha, "backend/api"],
                          capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
        tar.extractall(dest)
    # git does not hold the card fonts; both sides have what this tree has, or
    # their 503 answers name two different things that are missing.
    fonts = os.path.join("backend", "api", "assets", "fonts")
    if os.path.isdir(os.path.join(WORKTREE, fonts)):
        shutil.copytree(os.path.join(WORKTREE, fonts), os.path.join(dest, fonts), dirs_exist_ok=True)
    return dest


def _seed(lane):
    for sid, name in ((ME, "vr-oracle-a"), (ME2, "vr-oracle-b")):
        lane.execute("INSERT INTO players (id, steam_id, display_name, last_seen, presence_seen_at) "
                     "VALUES (gen_random_uuid(), $1, $2, $3, $3) ON CONFLICT DO NOTHING",
                     sid, name, ANCHOR)
    lane.execute("INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at) "
                 "VALUES ($1, $2, true, now(), now() + interval '1 day')", ME, K.sha(SESSION))
    _seed_title_holders(lane)


# Three players who earned one achievement, each first on the board of one ladder
# and wearing its podium title. The titles in the list of the earners come from
# the podium read (main._podium_maps_for), which has no request of its own: for
# this list alone the replay would else compare two answers without a title.
EARNERS_URL = "/api/v1/achievements/untouchable/earners"
HOLDERS = [("76561190000004373", "vr-oracle-c", "title_podium", "1v1 1st Place"),
           ("76561190000004374", "vr-oracle-d", "title_podium_2v2", "2v2 1st Place"),
           ("76561190000004375", "vr-oracle-e", "title_podium_ffa", "FFA 1st Place")]


def _seed_title_holders(lane):
    """The same ids and instants on every side. Seen ten days ago: a podium takes
    no player who was away for long, and no answer may name a day of the build.
    The titles are migrations 123's and 216's rows: the build replays tables, not rows."""
    seen = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=10)
    ids = [f"00000000-0000-4000-8000-0000000000a{n}" for n in range(1, 4)]
    for n, (pid, (sid, name, sku, title)) in enumerate(zip(ids, HOLDERS)):
        lane.execute("INSERT INTO shop_items (sku, kind, name, description, price, rarity, rotation_pool, preview_color) "
                     "SELECT $1::varchar, 'title', $2::varchar, 'Held by the top 3', 0, 'legendary', 'achievement', '#FFD700' "
                     "WHERE NOT EXISTS (SELECT 1 FROM shop_items WHERE sku = $1::varchar)", sku, title.split()[0] + " Podium")
        lane.execute("INSERT INTO players (id, steam_id, display_name, last_seen, presence_seen_at, active_title_id) "
                     "SELECT $1::uuid, $2, $3, $4, $4, id FROM shop_items WHERE sku = $5", pid, sid, name, seen, sku)
        lane.execute("INSERT INTO player_items (player_id, item_id, purchased_at, purchase_price) "
                     "SELECT $1::uuid, id, $2, 0 FROM shop_items WHERE sku = $3", pid, ANCHOR, sku)
        lane.execute("INSERT INTO player_achievements (player_id, achievement_key, unlocked_at) "
                     "VALUES ($1::uuid, 'untouchable', $2)", pid, ANCHOR + timedelta(hours=n))
    for table, pid, count in (("glicko_ratings", ids[0], "games_in_period"),
                              ("glicko_ratings_2v2", ids[1], "completed_series"),
                              ("glicko_ratings_ffa", ids[2], "games_played")):
        lane.execute(f"INSERT INTO {table} (player_id, rating, rating_deviation, volatility, {count}, "
                     "last_calculated, updated_at) VALUES ($1::uuid, 1800, 60, 0.06, 1, $2, $2)", pid, ANCHOR)
    lane.execute("INSERT INTO ranked_series (id, player1_id, player2_id, status, winner_id, p1_series_wins, "
                 "p2_series_wins, live_p1_points, live_p2_points, is_tournament, is_private, created_at, completed_at) "
                 "VALUES ('00000000-0000-4000-8000-0000000000b1', $1::uuid, $2::uuid, 'completed', $1::uuid, 2, 0, 0, 0, "
                 "false, false, $3, $3)", ids[0], ids[1], ANCHOR)


def earners_shown(requests, base, lane):
    """Each request for the earners with both statuses and both sides' titles."""
    def titles(r):
        doc = _decode(r)
        return [e.get("title") for e in doc.get("earners", [])] if isinstance(doc, dict) else None
    return [(q["method"], q["url"], q["session"], b["status"], l["status"], titles(b), titles(l))
            for q, b, l in zip(requests, base, lane) if q["url"] == EARNERS_URL]


def _pin_build_clock(lane, built_after):
    """Move every shop item stamp the build took from the database clock onto
    one fixed day, keeping the stamps distinct and in their build order.

    Migration 148's trigger stamps released_at = NOW() on each item a release
    migration flips catalog-ready, and created_at defaults to the same clock;
    /shop/items answers released_iso and /shop/newest answers added and
    date_iso as DATES of those stamps. Two sides built on different UTC days
    therefore answer different dates (lesson 1062: red on every run straddling
    00:00Z), and a same-day run cannot see it. One shift per lane puts the
    earliest build stamp at PIN_AT and the rest minutes after it, so every
    side answers the same dates whatever day built it, and /shop/newest keeps
    its order (it sorts by the stamp; a collapse to one instant would leave the
    order among ties to the heap). PIN_AT is noon UTC on ANCHOR's day: Python
    dates it in UTC and to_char dates it in the session's zone (Pacific on
    this seat), and noon is the same calendar day in every zone within eleven
    hours of UTC."""
    since = built_after - timedelta(seconds=BUILD_SLACK_S)
    window = "released_at >= $1 OR created_at >= $1"
    before = lane.fetch("SELECT id, released_at, created_at FROM shop_items WHERE " + window + " ORDER BY id", since)
    # The negative control: the build DOES stamp the clock. If this ever reads
    # empty the trigger or the default changed and this pin is dead code to remove.
    assert before, "no shop item carries a build-time stamp; the pin is dead"
    stamps = [v for r in before for v in (r["released_at"], r["created_at"]) if v is not None and v >= since]
    assert max(stamps) - min(stamps) < timedelta(hours=1), (min(stamps), max(stamps))   # one build, one day
    shift = PIN_AT - min(stamps)
    expect = {r["id"]: tuple(v + shift if v is not None and v >= since else v
                             for v in (r["released_at"], r["created_at"])) for r in before}
    # The target instants are computed here and written as values: `stamp + $2`
    # with an interval that carries days is calendar arithmetic in the
    # session's time zone, and the first run of this pin came back one hour off
    # across the DST change between October and January (local-refined-run3).
    for sid, (released_at, created_at) in expect.items():
        lane.execute("UPDATE shop_items SET released_at = $2, created_at = $3 WHERE id = $1",
                     sid, released_at, created_at)
    after = lane.fetch("SELECT id, released_at, created_at FROM shop_items WHERE id = ANY($1) ORDER BY id",
                       list(expect))
    assert {r["id"]: (r["released_at"], r["created_at"]) for r in after} == expect
    assert lane.fetch("SELECT count(*) FROM shop_items WHERE " + window, since)[0][0] == 0
    return len(before)


def _run(tree, lane, req_path, out_path, freeze):
    env = dict(os.environ, API_SECRET_KEY=K.INTERNAL_KEY, PYTHONDONTWRITEBYTECODE="1")
    env.pop("SCR_REPLICA_MODE", None)
    proc = subprocess.run([sys.executable, RUNNER, tree, PG.DSN, lane.schema, req_path, out_path,
                           str(freeze)], capture_output=True, text=True, env=env, timeout=3600)
    assert proc.returncode == 0, (proc.stdout[-2000:], proc.stderr[-4000:])
    return json.load(open(out_path, encoding="utf-8"))


def _decode(r):
    raw = base64.b64decode(r["body"])
    try:
        return json.loads(raw)
    except Exception:
        return raw


def _answer(r):
    """What a client receives: status, every header, every body byte."""
    return r["status"], sorted(map(tuple, r["headers"])), r["body"]


def _encode(doc) -> bytes:
    """The bytes the api's JSONResponse renders for doc."""
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=None,
                      separators=(",", ":")).encode("utf-8")


def _settle(req, r):
    """r with every TIES list's runs of adjacent equal-key rows in tiebreak
    order. An answer that does not round-trip through _encode byte for byte,
    or whose list is not rows that all carry both keys, is returned as it is:
    it is then compared raw, so a tie the settling cannot reach still counts."""
    path = req["url"].split("?")[0]
    ties = [(lst, key, tie) for method, url, lst, key, tie in TIES
            if req["method"] == method and path == url]
    if not ties:
        return r
    raw = base64.b64decode(r["body"])
    doc = _decode(r)
    if isinstance(doc, bytes) or _encode(doc) != raw:
        return r
    for lst, key, tie in ties:
        try:
            rows = _at(doc, lst)
        except (KeyError, IndexError, ValueError, TypeError):
            continue
        if not isinstance(rows, list) or not all(isinstance(x, dict) and key in x and tie in x for x in rows):
            continue
        i = 0
        while i < len(rows):
            j = i
            while j + 1 < len(rows) and rows[j + 1][key] == rows[i][key]:
                j += 1
            rows[i:j + 1] = sorted(rows[i:j + 1], key=lambda x: x[tie])
            i = j + 1
    body = _encode(doc)
    assert len(body) == len(raw)       # a permutation; the content-length still holds
    return dict(r, body=base64.b64encode(body).decode())


def _declared(req):
    return [(path, check) for method, prefix, path, check in NOISE
            if req["method"] == method and req["url"].startswith(prefix)]


def _carries_declared(req, result) -> bool:
    """True when this answer holds a value NOISE declares for its request: it
    is then judged field by field even if two runs happened to agree."""
    doc = _decode(result)
    for path, _check in _declared(req):
        try:
            _at(doc, path)
            return True
        except (KeyError, IndexError, ValueError, TypeError):
            pass
    return False


def _at(doc, path):
    for part in path.strip("/").split("/"):
        if isinstance(doc, list):
            doc = doc[int(part)]
        elif isinstance(doc, dict):
            doc = doc[part]
        else:
            raise KeyError(path)
    return doc


def _at_or_no_key(doc, path):
    """_at, but NO_KEY where only the path's last key is missing from its object."""
    parent, _, key = path.strip("/").rpartition("/")
    holder = _at(doc, parent) if parent else doc
    return NO_KEY if isinstance(holder, dict) and key not in holder else _at(doc, path)


def _paths(a, b, prefix=""):
    """JSON paths where a and b differ, a key that only one of them has included."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = set()
        for k in a.keys() | b.keys():
            here = prefix + "/" + str(k)
            out |= _paths(a[k], b[k], here) if k in a and k in b else {here}
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        out = set()
        for i, (x, y) in enumerate(zip(a, b)):
            out |= _paths(x, y, prefix + "/" + str(i))
        return out
    return set() if a == b else {prefix or "/"}


def _leaves(doc, prefix=""):
    """Every scalar in a decoded body, as (JSON path, value) in _paths' syntax."""
    if isinstance(doc, dict):
        for k, v in doc.items():
            yield from _leaves(v, prefix + "/" + str(k))
    elif isinstance(doc, list):
        for i, v in enumerate(doc):
            yield from _leaves(v, prefix + "/" + str(i))
    else:
        yield prefix or "/", doc


def _build_days(start, end):
    """Every UTC day the build window touched, first to last."""
    days, day = [], start.date()
    while day <= end.date():
        days.append(day)
        day += timedelta(days=1)
    return days


def _date_forms(day):
    """The two date-only spellings the api emits: ISO, and to_char 'Mon FMDD'."""
    return day.isoformat(), MONTHS[day.month - 1] + " " + str(day.day)


def build_day_leaks(requests, results, days):
    """Every date-only value in an answer that names a day of this run's build
    window, outside the paths NOISE declares. Every such value seen so far was
    a database-clock stamp truncated to a date, which two sides built on
    different UTC days answer differently and a same-day run cannot see vary
    (lesson 1062); a literal that happens to equal a build day is reported
    too, and either way the answer must not depend on the build day.
    Returns (site, method, url, session, path, value) per leak."""
    forms = {form for day in days for form in _date_forms(day)}
    leaks = []
    for req, r in zip(requests, results):
        declared = dict(_declared(req))
        doc = _decode(r)
        if isinstance(doc, bytes):
            continue
        for path, value in _leaves(doc):
            if isinstance(value, str) and value in forms and path not in declared:
                leaks.append((req["site"], req["method"], req["url"], req["session"], path, value))
    return leaks


def _same(value, want) -> bool:
    """value is want, of the same JSON type (1 is not True, 1 is not 1.0)."""
    return type(value) is type(want) and value == want


def _intended_rows(req):
    """The INTENDED rows of this request: its method and its URL's exact path."""
    path = req["url"].split("?")[0]
    return [row for row in INTENDED if row[0] == req["method"] and row[1] == path]


def _content_length_holds(x) -> bool:
    """Exactly one content-length, and it is the length of this side's own body."""
    lengths = [v for k, v in x["headers"] if k == "content-length"]
    return len(lengths) == 1 and lengths[0] == str(len(base64.b64decode(x["body"])))


def _intended(req, b, l) -> int:
    """The number of (request, path) pairs INTENDED accepts for a lane answer l
    that differs from trunk's deterministic answer b, or 0 when it accepts
    none: every condition must hold (see INTENDED)."""
    if b["status"] != l["status"]:
        return 0
    if (sorted((k, v) for k, v in b["headers"] if k != "content-length")
            != sorted((k, v) for k, v in l["headers"] if k != "content-length")):
        return 0
    if not (_content_length_holds(b) and _content_length_holds(l)):
        return 0
    rows = _intended_rows(req)
    declared = {row[2] for row in rows}
    db, dl = _decode(b), _decode(l)
    if not declared or isinstance(db, bytes) or isinstance(dl, bytes):
        return 0
    if _paths(db, dl) != declared:
        return 0
    for _method, _url, path, old, new, _reason in rows:
        try:
            if not (_same(_at_or_no_key(db, path), old) and _same(_at_or_no_key(dl, path), new)):
                return 0
        except (KeyError, IndexError, ValueError, TypeError):
            return 0
    return len(declared)


def intended_closing(requests, base, lane):
    """Every INTENDED row that describes nothing, by name: a row must name at
    least one request of the list, and over the requests it names it must be
    USED (trunk holds the old value and the lane the new one) or SETTLED (both
    hold the lane's value), the same state at every one of them. For a row with
    NO_KEY, and for a row of INTENDED_1410 (a request that names no version gets
    no such key), the requests whose answers lack the key on both sides are left out."""
    problems = []
    for row in INTENDED:
        method, url, path, old, new, _reason = row
        states = set()
        for req, b, l in zip(requests, base, lane):
            if (req["method"], req["url"].split("?")[0]) != (method, url):
                continue
            try:
                vb, vl = (_at_or_no_key(_decode(_settle(req, x)), path) for x in (b, l))
            except (KeyError, IndexError, ValueError, TypeError):
                states.add("neither")
                continue
            if (old is NO_KEY or row in INTENDED_1410) and vb is NO_KEY and vl is NO_KEY:
                states.add("no key")
            elif _same(vb, old) and _same(vl, new):
                states.add("used")
            elif _same(vb, new) and _same(vl, new):
                states.add("settled")
            else:
                states.add("neither")
        if not states:
            problems.append(("INTENDED row names no request of the list", method, url, path))
        elif states - {"no key"} not in ({"used"}, {"settled"}):
            problems.append(("INTENDED row is neither USED nor SETTLED", method, url, path, sorted(states)))
    return problems


def _header(x, name):
    """The value x's headers give for name: None where they give none, and the
    list of the values where they give more than one."""
    got = [v for k, v in x["headers"] if k == name]
    return got[0] if len(got) == 1 else (got or None)


def _intended_headers(req, b, l) -> int:
    """The number of (request, header) pairs INTENDED_HEADERS accepts for a lane
    answer l that differs from trunk's deterministic answer b, or 0 when it
    accepts none: every condition must hold (see INTENDED_HEADERS)."""
    if b["status"] != l["status"] or b["body"] != l["body"]:
        return 0
    path = req["url"].split("?")[0]
    rows = [row for row in INTENDED_HEADERS if row[0] == req["method"] and row[1] == path]
    declared = {row[2] for row in rows}

    def rest(x):
        return sorted((k, v) for k, v in x["headers"] if k not in declared)
    if not rows or rest(b) != rest(l):
        return 0
    if not all(_header(b, name) == old and _header(l, name) == new for _m, _u, name, old, new, _r in rows):
        return 0
    return len(rows)


def intended_headers_closing(requests, base, lane):
    """Every INTENDED_HEADERS row that describes nothing, by name: the same rule
    as intended_closing, over the header's value instead of a path's."""
    problems = []
    for method, url, name, old, new, _reason in INTENDED_HEADERS:
        states = set()
        for req, b, l in zip(requests, base, lane):
            if (req["method"], req["url"].split("?")[0]) != (method, url):
                continue
            vb, vl = _header(b, name), _header(l, name)
            states.add("used" if (vb, vl) == (old, new) else "settled" if vb == vl == new else "neither")
        if not states:
            problems.append(("INTENDED_HEADERS row names no request of the list", method, url, name))
        elif states not in ({"used"}, {"settled"}):
            problems.append(("INTENDED_HEADERS row is neither USED nor SETTLED", method, url, name, sorted(states)))
    return problems


def compare(requests, base, lane, ctl):
    """Every disagreement of the lane with trunk, judged against the frozen
    replay. Returns (problems, counts).

    An answer the control reproduces exactly is DETERMINISTIC: the lane must
    equal it exactly, or differ from it only as INTENDED or INTENDED_HEADERS
    declares for that request (_intended, _intended_headers; counts["intended"]
    is the number of (request, path) and (request, header) pairs accepted so).
    Otherwise every path where any two of the three bodies
    differ must be a path NOISE declares for this request, every declared
    value present on any side must pass its validator, the statuses must be
    equal, and the headers equal except a content-length that matches its own
    body. A trunk variation NOISE does not declare is itself a problem: the
    oracle then cannot compare that answer, and says so. Every side is
    settled first (_settle: the TIES lists' equal-key runs in tiebreak order)."""
    problems, counts = [], {"deterministic": 0, "varying": 0, "validated": 0, "intended": 0}
    for req, b, l, c in zip(requests, base, lane, ctl):
        b, l, c = (_settle(req, x) for x in (b, l, c))
        where = (req["site"], req["method"], req["url"], req["session"])
        if _answer(b) == _answer(c) and not _carries_declared(req, b):
            counts["deterministic"] += 1
            if _answer(l) != _answer(b):
                accepted = _intended(req, b, l) or _intended_headers(req, b, l)
                if accepted:
                    counts["intended"] += accepted
                    continue
                problems.append(where + ("differs from a deterministic trunk answer",
                                         b["status"], l["status"],
                                         sorted(set(map(tuple, l["headers"])) ^ set(map(tuple, b["headers"]))),
                                         sorted(_paths(_decode(b), _decode(l)))[:10]))
            continue
        counts["varying"] += 1
        declared = dict(_declared(req))
        db, dl, dc = (_decode(x) for x in (b, l, c))
        moved = _paths(db, dc) | _paths(db, dl)
        undeclared = sorted(p for p in moved if p not in declared)
        if undeclared:
            problems.append(where + ("varies in a path NOISE does not declare", undeclared[:10]))
        if not b["status"] == c["status"] == l["status"]:
            problems.append(where + ("status varies", b["status"], c["status"], l["status"]))

        def _hdrs(x):
            return sorted((k, v) for k, v in x["headers"] if k != "content-length")
        if not _hdrs(b) == _hdrs(c) == _hdrs(l):
            problems.append(where + ("headers vary",))
        for x in (b, l, c):
            for k, v in x["headers"]:
                if k == "content-length" and int(v) != len(base64.b64decode(x["body"])):
                    problems.append(where + ("content-length does not match its body",))
        for side, x, doc in (("base", b, db), ("lane", l, dl), ("control", c, dc)):
            for path, check in declared.items():
                try:
                    value = _at(doc, path)
                except (KeyError, IndexError, ValueError, TypeError):
                    if path in moved:
                        problems.append(where + ("declared path missing on " + side, path))
                    continue
                counts["validated"] += 1
                if not check(value, x):
                    problems.append(where + ("declared value fails its check on " + side, path, value))
    return problems, counts


# Requests that both sides answer 404 because the thing they name does not
# exist here: (method, the path as a pattern, which clients ask it, reason).
# Any other pair of 404 answers is a problem: it says that the list asked for a
# path that no route has, and compared nothing. The router's own answer
# ({"detail": "Not Found"}) is never accepted.
OLD, NEW = ("1.40.3",), ("1.41.0", "1.41.1")
NOT_FOUND = [
    ("POST", r"/api/v1/team/series/[^/]+/report-dc", OLD + NEW, "no 2v2 series of that id"),
    ("POST", r"/api/v1/team/series/[^/]+/spawn-confirm", OLD + NEW, "no 2v2 series of that id"),
    ("GET", r"/api/v1/team/series/[^/]+/state", OLD + NEW, "no 2v2 series of that id"),
    ("GET", r"/api/v1/team/series/[^/]+/status", NEW, "no 2v2 series of that id"),
    ("GET", r"/api/v1/pc-face/[^/]+/[^/]+/[^/]+/[^/]+\.png", NEW, "no card of that id"),
    ("GET", r"/api/v1/pc-face/motion/[^/]+/[^/]+/[^/]+/[^/]+\.png", NEW, "no card of that id"),
    ("GET", r"/api/v1/match/hold/[^/]+/state", NEW, "no hold of that id"),
    ("GET", r"/api/v1/match/hold/by-room", NEW, "no hold of that room and game"),
]
# For a thing that exists the live server answers each of them 200: the replay
# holds their refusal equal and says nothing about that answer. The same goes
# for the requests that both sides answer 503 by this setup: no key for the
# signatures is set (HMAC not configured), and no card colours are loaded, so
# /pc/face/preview and /pc-face/motion?ids= are asked here and not covered.


def not_found(requests, base, lane, client):
    problems, used = [], set()
    rows = [row for row in NOT_FOUND if client in row[2]]
    for req, b, l in zip(requests, base, lane):
        if not b["status"] == l["status"] == 404:
            continue
        path = req["url"].split("?")[0]
        row = next((r for r in rows if r[0] == req["method"] and re.fullmatch(r[1], path)), None)
        if row is None or _decode(l) == {"detail": "Not Found"}:
            problems.append((req["site"], req["method"], req["url"], req["session"],
                             "404 on both sides", str(_decode(l))[:120]))
        else:
            used.add(row)
    return problems + [("NOT_FOUND row names no 404 answer of " + client, *row[:2]) for row in rows if row not in used]


@pytest.fixture(scope="module")
def three_lanes():
    PG.require_live_pg()
    lanes = []
    try:
        built_from = datetime.now(timezone.utc)
        for prefix in ("rg_oracle_base", "rg_oracle_lane", "rg_oracle_ctl"):
            built_after = datetime.now(timezone.utc)
            lane = PG.Lane(prefix).open()
            lanes.append(lane)
            _seed(lane)
            _pin_build_clock(lane, built_after)
        yield lanes, built_from
    finally:
        for lane in lanes:
            lane.close()


def test_1403_replay_matches_trunk_oracle(three_lanes, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "INTENDED", INTENDED + INTENDED_1403)
    _replay(three_lanes, tmp_path, capsys, "1.40.3", CALLS_AT_TAG,
            Q.request_list(WORKTREE, ME, ME2, UUID, SESSION))


@pytest.mark.parametrize("version", R.VERSIONS)
def test_1411_replay_matches_trunk_oracle(three_lanes, harvest, tmp_path, capsys, monkeypatch, version):
    monkeypatch.setattr(sys.modules[__name__], "INTENDED", INTENDED + INTENDED_1410)
    _replay(three_lanes, tmp_path, capsys, version, SITES_1410,
            R.request_list(harvest, version, ME, ME2, UUID, SESSION))


def _replay(three_lanes, tmp_path, capsys, client, calls, requests):
    (base_lane, lane_lane, ctl_lane), built_from = three_lanes
    sha = _base_sha()
    trunk = _export(sha, str(tmp_path / "trunk"))
    req_path = tmp_path / "requests.json"
    req_path.write_text(json.dumps(requests), encoding="utf-8")
    freeze = int(time.time())          # one instant for all three sides
    base = _run(trunk, base_lane, str(req_path), str(tmp_path / "base.json"), freeze)
    lane = _run(WORKTREE, lane_lane, str(req_path), str(tmp_path / "lane.json"), freeze)
    ctl = _run(trunk, ctl_lane, str(req_path), str(tmp_path / "ctl.json"), freeze)
    assert os.path.normcase(os.path.abspath(trunk)) in base["main"], base["main"]
    assert os.path.normcase(os.path.abspath(WORKTREE)) in lane["main"], lane["main"]
    assert len(base["results"]) == len(lane["results"]) == len(ctl["results"]) == len(requests)
    for r in base["results"] + lane["results"] + ctl["results"]:
        r["from"] = freeze             # the replay's own start (_alerts_revision)
    problems, counts = compare(requests, base["results"], lane["results"], ctl["results"])
    # Every INTENDED row is USED or SETTLED over the requests it names (see INTENDED).
    problems += intended_closing(requests, base["results"], lane["results"])
    problems += intended_headers_closing(requests, base["results"], lane["results"])
    problems += not_found(requests, base["results"], lane["results"], client)
    statuses = {}
    for r in base["results"]:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    with capsys.disabled():
        print(f"\n[bv-a oracle] client {client} base {sha[:8]} requests {len(requests)} "
              f"(calls {calls}) frozen at {freeze} deterministic {counts['deterministic']} "
              f"varying {counts['varying']} validated {counts['validated']} intended {counts['intended']} "
              f"trunk statuses {sorted(statuses.items())} problems {len(problems)}")
        for q, b, c in zip(requests, base["results"], ctl["results"]):
            b, c = _settle(q, b), _settle(q, c)
            if _answer(b) != _answer(c):
                print("[bv-a varying on trunk]", q["method"], q["url"], "session" if q["session"] else "",
                      sorted(_paths(_decode(b), _decode(c)))[:6])
        for p in problems[:40]:
            print("[bv-a problem]", p)
        shown = earners_shown(requests, base["results"], lane["results"])
        for row in shown:
            print("[bv-a earners] client", client, *row)
    assert not problems
    want = [title for *_, title in HOLDERS]
    assert [row[2:] for row in shown] == [(s, 200, 200, want, want) for s in (False, True)], shown
    # No answer names a day of the build window as a date-only value (see
    # build_day_leaks): _pin_build_clock is what keeps this empty, and this is
    # what notices the next build-time stamp a response starts to carry.
    # One day wider on each side: to_char renders in the session's zone, so a
    # build-time stamp can date as the day before or after the UTC build day.
    days = _build_days(built_from - timedelta(days=1), datetime.now(timezone.utc) + timedelta(days=1))
    leaks = [(side,) + leak for side, out in (("base", base), ("lane", lane), ("control", ctl))
             for leak in build_day_leaks(requests, out["results"], days)]
    with capsys.disabled():
        for leak in leaks[:40]:
            print("[bv-a build-day leak]", leak)
    assert not leaks, leaks[:10]
    # Every declared noisy value was seen and validated on all three sides,
    # and nothing else varied: the freeze took the boards and the link code
    # out of the varying set.
    assert counts["varying"] >= 1 and counts["validated"] == 3 * counts["varying"], counts
    # The freeze reached every side: each board's last_updated IS the instant.
    boards = [i for i, q in enumerate(requests) if q["method"] == "GET"
              and q["url"].split("?")[0] in ("/api/v1/team/leaderboard", "/api/v1/ovt/leaderboard",
                                             "/api/v1/ffa/leaderboard")
              and base["results"][i]["status"] == 200]
    assert len(boards) >= 6, boards
    for i in boards:
        for side in (base, lane, ctl):
            stamp = _decode(side["results"][i])["last_updated"]
            assert datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() == freeze, stamp
    # the replay reached the app: the version check and the boot probe answered 200
    mv = [(q, r) for q, r in zip(requests, lane["results"]) if q["url"] == "/api/v1/mod-version"]
    assert mv and all(r["status"] == 200 for _q, r in mv)
    # The gate's two words answer a request that names 1.41.0 or later, and no other.
    told = []
    for q, r in mv:
        named, body = q["headers"].get("X-Mod-Version"), _decode(r)
        told.append(bool(named) and tuple(int(p) for p in named.split(".")) >= (1, 41, 0))
        assert ("read_gate" in body, "read_gate_open" in body) == (told[-1], told[-1]), (named, body)
    assert any(told) == (client != "1.40.3"), (client, told)


def _r(body: bytes, t0=0.0, t1=0.0, status=200):
    return {"status": status, "headers": [["content-length", str(len(body))],
                                          ["content-type", "application/json"]],
            "body": base64.b64encode(body).decode(), "t0": t0, "t1": t1}


def test_compare_control():
    """The comparator reports a one-byte change to a deterministic answer, a
    variation in any path NOISE does not declare (on trunk's own runs too),
    and a declared value outside its check; it accepts a declared value
    inside it."""
    req = [{"site": "s", "method": "GET", "url": "/u", "session": False}]
    one, t6 = _r(b'{"a": 1, "t": 5}'), _r(b'{"a": 1, "t": 6}')
    # deterministic: base == ctl; a lane change is reported
    assert compare(req, [one], [t6], [one])[0]
    assert not compare(req, [one], [one], [one])[0]
    # trunk itself varies in an undeclared path: reported, even if the lane agrees
    assert compare(req, [one], [one], [t6])[0]
    # the declared h2h field: valid inside the request's window, invalid outside
    h2h = [{"site": "s", "method": "GET", "url": "/api/v1/h2h/1/2", "session": True}]
    at = ANCHOR.timestamp() + 1000.0

    def card(v, t=at, extra=b""):
        return _r(b'{"line": 3, "profile": {"last_seen_s": ' + str(v).encode() + b'}' + extra + b'}',
                  t0=t, t1=t + 0.5)
    base, ctl = card(1000), card(1060, t=at + 60)
    assert not compare(h2h, [base], [card(1030, t=at + 30)], [ctl])[0]
    assert compare(h2h, [base], [card(1090, t=at + 30)], [ctl])[0]          # outside its window
    assert compare(h2h, [base], [card('"1030"', t=at + 30)], [ctl])[0]      # not an int
    assert compare(h2h, [base], [card("true", t=at + 30)], [ctl])[0]        # a bool is not a count
    # the declared field equal on base and control is STILL checked
    assert compare(h2h, [card(1000)], [card(5, t=at)], [card(1000)])[0]
    # a declared field never excuses another path
    other = _r(b'{"line": 4, "profile": {"last_seen_s": 1030}}', t0=at + 30, t1=at + 30.5)
    assert compare(h2h, [base], [other], [ctl])[0]
    # and a content-length that does not match its body is reported
    bad_len = dict(card(1030, t=at + 30), headers=[["content-length", "1"],
                                                   ["content-type", "application/json"]])
    assert compare(h2h, [base], [bad_len], [ctl])[0]

    # the alerts' revision: main's 1 and a second of this replay, each on its own side; nothing else, and no other path
    act = [{"site": "s", "method": "GET", "url": "/api/v1/alerts/active", "session": False}]

    def alerts(rev, more=b"[]", t=at):
        return dict(_r(b'{"rev":' + str(rev).encode() + b',"alerts":' + more + b'}', t0=t, t1=t + 0.5), **{"from": int(at) - 20})
    was, now, note = alerts(1), alerts(int(at)), b'[{"id":1}]'
    assert not compare(act, [was], [now], [was])[0]
    assert not compare(act, [now], [alerts(int(at) + 9, t=at + 9)], [alerts(int(at) + 5, t=at + 5)])[0]
    assert not compare(act, [now], [alerts(int(at) - 20)], [now])[0]               # the first second of the replay
    for wrong in (0, 2, int(at) - 21, int(at) + 2, '"1"', "true", "null"):
        assert compare(act, [was], [alerts(wrong)], [was])[0], wrong
    assert compare(act, [was], [alerts(int(at), note)], [was])[0]
    # 1 only where there is no notice: with one, every side that says 1 is a problem, and all three saying it too
    assert not compare(act, [alerts(int(at), note)], [alerts(int(at), note)], [alerts(int(at), note)])[0]
    assert compare(act, [alerts(1, note)], [alerts(int(at), note)], [alerts(1, note)])[0]
    assert compare(act, [alerts(1, note)], [alerts(1, note)], [alerts(1, note)])[0]
    # one route and one key: the same number under another key of it, and `rev` of another route, are held exactly
    other = _r(b'{"rev":1,"alerts":[],"n":1}'), _r(b'{"rev":1,"alerts":[],"n":2}')
    assert compare(act, [dict(other[0], **{"from": 0})], [dict(other[1], **{"from": 0})], [dict(other[0], **{"from": 0})])[0]
    elsewhere = [{"site": "s", "method": "GET", "url": "/api/v1/alerts/list", "session": False}]
    assert compare(elsewhere, [was], [now], [was])[0]
    assert [row[:3] for row in NOISE] == [("GET", "/api/v1/h2h/", "/profile/last_seen_s"),
                                          ("GET", "/api/v1/alerts/active", "/rev")]


def _shop(*rows):
    """A /shop/items body in the api's own encoding: rows are (id, price)."""
    return _r(_encode({"items": [{"id": i, "sku": "s%d" % i, "price": p} for i, p in rows]}))


def test_settle_control(monkeypatch):
    """TIES settles trunk's equal-price order and nothing else: base and
    control that disagree only inside a run of adjacent equal prices compare
    equal, and so does a lane in id order; a row moved to another price, a
    changed row inside a run, a merge of two NON-adjacent equal-price runs, a
    body the settling cannot round-trip and another url are all still
    reported. With TIES empty the tie disagreement is reported again, so the
    declaration is what accepts it."""
    shop = [{"site": "s", "method": "GET", "url": "/api/v1/shop/items?steam_id=1", "session": True}]
    base = _shop((3, 100), (1, 100), (2, 100), (7, 200), (5, 300))
    ctl = _shop((2, 100), (3, 100), (1, 100), (7, 200), (5, 300))
    lane = _shop((1, 100), (2, 100), (3, 100), (7, 200), (5, 300))
    assert not compare(shop, [base], [lane], [ctl])[0]
    assert not compare(shop, [base], [base], [ctl])[0]
    counts = compare(shop, [base], [lane], [ctl])[1]
    assert counts == {"deterministic": 1, "varying": 0, "validated": 0, "intended": 0}, counts
    # a row at another price is a difference
    assert compare(shop, [base], [_shop((1, 100), (2, 100), (7, 100), (3, 200), (5, 300))], [ctl])[0]
    # a changed row inside a run is a difference
    changed = _r(_encode({"items": [{"id": 1, "sku": "x", "price": 100}, {"id": 2, "sku": "s2", "price": 100},
                                    {"id": 3, "sku": "s3", "price": 100}, {"id": 7, "sku": "s7", "price": 200},
                                    {"id": 5, "sku": "s5", "price": 300}]}))
    assert compare(shop, [base], [changed], [ctl])[0]
    # only ADJACENT equal prices form a run: an appended row at another price keeps its place
    tail = _shop((3, 100), (1, 100), (7, 200), (2, 100))
    assert compare(shop, [tail], [_shop((1, 100), (2, 100), (3, 100), (7, 200))], [tail])[0]
    assert not compare(shop, [tail], [_shop((1, 100), (3, 100), (7, 200), (2, 100))], [tail])[0]
    # the limit, stated: a run is not split at the catalogue's end, so appended rows at the
    # last catalogue price are settled into its run (no answered field names a row's pool)
    joined = _shop((5, 300), (9, 300), (7, 300))
    assert not compare(shop, [joined], [_shop((5, 300), (7, 300), (9, 300))], [joined])[0]
    # a body that does not round-trip is compared raw
    spaced = _r(b'{"items": [{"id": 3, "price": 100}, {"id": 1, "price": 100}]}')
    plain = _r(b'{"items": [{"id": 1, "price": 100}, {"id": 3, "price": 100}]}')
    assert compare(shop, [spaced], [spaced], [plain])[0]
    # another url is not settled
    other = [{"site": "s", "method": "GET", "url": "/api/v1/shop/newest", "session": False}]
    assert compare(other, [base], [lane], [ctl])[0]
    # negative control: without the declaration trunk's tie disagreement is a problem
    monkeypatch.setattr(sys.modules[__name__], "TIES", [])
    assert compare(shop, [base], [lane], [ctl])[0]


def test_build_day_sweep_control():
    """The sweep reports a date-only value naming a build day in either
    spelling, on any side; not another day, not a number, not a value at a
    path NOISE declares for the request; and the window spans the days."""
    day = datetime(2026, 10, 30, 23, 59, tzinfo=timezone.utc)
    days = _build_days(day, day + timedelta(minutes=2))
    assert [d.isoformat() for d in days] == ["2026-10-30", "2026-10-31"], days
    req = [{"site": "s", "method": "GET", "url": "/api/v1/shop/items", "session": False}]
    hit = _r(b'{"items": [{"released_iso": "2026-10-30", "added": "Oct 31", "n": 20261030}]}')
    assert [leak[4:] for leak in build_day_leaks(req, [hit], days)] == [
        ("/items/0/released_iso", "2026-10-30"), ("/items/0/added", "Oct 31")]
    miss = _r(b'{"items": [{"released_iso": "2026-10-29", "added": "Oct 29", "t": "2026-10-30T01:02:03Z"}]}')
    assert build_day_leaks(req, [miss], days) == []
    assert build_day_leaks(req, [_r(b"not json")], days) == []
    # a path NOISE declares for the request is judged by its own check, not here
    h2h = [{"site": "s", "method": "GET", "url": "/api/v1/h2h/1/2", "session": True}]
    declared = _r(b'{"profile": {"last_seen_s": "2026-10-30"}, "line": "2026-10-30"}')
    assert [leak[4] for leak in build_day_leaks(h2h, [declared], days)] == ["/line"]


def _quarantine_row():
    (row,) = [r for r in INTENDED if r[:3] == ("GET", "/api/v1/admin/quarantine", "/detail")]
    return row


def test_intended_control():
    """INTENDED accepts the declared difference with the row's exact values,
    and nothing else: the lane's value or trunk's value not the row's, a second
    differing path, a status, a header other than content-length, a
    content-length that does not match its own body, a sibling URL under the
    same prefix and the same path under another method are each a problem."""
    _m, url, _p, old, new, _reason = _quarantine_row()
    req = [{"site": "s", "method": "GET", "url": url + "?admin_steam_id=1&hmac_signature=00", "session": False}]

    def ans(detail, status=403, **more):
        return _r(_encode(dict({"detail": detail}, **more)), status=status)
    trunk, lane = ans(old), ans(new)
    problems, counts = compare(req, [trunk], [lane], [trunk])
    assert not problems, problems
    assert counts == {"deterministic": 1, "varying": 0, "validated": 0, "intended": 1}, counts
    # the lane's value is not the row's
    assert compare(req, [trunk], [ans(new + " ")], [trunk])[0]
    # trunk's value is not the row's
    other = ans("Bad admin signature")
    assert compare(req, [other], [lane], [other])[0]
    # a second path differs that the row does not declare
    two_t, two_l = ans(old, n=1), ans(new, n=2)
    assert compare(req, [two_t], [two_l], [two_t])[0]
    # the status differs
    assert compare(req, [trunk], [ans(new, status=401)], [trunk])[0]
    # a header other than content-length differs
    typed = dict(lane, headers=[h for h in lane["headers"] if h[0] != "content-type"]
                 + [["content-type", "text/plain"]])
    assert compare(req, [trunk], [typed], [trunk])[0]
    # a content-length that does not match its own body (on either side)
    bad = dict(lane, headers=[["content-length", "25"], ["content-type", "application/json"]])
    assert compare(req, [trunk], [bad], [trunk])[0]
    bad_t = dict(trunk, headers=[["content-length", "97"], ["content-type", "application/json"]])
    assert compare(req, [bad_t], [lane], [bad_t])[0]
    # the same difference on a request the row does not name
    for method, sibling in (("GET", url + "/00000000-0000-4000-8000-000000000001/discard"),
                            ("POST", url + "/00000000-0000-4000-8000-000000000001/discard"),
                            ("POST", url + "?admin_steam_id=1&hmac_signature=00")):
        q = [{"site": "s", "method": method, "url": sibling, "session": False}]
        assert compare(q, [trunk], [lane], [trunk])[0], (method, sibling)


def test_intended_new_key_control(monkeypatch):
    """A row with NO_KEY accepts the added key with the row's value and nothing
    else: another value, a second added key, a key gone, another changed value,
    or a key that trunk has with another value are each a problem. The closing
    check passes USED and SETTLED beside a refused request that lacks the key
    on both sides, and names a row whose key no answer has, or only trunk's."""
    url, path = "/api/v1/zz/one", "/new"
    monkeypatch.setattr(sys.modules[__name__], "INTENDED", [("GET", url, path, NO_KEY, None, "a control")])
    req = [{"site": "s", "method": "GET", "url": url, "session": s} for s in (False, True)]
    refused = _r(_encode({"detail": "session_required"}), status=401)

    def ans(**keys):
        return _r(_encode(dict({"status": "none", "other": None}, **keys)))
    trunk, lane = ans(), ans(new=None)
    problems, counts = compare(req, [refused, trunk], [refused, lane], [refused, trunk])
    assert not problems, problems
    assert counts == {"deterministic": 2, "varying": 0, "validated": 0, "intended": 1}, counts
    wrong = {"another value": ans(new=False), "a second added key": ans(new=None, more=None),
             "another value beside it": ans(new=None, other=1),
             "a key gone": _r(_encode({"status": "none", "new": None}))}
    passed = [why for why, bad in wrong.items() if not compare(req[1:], [trunk], [bad], [trunk])[0]]
    assert passed == [], passed
    for other in (ans(new=1), ans(new={})):                                   # trunk has the key: not a new one
        assert compare(req[1:], [other], [lane], [other])[0]
    assert compare(req[1:], [lane], [trunk], [lane])[0]                       # the lane lost it
    assert intended_closing(req, [refused, trunk], [refused, lane]) == []     # USED
    assert intended_closing(req, [refused, lane], [refused, lane]) == []      # SETTLED
    # no answer has the key: the replay is equal, so only the closing check can say it
    assert compare(req, [refused, trunk], [refused, trunk], [refused, trunk])[0] == []
    named = ("INTENDED row is neither USED nor SETTLED", "GET", url, path)
    assert intended_closing(req, [refused, trunk], [refused, trunk]) == [named + (["no key"],)]
    assert intended_closing(req, [refused, lane], [refused, trunk]) == [named + (["neither", "no key"],)]
    assert intended_closing(req, [lane, trunk], [lane, lane]) == [named + (["settled", "used"],)]
    # an ordinary row, used once: the answer that lacks its key on both sides is not left out
    monkeypatch.setattr(sys.modules[__name__], "INTENDED", [("GET", url, path, 1, 2, "a control")])
    assert intended_closing(req, [refused, ans(new=1)], [refused, ans(new=2)]) == [named + (["neither", "used"],)]


def test_intended_closing_control(monkeypatch):
    """The closing check: a USED row and a SETTLED row pass; a row whose request
    holds the OLD value on both sides is named; a row that names no request of
    the list is named; and the test of record calls the check. The table holds
    this control's row alone, however many rows a landing declares."""
    row = _quarantine_row()
    monkeypatch.setattr(sys.modules[__name__], "INTENDED", [row])
    _m, url, path, old, new, _reason = row
    req = [{"site": "s", "method": "GET", "url": url + "?admin_steam_id=1&hmac_signature=00", "session": s}
           for s in (False, True)]
    trunk, lane = (_r(_encode({"detail": v}), status=403) for v in (old, new))
    assert intended_closing(req, [trunk, trunk], [lane, lane]) == []          # USED
    assert intended_closing(req, [lane, lane], [lane, lane]) == []            # SETTLED
    stale = intended_closing(req, [trunk, trunk], [trunk, trunk])
    assert [p[:4] for p in stale] == [("INTENDED row is neither USED nor SETTLED", "GET", url, path)], stale
    mixed = intended_closing(req, [trunk, lane], [lane, lane])
    assert [p[:4] for p in mixed] == [("INTENDED row is neither USED nor SETTLED", "GET", url, path)], mixed
    # a row of INTENDED_1410: the answer without the key is left out on both sides, never on one
    monkeypatch.setattr(sys.modules[__name__], "INTENDED_1410", [row])
    bare = _r(_encode({"other": 1}), status=403)
    assert intended_closing(req, [trunk, bare], [lane, bare]) == []
    for b, l in ((trunk, bare), (bare, lane)):
        assert [p[4] for p in intended_closing(req, [trunk, b], [lane, l])] == [["neither", "used"]]
    assert [p[4] for p in intended_closing(req, [bare, bare], [bare, bare])] == [["no key"]]
    elsewhere = [dict(q, url="/api/v1/mod-version") for q in req]
    gone = intended_closing(elsewhere, [trunk, trunk], [lane, lane])
    assert gone == [("INTENDED row names no request of the list", "GET", url, path)], gone
    def called(function):
        return {n.func.id for n in ast.walk(ast.parse(inspect.getsource(function)))
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert {"intended_closing", "intended_headers_closing", "not_found"} <= called(_replay), called(_replay)
    assert "_replay" in called(test_1403_replay_matches_trunk_oracle)
    assert "_replay" in called(test_1411_replay_matches_trunk_oracle)


def test_not_found_control(monkeypatch):
    """Two 404 answers are a problem unless a row of the client names them; the
    router's own answer is one with a row too; a row that no answer uses is
    named; a 404 on one side alone is compare()'s."""
    row = ("GET", r"/api/v1/zz/[^/]+", NEW, "a control")
    monkeypatch.setattr(sys.modules[__name__], "NOT_FOUND", [row])
    req = [{"site": "s", "method": "GET", "url": "/api/v1/zz/1?q=1", "session": False}]
    gone, router, there = (_r(_encode({"detail": v}), status=s)
                           for v, s in (("no such zz", 404), ("Not Found", 404), ("x", 200)))
    assert not_found(req, [gone], [gone], "1.41.1") == []
    assert [p[4] for p in not_found(req, [gone], [gone], "1.40.3")] == ["404 on both sides"]
    assert [p[4] for p in not_found(req, [router], [router], "1.41.1")[:1]] == ["404 on both sides"]
    assert not_found(req, [there], [there], "1.41.1") == [("NOT_FOUND row names no 404 answer of 1.41.1", *row[:2])]
    assert not_found(req, [there], [gone], "1.40.3") == []


def test_intended_headers_control(monkeypatch):
    """INTENDED_HEADERS accepts the declared header with the row's exact values
    and nothing else: another value on either side, a second header, the header
    twice, a header gone, another body, another status, a lane that lost what
    trunk already sends, another route or method are each a problem. The closing
    check passes USED and SETTLED and names every other state."""
    (row,) = [r for r in INTENDED_HEADERS if r[:3] == ("GET", "/api/v1/team/all-series-paged", "cache-control")]
    _m, url, name, old, new, _reason = row
    req = [{"site": "s", "method": "GET", "url": url + "?page=1&page_size=1", "session": False}]

    def ans(value, body=b'{"series":[]}', status=200):
        r = _r(body, status=status)
        return dict(r, headers=r["headers"] + ([] if value is None else [[name, value]]))
    trunk, lane = ans(old), ans(new)
    problems, counts = compare(req, [trunk], [lane], [trunk])
    assert not problems, problems
    assert counts == {"deterministic": 1, "varying": 0, "validated": 0, "intended": 1}, counts
    wrong = {"another value": ans("no-store"), "another body": ans(new, b'{"series":[1]}'),
             "another status": ans(new, status=206),
             "a second header": dict(lane, headers=lane["headers"] + [["x-more", "1"]]),
             "the header twice": dict(lane, headers=lane["headers"] + [[name, new]]),
             "a header gone": dict(lane, headers=[h for h in lane["headers"] if h[0] != "content-type"])}
    passed = [why for why, bad in wrong.items() if not compare(req, [trunk], [bad], [trunk])[0]]
    assert passed == [], passed
    other = ans("public")                                                     # trunk's value is not the row's
    assert compare(req, [other], [lane], [other])[0]
    assert compare(req, [lane], [trunk], [lane])[0]                           # the lane lost it
    for method, sibling in (("POST", url), ("GET", url + "/x"), ("GET", "/api/v1/team/leaderboard")):
        q = [{"site": "s", "method": method, "url": sibling, "session": False}]
        assert compare(q, [trunk], [lane], [trunk])[0], (method, sibling)
    two = [dict(req[0], session=s) for s in (False, True)]
    assert intended_headers_closing(two, [trunk, trunk], [lane, lane]) == []  # USED
    assert intended_headers_closing(two, [lane, lane], [lane, lane]) == []    # SETTLED
    for b, l in (([trunk, trunk], [trunk, trunk]), ([trunk, lane], [lane, lane]), ([lane, lane], [trunk, trunk])):
        named = intended_headers_closing(two, b, l)
        assert [p[:4] for p in named] == [
            ("INTENDED_HEADERS row is neither USED nor SETTLED", "GET", url, name)], named
    gone = intended_headers_closing([dict(q, url="/api/v1/mod-version") for q in two], [trunk, trunk], [lane, lane])
    assert gone == [("INTENDED_HEADERS row names no request of the list", "GET", url, name)], gone
    # negative control: without the declaration the header is a problem
    monkeypatch.setattr(sys.modules[__name__], "INTENDED_HEADERS", [])
    assert compare(req, [trunk], [lane], [trunk])[0]
