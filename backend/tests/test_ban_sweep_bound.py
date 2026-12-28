"""The ban census's statement-text resolver (ban_sweep_bound.py) over its closed failures: the census line,
the judged table (RULING-CENSUS-6 J1 to J11, RULING-CENSUS-7), one mutant per form with a control, the __doc__ pin and the
limits. RULING-CENSUS-3 section 8, RULING-CENSUS-4, RULING-CENSUS-5, RULING-CENSUS-6.

Every run reads main.py from the text it is given (a mutant is an edit of that text in memory), and every
VALUE comes from one child process (ban_sweep_values_child.py) that imports the read modules with no
database; an import that fails there fails the test, it is never skipped. Each resolver run takes two to
seven minutes and a whole file run on the VM seat about an hour; the module's base run is shared, and so
is each form's own base (a form's mutants run with that form alone)."""
import ast
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
from collections import Counter

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ban_sweep_census as B  # noqa: E402
import mdpl_census as mc  # noqa: E402

BOUND = os.path.join(HERE, "ban_sweep_bound.py")
CHILD = os.path.join(HERE, "ban_sweep_values_child.py")
API = B.API


def _api_sources():
    srcs = {}
    for f in sorted(os.listdir(API)):
        if f.endswith(".py"):
            with open(os.path.join(API, f), encoding="utf-8") as fh:
                srcs[f[:-3]] = fh.read()
    return srcs


def _sources(*edits, append=""):
    srcs = _api_sources()
    for old, new in edits:
        assert srcs["main"].count(old) == 1, old
        srcs["main"] = srcs["main"].replace(old, new)
    srcs["main"] += append
    return srcs


def _run(srcs, values=None, collect=False, switches=None):
    saved = mc.Source.text, mc.Source._module_consts
    try:
        return runpy.run_path(BOUND, init_globals={"_BOUND_IN": {"srcs": srcs, "values": values,
                                                                 "collect": collect, "switches": switches}})
    finally:
        mc.Source.text, mc.Source._module_consts = saved


def _child(requests, tmp, main_text=None):
    req, out = os.path.join(tmp, "req.json"), os.path.join(tmp, "out.json")
    with open(req, "w", encoding="utf-8") as fh:
        json.dump(requests, fh)
    args = [sys.executable, "-I", CHILD, API, req, out]
    if main_text is not None:
        mf = os.path.join(tmp, "main_mutant.py")
        with open(mf, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(main_text)
        args.append(mf)
    r = subprocess.run(args, capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-3000:]
    with open(out, encoding="utf-8") as fh:
        vals = json.load(fh)
    bad = {k: v["error"] for k, v in vals.items() if "error" in v}
    assert not bad, bad                       # an import that fails is a closed failure, never a skip
    return vals


# what the judged table pins beside the resolver's own requests
EXTRA_REQUESTS = {
    "main|_JANITOR_EXPLAIN_WORDS": ["main", "_JANITOR_EXPLAIN_WORDS", True],
    "main|_JANITOR_SESSION_WORDS": ["main", "_JANITOR_SESSION_WORDS", True],
    "__sitting__": ["review_measures", "", True],
    "__mode_sitting__": ["review_measures", "", True],
    "__registry_columns__": ["admin_evidence", "", True],
    "admin_evidence|SEAT_BASELINE_SQL": ["admin_evidence", "SEAT_BASELINE_SQL", True],
    "admin_evidence|PAIR_BASELINE_SQL": ["admin_evidence", "PAIR_BASELINE_SQL", True],
    # J13 to J15: the counting program's places (review_calibrate.py), their texts and mappings' values. The
    # paged read (CHEAT-COUNT-TOOL, 19 Dec 2026) replaced _GAMES_SQL: a page is _CALIB_PAGE_SQL with its keyset
    # part _CALIB_AFTER, bounded by LIMIT CAST(:n AS int) with n at most CALIB_PAGE_MAX; a total is
    # _CALIB_COUNT_SQL.
    "review_calibrate|_CALIB_PAGE_SQL": ["review_calibrate", "_CALIB_PAGE_SQL", True],
    "review_calibrate|_CALIB_AFTER": ["review_calibrate", "_CALIB_AFTER", True],
    "review_calibrate|_CALIB_COUNT_SQL": ["review_calibrate", "_CALIB_COUNT_SQL", True],
    "review_calibrate|CALIB_PAGE_MAX": ["review_calibrate", "str(CALIB_PAGE_MAX)", True],
    "review_calibrate|_TABLES.values": ["review_calibrate", "list(_TABLES.values())", True],
    "review_calibrate|_CARD_MATCH.text": ["review_calibrate", "_CARD_MATCH.text", True],
    "review_calibrate|_COHORT_SQL": ["review_calibrate", "_COHORT_SQL", True],
    "review_calibrate|_GAMES_TABLES.values": ["review_calibrate", "list(_GAMES_TABLES.values())", True],
    "review_calibrate|_FAILED.values": ["review_calibrate", "list(_FAILED.values())", True],
    "review_calibrate|_MARKED.values": ["review_calibrate", "list(_MARKED.values())", True],
    "aim_normal|AN_SQL": ["aim_normal", "AN_SQL", True],                # J16: the normal aim band's one statement
    "report_play|RPLAY_SEATS_SQL": ["report_play", "RPLAY_SEATS_SQL", True],   # J18: the session report's seats statement
    # J19: the marks of flagged findings and their stored rows (seat_evidence), a room's records and the games with work
    # (team_attach): each a text() put together at import, whose text alone is read
    "seat_evidence|_UNFOUND.text": ["seat_evidence", "_UNFOUND.text", True],
    "seat_evidence|_SITTING_STORED.text": ["seat_evidence", "_SITTING_STORED.text", True],
    "seat_evidence|_SITTING_UNFOUND.text": ["seat_evidence", "_SITTING_UNFOUND.text", True],
    "team_attach|ATTACH_CANDIDATES.text": ["team_attach", "ATTACH_CANDIDATES.text", True],
    "team_attach|RECORDS_2V2.text": ["team_attach", "RECORDS_2V2.text", True],
    "team_attach|RECORDS_FFA.text": ["team_attach", "RECORDS_FFA.text", True],
    # J20: what is owed of deleted accounts (evidence_forget), the closed games of the card windows (card_evidence)
    # and the candidates of the four lanes: each a text() put together at import, whose text alone is read
    "evidence_forget|BANNED.text": ["evidence_forget", "BANNED.text", True],
    "evidence_forget|FINDINGS.text": ["evidence_forget", "FINDINGS.text", True],
    "evidence_forget|FINDINGS_HELD.text": ["evidence_forget", "FINDINGS_HELD.text", True],
    "evidence_forget|OWN_LEFT.text": ["evidence_forget", "OWN_LEFT.text", True],
    "card_evidence|_CANDIDATES.text": ["card_evidence", "_CANDIDATES.text", True],
    "card_evidence|_CLOSED_DAYS.text": ["card_evidence", "_CLOSED_DAYS.text", True],
    "card_evidence|_ON_CLOSED.text": ["card_evidence", "_ON_CLOSED.text", True],
    "combat_evidence|_CANDIDATES.text": ["combat_evidence", "_CANDIDATES.text", True],
    "identity_clock_evidence|_ICE_CANDIDATES.text": ["identity_clock_evidence", "_ICE_CANDIDATES.text", True],
    "seat_evidence|_CANDIDATES.text": ["seat_evidence", "_CANDIDATES.text", True],
    # and the texts main.py builds for the copies of a deleted account's name: every one that is built, read whole
    "main|_NAMES_IDS.texts": ["main", "[q.text for _t, q in _NAMES_STEAM_IDS + _NAMES_DISCORD_IDS]", True],
    "main|_NAMES_GONE.texts": ["main", "[q.text for _i, q in _NAMES_GONE]", True],
    "main|_DELETION_NAME_STEPS.changes": ["main", "[s[3].text for s in _DELETION_NAME_STEPS]", True],
    "main|_DELETION_NAME_STEPS.asks": ["main", "[s[5].text for s in _DELETION_NAME_STEPS]", True],
}


def _measure(srcs, tmp, main_text=None):
    ns = _run(srcs, collect=True)
    req = dict(ns["VALUE_REQ"])
    req.update(EXTRA_REQUESTS)
    vals = _child(req, tmp, main_text)
    return _run(srcs, values=vals), vals


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    ns, vals = _measure(_api_sources(), str(tmp_path_factory.mktemp("bound")))
    return ns, vals, {r["place"]: r for r in ns["rows"]}


def _rows_by_key(rows):
    """place -> row, the place keyed by its module, function and line (the expression text after it)."""
    return {r["place"].split(": ")[0]: r for r in rows}


def _digest(items):
    return hashlib.sha256("\x00".join(sorted(items)).encode("utf-8")).hexdigest()[:16]


def _value_text(v):
    return v if isinstance(v, str) else "\x00".join(v)


def _census_line(rows):
    return dict(sorted(Counter(r["verdict"] for r in rows).items()))


# ---- the census line --------------------------------------------------------------------------------
# At the stack lane's merge of the counting tool (2026-11-23), measured: bounded 25 -> 26 by the helper's SET LOCAL
# lock_timeout statement, main._player_deletion_key_shared_bounded:92726 (named _identity_key_shared_bounded until
# round mdplg-r2, which measured the line unchanged); "bounded": every text the statement can send is known, a word
# about its text and nothing about a wait; remaining 8 -> 11 by the counting program's three places (J13 to J15).
# BAN-RECORD-1 (RULING-BAN-RECORD-R1 7.3, J03), measured by _measure at a9c1ac01 and at the fix tip, 270 rows each:
# bounded 26 -> 27 and expanded 122 -> 121, both by 247d6bb6. The details route's UPDATE, main.admin_ban_details
# (POST /api/v1/admin/ban/details), is a new place, bounded: its SET list is built from literals alone. The admin
# list, main.admin_list_bans (GET /api/v1/admin/banned-users), reads its count and its page in ONE statement
# (_BAN_LIST_SQL.format, bounded) where it sent an expanded count and a bounded page. tournaments._player_id_banned's
# one statement (73bc3072) stays read. J03 read the same line at 73edff39; the fix moved no value.
# ALT-BAN-1 with main e2b485d9 merged in (2026-11-25), measured by _measure on main (270 rows, the line above) and
# on the merged tree (280 rows): read 107 -> 117 by ten new places, each read and each the stack's own, none of
# main's moved: main._alt_retention_batch's three DELETEs and main._alt_retention_left's count (427), and
# main._ban_retention_batch's two DELETEs, main._ban_retention_left's count, main._ban_ticket_seen's ban read and
# main.alt_relations' two _alt_relation_sql texts (431). Judged failures 0.
# ALT-BAN-1 turn 2 (2026-11-26), measured by this module's census case at the item's step 8 tree: bounded 27 -> 30 by
# three new places that read player_bans, each through player_ban_active_sql formatted from literals: main.admin_ban_links'
# head read (_BAN_LINKS_HEAD_SQL, step 6), main.ban_link_notice_pass' candidate read (_BAN_NOTICE_CANDIDATE_SQL) and
# main._ban_notice_pair_tx' read of a pair under the other account's key (_BAN_NOTICE_PAIR_FACTS, step 7). The other
# four counts stay.
# ALT-BAN-1 fix 3 (2026-11-26, F3-A), measured by _measure at 82b1abfd (30), 776f22af (30), 2c689e49 (31), 3e5d62a7 (31)
# and bf9779b9 (31): bounded 30 -> 31 by one place, main.ban_link_notice_pass:93940, the due read
# text(_BAN_NOTICE_DUE_SQL.format(active=player_ban_active_sql("pb"))). Fix 1's M1 (2c689e49) ranks due pairs by their
# qualifying shared codes alone, so the read joins player_bans through player_ban_active_sql formatted from literals;
# before it the statement was text(_BAN_NOTICE_DUE_SQL), read whole. The other four counts stay.
# BAN-MAIL-1 (2026-11-27), measured by _measure at the lane's tip f6fdf973 (and 119 at its step 5, 9aa963ea): read
# 117 -> 120 by three places that read player_bans through a module constant read whole: main._ban_session_ban
# (_BAN_SESSION_BAN_SQL, step 3), main.ban_appeal_send (_BAN_APPEAL_FANOUT_SQL, step 5) and main._mail_write_message
# (_MAIL_FANOUT_SQL, whose 'ban_page' arm reads the recipient's active ban, step 6). The other four counts stay.
# TRADE-GOLD-1 (migration 434) with main a07b60b5 merged in (2026-11-27), measured by _measure on main (the line above,
# equal to its pin) and on the merged tree: expanded 121 -> 125 and read 117 -> 115, the lane's own step (measured at
# its base and tip on 25 Nov: expanded +4, read -2, all in main._pc_trades_read_tx, GET /api/v1/pc/trades, whose
# statements append the read's first-generation filter unless the caller states the second generation's capability);
# bounded, judged and remaining stay. The main.py line keys of this file moved with the lane's code above them (22
# keys, each carried by main.py's own diff from main's lines, in the same function, its line text equal at both ends).
# TRADE-GOLD-1 fix 1 (2026-11-27), measured by _measure at 8519d017 (the line above) and at ab2aa81e: read 115 -> 116
# by one new place, main._pc_trade_replay's read of the spent nonce's trade row (_PC_TRADE_ROW_SQL + its WHERE, H2: the
# replay compares the row's digest and generation with the request's before it answers the stored projection, which
# it then builds from that row). No place is gone; bounded, expanded, judged and remaining stay.
# TRADE-GOLD-1 fix 2 (2026-11-28): the census line stays as measured; 22 of this file's 29 main.py line keys moved by
# 33 lines with fix 2's main.py above them, each carried by main.py's own diff from 0e138f3f, in the same function,
# its line text equal at both ends.
# TRADE-GOLD-1 with main 68c0ef63 merged in (2026-11-29), measured by _measure on main (the line above, equal to
# its pin: 287 rows) and on the merged tree (290 rows): expanded 121 -> 125 and read 120 -> 119, the lane's own step
# and nothing else (places compared with their line numbers masked: main._pc_trades_read_tx's four statements
# expanded, two of which main reads whole, and main._pc_trade_replay's read of the trade row); bounded, judged and
# remaining stay, judged failures 0. All 29 main.py line keys of this file stand: main's change moves no line
# under any of them (each carried by main.py's own diff from its side, text equal at both ends).
# ADMIN-OVERVIEW-1 on its merge of main 68c0ef63 (2026-11-29), measured by _measure on the lane's tree (292 rows) and
# on a proven copy of main 68c0ef63 as the control (287 rows, this line before the edit): main's 287 rows stand
# unchanged, and the lane adds five places of admin_overview.py, each the lane's own: read 120 -> 124 by four
# constants read whole (build's SQL_NOW and SQL_DAYS, player_file's SQL_FILE_RECORD, take_reading's SQL_READING), and
# bounded 31 -> 32 by ended_bans' call sql_ended(bool(search)), whose text is chosen by a bool from literals alone.
# The other three counts stay.
# The stack claude/stack-1129 with ADMIN-OVERVIEW-1 merged in (merge 3, 29 Nov 2026): the two blocks above are the
# sides' own. The line below is the stack's before this merge; the stack's closing commit sets it to the value
# _measure gives on the merged tree (expected: the stack's line plus the lane's step, bounded +1 and read +4).
# The stack's closing commit (over merge 5 aa1a0b00, 30 Nov 2026): _measure on the merged tree gives the line below,
# the stack's line plus that step and nothing else (bounded 31 -> 32, read 119 -> 123).
# CHEAT-COUNT-TOOL (19 Dec 2026, on F6 cafc9ee9), measured by _measure in its three steps over the lane's tree:
# remaining 11 -> 13. The counting program's places are now five: the paged read (items), the totals (total),
# the card match (_card), the cohort (read_cohort) and the sitting statements (sittings); the removed
# games place is gone. The other four counts stay.
# The Cheats tab batch (claude/rz-tables-1221 on 8610c46c, 21 Dec 2026), measured by _measure on the seat over
# that tree: expanded 125 -> 124 and remaining 16 -> 14; the other three counts stay. The line before was the rv/rx
# lanes' (the three seat_evidence._judge_rule places, remaining, and the sitting batch's key filter
# _sitting_batch:980, expanded); 7e86827e removed _judge_rule and _sitting_batch with the receipts, so the key
# filter's place is gone (expanded -1), the receipt INSERT and revoke places are gone, and the sitting statement
# stands again at seat_evidence.sitting_pass:752 (remaining -2). Against main 98926126 (125 / 11): expanded -1 is the
# service audit, read as remaining here (its pin below); remaining +3 is that audit and the counting program's five
# places for main's three (items, total and sittings in, games out). The measured open places are the table's 18,
# the cohort's at its new line: read_cohort's statement moved from :1833 to :1852 with the module's edits above it,
# and its five pinned digests measure unchanged.
# The mend of the evaluator's closure (22 Dec 2026) put two lines at the head of review_calibrate.py: the module's five
# places stand two lines lower (items :1032, total :978, _card :1068, sittings :1000, read_cohort :1854). Their texts,
# their pinned digests and the line below did not move.
# Migration 472's batch counts the 2v2 and FFA rules in that program too: the five places stand at items :1040,
# total :985, _card :1076, sittings :1008, read_cohort :1863. Their texts and pinned digests did not move.
# The sitting pass over the whole window (claude/judge2a-1221): the sitting statement stands at
# seat_evidence.sitting_pass:718. The marking and clearing statements are gone and the removal is new.
# The marks of flagged findings (migration 478) stand above it in the module: the same statement, at :813.
# Two lines for the bounded values then put the five places at items :1042, total :987, _card :1078, sittings :1010 and
# read_cohort :1865, and the sitting statement stands at seat_evidence.sitting_pass:837 (counted in the file).
# The statement is sent from one helper now, for the run and for the days it could judge: seat_evidence._sitting_rows:1667
# (counted in the file). Its text is the same one; the numbers of the line below are to be measured again.
# The Cheats tab's play view (22 Dec 2026) brings one place, aim_normal._an_rows:163, the default runner of the normal
# aim band: remaining 14 -> 15 (J16 below judges it). The other four counts stay, as measured on a tree that holds it.
# Small batch 1 (22 Dec 2026) brings one place, main._room_issued_to_pair, whose text names _TM_ROOM_MATCH_SQL:
# read 123 -> 124. Its other new statements are plain literals. The other four counts stay.
# Read from the code; the ban census' row measures these numbers before the seal.
# The speed batch (22 Dec 2026): read 124 -> 131. The 1v1 board's question is a named text in four statements (the
# podium, the board's count, a player's own standing, the card board's ranks); the left room's read and DELETE and
# the held seat's read name texts formatted at import with constants. The other four counts stay.
# Read from the code; the ban census' row measures these numbers before the seal.
# The three-server landing (22 Dec 2026), measured by _measure on the joined tree: expanded 124 -> 123, remaining 15 -> 16. The public chat's
# read has one arm a channel now, joined from a generator, which the resolver does not read exactly; its place is judged below.
# Server batch 2 (24 Dec 2026), measured by _measure on the joined tree: read 131 -> 132. The card pages, the
# record boards and the podium step ask by texts put together from closed parts; the old single texts are gone.
# Set 5 on batch 2 and the leave part (24 Dec 2026), measured by _measure on the trial join: remaining 16 -> 24 and
# judged 4 -> 5, nine places, each new and each in the table below: mode_evidence._day_rows (J17) and
# report_play.rplay_rows (J18); three statements of seat_evidence that hold the text of a mark, and three of team_attach
# that hold a room's index expression (J19); and, judged, seat_evidence.stored_findings (J19). expanded and read grow by
# one each; those are closed readings, and the run's text names open places alone. _report_rows' reach moved with
# ten columns of matches in the 1v1 report's statement (the seen counters): the tables are the same.
# The report intake batch joined with main of 27 December, measured by _measure on both trees; main alone: bounded:
# 32, expanded: 124, judged: 5, read: 133, remaining: 24. Four texts are new and closed (game_identity.recorded_game's
# one of three candidates, three of _report_window_duplicate), three are gone (_recorded_physical_report's and two
# older ones of _report_window_duplicate). main._report_rows: the reach moved with the two game-point columns in the
# session report's 1v1, 2v2 and 1v2 statements; they are plain columns of rows the statements read already, so the
# tables are the same and no lock word comes in.
# Server batch 3 (28 Dec 2026), measured by _measure on the batch's tree: expanded 125 -> 126 and remaining 24 -> 25.
# expanded: seat_evidence.register_digest:2090, the INSERT of a release's row, is one of two literal texts now, with
# or without the file's module id and length. remaining: main._lobby_members_for_page:97070, judged below. Five places
# of seat_evidence stand five lines lower, their statements as they were: stored_findings 756 -> 761, settle_unfound
# 911 -> 916, _sitting_rows 1477 -> 1482, _sitting_details 1506 -> 1511 and sitting_pass 1679 -> 1684.
# The report batch behind the pack (26 Dec 2026), printed by this file on the joined tree: remaining 25 -> 41, sixteen
# places, each in the table below (J20): seven of evidence_forget; card_evidence._closed_days and ._on_closed; the
# games_pass of the four lanes, whose candidate texts take their part about deleted accounts from
# seat_evidence.open_or_untied; and the three texts main.py builds at import for the names a deletion leaves. expanded
# grows by one, a closed reading.
# The mends of 26 Dec 2026, printed by a run: remaining 41 -> 42, main._name_gone, in the table below (J20). read stays
# 133: this line counts what the first census cannot read whole, and it reads the two selects of
# main._report_window_janitor whole, their conditions as named texts of the module too.
# The tournament batch (23 Dec 2026): read 133 -> 135 by two places that read player_bans through player_ban_active_sql
# with literal arguments: tournaments._player_id_out (a ban at a match's deadline) and the message to the waiting list
# in tournaments.lock_tournament. Its other new statements are literals or join constants of the module.
# Behind round f7 (24 Dec 2026), read 135 -> 136, the one reading behind every decision by time or by a ban, tournaments._evidence.
# Behind the reversals (27 Dec 2026), measured by _measure on the joined tree: read 136 -> 138, the two reads of
# title_ladders.void_recount_ladders, whose joins take a credit's reference as an id from a text of the module
# (_REF_AS_ID, _GAME_REF_AS_ID). Both are plain SELECTs with no lock word, so they wait for no row and need no bound.
# bounded 32 -> 33: main._void_recount's UPDATE of a player's counters, whose SET list is put together from the names of
# _VOID_RECOUNT_COLUMNS alone; it writes one row of players that the caller holds already.
# The free half of small batch 2 (27 Dec 2026), measured by _measure on its tree: read 138 -> 135. Four go: the lease
# text of main._held_seat_refusal is one whole literal again, main._left_room_free is gone with its two texts, and
# the roster read of main._ovt_join_roster changes its kind. One comes: main.team_queue_count, whose text takes the
# freshness rule of the lobby browser. bounded 33 -> 34: that roster read, which now asks for the caller's own live hold
# through _S2_LIVE_HOLD_SQL with one literal column name. expanded 127 -> 128: main._invite_look, one text a mode, its
# table from _INVITE_LOBBY_TABLES. All of these are plain SELECTs with no lock word: they wait for no row.
# Small batch 3 (2 Jan 2027), measured by _measure on its tree, 28 Dec 2026: expanded 128 -> 129: main._shop_item_locked, the shop
# row under its lock, one of two whole texts by the item's kind; both arms are judged. read 135 -> 135, three gone and three come.
# Gone: the three places of main._ffa_queue_poll_inner that read _FFA_CANDIDATE_SQL, since the poll forms no lobby any more. Come:
# main.get_player_stats (RANKED_DCS_OF_ONE_SQL), admin_overview.dc_share_usual (SQL_USUAL) and admin_overview.player_file
# (SQL_FILE_PLAYER), which take the count of left ranked games from one text of the module. Plain SELECTs with no lock word.
CENSUS_LINE = {"bounded": 34, "expanded": 129, "judged": 5, "read": 135, "remaining": 42}


def test_the_census_line_is_as_measured(base):
    ns, _vals, _rows = base
    assert _census_line(ns["rows"]) == CENSUS_LINE


# ---- the judged table (RULING-CENSUS-6 section 4) -------------------------------------------------------
# reading: VALUE (the child's exact value, pinned by digest), BLANK, WIDEST (the reaching constants' digest
# and the tables the widest texts name), or CALLERS / TEMPLATES (their own tests below). The reason is the
# first clause of the integrator's sentence.
JUDGED = {
    "admin_evidence._aer_rows:1596": {
        "reading": "VALUE", "values": {"admin_evidence|GAME_ROWS_SQL": "e0db82c239a691c3"},
        "reason": "the place runs the statement its caller passes; GAME_ROWS_SQL is built at import"},
    "main._discord_fix_probe:38198": {
        "reading": "VALUE", "values": {"main|_DISCORD_FIX_PROBE": "5fdd7743d8c5d886"},
        "reason": "the probe is taken at import from the constants of the function whose statement it probes"},
    "main._ffa_finishing_count_probe:76774": {
        "reading": "VALUE", "values": {"main|_FFA_FINISHING_COUNT_LOBBY_COLUMNS": "bba789f6bf1d525a",
                                       "main|_FFA_FINISHING_COUNT_PLAYER_COLUMNS": "0f0ed910ba151a80"},
        "reason": "each probe selects harvested column names"},
    "main._team_dc_fallback_probe:60454": {
        "reading": "VALUE", "values": {"main|_TEAM_DC_FALLBACK_COLUMNS": "b672923b95330f4b"},
        "reason": "as J3: the harvested value is (dc_fallback_at, dc_fallback_player_id)"},
    "main._janitor_check_statement:3796": {
        "reading": "BLANK", "expression": "'EXPLAIN ' + s['sql'] if cls == 'explain' else s['sql']",
        "explain_words": ["DELETE", "INSERT", "MERGE", "SELECT", "UPDATE", "VALUES", "WITH"],
        "session_words": ["ABORT", "BEGIN", "COMMIT", "END", "RELEASE", "RESET", "ROLLBACK", "SAVEPOINT", "SET",
                          "SHOW", "START"],
        "reason": "a DML statement is only EXPLAINed, a session-word statement runs as it is, anything else "
                  "is not sent, and every check is rolled back"},
    "admin_evidence.rebuild_game_population:1087": {
        "reading": "WIDEST", "reach": "a187c14dd4da0784", "tables": ["matches"],
        "reason": "every branch selects from the CTE g alone, and g reads matches"},
    "admin_evidence.rebuild_window_source:1114": {
        "reading": "WIDEST", "reach": "b80fa6f95bcb977a", "tables": ["matches"],
        "reason": "every branch selects from the CTE g alone, and g reads matches"},
    "admin_evidence._section_rows:2142": {
        "reading": "WIDEST", "reach": "e4a6001b33b5087e", "tables": ['card_contrib', 'card_evidence', 'card_games', 'card_player_daily', 'combat_contrib', 'combat_evidence', 'combat_games', 'combat_player_daily', 'identity_clock_evidence', 'identity_clock_games', 'runtime_settings'],
        "reason": "the place runs what a caller passes; the widest reading is the union of what any call can run"},
    "main._report_rows:87802": {
        "reading": "WIDEST", "reach": "a1554493a612dde6", "tables": ['ffa_lobbies', 'ffa_match_cards', 'ffa_match_players', 'ffa_matches', 'gold_transactions', 'match_cards', 'matches', 'ovt_match_cards', 'ovt_match_telemetry', 'ovt_matches', 'ovt_series', 'players', 'ranked_series', 'rating_history', 'spectate_games', 'spectate_watch_grants', 'team_match_cards', 'team_match_telemetry', 'team_matches', 'team_series', 'tournament_matches'],
        "reason": "as J8"},
    # get_recent_chat's statement: a literal, the arms joined by UNION ALL, a literal. The arms are one f-string over
    # range(len(channels)); its one hole is the arm's number, in the bind's name :c<number>. The channel itself is bound.
    "main.get_recent_chat:27159": {
        "reading": "WIDEST", "reach": "502d7e0122989168", "tables": ["chat_messages", "glicko_ratings", "players", "shop_items"],
        "reason": "each arm is the same literal but for its number in a bind's name; no part holds a lock word"},
    # The fresh members of a browser page's lobbies in one question, where _lobby_live_members and _ffa_live_lobby_members
    # ask for one lobby each. Three names go into the text: the queue table and its count column, chosen by the mode
    # (ffa_queue and games_played, else the "queue" of _LOBBY_MODE_CFG and completed_series), and the constant
    # LOBBY_MEMBER_FRESH_SQL. The lobby ids are bound. The reach is every string of _LOBBY_MODE_CFG, its keys too, so the
    # widest reading also names the two lobby tables and players; the statement reads one of the three queues alone.
    "main._lobby_members_for_page:97070": {
        "reading": "WIDEST", "reach": "9b1395758c4a4ff7",
        "tables": ["ffa_queue", "ovt_lobbies", "ovt_queue", "players", "team_lobbies", "team_queue"],
        "reason": "a plain read of one queue table that takes no lock; the table and the column are of closed sets, never "
                  "from a request, and no string of the reach is a lock word"},
    # expanded at main 98926126; remaining here, because card_evidence and combat_evidence pass a list named
    # `checks` whole to stored_fault and the analyzer reads that name as changed in every module. Pinned WIDEST.
    "main._run_service_policy_audit:84632": {
        "reading": "WIDEST", "reach": "1bbd7c291d6acb2d",
        "tables": ["bets", "ffa_bets", "ffa_lobbies", "ffa_match_players", "ffa_matches", "glicko_ratings",
                   "glicko_ratings_1v2", "glicko_ratings_2v2", "glicko_ratings_ffa", "gold_transactions", "lobby_bets",
                   "matches", "ovt_matches", "ovt_series", "players", "ranked_series", "rating_history", "team_bets",
                   "team_matches", "team_series", "tournament_signups"],
        "reason": "each audit body is a literal of the checks table: COUNT(*) reads under a CTE of players"},
    "main.read:82301": {
        "reading": "CALLERS", "reason": "judged by its callers: the union of the 25 handle calls' statements"},
    "admin_evidence.read_baseline:756": {
        "reading": "VALUE", "requested": True,
        "values": {"admin_evidence|PAIR_BASELINE_SQL": "09d1bfda19831a69",
                   "admin_evidence|SEAT_BASELINE_SQL": "129162791d047680"},
        "causes": ["attribute: v.column"], "tables": ["matches"],
        "reason": "the place runs SEAT_BASELINE_SQL or PAIR_BASELINE_SQL, each a literal formatted at import "
                  "with _SELECT_LIST"},
    "seat_evidence._sitting_rows:1667": {
        "reading": "TEMPLATES", "reason": "a rule's argument reaches a sitting statement's text only as a registry "
                                          "name given to R, through _pop, or as the length of a list argument "
                                          "written by %d"},
    "mode_evidence._day_rows:185": {
        "reading": "TEMPLATES", "reason": "a rule's argument reaches the statement of a 2v2 or FFA day only as a "
                                          "registry name given to R (J17)"},
    # J13 to J15 (the counting program, review_calibrate.py): each pin holds every text the place can run; the
    # texts, each field filled by each of its values, are scanned as J12's are (j13_scan_failures below).
    "review_calibrate.items:1042": {
        "reading": "VALUE", "requested": True,
        "values": {"review_calibrate|_CALIB_PAGE_SQL": "1da4462770ab0d47",
                   "review_calibrate|_CALIB_AFTER": "bf7fa4e453f80889",
                   "review_calibrate|CALIB_PAGE_MAX": "27badc983df1780b",
                   "review_calibrate|_TABLES.values": "ff28b612632b9972"},
        "tables": ["card_evidence", "combat_evidence", "identity_clock_evidence", "matches", "seat_evidence"],
        "reason": "the place runs calib_page_sql(domain, after): _CALIB_PAGE_SQL with {t} filled from _TABLES and "
                  "{after} empty or _CALIB_AFTER; every page is bounded by LIMIT CAST(:n AS int), n at most "
                  "CALIB_PAGE_MAX"},
    "review_calibrate.total:987": {
        "reading": "VALUE", "requested": True,
        "values": {"review_calibrate|_CALIB_COUNT_SQL": "6e06db7ac32c963c",
                   "review_calibrate|_TABLES.values": "ff28b612632b9972"},
        "tables": ["card_evidence", "combat_evidence", "identity_clock_evidence", "matches", "seat_evidence"],
        "reason": "the place runs calib_count_sql(domain): _CALIB_COUNT_SQL with its one field filled from "
                  "_TABLES, a table name of the module per domain"},
    "review_calibrate._card:1078": {
        "reading": "VALUE", "requested": True,
        "values": {"review_calibrate|_CARD_MATCH.text": "9d77b9fc8657e57f"},
        "tables": ["matches", "ranked_series"],
        "reason": "the place runs _CARD_MATCH, built at import from card_evidence's _MATCH text before its first "
                  "WHERE, with one bound id"},
    "review_calibrate.sittings:1010": {
        "reading": "TEMPLATES", "reason": "the place runs a revision's sitting statement in its days_back mode, "
                                          "review_rules.sitting_statement over the bound sitting operators: the "
                                          "templates J11 judges for seat_evidence.sitting_pass; for a rule of a "
                                          "2v2 or FFA day, review_rules.mode_statement: the templates J17 judges"},
    # at :1833 until the Cheats tab batch, at :1852 until its closure mend; the place is the cohort_sql execute in
    # read_cohort, at :1865
    "review_calibrate.read_cohort:1865": {
        "reading": "VALUE", "requested": True,
        "values": {"review_calibrate|_COHORT_SQL": "b8a30fba0c88a71b",
                   "review_calibrate|_TABLES.values": "ff28b612632b9972",
                   "review_calibrate|_GAMES_TABLES.values": "68ff1a5aacc8d327",
                   "review_calibrate|_FAILED.values": "edac0aaf9ed80aad",
                   "review_calibrate|_MARKED.values": "f1b9b5cd385ba450"},
        "tables": ["card_evidence", "card_games", "combat_evidence", "combat_games", "identity_clock_evidence",
                   "identity_clock_games", "matches"],
        "reason": "the place runs cohort_sql(domain): _COHORT_SQL with its four fields filled from four "
                  "per-domain mappings of the module"},
    # J18: the text is a parameter; j18_failures holds that it is RPLAY_SEATS_SQL alone where the place sends it.
    "report_play.rplay_rows:281": {
        "reading": "VALUE", "requested": True,
        "values": {"report_play|RPLAY_SEATS_SQL": "c612dc79416eaa28"},
        "tables": ["combat_evidence", "matches", "players", "seat_evidence"],
        "reason": "the place runs RPLAY_SEATS_SQL alone, a literal: one read of the stored records of the shown games, "
                  "bounded by LIMIT CAST(:rp_n AS integer); a call with limited=True sends its text elsewhere"},
    # J16: the runner takes its text as a parameter; j16_failures holds that this parameter is AN_SQL alone.
    "aim_normal._an_rows:163": {
        "reading": "VALUE", "requested": True,
        "values": {"aim_normal|AN_SQL": "03617d743fb290e8"}, "tables": ["combat_player_daily"],
        "reason": "the place runs AN_SQL alone, built at import from literals and the bin numbers: one grouped read "
                  "of combat_player_daily that takes no lock, bounded by LIMIT CAST(:an_lim AS int)"},
    # J19: each text is one literal but for a part made at import: _own_missed's or _mark's CASE over columns of the
    # same row (seat_evidence), or the index expression ROOM with its number (team_attach).
    # j19_failures scans them whole.
    # The worker alone runs them, never a route; no table of theirs is one that a ban changes (ban_sweep_tables).
    "seat_evidence.stored_findings:803": {
        "reading": "VALUE", "values": {"seat_evidence|_MISSED": "ccbb6e3294f9a395"},
        "tables": ["seat_evidence_findings"],
        "reason": "a plain read of one game key's findings; every lane sets the limits of a judging before it"},
    "seat_evidence.settle_unfound:958": {
        "reading": "VALUE", "requested": True, "writes": True,
        "values": {"seat_evidence|_UNFOUND.text": "3a8b105189ac995e"}, "tables": ["seat_evidence_findings"],
        "reason": "marks the flagged findings of the judged keys that were not found again: it locks those rows and no "
                  "other, and waits for one at most as long as judging_limits says"},
    "seat_evidence._sitting_details:1696": {
        "reading": "VALUE", "requested": True,
        "values": {"seat_evidence|_SITTING_STORED.text": "016a74375baa6eb2"}, "tables": ["seat_evidence_findings"],
        "reason": "a plain read of one rule's findings under the keys its run produced; it takes no row lock and runs "
                  "behind judging_limits and before the first write"},
    "seat_evidence.sitting_pass:1875": {
        "reading": "VALUE", "requested": True, "writes": True,
        "values": {"seat_evidence|_SITTING_UNFOUND.text": "39bfbbb75b6c5db4"}, "tables": ["seat_evidence_findings"],
        "reason": "marks one rule's flagged findings on the days its run judged that it did not find: the rows of that "
                  "rule alone, behind judging_limits, the last statement before the commit"},
    "team_attach.attach_game:401": {
        "reading": "VALUE", "requested": True,
        "values": {"team_attach|RECORDS_2V2.text": "c01c394413fb35e6"}, "tables": ["team_evidence"],
        "reason": "a plain read of one room's records by the expression of ix_team_evidence_room; the visit has "
                  "VISIT_S"},
    "team_attach.attach_game:403": {
        "reading": "VALUE", "requested": True,
        "values": {"team_attach|RECORDS_FFA.text": "ef218e80474ab748"}, "tables": ["team_evidence"],
        "reason": "as the 2v2 read, for one record key of the room"},
    "team_attach.attach_pass:663": {
        "reading": "VALUE", "requested": True,
        "values": {"team_attach|ATTACH_CANDIDATES.text": "03e0644dafd2fa6a"},
        "tables": ["team_evidence", "team_evidence_games"],
        "reason": "a plain read of the games with work, bounded by LIMIT CAST(:lim AS int) and by the time of the "
                  "attaching"},
    # J20: what is owed of deleted accounts, the closed games of the card windows, and the candidates of the four lanes.
    # Each VALUE text is put together at import from literals of its module and the parts it shares (seat_evidence's
    # open_pair and open_or_untied, models.player_ban_active_sql); j20_failures scans them whole.
    # The worker runs these thirteen; an account's deletion, behind that account's own key, runs _find and take_out too.
    # ban_sweep_tables has no table of theirs as live state that a ban must end.
    # The four of main.py, built at import from literals of main.py alone, for the copies of a deleted account's name.
    # ban_sweep_tables: a ban leaves every one of these tables as it is. j20_name_failures scans each built text.
    "main._name_ids:98113": {
        "reading": "VALUE", "requested": True, "values": {"main|_NAMES_IDS.texts": "2ff7acf76fc7c487"},
        "tables": ["admin_alerts", "artist_actions", "artist_users", "bridge_mutes", "bug_report_events", "bug_reports",
                   "chat_mutes", "pending_channel_posts", "players", "tournament_notices"],
        "reason": "plain reads of the ids that stand beside a name and have no living account; the worker's look runs "
                  "each in a transaction of its own behind _NAMES_LIMITS"},
    "main._name_gone:98144": {
        "reading": "VALUE", "requested": True, "values": {"main|_NAMES_GONE.texts": "a1cd65df166069e3"},
        "tables": ["admin_actions", "bug_reports", "players", "tournament_matches", "tournament_notices",
                   "tournament_signups"],
        "reason": "plain reads of the deleted accounts that a step finds a row of by the account's key or its new id; the "
                  "worker's look runs each in a transaction of its own behind _NAMES_LIMITS"},
    "main._name_step:97943": {
        "reading": "VALUE", "requested": True, "writes": True, "locks_rows": True,
        "values": {"main|_DELETION_NAME_STEPS.changes": "fc1bff5ae0ecef2a"},
        "tables": ["admin_actions", "admin_alerts", "artist_actions", "artist_users", "bridge_mutes", "bug_report_events",
                   "bug_reports", "chat_mutes", "pending_channel_posts", "tournament_matches", "tournament_notices",
                   "tournament_signups"],
        "reason": "each takes a deleted account's name out of the rows it finds and locks with SKIP LOCKED: it waits for "
                  "no row, and it changes the text beside an id, no state of anything"},
    "main._name_step:97945": {
        "reading": "VALUE", "requested": True, "values": {"main|_DELETION_NAME_STEPS.asks": "70ceebc6ca2d7e59"},
        "tables": ["admin_actions", "admin_alerts", "artist_actions", "artist_users", "bridge_mutes", "bug_report_events",
                   "bug_reports", "chat_mutes", "pending_channel_posts", "tournament_matches", "tournament_notices",
                   "tournament_signups"],
        "reason": "asks without a lock whether such a row is left, which another transaction held"},
    "evidence_forget._find:124": {
        "reading": "WIDEST", "reach": "6bdd4a163e8cb44f",
        "tables": ["card_contrib", "card_evidence", "card_hand_outside", "card_phase_outside", "card_player_daily",
                   "client_compat_events", "combat_contrib", "combat_evidence", "combat_player_daily",
                   "identity_clock_evidence", "movement_evidence", "seat_evidence", "team_evidence",
                   "team_evidence_others"],
        "reason": "built at import for the six names of TEXTS alone, fewer than the pin holds: it locks, in id order, "
                  "the other players' records of games with a deleted account that hold its Steam id, to take the id out"},
    "evidence_forget._strays:419": {
        "reading": "WIDEST", "reach": "1129971b645546d1",
        "tables": ["card_contrib", "card_evidence", "card_hand_outside", "card_phase_outside", "card_player_daily",
                   "client_compat_events", "combat_contrib", "combat_evidence", "combat_player_daily",
                   "identity_clock_evidence", "movement_evidence", "players", "seat_evidence", "team_evidence",
                   "team_evidence_others"],
        "reason": "built at import for the six names of TEXTS alone, fewer than the pin holds: a plain read of the "
                  "records of games with accounts deleted lately; the worker runs it behind judging_limits"},
    "evidence_forget.take_out:314": {
        "reading": "VALUE", "requested": True, "locks_rows": True,
        "values": {"evidence_forget|FINDINGS_HELD.text": "440aaf5f7667027c"}, "tables": ["seat_evidence_findings"],
        "reason": "the findings whose key names the deleted account, locked in id order before each is cut or removed; "
                  "a deletion's own deadline or judging_limits bounds the wait"},
    "evidence_forget.strays:467": {
        "reading": "VALUE", "requested": True,
        "values": {"evidence_forget|BANNED.text": "0e31dd9ed4b3e9ac"}, "tables": ["player_bans"],
        "reason": "a plain read of the standing bans: the moderators' log keeps the lines of an id that is banned now"},
    "evidence_forget._left:527": {
        "reading": "VALUE", "requested": True,
        "values": {"evidence_forget|OWN_LEFT.text": "4b4e86a4204b994a"},
        "tables": ["card_contrib", "card_evidence", "card_hand_outside", "card_phase_outside", "card_player_daily",
                   "client_compat_events", "combat_contrib", "combat_evidence", "combat_player_daily",
                   "identity_clock_evidence", "movement_evidence", "players", "seat_evidence", "team_evidence",
                   "team_evidence_games"],
        "reason": "a plain read of the ids of deleted accounts that still have records or sums; the worker's sweep runs "
                  "it behind judging_limits"},
    "evidence_forget._left:529": {
        "reading": "VALUE", "requested": True,
        "values": {"evidence_forget|FINDINGS.text": "398c4073c587ecf7"}, "tables": ["seat_evidence_findings"],
        "reason": "take_out's read without its lock: the findings whose key names a deleted account, to say what is "
                  "still owed"},
    "evidence_forget._older:563": {
        "reading": "VALUE", "requested": True,
        "values": {"evidence_forget|BANNED.text": "0e31dd9ed4b3e9ac"}, "tables": ["player_bans"],
        "reason": "the same read as in strays: while a ban from before a deletion stands, the records without a name "
                  "from that time wait"},
    "card_evidence._closed_days:691": {
        "reading": "VALUE", "requested": True,
        "values": {"card_evidence|_CLOSED_DAYS.text": "6a93ee5b37e1278f"}, "tables": ["card_contrib", "players"],
        "reason": "a plain read of the days on which a subject's sums miss a game closed by a deletion; a card visit "
                  "runs it behind judging_limits"},
    "card_evidence._on_closed:698": {
        "reading": "VALUE", "requested": True,
        "values": {"card_evidence|_ON_CLOSED.text": "02be72410835b6fd"},
        "tables": ["card_contrib", "players", "seat_evidence_findings"],
        "reason": "a plain read of the card findings that rest on such a game, so that a visit leaves them as they "
                  "are; behind judging_limits"},
    "card_evidence.games_pass:1012": {
        "reading": "VALUE", "requested": True,
        "values": {"card_evidence|_CANDIDATES.text": "77717122b3598481"},
        "tables": ["card_contrib", "card_evidence", "card_games", "card_pool_registry", "players",
                   "seat_evidence_findings"],
        "reason": "a plain read of the card lane's games with work, bounded by LIMIT CAST(:lim AS int); each visit has "
                  "a session of its own"},
    "combat_evidence.games_pass:534": {
        "reading": "VALUE", "requested": True,
        "values": {"combat_evidence|_CANDIDATES.text": "bb23e0f5c66549da"},
        "tables": ["combat_evidence", "combat_games", "players"],
        "reason": "as the card lane's read, for the combat lane; bounded by LIMIT"},
    "identity_clock_evidence.ice_games_pass:731": {
        "reading": "VALUE", "requested": True,
        "values": {"identity_clock_evidence|_ICE_CANDIDATES.text": "48ead42cde1162a3"},
        "tables": ["identity_clock_evidence", "identity_clock_games", "players", "seat_evidence"],
        "reason": "as the card lane's read, for the identity and clock lane; bounded by LIMIT"},
    "seat_evidence.games_pass:1579": {
        "reading": "VALUE", "requested": True,
        "values": {"seat_evidence|_CANDIDATES.text": "624a1421d1ac20c2"},
        "tables": ["players", "seat_evidence", "seat_evidence_games"],
        "reason": "as the card lane's read, for the seat lane; bounded by LIMIT"},
}


def judged_table_failures(rows, vals):
    """every place judged or remaining that the table does not hold, or whose pin no longer holds."""
    by = _rows_by_key(rows)
    out = []
    open_places = {k for k, r in by.items() if r["verdict"] in ("judged", "remaining")}
    for k in sorted(open_places - set(JUDGED)):
        out.append("%s: %s and not in the judged table" % (k, by[k]["verdict"]))
    for k in sorted(set(JUDGED) - open_places):
        out.append("%s: in the judged table and no longer open (%s)" % (k, by[k]["verdict"] if k in by else "gone"))
    for k, j in sorted(JUDGED.items()):
        r = by.get(k)
        if r is None:
            continue
        if j["reading"] == "VALUE":
            keys = sorted(j["values"]) if j.get("requested") else r.get("judged_values", [])
            got = {key: _digest([_value_text((vals.get(key) or {}).get("value") or "")]) for key in keys}
            if got != j["values"]:
                out.append("%s: the values' digests are %s, the pin %s" % (k, got, j["values"]))
            if "causes" in j:
                causes = sorted({"%s: %s" % tuple(c) for c in r.get("causes", [])})
                if causes != j["causes"]:
                    out.append("%s: the causes are %s, the pin %s" % (k, causes, j["causes"]))
        elif j["reading"] == "BLANK":
            if r["place"].split(": ", 1)[1].split(" ", 1)[1] != repr(j["expression"]):
                out.append("%s: the expression is not the pinned one" % k)
            for name, pin in (("_JANITOR_EXPLAIN_WORDS", j["explain_words"]),
                              ("_JANITOR_SESSION_WORDS", j["session_words"])):
                if vals["main|" + name]["value"] != pin:
                    out.append("%s: %s is %s, the pin %s" % (k, name, vals["main|" + name]["value"], pin))
        elif j["reading"] == "WIDEST":
            if r.get("reach_digest", "")[:16] != j["reach"] or r.get("widest_tables") != j["tables"]:
                out.append("%s: the reach %s / tables %s are not the pinned %s / %s" % (
                    k, r.get("reach_digest", "")[:16], r.get("widest_tables"), j["reach"], j["tables"]))
    return out


def test_every_open_place_is_judged_with_its_pin_holding(base):
    ns, vals, _rows = base
    bad = judged_table_failures(ns["rows"], vals)
    assert bad == [], "\n".join(bad)          # every place by name: the short summary cuts a list


# ---- J10: main.read, the triage handle's method, judged by its callers --------------------------------
# ALT-BAN-1 on main e2b485d9 (2026-11-25), measured by this module's walk on the merged tree: "_rgn_os": 1 is new,
# geo_region._rgn_read's os.read under the reader's private name of the os module (the lane's tip af4693d6 reads
# the same table; main reads none). The stack of 2026-11-29 (QSCRUB-1, item 43), measured by this module's walk at
# B 05c4a5f1 and at the merged tree: "h": 22 to 25, each h the handle parameter: admin_list_quarantine's read and
# _qscrub_triage_ledger's two slot reads (_QSCRUB_SQL_SLOT_REFS, _QSCRUB_SQL_SLOT_PLAYERS).
# Small batch 3 (2 Jan 2027): the four reads of the face cache in main and its own one in pc_portrait stand on a thread, handed
# over by name, `in_lookup(cache.read, key)`; the motion cache's three stand so since the pictures came (asyncio.to_thread).
# _read_calls counts a read that is handed over with what stands behind it like the call it becomes.
READ_RECEIVERS = {"_pc_face_cache": 4, "_pc_motion_cache": 3, "_rgn_os": 1, "f": 3, "h": 25, "os": 1, "resp": 1, "self": 1}
READ_RECEIVER_REASONS = {
    "_pc_face_cache": "the face cache object: reads stored bytes by key",
    "_pc_motion_cache": "the motion picture's cache object: reads stored bytes by key",
    "_rgn_os": "os.read on the region file's descriptor (geo_region, the os module under its private name)",
    "f": "an open file: reads its bytes or text",
    "self": "pc_portrait's cache class reading its own entry by key",
    "resp": "an HTTP response: reads its body",
    "os": "os.read on a file descriptor (review_rules)",
}
# The seats of a held 1v2 and of a held 1v1 report in _QSCRUB_SQL_SLOT_REFS: the text alone moved, no reading is new.
HANDLE_READINGS = "ae0a78b287265419"


def _handed_reads(c, made):
    """The reads that the call `c` hands over, each as the call it becomes: f(x.read, key) is x.read(key). `made` keeps one node
    a place, so a place inside a nested function is one place."""
    for k, a in enumerate(c.args):
        rest, keys = c.args[k + 1:], c.keywords
        if isinstance(a, ast.Attribute) and a.attr == "read" and (rest or keys):
            yield made.setdefault(id(a), ast.copy_location(ast.Call(func=a, args=rest, keywords=keys), a))


def _read_calls(srcs):
    out, made = [], {}
    for m, s in srcs.items():
        tr = ast.parse(s)
        for fn in ast.walk(tr):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for c in ast.walk(fn):
                    if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "read" \
                            and (c.args or c.keywords):
                        out.append((m, fn, c))
                    if isinstance(c, ast.Call):
                        out += [(m, fn, h) for h in _handed_reads(c, made)]
    return out


def _innermost(calls):
    """each call once, with its innermost enclosing function."""
    best = {}
    for m, fn, c in calls:
        k = id(c)
        if k not in best or fn.lineno > best[k][1].lineno:
            best[k] = (m, fn, c)
    return list(best.values())


def handle_read_failures(srcs, ns):
    calls = _innermost(_read_calls(srcs))
    out = []
    table = Counter(ast.unparse(c.func.value) for _m, _f, c in calls)
    if dict(table) != READ_RECEIVERS:
        out.append("the receiver table is %s, the pin %s" % (dict(sorted(table.items())), READ_RECEIVERS))
    for r in table:
        if r != "h" and r not in READ_RECEIVER_REASONS:
            out.append("a receiver with no reason: %s" % r)
    texts = []
    for m, fn, c in calls:
        if ast.unparse(c.func.value) != "h":
            continue
        where = "%s.%s:%d" % (m, fn.name, c.lineno)
        params = {a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs}
        binds = [n for n in ast.walk(fn) if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For,
                                                            ast.With, ast.NamedExpr))
                 and any(isinstance(s, ast.Name) and s.id == "h" and isinstance(s.ctx, ast.Store)
                         for s in ast.walk(n.target if not isinstance(n, (ast.Assign, ast.With))
                                           else (ast.Tuple(elts=n.targets, ctx=ast.Store())
                                                 if isinstance(n, ast.Assign) else n)))]
        handle = [n for n in binds if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                  and isinstance(n.value.func, ast.Name) and n.value.func.id == "_TriageReadHandle"]
        if not (("h" in params and not binds) or ("h" not in params and len(binds) == 1 and handle)):
            out.append("%s: h is not the handle (a parameter, or bound once from _TriageReadHandle)" % where)
            continue
        got = ns["exact_texts"](c.args[0], fn, m) if c.args else None
        if got is None:
            out.append("%s: the first argument does not read: %s" % (where, ast.unparse(c.args[0])[:80]))
            continue
        texts += got
    if not out and _digest(texts) != HANDLE_READINGS:
        out.append("the 25 readings' digest is %s, the pin %s" % (_digest(texts), HANDLE_READINGS))
    return out, texts


def test_j10_the_handle_read_is_judged_by_its_callers(base):
    ns, _vals, _rows = base
    bad, _texts = handle_read_failures(_api_sources(), ns)
    assert bad == []


def test_j10_a_read_that_is_handed_over_is_judged_like_a_call(base):
    """A read by a name nobody gave a reason for, and one of the triage handle in a function that has no such handle."""
    ns, _vals, _rows = base
    srcs = _api_sources()
    srcs["main"] += ("\n\nasync def _planted(x, s):\n    await asyncio.to_thread(x.read, s)\n"
                     "\n\nasync def _planted_too(s):\n    await asyncio.to_thread(h.read, s)\n")
    bad, _texts = handle_read_failures(srcs, ns)
    assert "a receiver with no reason: x" in bad
    assert any(b.startswith("main._planted_too:") and "h is not the handle" in b for b in bad), bad


# ---- J11: seat_evidence.sitting_pass, judged by its templates ------------------------------------------
# Set 5 (24 Dec 2026) moved the digest and nothing else of the reading: sit_binomial_vs_own takes a player's other days
# as a sum less the day's own (CTEs of its own rows), and _scope has one word for the days.
SITTING_READING = {"lock_words": [], "tables": ["matches", "ranked_series"],
                   "digest": "2b079e3ade2bb59f"}


def _operator_defs(src, names):
    tr = ast.parse(src)
    return [n for n in tr.body if isinstance(n, ast.FunctionDef) and n.name in names], tr


def _string_constants(fn):
    doc = ast.get_docstring(fn, clean=False)
    out = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value != doc:
            out.append(n.value)
    return out


SITTING_FORMAT_CONSTANTS = {
    "DAY": "the UTC day expression: a module constant, one of the four constants the reading reads",
}
SITTING_LENGTH_ROWS = [
    ["sitting.binomial_vs_own", "edges", "ELSE %d END"],
    ["sitting.binomial_vs_own", "edges", "WHEN xp < CAST(:edge_%d AS numeric) THEN %d"],
]
_CONVERSION = re.compile(r"%(?:\([^)]*\))?[-#0 +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[hlL]?(.)")


def sitting_argument_failures(d, op_name, helpers, constants):
    """RULING-CENSUS-7 section 3, by ast over one sitting operator: every a[...] stands as (1) an argument of
    R, (2) an argument of _pop, or (3) the argument of len(...) where that len(...) is the argument of
    range(...) in a for statement's iterator or a value of a % format; every % format has a string constant
    on its left whose conversions are all %d, with only such loop variables or such len(...) on its right,
    or formats named module constants (SITTING_FORMAT_CONSTANTS). Returns (failures, shape-3 rows)."""
    a, r_name = d.args.args[0].arg, d.args.args[1].arg
    parents = {id(c): p for p in ast.walk(d) for c in ast.iter_child_nodes(p)}
    out, rows = [], set()

    def where(n):
        return "review_measures.%s:%d" % (d.name, n.lineno)

    def key_of(sub):
        s = sub.slice
        return s.value if isinstance(s, ast.Constant) and isinstance(s.value, str) else None

    def is_len_of_arg(n):
        return (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "len"
                and len(n.args) == 1 and not n.keywords and isinstance(n.args[0], ast.Subscript)
                and isinstance(n.args[0].value, ast.Name) and n.args[0].value.id == a
                and key_of(n.args[0]) is not None)

    def is_mod(n):
        return isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod)

    def stores(name):
        return [m for m in ast.walk(d) if isinstance(m, ast.Name) and m.id == name and isinstance(m.ctx, ast.Store)]

    loops = {}
    for n in ast.walk(d):
        if (isinstance(n, ast.For) and isinstance(n.target, ast.Name) and isinstance(n.iter, ast.Call)
                and isinstance(n.iter.func, ast.Name) and n.iter.func.id == "range" and len(n.iter.args) == 1
                and not n.iter.keywords and is_len_of_arg(n.iter.args[0]) and len(stores(n.target.id)) == 1):
            loops[n.target.id] = (n, key_of(n.iter.args[0].args[0]))

    for n in ast.walk(d):
        if not (isinstance(n, ast.Name) and n.id == a):
            continue
        sub = parents.get(id(n))
        if not (isinstance(sub, ast.Subscript) and sub.value is n and key_of(sub) is not None):
            out.append("%s: the argument parameter is used other than as a[<name>]: %s"
                       % (where(n), ast.unparse(sub if sub is not None else n)[:80]))
            continue
        call = parents.get(id(sub))
        if (isinstance(call, ast.Call) and call.args and call.args[0] is sub and isinstance(call.func, ast.Name)
                and (call.func.id == r_name
                     or call.func.id == "_pop" and _registry_name_helper(helpers.get("_pop")))):
            continue
        if is_len_of_arg(call):
            up = parents.get(id(call))
            loop = parents.get(id(up))
            if (isinstance(up, ast.Call) and isinstance(up.func, ast.Name) and up.func.id == "range"
                    and len(up.args) == 1 and up.args[0] is call and isinstance(loop, ast.For) and loop.iter is up):
                continue
            if is_mod(up) and up.right is call:
                continue
            if isinstance(up, ast.Tuple) and is_mod(parents.get(id(up))) and parents[id(up)].right is up:
                continue
        out.append("%s: a rule argument reaches the text other than as a registry name given to R, a name "
                   "through _pop, or the length of a list argument as digits: %s"
                   % (where(n), ast.unparse(call if call is not None else sub)[:80]))

    for n in ast.walk(d):
        if not is_mod(n):
            continue
        values = list(n.right.elts) if isinstance(n.right, ast.Tuple) else [n.right]
        if not (isinstance(n.left, ast.Constant) and isinstance(n.left.value, str)):
            out.append("%s: a %% format whose left is not a string constant: %s" % (where(n), ast.unparse(n)[:80]))
            continue
        if all(isinstance(v, ast.Name) and v.id in SITTING_FORMAT_CONSTANTS and v.id in constants
               and not stores(v.id) for v in values):
            continue
        convs = [c for c in _CONVERSION.findall(n.left.value) if c != "%"]
        if any(c != "d" for c in convs):
            out.append("%s: a %% format with a conversion other than %%d: %r" % (where(n), n.left.value))
            continue
        keys = set()
        for v in values:
            if isinstance(v, ast.Name) and v.id in loops and any(m is n for m in ast.walk(loops[v.id][0])):
                keys.add(loops[v.id][1])
            elif is_len_of_arg(v):
                keys.add(key_of(v.args[0]))
            else:
                out.append("%s: a %%d value that is neither a loop variable of range(len(a[...])) nor "
                           "len(a[...]): %s" % (where(n), ast.unparse(v)[:80]))
                break
        else:
            rows.update((op_name, k, n.left.value) for k in keys)
    return out, rows


def _text_reading(texts, ns):
    words = sorted({w.upper() for t in texts for w in ns["LOCK_RX"].findall(t)})
    tables = sorted({tb for t in texts for tb, rx in ns["TABLE_RX"].items() if rx.search(t)})
    return {"lock_words": words, "tables": tables, "digest": _digest(texts)}


def sitting_failures(srcs, vals, ns):
    """the reading over the registry's sitting operators, their registered parts and the four constants;
    the argument check of RULING-CENSUS-7 section 3 over every operator; the shape-3 rows against their pin."""
    s = vals["__sitting__"]["value"]
    names = {fname: op for op, fname in s["operators"]}
    defs, tr = _operator_defs(srcs["review_measures"], set(names))
    out = []
    if {d.name for d in defs} != set(names):
        out.append("an operator is not a module-level def of review_measures: %s" % sorted(names))
    helpers = {n.name: n for n in tr.body if isinstance(n, ast.FunctionDef)}
    rows = set()
    for d in defs:
        bad, got = sitting_argument_failures(d, names[d.name], helpers, s["constants"])
        out += bad
        rows |= got
    if sorted(list(r) for r in rows) != SITTING_LENGTH_ROWS:
        out.append("the length rows are %s, the pin %s" % (sorted(list(r) for r in rows), SITTING_LENGTH_ROWS))
    texts = [t for d in defs for t in _string_constants(d)]
    texts += [p for _k, (_kind, parts) in sorted(s["parts"].items()) for p in parts]
    texts += [v for _k, v in sorted(s["constants"].items())]
    reading = _text_reading(texts, ns)
    if reading != SITTING_READING:
        out.append("the sitting reading is %s, the pin %s" % (reading, SITTING_READING))
    return out, reading


def _registry_name_helper(fn):
    """a helper whose first parameter is used only as the iterable of loops whose target is used only as
    the first argument of the registry lookup R (review_measures._pop)."""
    if fn is None or len(fn.args.args) < 2:
        return False
    p, r_name = fn.args.args[0].arg, fn.args.args[1].arg
    loops = [n for n in ast.walk(fn) if isinstance(n, ast.For) and isinstance(n.iter, ast.Name) and n.iter.id == p]
    uses = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == p]
    if not loops or len(uses) != len(loops):
        return False
    for lp in loops:
        if not isinstance(lp.target, ast.Name):
            return False
        tgt = lp.target.id
        calls = [c for c in ast.walk(lp) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                 and c.func.id == r_name and c.args and isinstance(c.args[0], ast.Name) and c.args[0].id == tgt]
        names = [n for n in ast.walk(lp) if isinstance(n, ast.Name) and n.id == tgt and n is not lp.target]
        if len(names) != len(calls):
            return False
    return True


def test_j11_the_sitting_pass_is_judged_by_its_templates(base):
    ns, vals, _rows = base
    bad, _reading = sitting_failures(_api_sources(), vals, ns)
    assert bad == []


def _rm_sources(old, new):
    srcs = _api_sources()
    assert srcs["review_measures"].count(old) == 1, old
    srcs["review_measures"] = srcs["review_measures"].replace(old, new)
    return srcs


_J11_MUTANTS = [
    ("an argument's value formatted by %s into the text",
     'case.append("ELSE %d END" % len(a["edges"]))',
     'case.append("ELSE %d END %s" % (len(a["edges"]), a["strata_label"]))'),
    ("an argument's value joined into the text by an f-string",
     "WHEN na >= CAST(:base_min AS int) THEN 'all' END basis FROM base)",
     "WHEN na >= CAST(:base_min AS int) THEN '{a['strata_label']}' END basis FROM base)"),
    ("a %s conversion beside the %d ones",
     '"WHEN xp < CAST(:edge_%d AS numeric) THEN %d" % (i, i)',
     '"WHEN xp < CAST(:edge_%d AS numeric) THEN %s" % (i, i)'),
    ("a subscript passed to a function that is neither R nor _pop",
     'x1, x2 = R(a["stratify"], "side").data',
     'x1, x2 = R(str(a["stratify"]), "side").data'),
]


@pytest.mark.parametrize("why,old,new", _J11_MUTANTS, ids=[m[0] for m in _J11_MUTANTS])
def test_j11_each_mutant_turns_the_argument_check_red(base, why, old, new):
    ns, vals, _rows = base
    bad, _reading = sitting_failures(_rm_sources(old, new), vals, ns)
    assert [b for b in bad if b.startswith("review_measures.sit_binomial_vs_own:")], (why, bad)


def test_j11_control_renaming_the_loop_variable_leaves_the_check_green(base):
    ns, vals, _rows = base
    old = ('    for i in range(len(a["edges"])):\n'
           '        case.append("WHEN xp < CAST(:edge_%d AS numeric) THEN %d" % (i, i))\n')
    new = old.replace("for i in", "for k in").replace("(i, i)", "(k, k)")
    bad, _reading = sitting_failures(_rm_sources(old, new), vals, ns)
    assert bad == []


# ---- J17: mode_evidence._day_rows, a day of 2v2 or FFA, judged by its templates ------------------------
# What J11 is for the 1v1 days. A mode operator hands its arguments whole to _mode_rows, which gives them to
# the registry lookup R alone, so a rule's argument is never text. The texts: the operators' own, _mode_rows',
# every part of the modes and counters, and the four constants.
MODE_HELPER = "_mode_rows"
MODE_FIELDS = {"operator": ["SCOPE_DAYS_BACK", "rows"], "helper": ["DAY", "games", "seats.format(f=f, h=h)"]}
MODE_READING = {"lock_words": [],
                "tables": ["ffa_lobbies", "ffa_match_players", "ffa_matches", "players", "team_match_telemetry",
                           "team_matches", "team_series"],
                "digest": "a00040ff3758183d"}
# the kinds of the registry: those J11 and J17 read, and those whose entries hold no statement text
SQL_KINDS = {"sitting", "side", "row", "reporter", "population", "mode_sitting", "mode", "counter"}
NO_SQL_KINDS = {"measure", "operator", "params", "core"}


def mode_argument_failures(defs, helper):
    """By ast over the mode operators and _mode_rows: an operator's argument parameter stands only as the first
    argument of _mode_rows(a, R, <word>, <word>), _mode_rows' only as R(a[...], ...); the fields of their
    f-strings are the pinned ones, and nothing is put together by an operator (+ or %)."""
    out = []
    for d in list(defs) + [helper]:
        a, r_name = d.args.args[0].arg, d.args.args[1].arg
        parents = {id(c): p for p in ast.walk(d) for c in ast.iter_child_nodes(p)}

        def called(n, name):
            c = parents.get(id(n))
            return c if (isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == name
                         and c.args and c.args[0] is n) else None

        for n in ast.walk(d):
            if isinstance(n, ast.BinOp):
                out.append("review_measures.%s: a text put together by an operator: %s" % (d.name, ast.unparse(n)[:80]))
            if not (isinstance(n, ast.Name) and n.id == a):
                continue
            up = parents.get(id(n))
            if d is helper:
                good = isinstance(up, ast.Subscript) and up.value is n and called(up, r_name) is not None
            else:
                c = called(n, MODE_HELPER)
                good = (c is not None and len(c.args) == 4 and not c.keywords and isinstance(c.args[1], ast.Name)
                        and c.args[1].id == r_name
                        and all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in c.args[2:]))
            if not good:
                out.append("review_measures.%s: a rule argument is used other than as a registry name given to R: %s"
                           % (d.name, ast.unparse(up if up is not None else n)[:80]))
        fields = sorted({ast.unparse(n.value) for n in ast.walk(d) if isinstance(n, ast.FormattedValue)})
        want = MODE_FIELDS["helper" if d is helper else "operator"]
        if fields != want:
            out.append("review_measures.%s: the fields of its text are %s, the pin %s" % (d.name, fields, want))
    return out


def mode_failures(srcs, vals, ns):
    """(failures, reading) of the mode operators, _mode_rows, their registered parts and the four constants."""
    s = vals["__mode_sitting__"]["value"]
    names = {fname for _op, fname in s["operators"]}
    defs, tr = _operator_defs(srcs["review_measures"], names)
    (helper,) = [n for n in tr.body if isinstance(n, ast.FunctionDef) and n.name == MODE_HELPER]
    out = []
    if not names or {d.name for d in defs} != names:
        out.append("a mode operator is not a module-level def of review_measures: %s" % sorted(names))
    out += mode_argument_failures(defs, helper)
    texts = [t for d in defs + [helper] for t in _string_constants(d)]
    texts += [p for _k, (_kind, parts) in sorted(s["parts"].items()) for p in parts]
    texts += [v for _k, v in sorted(s["constants"].items())]
    reading = _text_reading(texts, ns)
    if reading != MODE_READING:
        out.append("the mode reading is %s, the pin %s" % (reading, MODE_READING))
    return out, reading


def test_j17_the_mode_statements_are_judged_by_their_templates(base):
    ns, vals, _rows = base
    bad, _reading = mode_failures(_api_sources(), vals, ns)
    assert bad == [], "\n".join(bad)


_J17_TEXT = [
    ("a lock in an operator's text", "SELECT pid subject, d, n games, aa trials, hh successes, rate,",
     "SELECT pid subject, d, n games, aa trials, hh successes, rate /* FOR SHARE */,", ["FOR"], []),
    ("a further table in an operator's text", "nd AS (SELECT fd.*, ns.others FROM fd LEFT JOIN ns",
     "nd AS (SELECT fd.*, ns.others, (SELECT count(*) FROM gold_transactions) FROM fd LEFT JOIN ns", [],
     ["gold_transactions"]),
    ("a further table in the rows every mode reads", "WITH gm AS ({games}),",
     "WITH gm AS ({games}), wx AS (SELECT * FROM bets),", [], ["bets"]),
]


@pytest.mark.parametrize("why,old,new,words,tables", _J17_TEXT, ids=[m[0] for m in _J17_TEXT])
def test_j17_a_new_lock_word_or_table_is_seen(base, why, old, new, words, tables):
    ns, vals, _rows = base
    bad, reading = mode_failures(_rm_sources(old, new), vals, ns)
    assert reading["lock_words"] == words and reading["tables"] == sorted(MODE_READING["tables"] + tables), reading
    assert [b for b in bad if b.startswith("the mode reading is ")]


@pytest.mark.parametrize("name,text,words,tables", [
    ("counter.shots_hit", "t.bullets_hit FOR SHARE", ["FOR"], []),
    ("mode.2v2", "SELECT 1 FROM team_queue", [], ["team_queue"])])
def test_j17_a_new_lock_word_or_table_in_a_registered_part_is_seen(base, name, text, words, tables):
    ns, vals, _rows = base
    v2 = json.loads(json.dumps(vals))
    v2["__mode_sitting__"]["value"]["parts"][name][1].append(text)
    _bad, reading = mode_failures(_api_sources(), v2, ns)
    assert reading["lock_words"] == words and reading["tables"] == sorted(MODE_READING["tables"] + tables), reading


_J17_ARGUMENTS = [
    ("an operator writes an argument into its text", "AS (SELECT pid, sum(n) n, sum(aa) aa, sum(hh) hh FROM dy",
     "AS (SELECT pid, sum(n) n, sum(aa) aa, sum(hh) hh, {a['z']} zz FROM dy"),
    ("the rows' helper writes an argument into its text", "WITH gm AS ({games}),", "WITH gm AS ({games} {a['mode']}),"),
    ("the rows' helper looks a changed name up", '    (f,) = R(a[den], "counter").data\n',
     '    (f,) = R(str(a[den]), "counter").data\n'),
]


@pytest.mark.parametrize("why,old,new", _J17_ARGUMENTS, ids=[m[0] for m in _J17_ARGUMENTS])
def test_j17_each_mutant_turns_the_argument_check_red(base, why, old, new):
    ns, vals, _rows = base
    bad, _reading = mode_failures(_rm_sources(old, new), vals, ns)
    assert [b for b in bad if "a rule argument is used other than" in b], (why, bad)


def test_j17_control_a_word_of_a_docstring_leaves_the_reading(base):
    ns, vals, _rows = base
    _bad, first = mode_failures(_api_sources(), vals, ns)
    _bad, again = mode_failures(_rm_sources("a partner is no witness.", "a partner is NOT a witness."), vals, ns)
    assert again == first


def kind_failures(kinds):
    """The kinds of the registry that neither J11 nor J17 reads and that are not named as holding no text."""
    return sorted(set(kinds) - SQL_KINDS - NO_SQL_KINDS)


def test_every_kind_of_the_registry_is_read_or_holds_no_statement_text(base):
    _ns, vals, _rows = base
    kinds = vals["__mode_sitting__"]["value"]["kinds"]
    assert SQL_KINDS <= set(kinds) and kind_failures(kinds) == []
    assert kind_failures(kinds + ["other_sitting"]) == ["other_sitting"]


# ---- one mutant per form, and a control per family ----------------------------------------------------
_BAN_LOCK = ["main._ban_void_lock:54857", "main._ban_void_lock:54861", "main._ban_void_lock:54864",
             "main._ban_void_lock:54867"]
_RANKED = '"ranked_series": {"active": "live", "completed": "terminal", "abandoned": "terminal"},'
_CHECKS = '    checks = {\n'
_OWN_CHECKS = '    o3_audit_checks = {\n'
_OWN_LOOP = ('        for label, body in checks.items():\n', '        for label, body in o3_audit_checks.items():\n')
_SETS = '        sets.append("present_at = CAST(:now AS timestamptz)")\n'
_PC_RETURN = '    return _PC_PRINT_FACE_SELECT.replace(frag, cols, 1) + _pc_motion_servable_joins("s")\n'
_PC_PLACES = ["main._pc_bot_face_row:38662", "main._pc_motion_atlas_job:40644", "main.pc_face_motion_atlas:40722",
              "main.pc_face_motion_read:40688"]
_FLAG_PLACE = "flag_evidence.fetch_flag_context_rows:363"
_ASM_PLACE = "main._asm_census_write:70914"
_AUDIT_PLACE = "main._run_service_policy_audit:84632"


FORMS = ("DICT_PARTS", "EXPANSION", "PARAM", "MUTATION", "VALUE")
_FORM_BASE = {}


def _form_run(form, vals, srcs=None):
    """one run with this form alone: a form's mutant is judged by that form, never pre-empted by another."""
    return _run(srcs if srcs is not None else _api_sources(), values=vals,
                switches={f: f == form for f in FORMS})


def _form_base(form, vals):
    if form not in _FORM_BASE:                    # the rows alone: a whole namespace per form outgrows the cap
        _FORM_BASE[form] = {"rows": _form_run(form, vals)["rows"]}
    return _FORM_BASE[form]


def _row_at(rows0, rows1, key):
    """the row of rows1 that stands for rows0's place `key`: the same module.function, the same rank by line
    among that function's places (a mutant that adds a line moves the line, never the rank)."""
    fn = key.rsplit(":", 1)[0]

    def of(rows):
        return sorted((r for r in rows if r["place"].split(": ")[0].rsplit(":", 1)[0] == fn),
                      key=lambda r: int(r["place"].split(": ")[0].rsplit(":", 1)[1]))
    a, b = of(rows0), of(rows1)
    assert len(a) == len(b), (key, len(a), len(b))
    return b[[r["place"].split(": ")[0] for r in a].index(key)]


def _verdicts_of(ns0, ns, keys):
    return {k: _row_at(ns0["rows"], ns["rows"], k)["verdict"] for k in keys}


def test_dict_parts_a_lock_word_in_the_part_that_does_not_reach_leaves_the_place_bounded(base):
    """The hole of _ban_live_statuses_sql reads the inner KEYS (the status words); the inner values (the
    classes) do not reach it, so a lock word there leaves the four places bounded."""
    _ns, vals, _rows = base
    ns0 = _form_base("DICT_PARTS", vals)
    assert set(_verdicts_of(ns0, ns0, _BAN_LOCK).values()) == {"bounded"}
    ns = _form_run("DICT_PARTS", vals, _sources(
        (_RANKED, _RANKED.replace('"abandoned": "terminal"', '"abandoned": "terminal FOR UPDATE"'))))
    assert set(_verdicts_of(ns0, ns, _BAN_LOCK).values()) == {"bounded"}


def test_dict_parts_the_same_word_in_the_part_that_reaches_ends_the_bound(base):
    _ns, vals, _rows = base
    ns0 = _form_base("DICT_PARTS", vals)
    ns = _form_run("DICT_PARTS", vals, _sources(
        (_RANKED, _RANKED.replace('"abandoned": "terminal"', '"abandoned FOR UPDATE": "terminal"'))))
    assert "bounded" not in set(_verdicts_of(ns0, ns, _BAN_LOCK).values())


def test_dict_parts_a_store_into_the_dictionary_ends_the_split(base):
    _ns, vals, _rows = base
    ns0 = _form_base("DICT_PARTS", vals)
    ns = _form_run("DICT_PARTS", vals, _sources(
        append='\n\ndef _o3_mutant_store():\n    BAN_RECORD_STATUSES["ranked_series"]["x"] = "live"\n'))
    assert "bounded" not in set(_verdicts_of(ns0, ns, _BAN_LOCK).values())


def test_expansion_a_further_value_holding_a_lock_clause_changes_a_verdict(base):
    _ns, vals, _rows = base
    # `checks` is also the name of a list that card_evidence and combat_evidence pass whole to stored_fault, and
    # the analyzer reads such a name as changed in every module: the place is judged by its pin (JUDGED). Here
    # the audit's dictionary has a name of its own, in the base and in the mutant, so that the form is read.
    ns0 = _form_run("EXPANSION", vals, _sources((_CHECKS, _OWN_CHECKS), _OWN_LOOP))
    ns = _form_run("EXPANSION", vals, _sources(
        (_CHECKS, _OWN_CHECKS + '        "o3_mutant": "SELECT id FROM players FOR UPDATE",\n'), _OWN_LOOP))
    a = _rows_by_key(ns0["rows"])[_AUDIT_PLACE]
    b = _row_at(ns0["rows"], ns["rows"], _AUDIT_PLACE)
    assert a["verdict"] == "expanded"
    assert b["verdict"] == "expanded" and b["verdict_set"] != a["verdict_set"]


_LOCK_CALLER = ('\n\nasync def _o3_mutant_caller(db):\n'
                '    return await fetch_flag_context_rows(db, "fm.id = 1 FOR UPDATE", {}, "fm.id", 1)\n')


def _locked(row):
    return row["verdict"] == "remaining" or any("True" in v.split("]")[0] for v in row.get("verdict_set", []))


def test_param_a_new_caller_passing_a_lock_statement_changes_a_verdict(base):
    _ns, vals, _rows = base
    ns0 = _form_base("PARAM", vals)
    a = _rows_by_key(ns0["rows"])[_FLAG_PLACE]
    assert not _locked(a), a
    b = _rows_by_key(_form_run("PARAM", vals, _sources(append=_LOCK_CALLER))["rows"])[_FLAG_PLACE]
    assert _locked(b), b


def test_param_under_every_switch_a_new_caller_passing_a_lock_statement_is_seen(base):
    """The mutant that found the def-identity defect: a hole's function was the reader's parse of the def, the
    caller index is keyed by the resolver's own, so the parameter had no caller and its empty reach was read
    as a number (patch 13). Under every switch the new caller must reach the place."""
    ns0, vals, _rows = base
    a = _rows_by_key(ns0["rows"])[_FLAG_PLACE]
    assert a["verdict"] == "expanded" and not _locked(a), a
    b = _rows_by_key(_run(_sources(append=_LOCK_CALLER), values=vals)["rows"])[_FLAG_PLACE]
    assert _locked(b), b


def test_param_a_caller_the_resolver_cannot_read_is_a_closed_failure_naming_it(base):
    _ns, vals, _rows = base
    ns = _form_run("PARAM", vals, _sources(append='\n\nasync def _o3_mutant_unread(db):\n'
                                                  '    return await fetch_flag_context_rows(db, _o3_nowhere(), {}, "fm.id", 1)\n'))
    r = _rows_by_key(ns["rows"])[_FLAG_PLACE]
    assert r["verdict"] == "remaining"
    assert any("main._o3_mutant_unread" in str(w) for _k, w in r.get("causes", [])), r.get("causes")


def test_param_a_parameter_no_call_passes_is_a_closed_failure_never_a_number(base):
    _ns, vals, _rows = base
    ns = _run(_sources(append='\n\nasync def _o3_uncalled(db, w):\n'
                              '    await db.execute(text(f"SELECT id FROM players WHERE {w}"))\n'), values=vals)
    rows = [r for r in ns["rows"] if r["place"].startswith("main._o3_uncalled:")]
    assert len(rows) == 1 and rows[0]["verdict"] == "remaining", rows
    assert any("no call of main._o3_uncalled" in str(w) for _k, w in rows[0].get("causes", [])), rows[0]


def test_mutation_a_lock_clause_appended_to_a_joined_local_list_ends_the_bound(base):
    _ns, vals, _rows = base
    ns0 = _form_base("MUTATION", vals)
    assert _rows_by_key(ns0["rows"])[_ASM_PLACE]["verdict"] == "bounded"
    ns = _form_run("MUTATION", vals, _sources((_SETS, _SETS + '        sets.append("x = 1 FOR UPDATE")\n')))
    assert _row_at(ns0["rows"], ns["rows"], _ASM_PLACE)["verdict"] != "bounded"


def test_mutation_a_subscript_store_of_a_lock_clause_ends_the_bound(base):
    _ns, vals, _rows = base
    ns0 = _form_base("MUTATION", vals)
    ns = _form_run("MUTATION", vals, _sources((_SETS, _SETS + '        sets[0] = "x = 1 FOR UPDATE"\n')))
    assert _row_at(ns0["rows"], ns["rows"], _ASM_PLACE)["verdict"] != "bounded"


_CONTROLS = {
    "DICT_PARTS": dict(edits=[(_RANKED, _RANKED.replace('"abandoned": "terminal"',
                                                        '"abandoned": "terminal", "forfeit": "terminal"'))]),
    "EXPANSION": dict(edits=[(_CHECKS, _CHECKS + '        "o3_control": "SELECT id FROM players",\n')]),
    "PARAM": dict(edits=[], append='\n\nasync def _o3_control_caller(db):\n'
                                   '    return await fetch_flag_context_rows(db, "fm.id = 1", {}, "fm.id", 1)\n'),
    "MUTATION": dict(edits=[(_SETS, _SETS + '        sets.append("x = 1")\n')]),
}


@pytest.mark.parametrize("form", sorted(_CONTROLS))
def test_control_of_each_form_alone_without_a_lock_word_leaves_every_count(base, form):
    _ns, vals, _rows = base
    ns0 = _form_base(form, vals)
    c = _CONTROLS[form]
    ns = _form_run(form, vals, _sources(*c["edits"], append=c.get("append", "")))
    assert _census_line(ns["rows"]) == _census_line(ns0["rows"])


def test_controls_a_change_of_each_family_without_a_lock_word_leaves_every_count(base):
    """One run under every switch holding the four controls: a status word with no lock word (DICT_PARTS), a
    further display value with no lock clause (EXPANSION), a new caller passing a plain predicate (PARAM), a
    plain text appended to the joined list (MUTATION)."""
    ns0, vals, _rows = base
    ns = _run(_sources(*[e for f in sorted(_CONTROLS) for e in _CONTROLS[f]["edits"]],
                       append=_CONTROLS["PARAM"]["append"]), values=vals)
    assert _census_line(ns["rows"]) == _census_line(ns0["rows"])


def test_value_a_module_level_text_gaining_a_lock_clause_changes_a_verdict(base, tmp_path):
    """The pc_face statement is read exactly through the child; the child imports the mutant."""
    ns0, _vals, _rows = base
    srcs = _sources((_PC_RETURN, _PC_RETURN.replace('_pc_motion_servable_joins("s")\n',
                                                    '_pc_motion_servable_joins("s") + " FOR UPDATE"\n')))
    ns, _v = _measure(srcs, str(tmp_path), main_text=srcs["main"])
    a, b = _rows_by_key(ns0["rows"]), _rows_by_key(ns["rows"])
    assert any(a[k]["verdict_set"] != b[k].get("verdict_set") for k in _PC_PLACES)


def test_value_control_a_name_with_a_second_binding_is_not_read_and_its_place_falls_back(base):
    ns0, vals, _rows = base
    ns = _run(_sources(append="\n\n_PC_PRINT_MOTION_SELECT = _PC_PRINT_MOTION_SELECT\n"), values=vals)
    a, b = _rows_by_key(ns0["rows"]), _rows_by_key(ns["rows"])
    readers = [k for k in _PC_PLACES if k != "main._pc_motion_atlas_job:40644"]   # the three that name it
    assert all(a[k]["verdict"] in ("read", "expanded") for k in readers), {k: a[k]["verdict"] for k in readers}
    assert all(b[k]["verdict"] not in ("read", "expanded") for k in readers), {k: b[k]["verdict"] for k in readers}


_LOCK_KEY_STORE = '\n\ndef _o3_mutant_store():\n    BAN_RECORD_STATUSES["ranked_series"]["x FOR UPDATE"] = "live"\n'


def test_value_a_name_the_closure_reads_changed_after_import_is_not_read_and_the_store_is_seen(base):
    """The ban lock statement is read exactly at import; a store into BAN_RECORD_STATUSES in any read
    module can change the text the place runs, so VALUE does not read it, the DICT_PARTS split ends, and the
    stored key's lock word reaches the place (MUTATION)."""
    ns0, vals, _rows = base
    a = _rows_by_key(ns0["rows"])["main._ban_void_lock:54861"]
    assert a["verdict"] == "read" and not _locked(a), a
    ns = _run(_sources(append=_LOCK_KEY_STORE), values=vals)
    b = _rows_by_key(ns["rows"])["main._ban_void_lock:54861"]
    assert b["verdict"] != "read" and _locked(b), b
    why = [w for k, w in ns["VALUE_WHY"].items() if "BAN_RECORD_STATUSES" in str(w)]
    assert why and all("changed after import" in str(w) for w in why), why


def test_value_control_a_store_into_a_name_no_place_reads_leaves_every_count(base):
    ns0, vals, _rows = base
    ns = _run(_sources(append='\n\n_O3_D = {"a": "b"}\n\n\ndef _o3_store():\n    _O3_D["c"] = "d FOR UPDATE"\n'),
              values=vals)
    assert _census_line(ns["rows"]) == _census_line(ns0["rows"])
    assert not [w for w in ns["VALUE_WHY"].values() if "changed after import" in str(w)]


# ---- RULING-CENSUS-8 (a): identity across two parses ---------------------------------------------------
def _defs_of(ns, mod):
    return [d for d in ast.walk(ns["trees"][mod]) if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _inside(hn, d):
    """hn is a node of d, or a node the reader built (no position) whose positioned parts are all nodes of d."""
    mine = {id(x) for x in ast.walk(d)}
    if id(hn) in mine:
        return True
    if hasattr(hn, "lineno"):
        return False
    parts = [x for x in ast.walk(hn) if hasattr(x, "lineno")]
    return bool(parts) and all(id(x) in mine for x in parts)


def one_parse_failures(ns, extra_holes=()):
    """every module the reader parsed is the resolver's own tree, and every hole's def (and the hole node in
    it) is a node of that tree: the caller, method and initializer indexes are keyed by those identities."""
    out, checked = [], 0
    for m, tr in sorted(ns["src"].trees.items()):
        if ns["trees"].get(m) is not tr:
            out.append("trees[%s] is not the reader's tree" % m)
    ids = {}
    for n, (hn, hfn, hmod) in list(ns["HOLES"].items()) + list(extra_holes):
        if not hfn:
            continue
        d = hfn[1] if isinstance(hfn, tuple) else ns["fnode"](hfn)
        if hmod not in ids:
            ids[hmod] = {id(x) for x in _defs_of(ns, hmod)}
        if d is None or id(d) not in ids[hmod]:
            out.append("hole %s: its def %s is not a def of trees[%s]" % (n, getattr(d, "name", None), hmod))
        elif not _inside(hn, d):
            out.append("hole %s: its node is not inside its def %s" % (n, d.name))
        checked += 1
    return out, checked


def test_one_parse_every_hole_and_def_is_a_node_of_the_resolvers_tree(base):
    ns, _vals, _rows = base
    bad, checked = one_parse_failures(ns)
    assert bad == [] and checked > 0, (bad[:5], checked)


def test_one_parse_a_hole_of_a_constant_of_an_unwalked_module_is_no_defs(base):
    """own_builds sends nothing itself, so the reader does not walk it and takes its constants where a function of
    admin_cheat_page first names one. Two of them end in a call of _ob_is_beta: those holes are the module's."""
    ns, _vals, _rows = base
    assert "own_builds" not in ns["src"].trees
    got = [(fn, ast.unparse(hn).split("(")[0]) for hn, fn, m in ns["HOLES"].values() if m == "own_builds"]
    assert got == [(None, "_ob_is_beta")] * 2, got


def test_one_parse_control_a_def_from_another_parse_finds_no_caller_and_is_reported(base):
    ns, _vals, _rows = base
    mine = [d for d in _defs_of(ns, "flag_evidence") if d.name == "fetch_flag_context_rows"][0]
    other = [d for d in ast.walk(ast.parse(_api_sources()["flag_evidence"]))
             if isinstance(d, ast.AsyncFunctionDef) and d.name == "fetch_flag_context_rows"][0]
    assert len(ns["param_calls"](mine, "flag_evidence", "where_sql")[0]) == 3
    assert ns["param_calls"](other, "flag_evidence", "where_sql")[0] == []      # the lookup the defect made
    hn = [x for x in ast.walk(other) if isinstance(x, ast.Name) and x.id == "where_sql"][0]
    bad, _n = one_parse_failures(ns, extra_holes=[("planted", (hn, ("DEF", other), "flag_evidence"))])
    assert bad == ["hole planted: its def fetch_flag_context_rows is not a def of trees[flag_evidence]"], bad


def test_one_parse_control_a_reader_built_node_over_another_parse_is_reported(base):
    """the reader's own tuple of a format call's arguments passes when its parts are the def's nodes (the base
    holds such holes), and is reported when a part comes from another parse."""
    ns, _vals, _rows = base
    mine = [d for d in _defs_of(ns, "flag_evidence") if d.name == "fetch_flag_context_rows"][0]
    own_node = [x for x in ast.walk(mine) if isinstance(x, ast.Name) and x.id == "where_sql"][0]
    other = [d for d in ast.walk(ast.parse(_api_sources()["flag_evidence"]))
             if isinstance(d, ast.AsyncFunctionDef) and d.name == "fetch_flag_context_rows"][0]
    foreign = [x for x in ast.walk(other) if isinstance(x, ast.Name) and x.id == "where_sql"][0]
    good = ("good", (ast.Tuple(elts=[own_node], ctx=ast.Load()), ("DEF", mine), "flag_evidence"))
    bad_ = ("bad", (ast.Tuple(elts=[foreign], ctx=ast.Load()), ("DEF", mine), "flag_evidence"))
    empty = ("empty", (ast.Tuple(elts=[], ctx=ast.Load()), ("DEF", mine), "flag_evidence"))
    got, _n = one_parse_failures(ns, extra_holes=[good, bad_, empty])
    assert got == ["hole bad: its node is not inside its def fetch_flag_context_rows",
                   "hole empty: its node is not inside its def fetch_flag_context_rows"], got
    assert sum(1 for h in ns["HOLES"].values() if not hasattr(h[0], "lineno")) > 0


def test_one_parse_a_reader_text_other_than_the_given_text_is_refused():
    srcs = _api_sources()
    srcs["flag_evidence"] += "\n# a text the reader does not parse\n"
    with pytest.raises(RuntimeError, match="the reader parsed flag_evidence.py from a text the resolver was not given"):
        _run(srcs)


# ---- RULING-CENSUS-8 (d): the name-and-first-line map -------------------------------------------------
_MAP_SRC = "def f():\n    return 1\n\n\nclass A:\n    def g(self):\n        return 2\n"


def test_the_map_takes_a_def_of_its_tree_as_itself_and_another_parse_by_name_and_line(base):
    ns, _vals, _rows = base
    tr = ast.parse(_MAP_SRC)
    ns["trees"]["_o3_map"] = tr
    ns["_DEFS_BY_MOD"].pop("_o3_map", None)
    try:
        f_own = tr.body[0]
        assert ns["as_trees_def"]("_o3_map", f_own) == (f_own, None)
        d, why = ns["as_trees_def"]("_o3_map", ast.parse(_MAP_SRC).body[0])
        assert d is f_own and why is None
        d, why = ns["as_trees_def"]("_o3_map", ast.parse("def h():\n    pass\n").body[0])
        assert why == "_o3_map.h:1 maps to 0 defs of _o3_map", why
        g = tr.body[1].body[0]
        g.name, g.lineno = "f", 1                       # two defs of one name on one first line
        ns["_DEFS_BY_MOD"].pop("_o3_map", None)
        foreign = ast.parse(_MAP_SRC).body[0]
        d, why = ns["as_trees_def"]("_o3_map", foreign)
        assert d is foreign and why == "_o3_map.f:1 maps to 2 defs of _o3_map", why
    finally:
        ns["trees"].pop("_o3_map", None)
        ns["_DEFS_BY_MOD"].pop("_o3_map", None)


def test_no_place_carries_a_def_map_failure_at_the_base(base):
    ns, _vals, _rows = base
    assert [r["place"] for r in ns["rows"] if any(c[0] == "def map" for c in r.get("causes") or [])] == []


# ---- RULING-CENSUS-8 (b) and (c): empty means failure, a mutant per route --------------------------------
_PLACE_SQL = 'await db.execute(text(f"SELECT id FROM players WHERE {%s}"))'
_ROUTE_MUTANTS = {
    # route: (form it belongs to, source appended to main, the function holding the place, the cause's words)
    "no caller": ("PARAM", "async def _o3_m_nocaller(db, w):\n    " + _PLACE_SQL % "w" + "\n",
                  "_o3_m_nocaller", "no call of main._o3_m_nocaller in the read modules passes w"),
    "an argument that reaches nothing": (
        "PARAM", "async def _o3_m_nothing(db, w):\n    " + _PLACE_SQL % "w" + "\n\n\n"
                 "async def _o3_m_nothing_caller(db):\n    await _o3_m_nothing(db, [])\n",
        "_o3_m_nothing", "reaches nothing"),
    "an empty reach": (None, "async def _o3_m_empty(db):\n    x = []\n    " + _PLACE_SQL % "x" + "\n",
                       "_o3_m_empty", "nothing reaches the hole x"),
    "no return": (None, "def _o3_m_noret():\n    pass\n\n\nasync def _o3_m_noret_use(db):\n    "
                        + _PLACE_SQL % "_o3_m_noret()" + "\n",
                  "_o3_m_noret_use", "no return with a value in the read function main._o3_m_noret"),
    "a yield": (None, "def _o3_m_gen():\n    yield 'id = 1'\n\n\nasync def _o3_m_gen_use(db):\n    "
                      + _PLACE_SQL % "_o3_m_gen()" + "\n",
                "_o3_m_gen_use", "the read function main._o3_m_gen yields"),
    "an empty loop": (None, "async def _o3_m_loop(db):\n    for q, w in ():\n        await db.execute(text(q))\n",
                      "_o3_m_loop", "the loop form reads no text"),
}
_ROUTE_CONTROLS = {
    "no caller": ("async def _o3_c_called(db, w):\n    " + _PLACE_SQL % "w" + "\n\n\n"
                  "async def _o3_c_called_caller(db):\n    await _o3_c_called(db, 'id = 1')\n", "_o3_c_called"),
    "an argument that reaches nothing": (
        "async def _o3_c_something(db, w):\n    " + _PLACE_SQL % "w" + "\n\n\n"
        "async def _o3_c_something_caller(db):\n    await _o3_c_something(db, 'id = 2')\n", "_o3_c_something"),
    "an empty reach": ("async def _o3_c_full(db):\n    x = 'id = 3'\n    " + _PLACE_SQL % "x" + "\n", "_o3_c_full"),
    "no return": ("def _o3_c_ret():\n    return 'id = 4'\n\n\nasync def _o3_c_ret_use(db):\n    "
                  + _PLACE_SQL % "_o3_c_ret()" + "\n", "_o3_c_ret_use"),
    "a yield": ("def _o3_c_ret2():\n    return 'id = 5'\n\n\nasync def _o3_c_ret2_use(db):\n    "
                + _PLACE_SQL % "_o3_c_ret2()" + "\n", "_o3_c_ret2_use"),
    "an empty loop": ("async def _o3_c_loop(db):\n    for q, w in (('SELECT id FROM players', 'x'),):\n"
                      "        await db.execute(text(q))\n", "_o3_c_loop"),
}
_ROUTE_RUNS = {}


def _route_run(kind, mode, vals, tmp):
    """the run of all route mutants (kind 'm') or all controls (kind 'c') in one appended source, under every
    switch (a fresh child that imports the mutant main) or under one form alone ('PARAM', or None: no form)."""
    key = (kind, mode)
    if key not in _ROUTE_RUNS:
        table = _ROUTE_MUTANTS if kind == "m" else _ROUTE_CONTROLS
        srcs = _sources(append="\n\n" + "\n\n".join(v[1] if kind == "m" else v[0] for v in table.values()))
        if mode == "ALL":
            ns, _v = _measure(srcs, tmp, main_text=srcs["main"])
        else:
            ns = _run(srcs, values=vals, switches={f: f == mode for f in FORMS})
        _ROUTE_RUNS[key] = {"rows": ns["rows"]}  # the rows alone, as _form_base
    return _ROUTE_RUNS[key]


def _place_of(ns, fname, census_may_read=False):
    """the one row of the place in fname; a control the census reads whole has no row (it is no closed
    failure of the census) and stands as read, a mutant must have its row."""
    rows = [r for r in ns["rows"] if r["place"].startswith("main.%s:" % fname)]
    if not rows and census_may_read:
        return {"place": "main.%s: read whole by the census" % fname, "verdict": "read"}
    assert len(rows) == 1, (fname, [r["place"] for r in rows])
    return rows[0]


def _cause_text(row):
    return " | ".join([row.get("cause", "")] + ["%s: %s" % (c[0], c[1]) for c in row.get("causes") or []])


_ROUTE_CASES = [(r, m) for r in sorted(_ROUTE_MUTANTS) for m in ("ALL", _ROUTE_MUTANTS[r][0])]


@pytest.mark.parametrize("route,mode", _ROUTE_CASES, ids=["%s-%s" % (r.replace(" ", "_"), m) for r, m in _ROUTE_CASES])
def test_each_empty_route_ends_in_a_closed_failure_naming_it(base, tmp_path_factory, route, mode):
    _ns, vals, _rows = base
    ns = _route_run("m", mode, vals, str(tmp_path_factory.mktemp("route")))
    row = _place_of(ns, _ROUTE_MUTANTS[route][2])
    assert row["verdict"] == "remaining" and _ROUTE_MUTANTS[route][3] in _cause_text(row), (route, mode, row)


@pytest.mark.parametrize("route,mode", _ROUTE_CASES, ids=["%s-%s" % (r.replace(" ", "_"), m) for r, m in _ROUTE_CASES])
def test_each_empty_routes_control_is_read_and_moves_no_other_place(base, tmp_path_factory, route, mode):
    ns0, vals, _rows = base
    ns = _route_run("c", mode, vals, str(tmp_path_factory.mktemp("route")))
    row = _place_of(ns, _ROUTE_CONTROLS[route][1], census_may_read=True)
    assert row["verdict"] in ("read", "expanded", "bounded"), (route, mode, row)
    base_rows = ns0["rows"] if mode == "ALL" else _form_base(mode, vals)["rows"]
    keep = {r["place"].split(": ")[0] for r in base_rows}
    assert _census_line([r for r in ns["rows"] if r["place"].split(": ")[0] in keep]) == _census_line(base_rows)


def test_the_empty_exact_routes_the_code_cannot_reach_are_never_taken_at_the_base(base):
    """exact_texts returns None or a list built from at least one text (a constant, a product of non-empty
    lists, a join's one text, the child's one string), so an empty exact reading at a place or at a hole is
    unreachable from the code as it stands; the guards stay, and no place carries their causes."""
    ns, _vals, _rows = base
    hit = [r["place"] for r in ns["rows"] if "an empty exact reading" in _cause_text(r)]
    assert hit == []


def test_an_empty_word_table_refuses_the_run(monkeypatch):
    import ban_sweep_tables
    monkeypatch.setattr(ban_sweep_tables, "TABLE_CLASSES", {})
    with pytest.raises(RuntimeError, match="an empty word table"):
        _run(_api_sources())


def test_the_judged_pins_refuse_an_empty_value_an_empty_word_table_and_no_table(base):
    """VALUE, BLANK and WIDEST read nothing new at the place: their pins are the reading, and each refuses
    the empty input (the control: the base passes)."""
    ns, vals, _rows = base
    bad = judged_table_failures(ns["rows"], vals)
    assert bad == [], "\n".join(bad)          # every place by name: the short summary cuts a list
    v2 = json.loads(json.dumps(vals))
    v2["admin_evidence|GAME_ROWS_SQL"]["value"] = ""
    v2["main|_JANITOR_EXPLAIN_WORDS"]["value"] = []
    rows2 = json.loads(json.dumps(ns["rows"], default=str))
    for r in rows2:
        if r["place"].startswith("admin_evidence.rebuild_game_population:1087"):
            r["widest_tables"] = []
    bad = judged_table_failures(rows2, v2)
    assert any(b.startswith("admin_evidence._aer_rows:1596: the values' digests") for b in bad), bad
    assert any(b.startswith("main._janitor_check_statement:3796: _JANITOR_EXPLAIN_WORDS is []") for b in bad), bad
    assert any(b.startswith("admin_evidence.rebuild_game_population:1087: the reach") for b in bad), bad
    # J13 to J15: one character of each pinned text, and one table name of a pinned mapping, names the row;
    # the unchanged copy names none (the control).
    assert judged_table_failures(ns["rows"], json.loads(json.dumps(vals))) == []
    for key, edit, place in (
            ("review_calibrate|_CALIB_PAGE_SQL", lambda t: t.replace("LIMIT CAST(:n AS int)", "", 1),
             "review_calibrate.items:1042"),
            ("review_calibrate|_CALIB_AFTER", lambda t: t.replace(" > ", " >= ", 1), "review_calibrate.items:1042"),
            ("review_calibrate|CALIB_PAGE_MAX", lambda t: t + "0", "review_calibrate.items:1042"),
            ("review_calibrate|_TABLES.values", lambda t: [t[0] + "x"] + t[1:], "review_calibrate.items:1042"),
            ("review_calibrate|_CALIB_COUNT_SQL", lambda t: t.replace("DISTINCT", "DISTINCt", 1),
             "review_calibrate.total:987"),
            ("review_calibrate|_CARD_MATCH.text", lambda t: t.replace("m.id = :mid", "m.id = :mie", 1),
             "review_calibrate._card:1078"),
            ("review_calibrate|_COHORT_SQL", lambda t: t.replace("DISTINCT", "DISTINCt", 1),
             "review_calibrate.read_cohort:1865"),
            ("review_calibrate|_GAMES_TABLES.values", lambda t: t[:-1] + [t[-1] + "x"],
             "review_calibrate.read_cohort:1865"),
            ("aim_normal|AN_SQL", lambda t: t.replace("LIMIT CAST(:an_lim AS int)", "", 1),
             "aim_normal._an_rows:163")):
        v2 = json.loads(json.dumps(vals))
        v2[key]["value"] = edit(v2[key]["value"])
        bad = judged_table_failures(ns["rows"], v2)
        assert any(b.startswith(place + ": the values' digests") for b in bad), (key, bad)


# The places whose every verdict holds no table, by name, each a true answer by the code. "read": the text is
# exact and names no table (main:1607 and main:25058, advisory key statements over _DC_PAIR_LOCK_KEY_SQL;
# report_play:285, the page's time limit put back by set_config).
# "bounded": every text the statement can send is known and none names a table (main:20428, main:20436 and
# main:92726, SET LOCAL lock_timeout statements whose one hole is a number of milliseconds); the word is about
# the text, not a wait.
NO_TABLE_PLACES = {"main._identity_lock_many:20428": "bounded", "main._identity_lock_many:20436": "bounded",
                   "main._publish_pair_sitting:1604": "read", "main._report_disconnect_once:25034": "read",
                   "main._player_deletion_key_shared_bounded:92726": "bounded", "report_play.rplay_rows:285": "read"}


def test_the_places_whose_verdicts_hold_no_table_are_the_named(base):
    ns, _vals, _rows = base
    got = {}
    for r in ns["rows"]:
        k = r["place"].split(": ")[0]
        vs = r.get("verdict_set")
        if r["verdict"] in ("read", "expanded", "judged") and vs is not None and all(x.endswith(", [])") for x in vs):
            got[k] = r["verdict"]
        if r["verdict"] == "bounded" and not r.get("widest_tables"):
            got[k] = "bounded"
    assert got == NO_TABLE_PLACES


# ---- the __doc__ pin (RULING-CENSUS-5 section 6) and the limits ----------------------------------------
DOC_READS = ["main._discord_fix_read", "main._ffa_finishing_count_columns",
             "main._team_dc_fallback_columns", "review_rules.<module>", "review_rules.cli"]


def doc_reads(srcs):
    out = []
    for m, s in sorted(srcs.items()):
        tr = ast.parse(s)
        fns = [n for n in ast.walk(tr) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for n in ast.walk(tr):
            if isinstance(n, ast.Attribute) and n.attr == "__doc__" or isinstance(n, ast.Name) and n.id == "__doc__":
                inner = [f for f in fns if f.lineno <= n.lineno <= f.end_lineno]
                out.append("%s.%s" % (m, max(inner, key=lambda f: f.lineno).name if inner else "<module>"))
    return sorted(out)


def test_the_doc_reads_are_the_five_named(base):
    assert doc_reads(_api_sources()) == DOC_READS


def test_the_limits_are_stated(base):
    ns, _vals, _rows = base
    lim = " ".join(ns["LIMITS"])
    for words in ("split across two constants", "without regard to case", "outside backend/api",
                  ".pattern", "local receiver passes by name", "a subscript store"):
        assert words in lim, words


# ---- RULING-CENSUS-9 section 3 (c): J12, the two baseline texts scanned whole ---------------------------
def j12_scan_failures(verdicts, vals):
    """each of J12's values holds no lock word and names exactly the pinned tables."""
    j = JUDGED["admin_evidence.read_baseline:756"]
    out = []
    for key in sorted(j["values"]):
        t = (vals.get(key) or {}).get("value")
        if not isinstance(t, str) or not t.strip():
            out.append("%s: no text" % key)
            continue
        v = verdicts(t)
        if any(v[:-1]):
            out.append("%s: a lock word %s" % (key, v[:-1]))
        if sorted(v[-1]) != j["tables"]:
            out.append("%s: the tables %s, the pin %s" % (key, sorted(v[-1]), j["tables"]))
    return out


def test_j12_the_baseline_texts_hold_no_lock_word_and_name_matches_alone(base):
    ns, vals, _rows = base
    assert j12_scan_failures(ns["verdicts"], vals) == []


def test_j12_the_scan_refuses_a_lock_word_a_further_table_and_an_empty_text(base):
    ns, vals, _rows = base
    for edit, words in ((lambda t: t + " FOR UPDATE", "a lock word"),
                        (lambda t: t.replace("FROM matches m", "FROM matches m JOIN players p ON true", 1),
                         "the tables"),
                        (lambda t: "", "no text")):
        v2 = json.loads(json.dumps(vals))
        key = "admin_evidence|SEAT_BASELINE_SQL"
        v2[key]["value"] = edit(v2[key]["value"])
        bad = j12_scan_failures(ns["verdicts"], v2)
        assert any(b.startswith(key + ": " + words) for b in bad), (words, bad)
    v2 = json.loads(json.dumps(vals))                       # control: a change with no lock word and no table
    v2["admin_evidence|SEAT_BASELINE_SQL"]["value"] += "\n"
    assert j12_scan_failures(ns["verdicts"], v2) == []


# ---- J13 to J15: the counting program's three texts, each field filled by each of its values, scanned whole --
def j13_texts(vals):
    """place -> the texts it can run: _CALIB_PAGE_SQL per domain with and without its keyset part,
    _CALIB_COUNT_SQL per domain, _CARD_MATCH, _COHORT_SQL per domain (the four mappings' values taken domain
    by domain, as cohort_sql fills them; zip stops at the three cohort domains)."""
    v = {k: (vals.get(k) or {}).get("value") for k in vals if k.startswith("review_calibrate|")}
    rc = "review_calibrate|"
    if not all(isinstance(v.get(rc + n), (str, list)) and v.get(rc + n) for n in (
            "_CALIB_PAGE_SQL", "_CALIB_AFTER", "_CALIB_COUNT_SQL", "_TABLES.values", "_CARD_MATCH.text",
            "_COHORT_SQL", "_GAMES_TABLES.values", "_FAILED.values", "_MARKED.values")):
        return None
    return {
        "review_calibrate.items:1042": [v[rc + "_CALIB_PAGE_SQL"].format(t=t, after=a)
                                       for t in v[rc + "_TABLES.values"] for a in ("", v[rc + "_CALIB_AFTER"])],
        "review_calibrate.total:987": [v[rc + "_CALIB_COUNT_SQL"].format(t=t) for t in v[rc + "_TABLES.values"]],
        "review_calibrate._card:1078": [v[rc + "_CARD_MATCH.text"]],
        "review_calibrate.read_cohort:1865": [
            v[rc + "_COHORT_SQL"].format(t=t, g=g, failed=f, marked=m) for t, g, f, m in zip(
                v[rc + "_TABLES.values"], v[rc + "_GAMES_TABLES.values"], v[rc + "_FAILED.values"],
                v[rc + "_MARKED.values"])],
    }


def j13_scan_failures(verdicts, vals):
    """each text of J13 to J15 holds no lock word, and each row's texts name exactly its pinned tables."""
    texts = j13_texts(vals)
    if texts is None:
        return ["review_calibrate: no text"]
    out = []
    for place, ts in sorted(texts.items()):
        tables = set()
        for t in ts:
            v = verdicts(t)
            if any(v[:-1]):
                out.append("%s: a lock word %s" % (place, v[:-1]))
            tables |= set(v[-1])
        if sorted(tables) != JUDGED[place]["tables"]:
            out.append("%s: the tables %s, the pin %s" % (place, sorted(tables), JUDGED[place]["tables"]))
    return out


def test_j13_the_counting_program_texts_hold_no_lock_word_and_name_their_tables(base):
    ns, vals, _rows = base
    assert j13_scan_failures(ns["verdicts"], vals) == []
    # one planted defect per place: a row lock appended to its text names that place; a further table in a
    # mapping names the places that read it
    for key, place in (("review_calibrate|_CALIB_PAGE_SQL", "review_calibrate.items:1042"),
                       ("review_calibrate|_CALIB_COUNT_SQL", "review_calibrate.total:987"),
                       ("review_calibrate|_CARD_MATCH.text", "review_calibrate._card:1078"),
                       ("review_calibrate|_COHORT_SQL", "review_calibrate.read_cohort:1865")):
        v2 = json.loads(json.dumps(vals))
        v2[key]["value"] += " FOR UPDATE"
        bad = j13_scan_failures(ns["verdicts"], v2)
        assert any(b.startswith(place + ": a lock word") for b in bad), (key, bad)
    v2 = json.loads(json.dumps(vals))
    v2["review_calibrate|_TABLES.values"]["value"][-1] = "players"
    bad = j13_scan_failures(ns["verdicts"], v2)
    assert any(b.startswith("review_calibrate.items:1042: the tables") for b in bad), bad
    assert any(b.startswith("review_calibrate.total:987: the tables") for b in bad), bad


# ---- J16: aim_normal's runner, which is handed AN_SQL and nothing else, and that text scanned whole ----------
def j16_failures(srcs, verdicts, vals):
    """aim_normal calls its runner once, with AN_SQL; _an_rows is named only as that runner's default, and by no
    other module; AN_SQL holds no lock word and names exactly the pinned table."""
    out = []
    tree = ast.parse(srcs["aim_normal"])
    fn = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "aim_normal"][0]
    texts = [ast.unparse(c.args[1]) for c in ast.walk(fn) if isinstance(c, ast.Call)
             and isinstance(c.func, ast.Name) and c.func.id == "rows" and len(c.args) == 3]
    if texts != ["AN_SQL"]:
        out.append("the runner is handed %s" % texts)
    named = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "_an_rows"]
    if len(named) != 1 or named[0] not in fn.args.kw_defaults:
        out.append("_an_rows is named %d times, or not as the default" % len(named))
    out += ["%s names _an_rows" % m for m, s in sorted(srcs.items()) if m != "aim_normal" and "_an_rows" in s]
    v = verdicts((vals.get("aim_normal|AN_SQL") or {}).get("value") or "")
    if any(v[:-1]):
        out.append("a lock word %s" % (v[:-1],))
    if sorted(v[-1]) != JUDGED["aim_normal._an_rows:163"]["tables"]:
        out.append("the tables %s" % sorted(v[-1]))
    return out


def test_j16_the_normal_band_runs_one_text_with_no_lock_word_on_one_table(base):
    ns, vals, _rows = base
    srcs = _api_sources()
    assert j16_failures(srcs, ns["verdicts"], vals) == []
    # one planted defect per clause
    an = srcs["aim_normal"]
    for old, new, words in (("rows(db, AN_SQL, {", "rows(db, AN_SQL + today, {", "the runner is handed"),
                            ("    if got is None:", "    await _an_rows(db, today, {})\n    if got is None:",
                             "_an_rows is named 2 times")):
        assert an.count(old) == 1, old
        bad = j16_failures(dict(srcs, aim_normal=an.replace(old, new)), ns["verdicts"], vals)
        assert any(b.startswith(words) for b in bad), (words, bad)
    bad = j16_failures(dict(srcs, other="import aim_normal\naim_normal._an_rows\n"), ns["verdicts"], vals)
    assert bad == ["other names _an_rows"]
    for add, words in ((" FOR UPDATE", "a lock word"), (" UNION ALL SELECT 1 FROM players", "the tables")):
        v2 = json.loads(json.dumps(vals))
        v2["aim_normal|AN_SQL"]["value"] += add
        bad = j16_failures(srcs, ns["verdicts"], v2)
        assert any(b.startswith(words) for b in bad), (words, bad)


# ---- J18: report_play's seats statement, the one text that rplay_rows sends itself, scanned whole ------------
def j18_failures(srcs, verdicts, vals):
    """rplay_rows is called without limited=True once, with RPLAY_SEATS_SQL, is named only where it is called, and by
    no other module; that text holds no lock word and names exactly the pinned tables."""
    out = []
    tree = ast.parse(srcs["report_play"])
    calls = [c for c in ast.walk(tree) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
             and c.func.id == "rplay_rows"]
    texts = [ast.unparse(c.args[1]) for c in calls if [ast.unparse(k) for k in c.keywords] != ["limited=True"]]
    if texts != ["RPLAY_SEATS_SQL"]:
        out.append("rplay_rows sends %s" % texts)
    named = sum(isinstance(n, ast.Name) and n.id == "rplay_rows" for n in ast.walk(tree))
    if named != len(calls):
        out.append("rplay_rows is named %d times and called %d times" % (named, len(calls)))
    out += ["%s names rplay_rows" % m for m, s in sorted(srcs.items()) if m != "report_play" and "rplay_rows" in s]
    v = verdicts((vals.get("report_play|RPLAY_SEATS_SQL") or {}).get("value") or "")
    if any(v[:-1]):
        out.append("a lock word %s" % (v[:-1],))
    if sorted(v[-1]) != JUDGED["report_play.rplay_rows:281"]["tables"]:
        out.append("the tables %s" % sorted(v[-1]))
    return out


def test_j18_the_reports_seats_statement_is_one_text_with_no_lock_word(base):
    ns, vals, _rows = base
    srcs = _api_sources()
    assert j18_failures(srcs, ns["verdicts"], vals) == []
    # one planted defect per clause
    rp = srcs["report_play"]
    for old, new, words in (("rplay_rows(db, RPLAY_SEATS_SQL, {", "rplay_rows(db, RPLAY_SEATS_SQL + mode, {",
                             "rplay_rows sends"),
                            ("rplay_rows(session, sql, params, limited=True)", "rplay_rows(session, sql, params)",
                             "rplay_rows sends")):
        assert rp.count(old) == 1, old
        bad = j18_failures(dict(srcs, report_play=rp.replace(old, new)), ns["verdicts"], vals)
        assert any(b.startswith(words) for b in bad), (words, bad)
    bad = j18_failures(dict(srcs, report_play=rp + "\n_other = rplay_rows\n"), ns["verdicts"], vals)
    assert bad == ["rplay_rows is named 3 times and called 2 times"]
    bad = j18_failures(dict(srcs, other="import report_play\nreport_play.rplay_rows\n"), ns["verdicts"], vals)
    assert bad == ["other names rplay_rows"]
    for add, words in ((" FOR UPDATE", "a lock word"), (" UNION ALL SELECT 1 FROM bets", "the tables")):
        v2 = json.loads(json.dumps(vals))
        v2["report_play|RPLAY_SEATS_SQL"]["value"] += add
        bad = j18_failures(srcs, ns["verdicts"], v2)
        assert any(b.startswith(words) for b in bad), (words, bad)


# ---- J19: the texts that hold a finding's mark or a room's index expression, scanned whole --------------------
J19_PLACES = ("seat_evidence.stored_findings:803", "seat_evidence.settle_unfound:958",
              "seat_evidence._sitting_details:1696", "seat_evidence.sitting_pass:1875", "team_attach.attach_game:401",
              "team_attach.attach_game:403", "team_attach.attach_pass:663")


def j19_failures(ns, vals):
    """Each text names exactly its row's pinned tables and holds no lock word; a row with `writes` holds a writing
    statement and no row lock or advisory key. stored_findings' text is the one the resolver itself read."""
    names = [n for n, _rx in ns["VERDICT_RX"]]
    by, out = _rows_by_key(ns["rows"]), []
    for place in J19_PLACES:
        j = JUDGED[place]
        if j.get("requested"):
            (key,) = j["values"]
            got = [ns["_vkey"](ns["verdicts"]((vals.get(key) or {}).get("value") or ""))]
        else:
            got = by[place].get("verdict_set")
        want = tuple(bool(j.get("writes")) and n == "_write_call" for n in names)
        if got != [ns["_vkey"](want + (j["tables"],))]:
            out.append("%s: the verdicts are %s" % (place, got))
    return out


def test_j19_the_texts_of_the_marks_and_of_the_rooms_lock_nothing_but_the_marked_rows(base):
    ns, vals, _rows = base
    assert j19_failures(ns, vals) == []
    for place in J19_PLACES:
        (key,) = JUDGED[place]["values"]
        # one planted defect per clause; the pin of the text names the place as well
        for add in (" FOR UPDATE", " UNION ALL SELECT 1 FROM bets", ""):
            v2 = json.loads(json.dumps(vals))
            v2[key]["value"] = v2[key]["value"] + add if add else ""
            if JUDGED[place].get("requested"):
                bad = j19_failures(ns, v2)
                assert [b.split(": ")[0] for b in bad] == [place], (place, add, bad)
            bad = judged_table_failures(ns["rows"], v2)
            assert [b.split(": ")[0] for b in bad] == [place], (place, add, bad)


# ---- J20: the texts about deleted accounts and the lanes' candidates, scanned whole ----------------------------
J20_PLACES = ("evidence_forget.take_out:314", "evidence_forget.strays:467", "evidence_forget._left:527",
              "evidence_forget._left:529", "evidence_forget._older:563", "card_evidence._closed_days:691",
              "card_evidence._on_closed:698", "card_evidence.games_pass:1012", "combat_evidence.games_pass:534",
              "identity_clock_evidence.ice_games_pass:731", "seat_evidence.games_pass:1579")
_J20_LOCK = " FOR NO KEY UPDATE"


def j20_failures(ns, vals):
    """Each text names exactly its row's pinned tables, writes nothing and holds no lock word; a row with `locks_rows`
    ends in the one row lock _J20_LOCK, and what stands before it holds none."""
    names, out = [n for n, _rx in ns["VERDICT_RX"]], []
    for place in J20_PLACES:
        j = JUDGED[place]
        (key,) = j["values"]
        value = (vals.get(key) or {}).get("value") or ""
        if j.get("locks_rows"):
            if not value.endswith(_J20_LOCK):
                out.append("%s: the text does not end in its row lock" % place)
                continue
            value = value[:-len(_J20_LOCK)]
        got = ns["_vkey"](ns["verdicts"](value))
        if got != ns["_vkey"](tuple(False for _n in names) + (j["tables"],)):
            out.append("%s: the verdicts are %s" % (place, got))
    return out


def test_j20_the_texts_about_deleted_accounts_and_the_candidates_lock_only_the_findings_taken_out(base):
    ns, vals, _rows = base
    assert j20_failures(ns, vals) == []
    assert [p for p in J20_PLACES if JUDGED[p].get("locks_rows")] == ["evidence_forget.take_out:314"]
    for key in sorted({k for p in J20_PLACES for k in JUDGED[p]["values"]}):
        places = sorted(p for p in J20_PLACES if key in JUDGED[p]["values"])       # one text may serve two places
        # one planted defect per clause; the pin of the text names the places as well
        for add in (" FOR UPDATE", " UNION ALL SELECT 1 FROM bets", ""):
            v2 = json.loads(json.dumps(vals))
            v2[key]["value"] = v2[key]["value"] + add if add else ""
            for bad in (j20_failures(ns, v2), judged_table_failures(ns["rows"], v2)):
                assert sorted(b.split(": ")[0] for b in bad) == places, (key, add, bad)


_J20_NAMES = {"main._name_ids:98113": (), "main._name_gone:98144": (), "main._name_step:97945": (),
              "main._name_step:97943": ("row_locks_before_the_gate", "_write_call")}
_J20_SKIP = " FOR NO KEY UPDATE OF n SKIP LOCKED) RETURNING 1"


def j20_name_failures(ns, vals):
    """Text by text: a question locks and writes nothing; a change ends in the one row lock that waits for nobody
    (_J20_SKIP) and holds no other. All texts of a place together name exactly its pinned tables."""
    names, out = [n for n, _rx in ns["VERDICT_RX"]], []
    for place, words in sorted(_J20_NAMES.items()):
        (key,) = JUDGED[place]["values"]
        texts, tables = (vals.get(key) or {}).get("value") or [], set()
        for t in texts:
            v = ns["verdicts"](t)
            tables |= set(v[-1])
            if v[:-1] != tuple(n in words for n in names):
                out.append("%s: the verdicts of a text are %s" % (place, v[:-1]))
            elif words and (not t.endswith(_J20_SKIP) or ns["verdicts"](t[:-len(_J20_SKIP)])[0]):
                out.append("%s: a text has another row lock than the one that skips" % place)
        if sorted(tables) != JUDGED[place]["tables"]:
            out.append("%s: the texts name %s" % (place, sorted(tables)))
    return out


def test_j20_the_texts_about_a_deleted_name_wait_for_no_row(base):
    ns, vals, _rows = base
    assert j20_name_failures(ns, vals) == []
    for place in _J20_NAMES:
        (key,) = JUDGED[place]["values"]
        first = vals[key]["value"][0]
        for bad_text in (first.replace(" SKIP LOCKED", "") if "SKIP LOCKED" in first else first + " FOR UPDATE",
                         first + " UNION ALL SELECT 1 FROM bets", None):
            v2 = json.loads(json.dumps(vals))
            v2[key]["value"] = [bad_text] + v2[key]["value"][1:] if bad_text else []
            for bad in (j20_name_failures(ns, v2), judged_table_failures(ns["rows"], v2)):
                assert {b.split(": ")[0] for b in bad} == {place}, (place, bad_text, bad)


# ---- RULING-CENSUS-9 section 3 (d): the registry strings J6 and J7 write are read by J12's scan ----------
def registry_failures(reg, seat_text):
    """(1) the strings c.format(s=s) over REPORT_REGISTRY are among MATCH_COLUMNS; (2) m.<name> of every
    MATCH_COLUMNS name stands, a whole word, in SEAT_BASELINE_SQL."""
    out = []
    if not reg["registry"] or not reg["match_columns"]:
        out.append("an empty list")
    out += ["%s: not in MATCH_COLUMNS" % c for c in sorted(set(reg["registry"]) - set(reg["match_columns"]))]
    out += ["%s: not in SEAT_BASELINE_SQL" % n for n in reg["match_columns"] if not re.search(
        r"(?<![A-Za-z0-9_])m\." + re.escape(n) + r"(?![A-Za-z0-9_])", seat_text)]
    return out


def test_j6_j7_every_registry_string_stands_in_the_text_j12_scans(base):
    _ns, vals, _rows = base
    reg = vals["__registry_columns__"]["value"]
    seat = vals["admin_evidence|SEAT_BASELINE_SQL"]["value"]
    assert registry_failures(reg, seat) == []
    assert reg["not_in_match_columns"] == [] and reg["not_in_seat_baseline"] == []    # the child agrees
    assert len(reg["registry"]) == 81 and len(reg["match_columns"]) == 81


def test_j6_j7_the_registry_check_refuses_a_string_outside_and_a_column_unscanned(base):
    _ns, vals, _rows = base
    reg = json.loads(json.dumps(vals["__registry_columns__"]["value"]))
    seat = vals["admin_evidence|SEAT_BASELINE_SQL"]["value"]
    reg2 = dict(reg, registry=reg["registry"] + ["o3_not_a_column"])
    assert registry_failures(reg2, seat) == ["o3_not_a_column: not in MATCH_COLUMNS"]
    n = reg["match_columns"][0]
    seat2 = re.sub(r"(?<![A-Za-z0-9_])m\." + re.escape(n) + r"(?![A-Za-z0-9_])", "m.o3_x", seat)
    assert registry_failures(reg, seat2) == ["%s: not in SEAT_BASELINE_SQL" % n]
    assert registry_failures(reg, seat + "\n") == []                          # control


# ---- RULING-CENSUS-9 section 2: R1 POSITIONAL RETURN, R2 STAR ARGUMENT ------------------------------------
_MODLOG = "main._modlog_answer:29279"
_PROBE = "main._session_report_probe:88671"
_R1_WHERE = '    return (" AND ".join(where) or "TRUE"), params\n'
_R1_AFTER = '    if not f.get("after"):\n        return "TRUE", {}\n'
_R1_BIND = '        params["msince"] = f["since"]\n'
_R2_ROW = '    "ovt": ("ovt_match_cards", False, False),\n'
_R2_COMP = ('_REPORT_CARD_STATEMENTS = {mode: _report_card_sql(*spec) for mode, spec in '
            '_REPORT_CARD_TABLES.items()}\n')


def _row_of(ns0, ns, key):
    return _row_at(ns0["rows"], ns["rows"], key)


def test_r1_the_ruled_place_is_bounded_on_admin_actions_alone(base):
    ns0, _vals, _rows = base
    r = _rows_by_key(ns0["rows"])[_MODLOG]
    assert r["verdict"] == "bounded" and r["widest_tables"] == ["admin_actions"], r
    assert not _locked(r), r


def test_r1_a_lock_word_in_the_first_position_reaches_the_text(base):
    ns0, vals, _rows = base
    ns = _run(_sources((_R1_WHERE, _R1_WHERE.replace('or "TRUE")', 'or "TRUE FOR UPDATE")'))), values=vals)
    b = _row_of(ns0, ns, _MODLOG)
    assert _locked(b), b


def test_r1_a_lock_word_in_the_second_position_a_bind_leaves_the_verdict(base):
    ns0, vals, _rows = base
    ns = _run(_sources((_R1_BIND, '        params["msince"] = "x FOR UPDATE"\n')), values=vals)
    a, b = _rows_by_key(ns0["rows"])[_MODLOG], _row_of(ns0, ns, _MODLOG)
    assert (b["verdict"], b.get("verdict_set")) == (a["verdict"], a.get("verdict_set")), b
    assert _census_line(ns["rows"]) == _census_line(ns0["rows"])


def test_r1_a_return_made_a_name_opens_the_place_and_it_is_red_by_name(base):
    ns0, vals, _rows = base
    ns = _run(_sources((_R1_AFTER, '    if not f.get("after"):\n        _o3_pair = ("TRUE", {})\n'
                                   '        return _o3_pair\n')), values=vals)
    b = _row_of(ns0, ns, _MODLOG)
    assert b["verdict"] == "remaining" and b.get("causes"), b
    fn = _MODLOG.rsplit(":", 1)[0] + ":"
    assert any(x.startswith(fn) and "not in the judged table" in x
               for x in judged_table_failures(ns["rows"], vals)), b


def test_r1_control_a_further_fixed_fragment_leaves_every_count(base):
    ns0, vals, _rows = base
    ns = _run(_sources((_R1_WHERE, _R1_WHERE.replace('or "TRUE")', 'or "TRUE AND TRUE")'))), values=vals)
    a, b = _rows_by_key(ns0["rows"])[_MODLOG], _row_of(ns0, ns, _MODLOG)
    assert (b["verdict"], b.get("verdict_set")) == (a["verdict"], a.get("verdict_set")), b
    assert _census_line(ns["rows"]) == _census_line(ns0["rows"])


def test_r2_the_ruled_place_is_read_by_value(base):
    ns0, _vals, _rows = base
    r = _rows_by_key(ns0["rows"])[_PROBE]
    assert r["verdict"] == "read" and r.get("how") == "exact at the place (VALUE)", r
    assert not _locked(r), r


def test_r2_a_lock_word_in_a_starred_row_reaches_the_probe(base, tmp_path):
    ns0, _vals, _rows = base
    srcs = _sources((_R2_ROW, _R2_ROW.replace('"ovt_match_cards"', '"ovt_match_cards FOR UPDATE"')))
    ns, _v = _measure(srcs, str(tmp_path), main_text=srcs["main"])
    b = _rows_by_key(ns["rows"])[_PROBE]
    assert _locked(b), b


def test_r2_the_starred_expression_made_a_parameter_is_bound_by_its_one_call_and_stays_read(base, tmp_path):
    """`*spec` with spec a parameter of one helper more is no break, because under the per-call binding of
    ruling 9 section 1 spec takes its one call's argument, the comprehension's target, which the standing
    loop form binds to the display's values; the probe stays read with the same verdicts."""
    ns0, _vals, _rows = base
    srcs = _sources((_R2_COMP, 'def _o3_cards(spec):\n    return _report_card_sql(*spec)\n\n\n'
                               '_REPORT_CARD_STATEMENTS = {mode: _o3_cards(_o3_spec) for mode, _o3_spec in '
                               '_REPORT_CARD_TABLES.items()}\n'))
    ns, _v = _measure(srcs, str(tmp_path), main_text=srcs["main"])
    a, b = _rows_by_key(ns0["rows"])[_PROBE], _row_of(ns0, ns, _PROBE)
    assert (b["verdict"], b.get("verdict_set")) == (a["verdict"], a.get("verdict_set")), b


def test_r2_the_dictionary_rebound_to_a_value_the_resolver_cannot_read_opens_the_place_red_by_name(base, tmp_path):
    """R2 binds a loop target over D only where D is bound once to a dict display (VALUE's condition (b)). A
    second binding through a call the resolver does not read (a JSON round trip, the same rows at import) ends
    that, so `*spec` reaches nothing closed and the probe is not read. (A second binding `dict(D)` keeps the
    place read: dict of a closed reach is closed, so it is no break.)"""
    ns0, _vals, _rows = base
    srcs = _sources((_R2_COMP, '_REPORT_CARD_TABLES = _json.loads(_json.dumps(_REPORT_CARD_TABLES))\n' + _R2_COMP))
    ns, v = _measure(srcs, str(tmp_path), main_text=srcs["main"])
    b = _row_of(ns0, ns, _PROBE)
    assert b["verdict"] != "read", b
    fn = _PROBE.rsplit(":", 1)[0] + ":"
    assert any(x.startswith(fn) and "not in the judged table" in x
               for x in judged_table_failures(ns["rows"], v)), b


def test_r2_control_a_row_with_no_lock_word_leaves_every_count(base, tmp_path):
    ns0, _vals, _rows = base
    srcs = _sources((_R2_ROW, _R2_ROW.replace("False, False)", "False, True)")))
    ns, _v = _measure(srcs, str(tmp_path), main_text=srcs["main"])
    a, b = _rows_by_key(ns0["rows"])[_PROBE], _rows_by_key(ns["rows"])[_PROBE]
    assert (b["verdict"], b.get("verdict_set")) == (a["verdict"], a.get("verdict_set")), b
    assert _census_line(ns["rows"]) == _census_line(ns0["rows"])
