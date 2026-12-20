"""The cheat page: one admin page that shows what the review worker judged.

What this module holds, in one place:

  * the LOGIN: `POST /api/v1/internal/cheat-page/session` requires the
    internal key and a STATED actor Discord id (holders of the internal key
    are trusted to state the actor, as for the evidence report); the account
    linked to that id must pass `account_admits` (live, on the admin roster,
    linked to that Discord id). It answers a page token. The token is
    STATELESS: a payload (version, account id, steam id, Discord id, issued,
    expires, a nonce) and an HMAC-SHA256 over it under a key DERIVED from
    API_SECRET_KEY with a fixed label; the raw secret never signs a token.
    No table.
  * the READS under /api/v1/admin/cheat-page/: `page_actor` is their one
    door, and it authorizes only, in this order: https (`cp_over_https`, the
    rule of main._require_https; else 400 `{"detail": "cheat_page_https"}`,
    before the token is read); the header X-Cheat-Page-Token, verified by
    `verify_token`; the token's account by `account_admits` (ONE statement
    for the link and the roster, under the reads' time limits; a failure of
    either is 401 `{"detail": "cheat_page_token"}`). The reads of one game,
    one player or the findings of one player (`page_read_audited`) then
    write their audit row (`page_audit`), committed before any row of the
    target is read (else 503 `audit_unavailable`, or 503 `cheat_page_slow`
    when it cannot be written within the time limits); the other three
    (`page_read`) write none. Then one REPEATABLE READ, READ ONLY transaction
    with a statement time limit, in which the whole answer is read (a
    statement cut by the limit is 503 `cheat_page_slow`). Every answer of the
    reads and of the login, refusals and failures included, carries
    `Cache-Control: no-store` and `Vary: X-Cheat-Page-Token` (`_CpRoute`).
  * the PAGE route GET /admin/cheats, which serves the page string of
    admin_cheat_page_html (no data, only the shell), or a 307 to the
    configured https address when X-Forwarded-Proto says plain http.
  * the PUBLIC table from measure name to cheat and plain words. Measures are
    public code (review_measures, card_measures, combat_measures,
    identity_clock_measures). Rule levels are NOT here: they come from the
    loaded rule set at run time (review_rules.current_rules()) and are shown
    to the admin only, never written into a file.
  * the operator command: `python -m admin_cheat_page mint --steam ID --hours N`.

Judging covers ranked 1v1 games only; /overview says so in its data.

Every query is bounded (a limit with a ceiling, days with a ceiling) and binds
typed parameters. No LATERAL join (asyncpg): CTEs only. A read of one game, of
one player, or of the findings filtered to one player writes one admin_actions
row (page_audit), as does a mint.
"""

from __future__ import annotations

# Every module-level name is this module's own (an underscore alias): the
# route gate folds each import line that binds a name a route reaches into
# that route's fingerprint (main.py:36), so a shared name here would move
# every route's fingerprint.
import base64 as _cp_base64
import datetime as _dt
import hashlib as _cp_hashlib
import hmac as _cp_hmac
import json as _cp_json
import logging as _cp_logging
import os as _cp_os
import re as _cp_re
import secrets as _cp_secrets
import sys as _cp_sys
import time as _cp_time
import uuid as _cp_uuid

from fastapi import APIRouter as _CpAPIRouter, Depends as _CpDepends
from fastapi import HTTPException as _CpHTTPException, Request as _CpRequest
from fastapi.responses import HTMLResponse as _CpHTMLResponse, JSONResponse as _CpJSONResponse
from fastapi.responses import RedirectResponse as _CpRedirectResponse
from sqlalchemy import text as _cp_text
from sqlalchemy.ext.asyncio import AsyncSession as _CpAsyncSession

import admin_evidence as _ae
from database import get_db as _cp_get_db
from read_gate import ReadGateRoute as _CpReadGateRoute

_cp_log = _cp_logging.getLogger("admin_cheat_page")

# -- Paths and bounds ----------------------------------------------------------

SESSION_PATH = "/api/v1/internal/cheat-page/session"
API_ROOT = "/api/v1/admin/cheat-page"
PAGE_PATH = "/admin/cheats"
READS = ("overview", "cheats", "findings", "game", "player", "players")
# The exact read paths. A browser sends no X-Mod-Version, so main.py's version
# gate lets exactly these through; each handler requires https and then its own
# token (page_actor).
VERSION_GATE_PATHS = frozenset(API_ROOT + "/" + r for r in READS)

TOKEN_HEADER = "X-Cheat-Page-Token"
TOKEN_PREFIX = "cp1"
TOKEN_VERSION = 1
TOKEN_LABEL = b"scr-cheat-page-token-v1"
TOKEN_HOURS = 12
TOKEN_HOURS_MAX = 72
TOKEN_CHARS_MAX = 512
TOKEN_SKEW_S = 120
TOKEN_REFUSED = "cheat_page_token"
CP_HTTPS_REFUSED = "cheat_page_https"
CP_SLOW = "cheat_page_slow"
CP_AUDIT_REFUSED = "audit_unavailable"
_PAYLOAD_KEYS = frozenset({"v", "a", "s", "d", "iat", "exp", "n"})

# The one statement time limit of a read's snapshot transaction (page_actor
# step 5), in milliseconds; a statement cut by it answers 503 cheat_page_slow.
CP_STATEMENT_TIMEOUT_MS = 5000
# The one deadline of a whole read (R2 22), in milliseconds from the start of
# its snapshot (begin_snapshot): a statement due past it is not sent, and the
# read answers 503 cheat_page_slow (cp_deadline_check).
CP_REQUEST_MS = 15000
CP_CANCELLED_SQLSTATE = "57014"          # PostgreSQL query_canceled (statement_timeout)
CP_LOCK_SQLSTATE = "55P03"               # PostgreSQL lock_not_available (lock_timeout)
CP_FAILED = "cheat_page_failed"          # 500: any other failure of a read or of the login

# Every answer of the six reads and of the login carries these (_CpRoute).
CP_PRIVATE_HEADERS = (("Cache-Control", "no-store"), ("Vary", TOKEN_HEADER))

# page_actor step 4: the reads that can name one game or one player, and the
# query parameters that name it. A request that sends one of them (non-empty)
# gets its audit row before any row is read. The findings read has no game
# filter; its player filter names one player.
CP_TARGETS = {"game": ("match_id",), "player": ("id",), "findings": ("player",)}
CP_ASKED_MAX = 16                        # parameters kept in an audit row's "asked"
CP_ASKED_CHARS = 64                      # characters kept of each name and value

BASE_URL_ENV = "CHEAT_PAGE_BASE_URL"
BASE_URL_DEFAULT = "https://competitive-rounds.duckdns.org:8444"

BOUNDS = {
    "DAYS_MAX": 365,
    "OVERVIEW_DAYS": 30,
    "DAILY_DAYS": 30,
    "LIMIT_MAX": 200,
    "LIMIT_DEFAULT": 50,
    "PLAYER_FINDINGS": 100,
    "PLAYERS_DEFAULT": 50,
    "SITTING_SCAN": 5000,
    "LITTLE_DATA_GAMES": 30,
    "GAME_FINDINGS": 200,
    "GAME_FLAGS": 50,
    "IN_SET_SHOWN": 8,
    "PASS_EVERY_MINUTES": 10,
}

LANES = ("seat", "card", "combat", "identity_clock")
PROGRESS_TABLE = {"seat": "seat_evidence_games", "card": "card_games",
                  "combat": "combat_games", "identity_clock": "identity_clock_games"}
EVIDENCE_TABLE = {"seat": "seat_evidence", "card": "card_evidence",
                  "combat": "combat_evidence", "identity_clock": "identity_clock_evidence"}
LANE_SWITCH = {"seat": "seat_evidence", "card": "card_evidence",
               "combat": "combat_evidence", "identity_clock": "identity_clock_evidence"}
SCOPE_LANE = {"game": "seat", "sitting": "seat", "card": "card", "combat": "combat",
              "identity": "identity_clock"}
IDENTITY_PREFIX = "identity "     # identity_clock_evidence.NAMESPACE (pinned by a test)

CHEAT_PAGE_MODES = (
    {"mode": "ranked_1v1", "judged": True, "words": "Judged: every ranked 1v1 game."},
    {"mode": "casual_1v1", "judged": False, "words": "Recorded, not judged."},
    {"mode": "ranked_2v2", "judged": False, "words": "Not judged yet."},
    {"mode": "ffa", "judged": False, "words": "Not judged yet."},
    {"mode": "1v2", "judged": False, "words": "Not judged yet."},
)

# -- The cheats, in Sid's order ------------------------------------------------

CHEATS = (
    ("extra_cards", "Extra cards", "More cards offered or picked than the game allows."),
    ("card_draw", "Card draw RNG", "The cards dealt do not follow the game's draw."),
    ("auto_block", "Auto-block", "Blocks timed by a program rather than a hand."),
    ("aimbot", "Aimbot", "Aim or bullets that find the other player better than a hand can."),
    ("game_speed", "Game speed or timing changes", "The game or its clock runs faster or slower than real."),
    ("extra_shots", "Extra shots", "More shots fired than the gun and its magazine allow."),
    ("instant_reload", "Instant reload", "Reloads sooner than the gun's stated reload time."),
    ("modified_client", "A modified client or mod", "The game or the mod is not a released build, or code was added."),
    ("vpn_shared", "VPNs or shared connections", "The connection comes through a VPN, a hosting range or a shared line."),
    ("other", "Other checks", "Checks that watch the records themselves, or are not tied to one cheat."),
)
CHEAT_KEYS = tuple(c[0] for c in CHEATS)
CHEAT_NAME = {c[0]: c[1] for c in CHEATS}

# Measure name (or name prefix) -> (cheat, plain words, unit). The longest
# matching prefix wins; a name no prefix matches is ("other", None, None).
# Public: names and meanings only, never a level.
MEASURES = (
    # seat evidence (review_measures.py)
    ("seat.index", "other", "which seat sent the record", None),
    ("seat.record_conflict", "other", "two different records sent for one seat", None),
    ("seat.build_", "modified_client", "the build the seat states, against released builds", None),
    ("seat.dll_state", "modified_client", "the state of the mod file on disk", None),
    ("seat.compat", "modified_client", "the client's compatibility statement", None),
    ("seat.published_hits", "other", "hits the seat published", "count"),
    ("seat.observed_hits", "other", "hits the other seat observed", "count"),
    ("seat.decided_hits", "other", "hits that decided rounds", "count"),
    ("seat.other_received_hits", "other", "hits the other seat received", "count"),
    ("seat.published_fps", "game_speed", "the frame rate the seat published", None),
    ("seat.cadence_interval_median", "game_speed", "the seat's reporting rhythm (median interval)", "ms"),
    ("seat.rounds_", "other", "rounds recorded against the result", "count"),
    ("seat.rounds_recorded", "other", "the rounds the seat's record holds", "count"),
    ("seat.rounds_match", "other", "the rounds of the game's result, from this seat's side", "count"),
    ("seat.blocks_", "auto_block", "blocks the two records disagree on", "count"),
    ("seat.shooter_block_faults", "auto_block", "blocks the shooter's record does not accept", "count"),
    ("game.age_sum", "auto_block", "how long a block was up before the shot met it", "ms"),
    ("game.drift_", "game_speed", "clock drift between the two seats", "ms"),
    # card evidence (card_measures.py)
    ("b4.rar.", "card_draw", "rarities drawn against what the deck should give", None),
    ("b4.hand.deal", "card_draw", "the deal of the offered hand", None),
    ("b4.pair.deal", "card_draw", "the deal both seats recorded", None),
    ("b4.hand.notpool", "card_draw", "offered cards that are not in the card pool", "count"),
    ("b4.hand.w0", "card_draw", "offered cards the draw cannot give", "count"),
    ("b4.hand.unres", "card_draw", "offered cards that could not be named", "count"),
    ("b4.hand.size", "extra_cards", "the size of the offered hand", "count"),
    ("b4.hand.n", "extra_cards", "the number of cards in the offered hand", "count"),
    ("b4.hand.notrun", "other", "hands the card check could not run on", "count"),
    ("b4.hand.eligible", "other", "hands the card check could run on", "count"),
    ("b4.hand.dup", "extra_cards", "the same card offered twice in one hand", "count"),
    ("b4.hand.heldrej", "extra_cards", "held cards taken back", "count"),
    ("b4.hand.picked", "extra_cards", "cards picked from the hand", "count"),
    ("b4.hand.spx", "extra_cards", "extra hand slots", "count"),
    ("b4.hand.spo", "extra_cards", "hand slots outside the game's rule", "count"),
    ("b4.pick.", "extra_cards", "the picks against the offered hands", "count"),
    ("b4.pair.pick", "extra_cards", "the picks both seats recorded", "count"),
    ("b4.pair.slot", "extra_cards", "the hand slots both seats recorded", "count"),
    ("b4.pair.held", "extra_cards", "the held cards both seats recorded", "count"),
    ("b4.pair.spawn", "extra_cards", "cards that appeared without a pick", "count"),
    ("b4.report.picks", "extra_cards", "the picks in the game report", "count"),
    ("b4.ph.", "extra_cards", "the pick phases and who picked", None),
    ("b4.hand.meas", "other", "the seat whose offered hand is measured", None),
    ("b4.app.unpaired", "extra_cards", "cards that appeared in play without a pick", "count"),
    ("b4.", "other", "the card record", None),
    # combat evidence (combat_measures.py)
    ("b1.", "aimbot", "how soon and how exactly the aim reached the other player", None),
    ("b1.react.first", "aimbot", "the first shot after the other player came into sight", "ms"),
    ("b1.react.aim_on", "aimbot", "the aim reaching the other player after sight", "ms"),
    ("b1.react.err", "aimbot", "the aim's error at the shot", None),
    ("b3.", "aimbot", "bullets steered off their natural flight", None),
    ("b3.hm.", "aimbot", "bullets turning toward the other player beyond the homing the cards give", None),
    ("b3.tb.", "aimbot", "bullets bouncing toward the other player", None),
    ("b3.top.", "aimbot", "bullet speed and angle against the game's flight", None),
    ("b3.vchange.", "aimbot", "the owner's own changes to a bullet's flight", None),
    ("b3.bounce.", "aimbot", "bounce targets the owner chose", None),
    ("b2.", "extra_shots", "shots fired against the magazine and its regeneration", "count"),
    ("b2.ivl.", "extra_shots", "the time between shots", "ms"),
    ("b2.cycle.excess", "extra_shots", "rounds fired beyond the magazine and regeneration", "count"),
    ("b2.refill.", "instant_reload", "a refill against the gun's stated reload time", "ms"),
    ("b2.regen.", "instant_reload", "ammunition regained against the gun's stated regeneration", None),
    ("b2.cycle.rexp", "instant_reload", "the expected reload time", "ms"),
    ("b2.cycle.regen", "instant_reload", "regeneration within a magazine cycle", None),
    ("b2.stat.d_rexp", "instant_reload", "the reload time the seat states, against the other record", "ms"),
    ("b2.stat.d_rtm", "instant_reload", "the reload time multiplier, against the other record", None),
    ("b5.", "auto_block", "block timing against the shot it met", "ms"),
    ("b5.push.", "other", "the push a hit applied", None),
    ("b5.chain.", "game_speed", "the time a hit took from the shooter to the victim's screen", "ms"),
    ("tb.", "game_speed", "the game clock against real time", None),
    ("death.", "other", "deaths at the map's edge", None),
    ("rec.b5_tot.contacts", "auto_block", "blocks that met a shot", "count"),
    ("rec.b5_tot.contacts_in_own_window", "auto_block", "blocks that met a shot inside the blocker's own block window",
     "count"),
    ("rec.tot_s.why_in_reload", "instant_reload", "shots this seat recorded while its gun should be reloading",
     "count"),
    ("rec.tot_s.why_short_gap", "instant_reload", "shots this seat recorded after too short a reload", "count"),
    ("rec.tot_s.gap_minus_rexp_min", "instant_reload",
     "the shortest reload this seat recorded, against the gun's stated reload time", "ms"),
    ("rec.tot_o.why_in_reload", "instant_reload", "shots seen from the other player while their gun should be reloading",
     "count"),
    ("rec.tot_o.why_short_gap", "instant_reload", "shots seen from the other player after too short a reload", "count"),
    ("rec.tot_o.gap_minus_rexp_min", "instant_reload",
     "the shortest reload seen from the other player, against the gun's stated reload time", "ms"),
    ("rec.", "other", "the combat record itself", None),
    # identity, clock and connection (identity_clock_measures.py)
    ("ic.seat.conn_", "vpn_shared", "the class of the connection's address range", None),
    ("ic.seat.build_", "modified_client", "the build the seat states, against released builds", None),
    ("ic.seat.chk_", "modified_client", "the client's own file checks", None),
    ("ic.seat.proc_", "modified_client", "other programs the client checks for", "count"),
    ("ic.seat.plug_", "modified_client", "plugins loaded beside the mod", None),
    ("ic.seat.asm_", "modified_client", "code assemblies loaded into the game", None),
    ("ic.seat.gdig_", "modified_client", "the game's own files against clean digests", None),
    ("ic.seat.aload_", "modified_client", "the mod file loaded against the one on disk", None),
    ("ic.seat.ldir_", "modified_client", "files in the plugin and patcher folders", None),
    ("ic.seat.hp_", "modified_client", "game methods patched by other code", None),
    ("ic.seat.rpc_", "modified_client", "network calls the client registered", None),
    ("ic.seat.send_cfg_changes", "modified_client", "changes to the network send settings", "count"),
    ("ic.seat.ser_rate_", "game_speed", "the network send rate", None),
    ("ic.seat.gclk_", "game_speed", "the game clock against the server clock", "ppm"),
    ("ic.seat.tdg_", "game_speed", "time steps the game took", None),
    ("ic.seat.cad_", "game_speed", "the step rhythm of the game clock", None),
    ("ic.seat.fit_", "game_speed", "the clock rate fitted against the server", "ppm"),
    ("ic.seat.chain_other_game_ppm", "game_speed", "the clock rate in the seat's other games", "ppm"),
    ("ic.seat.post_clock", "game_speed", "the clock the record was posted with", None),
    ("ic.point.", "game_speed", "clock points of the two seats", None),
    ("ic.", "other", "the identity and clock record", None),
)

# Sitting checks (review_measures sitting operators) read match rows by side.
SIDE_WORDS = {
    "side.shots_fired": "shots",
    "side.shots_hit": "shots that hit",
    "side.blocks_activated": "blocks",
    "side.blocks_successful": "blocks that stopped a shot",
    "side.opponent_ping_avg": "the opponent's average ping",
    "row.duration_s": "the game's length",
    "reporter.observed_batches": "the batches the reporting seat observed",
}
# `about`: whose play the check is about. "subject" = the stored subject;
# "opponent" = the other player (the stored subject is then the witness).
SITTING_KINDS = {
    "sitting.rate_vs_own": {
        "about": "subject",
        "words": "a player's rate against one opponent on one day, against their own rate in their other games"},
    "sitting.binomial_vs_own": {
        "about": "opponent",
        "words": ("how often a player's {what} worked against one opponent on one day, against their own usual "
                  "rate; a low rate points at the opponent's play, not at this player")},
    "sitting.step_ratio": {
        "about": "opponent",
        "words": "a sudden step, within one day, in what one seat recorded about the other"},
}
# (kind, the side measure counted) -> cheat. Unlisted kinds and sides: other.
SITTING_CHEAT = {
    ("sitting.rate_vs_own", "side.shots_hit"): "aimbot",
    ("sitting.rate_vs_own", "side.blocks_successful"): "auto_block",
    ("sitting.binomial_vs_own", "side.shots_hit"): "aimbot",
    ("sitting.step_ratio", "reporter.observed_batches"): "game_speed",
}
REL_WORDS = {"gt": ">", "ge": ">=", "lt": "<", "le": "<=", "eq": "=", "ne": "!="}

# Grade of a check: what happens when it fires (CONTRACT v3 item 1).
GRADES = ("posts", "recorded", "context")
GRADE_WORDS = {"posts": "Posts to admins", "recorded": "Recorded only", "context": "Context note"}

# Who an identity finding is about, from the key its stored items carry (the
# rule set says the side through the key): `seat` = about the player whose
# record raised it; `witness` = about the OTHER player, the record's player
# having seen it. Each holds identity_clock_measures.icm_seat_index (ctx.seat):
# the position of the record among the records the identity pass evaluated
# (identity_clock_evidence: rows ORDER BY id, then attached_records). A key is
# read only when the check shows it as that index measure. Neither key is
# ever a number on the page. Combat and card findings carry no key (no
# measure gives a combat record's seat; a card row key is the subject and a
# row number, and is not stored): their state is "unknown".
SEAT_KEY = "seat"
WITNESS_KEY = "witness"
INDEX_KEYS = (SEAT_KEY, WITNESS_KEY)
INDEX_MEASURE = {"identity_clock": "ic.seat.index"}


SIDE_UNITS = {"side.opponent_ping_avg": "ms", "row.duration_s": "seconds"}


def measure_info(name):
    """(cheat, words, unit) of one measure name by the longest prefix; a
    sitting check's side, row or reporter entry by SIDE_WORDS (the sitting
    kind, not the entry, gives its cheat)."""
    if name in SIDE_WORDS:
        return "other", SIDE_WORDS[name], SIDE_UNITS.get(name, "count")
    best = None
    for prefix, cheat, words, unit in MEASURES:
        if name == prefix or (name.startswith(prefix) and (best is None or len(prefix) > len(best[0]))):
            if name == prefix:
                return cheat, words, unit
            best = (prefix, cheat, words, unit)
    if best is None:
        return "other", None, None
    return best[1], best[2], best[3]


# -- Rules: what the loaded rule set says, read at run time ---------------------

def _walk_expr(node, out):
    if not isinstance(node, tuple) or not node:
        return
    k = node[0]
    if k == "m":
        out.append(node[1].name)
    elif k in ("add", "sub"):
        _walk_expr(node[1], out)
        _walk_expr(node[2], out)
    elif k == "abs":
        _walk_expr(node[1], out)


def _walk_pred(node, out):
    if not isinstance(node, tuple) or not node:
        return
    k = node[0]
    if k in ("all", "any"):
        for x in node[1]:
            _walk_pred(x, out)
    elif k == "not":
        _walk_pred(node[1], out)
    elif k == "op":
        for x in node[2]:
            _walk_expr(x, out)


def rule_measures(rule):
    """The measure names a rule's test reads, in order, without repeats; for a
    sitting rule the side, row and reporter entries it counts."""
    out = []
    if getattr(rule, "sitting", None):
        entry, args, _refs = rule.sitting
        for name, kind in entry.args:
            if kind in ("side", "row", "reporter"):
                out.append(args[name])
    else:
        _walk_pred(getattr(rule, "when", None), out)
    seen, uniq = set(), []
    for n in out:
        if n not in seen:
            seen.add(n)
            uniq.append(n)
    return uniq


def _expr_text(node):
    k = node[0]
    if k == "m":
        words = measure_info(node[1].name)[1]
        return words or node[1].name
    if k == "v":
        v = node[1]
        if isinstance(v, list):
            shown = v[:BOUNDS["IN_SET_SHOWN"]]
            more = len(v) - len(shown)
            return "[" + ", ".join(str(x) for x in shown) + (", +%d more" % more if more > 0 else "") + "]"
        return _cp_json.dumps(v) if isinstance(v, str) else str(v)
    if k in ("add", "sub"):
        return "(%s %s %s)" % (_expr_text(node[1]), "+" if k == "add" else "-", _expr_text(node[2]))
    if k == "abs":
        return "|%s|" % _expr_text(node[1])
    return "?"


def _pred_text(node):
    k = node[0]
    if k in ("all", "any"):
        parts = [_pred_text(x) for x in node[1]]
        return parts[0] if len(parts) == 1 else "(" + (" and " if k == "all" else " or ").join(parts) + ")"
    if k == "not":
        return "not " + _pred_text(node[1])
    if k == "op":
        entry, args = node[1], node[2]
        named = {name: a for (name, _kind), a in zip(entry.args, args)}
        if entry.name == "op.cmp" and set(named) == {"a", "rel", "b"}:
            rel = named["rel"][1]
            return "%s %s %s" % (_expr_text(named["a"]), REL_WORDS.get(rel, rel), _expr_text(named["b"]))
        if entry.name == "op.truth" and "a" in named:
            return "%s is true" % _expr_text(named["a"])
        if entry.name == "op.in_set" and set(named) == {"a", "set"}:
            return "%s is one of %s" % (_expr_text(named["a"]), _expr_text(named["set"]))
        return "%s(%s)" % (entry.name, ", ".join("%s=%s" % (n, _expr_text(a)) for n, a in named.items()))
    return "?"


def rule_condition(rule):
    """The rule's test in plain words with its levels. Run time only; the
    levels are the loaded rule set's and are shown to the admin, never stored."""
    try:
        if getattr(rule, "sitting", None):
            entry, args, _refs = rule.sitting
            parts = []
            for name, kind in entry.args:
                v = args[name]
                if kind in ("side", "row", "reporter"):
                    v = SIDE_WORDS.get(v, v)
                elif kind == "filters":
                    v = ", ".join(v) if v else "none"
                parts.append("%s=%s" % (name, v))
            return "%s(%s)" % (entry.name, "; ".join(parts))
        return _pred_text(rule.when)
    except Exception:                    # noqa: BLE001 -- a display aid never fails a read
        return None


def rule_line(rule):
    raw = getattr(rule, "raw", None)
    if isinstance(raw, dict) and isinstance(raw.get("line"), str):
        return raw["line"]
    return None


TITLE_MAX = 160
# Every placeholder: a {...} with no brace inside ({name}, {name:format}, {name|word}).
_CP_PLACEHOLDER = _cp_re.compile(r"\{[^{}]*\}")
# The old family form of a line, "<family>, check <code>: raised for review.":
# a family's words, not the check's own sentence. Decided by shape only.
_CP_FAMILY_LINE = _cp_re.compile(r"^[^,{}]+, check [\w.\-]+: raised for review\.?$")
# A raw line that opens with a lowercase key and a colon ("some_key: ...", "day: ...").
_CP_KEY_OPENING = _cp_re.compile(r"^[a-z][\w.\-]*\s*:")


def rule_title(rule):
    """The check's own line as a heading, ONLY when it is a plain sentence:
    every placeholder replaced by "…" and whitespace collapsed, the text must
    end with a full stop, hold no brace, hold no word with an underscore, not
    open with a lowercase word and a colon, and not be the old family form.
    A title is at most TITLE_MAX characters (cut at a word, ending "…"). Any
    other line, or none, gives None (the page then shows the label)."""
    line = rule_line(rule) if rule is not None else None
    if not isinstance(line, str):
        return None
    t = " ".join(_CP_PLACEHOLDER.sub("\u2026", line).split())
    if not any(c.isalnum() for c in t) or _CP_FAMILY_LINE.match(t):
        return None
    if not t.endswith(".") or "{" in t or "}" in t or "_" in t or _CP_KEY_OPENING.match(t):
        return None
    if len(t) > TITLE_MAX:
        cut = t[:TITLE_MAX - 1]
        if " " in cut:
            cut = cut[:cut.rindex(" ")]
        t = cut.rstrip(" ,;:.\u2026") + "\u2026"
    return t


def sitting_kind(rule):
    s = getattr(rule, "sitting", None)
    return s[0].name if s else None


def rule_cheat(rule):
    """The cheat of a rule: a sitting kind by its table, else the first cheat
    (in Sid's order) any measure it reads maps to; `other` when none."""
    kind = sitting_kind(rule)
    if kind:
        _e, args, _r = rule.sitting
        for side in (args.get("num"), args.get("successes"), args.get("trials")):
            c = SITTING_CHEAT.get((kind, side))
            if c:
                return c
        return "other"
    cheats = {measure_info(n)[0] for n in rule_measures(rule)}
    for key in CHEAT_KEYS:
        if key != "other" and key in cheats:
            return key
    return "other"


def rule_about(rule):
    kind = sitting_kind(rule)
    return SITTING_KINDS.get(kind, {}).get("about") if kind else None


def rule_sentence(rule):
    """One plain sentence of what the check looks at."""
    kind = sitting_kind(rule)
    if kind:
        _e, args, _r = rule.sitting
        what = SIDE_WORDS.get(args.get("successes") or args.get("num") or "", "plays")
        words = SITTING_KINDS.get(kind, {}).get("words", kind).replace("{what}", what)
        return "Looks at " + words + "."
    words = []
    for n in rule_measures(rule):
        w = measure_info(n)[1]
        if w and w not in words:
            words.append(w)
    if not words:
        return "Looks at measures this page has no words for yet."
    return "Looks at " + "; ".join(words[:3]) + ("; and more" if len(words) > 3 else "") + "."


def rule_label(rule):
    kind = sitting_kind(rule)
    if kind:
        _e, args, _r = rule.sitting
        side = SIDE_WORDS.get(args.get("successes") or args.get("num") or "", "")
        base = {"sitting.rate_vs_own": "Day rate against own rate",
                "sitting.binomial_vs_own": "Day result far below own usual",
                "sitting.step_ratio": "Sudden step in one day"}.get(kind, kind)
        return base + (" (" + side + ")" if side else "")
    # The words of the first measure whose cheat is the rule's own cheat (when
    # that is not `other`), else of the first measure that has words.
    own = rule_cheat(rule)
    worded = [(c, w) for c, w, _u in (measure_info(n) for n in rule_measures(rule)) if w]
    for c, w in worded:
        if own != "other" and c == own:
            return w[0].upper() + w[1:]
    if worded:
        w = worded[0][1]
        return w[0].upper() + w[1:]
    return "Check " + str(rule.id)


def rule_lane(rule):
    return SCOPE_LANE.get(getattr(rule, "scope", None), "seat")


def rule_show_units(rule):
    """label -> (words, unit) of the numbers a rule shows."""
    out = {}
    for label, target in getattr(rule, "show", None) or ():
        if isinstance(target, str):          # a sitting output column
            out[label] = (target.replace("_", " "), "percent" if target in SITTING_FRACTIONS else None)
        else:
            _c, words, unit = measure_info(getattr(target, "name", ""))
            out[label] = (words, unit)
    return out


def rule_grade(rule):
    """"posts" (a flag the rule set posts to the admin channel), "recorded"
    (a flag stored and posted nowhere) or "context" (a note: never stored on
    its own); None for no rule."""
    if rule is None:
        return None
    if rule.effect != "flag":
        return "context"
    return "posts" if rule.post else "recorded"


def index_keys(rule):
    """The index keys (`seat`, `witness`) the check shows as the seat-index
    measure of its own lane; only those keys of a stored item are read."""
    if rule is None or getattr(rule, "sitting", None):
        return ()
    lane = rule_lane(rule)
    want = INDEX_MEASURE.get(lane)
    if want is None or lane not in GAME_ROW_SQL or lane not in ORDER_SQL:
        return ()        # no lane without a game row statement reaches proof I
    shown = {lab for lab, m in (getattr(rule, "show", None) or ()) if getattr(m, "name", None) == want}
    return tuple(k for k in INDEX_KEYS if k in shown)


def item_index(item, keys, n_records):
    """(key, index) of an item's index (proof I, I2), or None: the item holds
    exactly one of ALL the index keys (INDEX_KEYS) AS A KEY, whatever the
    values (`{"seat": 0, "witness": null}` holds two and names nobody); that
    key is one of `keys` (the keys the check shows); its value is an int,
    not a bool, inside the record list."""
    if not isinstance(item, dict):
        return None
    have = [k for k in INDEX_KEYS if k in item]
    if len(have) != 1 or have[0] not in keys:
        return None
    v = item[have[0]]
    if isinstance(v, bool) or not isinstance(v, int) or not (0 <= v < n_records):
        return None
    return have[0], v


_ABSENT = object()       # a stored key that is not there


def _uncut(details):
    """True when a stored details object says its list is whole, in the
    contract's form only: the key `truncated` absent, or its value exactly
    the bool false. null, 0, "" and every other value mean the list is cut
    (tested by identity: `0 in (None, False)` is true in Python)."""
    if not isinstance(details, dict):
        return False
    t = details.get("truncated", _ABSENT)
    return t is _ABSENT or t is False


def index_about(rule, items, order, pair, truncated=_ABSENT):
    """(marked, witness, recorders) player-id sets of a finding by proof I, or
    None (the finding names nobody). `items` is the stored `details.items`
    exactly as stored, `truncated` the stored `details.truncated`; `order` is
    the seat player ids of the game's records in the order the pass evaluated
    them (seat_orders, after I3 and I4); `pair` the game's two player ids.
    I1: items is a list of at least one element and every element is an
    object, and the list is not cut (a cut list cannot show that every item
    names a record). I2 for every item (item_index), and the record it names
    is one of the pair."""
    keys = index_keys(rule)
    if not keys or not order:
        return None
    if truncated is not _ABSENT and truncated is not False:      # _uncut's form: absent or exactly false
        return None
    if not isinstance(items, list) or not items:      # every element an object: item_index, per item
        return None
    pair = [str(p) for p in pair if p is not None]
    if len(pair) != 2 or pair[0] == pair[1]:
        return None
    marked, witness, recorders = set(), set(), set()
    for it in items:
        got = item_index(it, keys, len(order))
        if got is None or str(order[got[1]]) not in pair:
            return None
        rec = str(order[got[1]])
        recorders.add(rec)
        if got[0] == SEAT_KEY:
            marked.add(rec)
        else:
            witness.add(rec)
            marked.add(next(p for p in pair if p != rec))
    return marked, witness - marked, recorders


def rule_doc(rule):
    """Everything the page says about one loaded rule (no counts)."""
    return {"rule_id": rule.id, "label": rule_label(rule), "title": rule_title(rule), "lane": rule_lane(rule),
            "grade": rule_grade(rule), "grade_words": GRADE_WORDS[rule_grade(rule)],
            "index_keys": list(index_keys(rule)),
            "scope": rule.scope, "effect": rule.effect, "posts": bool(rule.post),
            "post_since": _ae._iso(rule.post_since), "cheat": rule_cheat(rule),
            "about": rule_about(rule), "sentence": rule_sentence(rule), "line": rule_line(rule),
            "condition": rule_condition(rule),
            "measures": [{"name": n, "words": measure_info(n)[1], "unit": measure_info(n)[2]}
                         for n in rule_measures(rule)]}


def loaded_rules():
    """(state word, ruleset or None, reason) of the rule set published now."""
    import review_rules as _rr
    st = _rr.current_rules()
    return st.word, st.ruleset, st.reason


_CP_SEEN = {}       # rule set revision -> when this process first saw it loaded


def _seen_since(rev):
    if rev is None:
        return None
    if rev not in _CP_SEEN:
        _CP_SEEN[rev] = _dt.datetime.now(_dt.timezone.utc)
    return _CP_SEEN[rev]


# -- The token -------------------------------------------------------------------

class TokenRefused(Exception):
    """A token check refused; `cls` names the check (logged, never sent)."""

    def __init__(self, cls):
        super().__init__(cls)
        self.cls = cls


def _derived_key():
    """HMAC-SHA256(API_SECRET_KEY, TOKEN_LABEL): the only key a token is
    signed with. None when the secret is not set (every check then refuses)."""
    secret = _cp_os.getenv("API_SECRET_KEY", "")
    if not secret:
        return None
    return _cp_hmac.new(secret.encode("utf-8"), TOKEN_LABEL, _cp_hashlib.sha256).digest()


def _b64e(raw):
    return _cp_base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(s):
    if not s or not all(c.isascii() and (c.isalnum() or c in "-_") for c in s):
        raise ValueError("alphabet")
    return _cp_base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(key, body):
    return _cp_hmac.new(key, (TOKEN_PREFIX + "." + body).encode("ascii"), _cp_hashlib.sha256).digest()


def _discord_id_ok(d):
    """A Discord id as a token carries it: a str of 1 to ACTOR_ID_MAX_DIGITS
    ASCII digits (admin_evidence.actor_id_well_formed). Never empty."""
    return isinstance(d, str) and _ae.actor_id_well_formed(d)


def mint_token(account_id, steam_id, discord_id, hours=TOKEN_HOURS, now=None):
    """(token, expires epoch seconds). Refuses (ValueError) without a secret
    and without a well-formed Discord id: every token names the Discord id
    its account must still be linked to."""
    key = _derived_key()
    if key is None:
        raise ValueError("no secret")
    if not 1 <= int(hours) <= TOKEN_HOURS_MAX:
        raise ValueError("hours")
    if not _discord_id_ok(discord_id):
        raise ValueError("discord_id")
    iat = int(_cp_time.time() if now is None else now)
    exp = iat + int(hours) * 3600
    payload = {"v": TOKEN_VERSION, "a": str(account_id), "s": str(steam_id),
               "d": discord_id, "iat": iat, "exp": exp, "n": _cp_secrets.token_hex(8)}
    body = _b64e(_cp_json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return "%s.%s.%s" % (TOKEN_PREFIX, body, _b64e(_sign(key, body))), exp


def verify_token(token, now=None):
    """The payload of a valid token, else TokenRefused. Checks, in order: the
    form (prefix, three parts, alphabet, length), the signature (constant
    time, under the derived key), the payload's form, its version, its
    issue time and expiry."""
    if not isinstance(token, str) or not token or len(token) > TOKEN_CHARS_MAX:
        raise TokenRefused("missing")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise TokenRefused("malformed")
    try:
        sig = _b64d(parts[2])
        raw = _b64d(parts[1])
    except Exception:
        raise TokenRefused("malformed")
    key = _derived_key()
    if key is None:
        raise TokenRefused("no_secret")
    if not _cp_hmac.compare_digest(sig, _sign(key, parts[1])):
        raise TokenRefused("signature")
    try:
        payload = _cp_json.loads(raw.decode("utf-8"))
    except Exception:
        raise TokenRefused("malformed")
    if not isinstance(payload, dict) or set(payload) != _PAYLOAD_KEYS:
        raise TokenRefused("malformed")
    if type(payload["v"]) is not int or payload["v"] != TOKEN_VERSION:
        raise TokenRefused("version")
    iat, exp = payload["iat"], payload["exp"]
    if (not isinstance(iat, int) or not isinstance(exp, int) or isinstance(iat, bool)
            or isinstance(exp, bool) or exp <= iat or exp - iat > TOKEN_HOURS_MAX * 3600):
        raise TokenRefused("malformed")
    t = int(_cp_time.time() if now is None else now)
    if iat > t + TOKEN_SKEW_S:
        raise TokenRefused("not_yet")
    if t >= exp:
        raise TokenRefused("expired")
    s, a = payload["s"], payload["a"]
    if not (isinstance(s, str) and s.isascii() and s.isdigit() and isinstance(a, str)):
        raise TokenRefused("malformed")
    if not _discord_id_ok(payload["d"]):
        raise TokenRefused("malformed")
    return payload


def _refuse_token(cls):
    _cp_log.info("cheat_page refused: %s", cls)
    raise _CpHTTPException(status_code=401, detail=TOKEN_REFUSED)


# The link and the roster in ONE statement, so both facts come from one
# snapshot: `live` (the account row is live and holds exactly this steam id AND
# this linked Discord id) and `admin` (the steam id is on the admin roster,
# admin_users, the table admin_evidence.admin_roster_has reads).
CP_ACCOUNT_SQL = ("SELECT EXISTS (SELECT 1 FROM players WHERE id = CAST(:a AS uuid) "
                  "AND steam_id = CAST(:s AS varchar) AND discord_id = CAST(:d AS varchar) "
                  "AND deleted_at IS NULL) AS live, "
                  "EXISTS (SELECT 1 FROM admin_users WHERE steam_id = CAST(:s AS varchar)) AS admin")


async def cp_limits(db):
    """The reads' two limits for the open transaction only (SET LOCAL; the
    session begins one when none is open): statement_timeout and
    lock_timeout, each CP_STATEMENT_TIMEOUT_MS. The door's account statement
    and the audit row's write run under them."""
    await db.execute(_cp_text("SET LOCAL statement_timeout = %d" % int(CP_STATEMENT_TIMEOUT_MS)))
    await db.execute(_cp_text("SET LOCAL lock_timeout = %d" % int(CP_STATEMENT_TIMEOUT_MS)))


async def _account_facts(db, account_id, steam, discord_id):
    """(live and linked, on the roster) for this account, read by the ONE
    statement CP_ACCOUNT_SQL under the reads' limits (cp_limits). Ill-formed
    values are (False, False) before any statement."""
    try:
        _cp_uuid.UUID(account_id)
    except (ValueError, TypeError, AttributeError):
        return False, False
    if not (isinstance(steam, str) and steam.isascii() and steam.isdigit()) or not _discord_id_ok(discord_id):
        return False, False
    await cp_limits(db)
    row = (await db.execute(_cp_text(CP_ACCOUNT_SQL),
                            {"a": account_id, "s": steam, "d": discord_id})).mappings().first()
    if row is None:
        return False, False
    return bool(row["live"]), bool(row["admin"])


async def account_admits(db, account_id, steam, discord_id):
    """The ONE account check of the login, the operator command and every
    read (page_actor): the account is live, it is on the admin roster, AND it
    is linked to `discord_id`, all read by one statement (_account_facts).
    Returns the failed part ("not_live_or_unlinked", "not_admin") or None."""
    live, admin = await _account_facts(db, account_id, steam, discord_id)
    if not live:
        return "not_live_or_unlinked"
    if not admin:
        return "not_admin"
    return None


def cp_over_https(request):
    """True only when the request is proven to have come over https, by
    exactly what main._require_https accepts: the header X-Forwarded-Proto
    equal to "https" without regard to case (the edge sets it to the entry
    port's scheme), or the request's own scheme "https". A request without
    the header and with a plain scheme is not proven."""
    proto = (request.headers.get("X-Forwarded-Proto") or "").lower()
    return proto == "https" or request.url.scheme == "https"


def _cp_clip(value):
    return str(value)[:CP_ASKED_CHARS]


def _cp_game_text(raw):
    """A game argument as the game read parses it (_game_id): stripped,
    lower case, dashes removed; None when that is not 12 or 32 hex."""
    s = (raw or "").strip().lower().replace("-", "")
    return s if s and set(s) <= _CP_HEX and len(s) in (12, 32) else None


def cp_target(request, read, parsed=None):
    """page_audit's target: (t_steam, t_match, asked, refused) when this
    request names one game or one player, else None. No row is read.
    `parsed` is the handler's own cp_args(request, read) (parsed here when
    None). `asked` holds first EVERY argument the read uses (CP_ARGS[read]),
    as the read uses it: the parsed value, or its default when the argument
    is absent or empty; an argument the read's parsing refused is held as
    the text sent, never as a parsed value. Then other query names, as
    text, up to CP_ASKED_MAX parameters, each name and text value cut to
    CP_ASKED_CHARS. `refused` is the detail of the 400 the read answers (its
    first refused argument, in the read's order), or None. t_steam / t_match
    hold only a value that passed the read's own parsing (a steam id of the
    read's form; a full game id), never looked up: a refused value is never
    a target."""
    if read not in READS:
        raise ValueError("page_audit: unknown read %r" % (read,))
    named = [p for p in CP_TARGETS.get(read, ()) if _cp_arg(request, p) is not None]
    if not named:
        return None
    values, refusal, _bad = cp_args(request, read) if parsed is None else parsed
    asked = {}
    for k, _parse in CP_ARGS[read]:
        if k in values:
            v = values[k]
            asked[k] = _cp_clip(v) if isinstance(v, str) else v
        else:
            raw = _cp_arg(request, k)
            asked[k] = None if raw is None else _cp_clip(raw)
    for k, v in request.query_params.items():
        if len(asked) >= CP_ASKED_MAX:
            break
        asked.setdefault(_cp_clip(k), _cp_clip(v))
    t_steam = t_match = None
    for p in named:
        v = values.get(p)
        if v is None:
            continue
        if p == "match_id":
            t_match = str(_cp_uuid.UUID(v)) if len(v) == 32 else None
        else:
            t_steam = v
    return t_steam, t_match, asked, (None if refusal is None else refusal.detail)


async def begin_snapshot(db):
    """page_actor step 5: end the open transaction and start the one in which
    the whole answer is read: REPEATABLE READ, READ ONLY, with the statement
    time limit CP_STATEMENT_TIMEOUT_MS set for that transaction only (SET
    LOCAL). The two SET statements are the new transaction's first
    statements, before any query, as PostgreSQL requires."""
    await db.rollback()
    await db.execute(_cp_text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    await db.execute(_cp_text("SET LOCAL statement_timeout = %d" % int(CP_STATEMENT_TIMEOUT_MS)))
    cp_deadline_start(db)                       # R2 22: the read's one deadline starts here


_CP_DEADLINE = "cheat_page_deadline"         # the session's `info` key: the clock second the read ends
_cp_clock = _cp_time.monotonic


def cp_deadline_start(db):
    """R2 22: the read's deadline, CP_REQUEST_MS from now, kept on the session
    (SQLAlchemy's per-session `info` dict; one session per request)."""
    info = getattr(db, "info", None)
    if isinstance(info, dict):
        info[_CP_DEADLINE] = _cp_clock() + CP_REQUEST_MS / 1000.0


def cp_deadline_check(db):
    """Before a statement of a read: past the read's deadline, 503
    cheat_page_slow and the statement is not sent. A session whose snapshot
    was never begun has no deadline."""
    info = getattr(db, "info", None)
    at = info.get(_CP_DEADLINE) if isinstance(info, dict) else None
    if at is not None and _cp_clock() >= at:
        _cp_log.warning("cheat_page read past its request deadline")
        raise _CpHTTPException(status_code=503, detail=CP_SLOW)


async def page_actor(request: _CpRequest, db, read):
    """The one door of the six reads (`read` names which). It authorizes and
    does nothing else, in this order:
      1. https: the request proven to have come over https (cp_over_https),
         else 400 cheat_page_https, decided before the token is read: no
         statement runs;
      2. the token (verify_token);
      3. the token's account by account_admits (live, on the admin roster,
         linked to the token's Discord id; one statement under the reads'
         limits); a failure of 2 or 3 is 401 cheat_page_token.
    Returns the admin's steam id. A read never calls it alone: page_read
    (the reads of no target) and page_read_audited (the reads of one game or
    one player) add the next steps."""
    if not cp_over_https(request):
        _cp_log.info("cheat_page refused: not_https")
        raise _CpHTTPException(status_code=400, detail=CP_HTTPS_REFUSED)
    if read not in READS:
        raise ValueError("page_actor: unknown read %r" % (read,))
    try:
        payload = verify_token(request.headers.get(TOKEN_HEADER))
    except TokenRefused as r:
        _refuse_token(r.cls)
    failed = await account_admits(db, payload["a"], payload["s"], payload["d"])
    if failed is not None:
        _refuse_token(failed)
    return payload["s"]


async def page_audit(request: _CpRequest, db, read, actor, parsed=None):
    """Step 4 of a read of one game or one player: when the request names its
    target (cp_target, from the handler's own parsed arguments `parsed`),
    the admin_actions row of the read, written and COMMITTED before any row
    of the target is read; a request the read refuses (400) leaves its row
    too, with `refused`. A row that cannot be written is 503 (audit:
    audit_unavailable, or cheat_page_slow past the reads' limits) and
    nothing is read."""
    target = cp_target(request, read, parsed)
    if target is None:
        return
    t_steam, t_match, asked, refused = target
    details = {"via": "cheat_page", "shape": read, "asked": asked}
    if refused is not None:
        details["refused"] = refused
    await audit(db, actor, "cheat_page_read", details, t_steam=t_steam, t_match=t_match)


async def page_read(request: _CpRequest, db, read):
    """The reads that name no game and no player (overview, cheats,
    players): the door (page_actor), then begin_snapshot. Nothing here
    reaches the audit row. Returns the admin's steam id."""
    if read in CP_TARGETS:
        raise ValueError("page_read: the read %r names a target; it enters by page_read_audited" % (read,))
    actor = await page_actor(request, db, read)
    await begin_snapshot(db)
    return actor


async def page_read_audited(request: _CpRequest, db, read, parsed=None):
    """The reads of one game, one player or the findings of one player
    (CP_TARGETS): the door (page_actor), the audit row (page_audit, from
    `parsed`, the handler's own cp_args(request, read)), the read's 400
    when its parsing refused an argument, then begin_snapshot, in that
    order. The handler hands the SAME parsed values to its builder, so the
    row records what the read uses. Returns the admin's steam id."""
    if read not in CP_TARGETS:
        raise ValueError("page_read_audited: the read %r names no target; it enters by page_read" % (read,))
    parsed = cp_args(request, read) if parsed is None else parsed
    actor = await page_actor(request, db, read)
    await page_audit(request, db, read, actor, parsed)
    if parsed[1] is not None:
        raise parsed[1]
    await begin_snapshot(db)
    return actor


# -- Audit -----------------------------------------------------------------------

CP_AUDIT_SQL = """
INSERT INTO admin_actions (id, admin_steam_id, action, target_steam_id, target_match_id,
                           target_series_id, details, created_at)
VALUES (CAST(:id AS uuid), :admin, CAST(:action AS text), :t_steam, CAST(:t_match AS uuid),
        NULL, CAST(:details AS jsonb), now())"""


CP_NUL_STAND_IN = "\ufffd"     # what a NUL of the row's text is stored as (jsonb holds no NUL)


def _cp_jsonb_text(value, hit):
    """`value` with every NUL of every string in it (keys of a dict too)
    replaced by CP_NUL_STAND_IN; hit[0] becomes True when one was. rm R27:
    two keys of one dict that are equal only once a NUL is replaced keep
    every value: that key then holds the list of their values, in the
    dict's order (a NUL was replaced, so the row says `nul_replaced`)."""
    if isinstance(value, str):
        if "\x00" in value:
            hit[0] = True
            return value.replace("\x00", CP_NUL_STAND_IN)
        return value
    if isinstance(value, dict):
        out, merged = {}, set()
        for k, v in value.items():
            sk, sv = _cp_jsonb_text(k, hit), _cp_jsonb_text(v, hit)
            if sk not in out:
                out[sk] = sv
            elif sk in merged:
                out[sk].append(sv)
            else:
                out[sk] = [out[sk], sv]
                merged.add(sk)
        return out
    if isinstance(value, (list, tuple)):
        return [_cp_jsonb_text(v, hit) for v in value]
    return value


def cp_audit_details(details):
    """The row's details as jsonb can hold them: every NUL replaced
    (_cp_jsonb_text) and, when one was, `nul_replaced: true` added, so the
    stored text says it is not the text sent."""
    hit = [False]
    out = _cp_jsonb_text(details, hit)
    if hit[0]:
        out = dict(out, nul_replaced=True)
    return out


async def audit_write(db, actor, action, details, t_steam=None, t_match=None):
    """One admin_actions row in its own short transaction, under the reads'
    limits (cp_limits), its details stored as jsonb can hold them
    (cp_audit_details). A failed write is rolled back and its exception
    raised again, unlogged: each caller says the refusal its own way (audit
    for the page, _mint_cli for the shell)."""
    try:
        await db.rollback()
        await cp_limits(db)
        await db.execute(_cp_text(CP_AUDIT_SQL), {
            "id": str(_cp_uuid.uuid4()), "admin": actor, "action": action, "t_steam": t_steam,
            "t_match": t_match,
            "details": _cp_json.dumps(cp_audit_details(details), separators=(",", ":"), sort_keys=True)})
        await db.commit()
    except Exception:
        try:
            await db.rollback()
        except Exception:
            pass
        raise


async def audit(db, actor, action, details, t_steam=None, t_match=None):
    """audit_write for the page; a failed write is logged and is 503
    cheat_page_slow when the reads' limits cut it (cp_query_cancelled), else
    503 audit_unavailable (the read then answers no data)."""
    try:
        await audit_write(db, actor, action, details, t_steam=t_steam, t_match=t_match)
    except Exception as exc:
        if cp_query_cancelled(exc):
            _cp_log.warning("cheat_page audit cut by the time limits")
            raise _CpHTTPException(status_code=503, detail=CP_SLOW)
        _cp_log.warning("cheat_page audit unavailable: %s", type(exc).__name__)
        raise _CpHTTPException(status_code=503, detail=CP_AUDIT_REFUSED)


# -- Arguments -------------------------------------------------------------------

def _cp_arg(request, name):
    """The ONE reader of a read's query parameters: the raw text, or None when
    the parameter is absent OR sent empty (`before=` is the same as no
    `before`). Every parameter of the six reads goes through it."""
    raw = request.query_params.get(name)
    return None if raw is None or raw == "" else raw


def _int_arg(request, name, default, lo, hi):
    raw = _cp_arg(request, name)
    if raw is None:
        return default
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 20) or not lo <= int(raw) <= hi:
        raise _CpHTTPException(400, "bad_argument (%s)" % name)
    return int(raw)


_CP_HEX = frozenset("0123456789abcdef")


async def _game_id(db, raw):
    """A game by its full id (32 hex, dashes allowed) or its 12-hex code, with
    the evidence report's selectors (admin_evidence.R1_ID_SQL, R1_CODE_SQL)."""
    s = (raw or "").strip().lower().replace("-", "")
    if not s or not set(s) <= _CP_HEX or len(s) not in (12, 32):
        raise _CpHTTPException(400, "bad_argument (match_id)")
    if len(s) == 32:
        rows = await _cp_rows(db, _ae.R1_ID_SQL, {"id": s})
    else:
        rows = await _cp_rows(db, _ae.R1_CODE_SQL, {"code": s})
        if len(rows) > 1:
            raise _CpHTTPException(400, "bad_argument (match_id: code ambiguous; use the full id)")
    if not rows:
        raise _CpHTTPException(404, "not_found")
    return rows[0]["id"]


CP_NAME_MAX = 64


def _cp_name(value):
    """A display name for the page (sent as JSON; the page sets it as text)."""
    return value[:CP_NAME_MAX] if isinstance(value, str) and value else None


def _days(request, default):
    return _int_arg(request, "days", default, 1, BOUNDS["DAYS_MAX"])


def _since(days, now=None):
    """The start of the UTC day `days - 1` days before today."""
    now = now or _dt.datetime.now(_dt.timezone.utc)
    d0 = now.date() - _dt.timedelta(days=days - 1)
    return _dt.datetime(d0.year, d0.month, d0.day, tzinfo=_dt.timezone.utc)


def _day_list(days, now=None):
    now = now or _dt.datetime.now(_dt.timezone.utc)
    return [now.date() - _dt.timedelta(days=i) for i in range(days)]


def _steam_arg(request, name):
    raw = _cp_arg(request, name)
    if raw is None:
        return None
    lo, hi = _ae.AER_CONTRACT_BOUNDS["STEAM_ID_MIN_DIGITS"], _ae.AER_CONTRACT_BOUNDS["STEAM_ID_MAX_DIGITS"]
    if lo <= len(raw) <= hi and raw.isascii() and raw.isdigit():
        return raw
    raise _CpHTTPException(400, "bad_argument (%s)" % name)


def _cheat_arg(request):
    """The findings read's `cheat`: one key of CHEATS, or None."""
    cheat = _cp_arg(request, "cheat")
    if cheat is not None and cheat not in CHEAT_KEYS:
        raise _CpHTTPException(400, "bad_argument (cheat)")
    return cheat


def _rule_arg(request):
    """The findings read's `rule`: `r` + 1 to 15 lowercase hex, or None."""
    rule = _cp_arg(request, "rule")
    if rule is not None and not (2 <= len(rule) <= 16 and rule[0] == "r"
                                 and all(c in "0123456789abcdef" for c in rule[1:])):
        raise _CpHTTPException(400, "bad_argument (rule)")
    return rule


def _game_arg(request):
    """The game read's `match_id` as it parses it (_cp_game_text): 12 or 32
    lower-case hex; anything else is 400."""
    s = _cp_game_text(_cp_arg(request, "match_id"))
    if s is None:
        raise _CpHTTPException(400, "bad_argument (match_id)")
    return s


def _player_id_arg(request):
    """The player read's `id`: a steam id of the read's form; required."""
    steam = _steam_arg(request, "id")
    if steam is None:
        raise _CpHTTPException(400, "bad_argument (id)")
    return steam


# Every argument a read of one target USES, in the order the read parses it
# (its first refusal is the 400 it answers): its name and its parser, which
# returns the value the read uses (its default when absent or empty) or
# raises the 400. The handler parses ONCE (cp_args) and hands the same values
# to the audit row (page_read_audited) and to its builder.
CP_ARGS = {
    "game": (("match_id", _game_arg),
             ("full", lambda r: _int_arg(r, "full", 0, 0, 1))),
    "player": (("id", _player_id_arg),
               ("days", lambda r: _days(r, 90))),
    "findings": (("days", lambda r: _days(r, 30)),
                 ("limit", lambda r: _int_arg(r, "limit", BOUNDS["LIMIT_DEFAULT"], 1, BOUNDS["LIMIT_MAX"])),
                 # R2 44: no `before`, no bound; the largest accepted `before` is the largest bigint
                 ("before", lambda r: _int_arg(r, "before", None, 1, 2 ** 63 - 1)),
                 ("flags_only", lambda r: _int_arg(r, "flags_only", 0, 0, 1)),
                 ("cheat", _cheat_arg),
                 ("rule", _rule_arg),
                 ("player", lambda r: _steam_arg(r, "player"))),
}


def cp_args(request, read):
    """(values, refusal, refused names) of a read of one target: `values`
    holds every argument of CP_ARGS[read] that its parser accepted (the
    value the read uses); `refusal` is the first parser's 400 in the read's
    order, or None. Never raises an HTTPException; reads no row."""
    values, refusal, bad = {}, None, []
    for name, parse in CP_ARGS[read]:
        try:
            values[name] = parse(request)
        except _CpHTTPException as exc:
            bad.append(name)
            if refusal is None:
                refusal = exc
    return values, refusal, tuple(bad)


def cp_read_args(request, read):
    """The values of cp_args, or its refusal raised: a builder called
    without its handler's values parses them so."""
    values, refusal, _bad = cp_args(request, read)
    if refusal is not None:
        raise refusal
    return values


def _cp_now():
    return _dt.datetime.now(_dt.timezone.utc)


def _cp_jsonv(v):
    return _cp_json.loads(v) if isinstance(v, (str, bytes)) else v


async def _cp_rows(db, sql, params=None):
    """The route of every statement a read sends itself (R2 22): the request
    deadline is tested before the statement. The lane views' statements go
    through _CpDeadlineDb. The module's other direct statements are
    begin_snapshot's two SET statements (they come before the deadline
    starts) and the steps outside a read's snapshot (_account_facts,
    cp_limits, audit_write, _linked_account, _mint_cli);
    test_admin_cheat_page_r2_G.py pins that list. rm R15: the deadline is
    tested again once the rows are read, so a statement that ends past it
    is never used."""
    cp_deadline_check(db)                       # R2 22: before each statement
    rows = [dict(r) for r in (await db.execute(_cp_text(sql), params or {})).mappings().all()]
    cp_deadline_check(db)                       # rm R15: and after it
    return rows


# -- Router ------------------------------------------------------------------------

# Every route of the router: the login, the six reads and the page shell.
CP_PRIVATE_PATHS = frozenset({SESSION_PATH, PAGE_PATH}) | VERSION_GATE_PATHS


def cp_query_cancelled(exc):
    """True when `exc`, or an error it wraps (SQLAlchemy's DBAPIError.orig,
    the adapter's __cause__), carries PostgreSQL's query_canceled state (a
    statement cut by statement_timeout) or its lock_not_available state (a
    lock wait cut by lock_timeout, cp_limits)."""
    cut = (CP_CANCELLED_SQLSTATE, CP_LOCK_SQLSTATE)
    seen, todo = set(), [exc]
    while todo:
        e = todo.pop()
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        if getattr(e, "sqlstate", None) in cut or getattr(e, "pgcode", None) in cut:
            return True
        todo.extend((getattr(e, "orig", None), e.__cause__, e.__context__))
    return False


class _CpRoute(_CpReadGateRoute):
    """The page's routes. For every route of CP_PRIVATE_PATHS (the six reads,
    the login and the page shell) it is the one place that (a) puts
    CP_PRIVATE_HEADERS on every answer, success, redirect, refusal or
    failure (an HTTPException raised anywhere in the handler or its
    dependencies gets them too), (b) answers 503 cheat_page_slow for a
    statement cut by the time limits, and (c) answers any other failure,
    one before or during authorization included, as 500 cheat_page_failed
    with those headers, never as the framework's bare 500. A route not in
    CP_PRIVATE_PATHS is left as the read gate's route builds it."""

    def get_route_handler(self):
        inner = super().get_route_handler()
        if self.path not in CP_PRIVATE_PATHS:
            return inner
        private = dict(CP_PRIVATE_HEADERS)

        async def handler(request):
            try:
                response = await inner(request)
            except _CpHTTPException as exc:
                exc.headers = dict(exc.headers or {}, **private)
                raise
            except Exception as exc:
                if cp_query_cancelled(exc):
                    _cp_log.warning("cheat_page read cut by the statement time limit: %s", self.path)
                    raise _CpHTTPException(status_code=503, detail=CP_SLOW, headers=private)
                _cp_log.warning("cheat_page answer failed: %s %s", self.path, type(exc).__name__)
                raise _CpHTTPException(status_code=500, detail=CP_FAILED, headers=private)
            for k, v in private.items():
                response.headers[k] = v
            return response
        return handler


cheat_page_router = _CpAPIRouter(route_class=_CpRoute)


async def _linked_account(db, discord_id):
    """(account id, steam id) of the live account linked to this Discord id,
    or (None, None). The login's first statement: it runs under the reads'
    limits (cp_limits), as every later statement of the login does."""
    await cp_limits(db)
    steam = await _ae.linked_live_steam(db, discord_id)
    if not steam:
        return None, None
    account = (await db.execute(_cp_text(
        "SELECT id FROM players WHERE steam_id = :s AND deleted_at IS NULL"), {"s": steam})).scalar()
    return (str(account), steam) if account is not None else (None, None)


@cheat_page_router.post(SESSION_PATH, tags=["Internal"])
async def cheat_page_session(request: _CpRequest, db: _CpAsyncSession = _CpDepends(_cp_get_db)):
    """Mint a page token for the admin the caller states. Requires
    X-Internal-Key; the holder of that key is trusted to STATE the actor in
    X-Actor-Discord-Id (as for the evidence report). The account linked to
    the stated id must pass account_admits (live, on the admin roster, linked
    to that id); any failure is 403 `refused`. The audit row records what was
    verified (the internal key) and what was stated (the Discord id)."""
    if not _ae._key_matches(request.headers.get("X-Internal-Key")):
        _cp_log.info("cheat_page mint refused: no_key")
        return _ae._evidence_refusal()
    d = request.headers.get("X-Actor-Discord-Id")
    if not _discord_id_ok(d):
        _cp_log.info("cheat_page mint refused: bad_actor")
        return _ae._evidence_refusal()
    account, steam = await _linked_account(db, d)
    if account is None:
        _cp_log.info("cheat_page mint refused: not_linked")
        return _ae._evidence_refusal()
    failed = await account_admits(db, account, steam, d)
    if failed is not None:
        _cp_log.info("cheat_page mint refused: %s", failed)
        return _ae._evidence_refusal()
    try:
        token, exp = mint_token(account, steam, d)
    except ValueError:
        return _CpJSONResponse(status_code=503, content={"detail": "token_unavailable"})
    await audit(db, steam, "cheat_page_mint", {"verified": "internal_key", "stated_via": "discord",
                                               "stated_discord_id": d, "hours": TOKEN_HOURS, "exp": exp})
    return {"token": token, "expires_at": _ae._iso(exp), "hours": TOKEN_HOURS, "url": page_url(token)}


def cp_page_base():
    """The page's configured address: CHEAT_PAGE_BASE_URL or the default,
    without a trailing slash. Never built from a request."""
    return (_cp_os.getenv(BASE_URL_ENV) or BASE_URL_DEFAULT).rstrip("/")


def page_url(token):
    return cp_page_base() + PAGE_PATH + "#t=" + token


@cheat_page_router.get(PAGE_PATH, include_in_schema=False)
async def cheat_page_html(request: _CpRequest):
    """The page shell. It carries no data; every data call it makes requires
    https and the page token. When the header X-Forwarded-Proto is present
    and is not "https" (the edge's plain port) and the configured base begins
    with "https://", the answer is a 307 to that base plus the page path (the
    browser keeps the fragment, so the token is next sent over https); the
    address is the configured base only, never one made from the request. In
    every other case the page itself, 200. This path never answers a 4xx."""
    proto = request.headers.get("X-Forwarded-Proto")
    if proto is not None and proto.lower() != "https":
        base = cp_page_base()
        if base.startswith("https://"):
            return _CpRedirectResponse(base + PAGE_PATH, status_code=307,
                                       headers={"Cache-Control": "no-store"})
    from admin_cheat_page_html import CHEAT_PAGE_HTML, CHEAT_PAGE_HEADERS
    return _CpHTMLResponse(CHEAT_PAGE_HTML, headers=dict(CHEAT_PAGE_HEADERS))


# -- the window: which games every figure counts (ORDER-5 law 3, C1 and C8) ---------
#
# ONE text says which games are "in the window": a ranked 1v1 game that ended
# at or after :since and at or before :now (the answer's own `now`; R2 28: the
# window is closed at both ends, so a game with a later end time is in no
# window) and was not invalidated. Every windowed statement of the reads takes
# its games through WINDOW_GAME, and takes a finding by the end time of ITS
# GAME (never by the finding's own computed_at): a finding with no game row is
# in no window. The player view's flags take the same two bounds on their
# game's end time (PLAYER_FLAGS_SQL).
WINDOW_GAME = ("m.is_ranked IS TRUE AND m.invalidated_at IS NULL "
               "AND m.ended_at >= CAST(:since AS timestamptz) "
               "AND m.ended_at <= CAST(:now AS timestamptz)")
# A game is judged in a lane only when the lane's progress row carries the
# LOADED revision: a row with no evaluated revision is not judged (C3), and with
# no rule set loaded :rev is null and no game is judged.
JUDGED_TEST = "g.evaluated_rev = CAST(:rev AS varchar)"
# A game in any of the four lanes' j_<lane> (C4: judged_any).
JUDGED_ANY = "(" + " OR ".join("j_%s.id IS NOT NULL" % l for l in LANES) + ")"
JUDGED_JOINS = " ".join("LEFT JOIN j_%s ON j_%s.id = m.id" % (l, l) for l in LANES)
# The sitting pass's own progress (C2): it takes a ranked game into review_seen
# under the revision review_cursor names, and the game's sitting stays in
# review_sitting_dirty until every sitting rule has run over it. A game is
# judged by the sitting checks under the loaded revision when the cursor names
# that revision, the game is in review_seen, and its sitting is not waiting.
# rm R17: the pass takes a game in by its creation time, but every sitting
# rule's statement reads only games that ended at least the worker's own end
# lag ago (review_measures.POP_BASE, `:lag_s`); a game that ended later than
# that is examined by no sitting rule yet, so it is in no sitting base.
# `:lag_s` is bound from the worker's constant (sitting_lag_s).
SITTING_CURSOR = "sittings"      # seat_evidence.CURSOR (pinned by a test)
SITTING_JUDGED = (
    "s_j AS (SELECT m.id FROM m JOIN review_seen s ON s.match_id = m.id "
    " WHERE m.ended_at <= CAST(:now AS timestamptz) - make_interval(secs => CAST(:lag_s AS int)) "
    "   AND EXISTS (SELECT 1 FROM review_cursor c WHERE c.name = CAST(:cursor AS varchar) "
    "                 AND c.rules_rev = CAST(:rev AS varchar)) "
    "   AND NOT EXISTS (SELECT 1 FROM review_sitting_dirty d "
    "        WHERE d.pair_lo = LEAST(m.player1_id, m.player2_id) "
    "          AND d.pair_hi = GREATEST(m.player1_id, m.player2_id) "
    "          AND d.day = (m.ended_at AT TIME ZONE 'UTC')::date))")


def sitting_lag_s():
    """The sitting worker's own end lag in seconds (seat_evidence.READY_LAG_S,
    the value its sitting statements bind as `:lag_s`), read from the
    worker's module, never copied."""
    import seat_evidence as _se
    return int(_se.READY_LAG_S)


def window_cte(cols="m.id"):
    """The CTE `m`: the window's games (WINDOW_GAME), with `cols`."""
    return "m AS (SELECT %s FROM matches m WHERE %s)" % (cols, WINDOW_GAME)


def judged_ctes():
    """j_<lane> for each lane: the games of the CTE `m` judged in that lane
    under the loaded revision (JUDGED_TEST)."""
    return ", ".join("j_%s AS (SELECT DISTINCT g.match_id id FROM %s g WHERE %s "
                     "AND g.match_id IN (SELECT id FROM m))" % (l, PROGRESS_TABLE[l], JUDGED_TEST)
                     for l in LANES)


def rules_words(word, rs):
    """(rules_state, rules_rev) of the rule set published now, as every
    answer carries them (C6): "loaded" | "absent" | "refused"."""
    if rs is not None:
        return "loaded", rs.rev
    return ("absent" if word == "absent" else "refused"), None


def rule_names_players(rule):
    """True when a finding of this check can name a player (law 1's two
    proofs): a sitting check with an `about` (proof S), or a check that
    shows its lane's index measure (proof I; a plugin check names a player
    only that way). Else its findings name nobody by kind, and its
    `players_marked` is null."""
    return rule is not None and bool(rule_about(rule) or index_keys(rule))


async def _finding_items(db, rows, rules_by_id, rs):
    """finding_item over `rows` (FINDINGS_SELECT rows), with the lookups it
    needs: the ONE place the counting reads (/cheats, /player) call them."""
    orders = await seat_orders(db, rows, rules_by_id)
    return [finding_item(r, rules_by_id, rs, orders=orders) for r in rows]


# -- /overview -------------------------------------------------------------------

def _days_sql():
    counts = ", ".join("count(j_%s.id) j_%s" % (l, l) for l in LANES)
    return ("WITH " + window_cte("m.id, (m.ended_at AT TIME ZONE 'UTC')::date AS day") + ", "
            + judged_ctes() + ", "
            "fd AS (SELECT f.match_id id, count(*) n, count(*) FILTER (WHERE f.flag_id IS NOT NULL) nf "
            "        FROM seat_evidence_findings f WHERE f.match_id IN (SELECT id FROM m) "
            "         AND f.rules_rev = CAST(:rev AS varchar) GROUP BY f.match_id) "
            "SELECT m.day, count(*) games, " + counts + ", "
            "count(*) FILTER (WHERE " + JUDGED_ANY + ") j_any, "
            "COALESCE(sum(fd.n), 0) findings, COALESCE(sum(fd.nf), 0) flags "
            "FROM m " + JUDGED_JOINS + " LEFT JOIN fd ON fd.id = m.id GROUP BY m.day")


DAYS_SQL = _days_sql()


def _coverage_sql():
    ctes, cols = [], []
    for lane in LANES:
        # a game's records (R2 24), the rule of the game's columns (_records_sql): the records
        # whose lane game row of (stable key, pair) names the match and whose own attach key is
        # the match's room. A record no game row attaches yet counts for no game.
        ctes.append("r_%s AS (SELECT m.id, count(DISTINCT e.seat_player_id) n FROM m "
                    "JOIN %s g ON g.match_id = m.id "
                    "JOIN %s e ON e.stable_game_key = g.stable_game_key "
                    " AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo "
                    " AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi "
                    " AND e.attach_key = m.room "
                    " AND ((e.seat_player_id = m.p1 AND e.other_player_id = m.p2) "
                    "   OR (e.seat_player_id = m.p2 AND e.other_player_id = m.p1)) "
                    "GROUP BY m.id)"
                    % (lane, PROGRESS_TABLE[lane], EVIDENCE_TABLE[lane]))
        for win in ("all", "recent"):
            w = "" if win == "all" else " AND m.recent"
            cols.append("count(*) FILTER (WHERE r_%s.n >= 1%s) %s_one_%s" % (lane, w, lane, win))
            cols.append("count(*) FILTER (WHERE r_%s.n >= 2%s) %s_both_%s" % (lane, w, lane, win))
            cols.append("count(*) FILTER (WHERE j_%s.id IS NOT NULL%s) %s_judged_%s" % (lane, w, lane, win))
    for win in ("all", "recent"):
        w = "" if win == "all" else " AND m.recent"
        cols.append("count(*) FILTER (WHERE %s%s) judged_any_%s" % (JUDGED_ANY, w, win))
    joins = " ".join("LEFT JOIN r_%s ON r_%s.id = m.id" % (l, l) for l in LANES)
    return ("WITH " + window_cte("m.id, m.photon_room_id room, m.player1_id p1, m.player2_id p2, "
                                 "m.ended_at >= CAST(:since_recent AS timestamptz) recent") + ", "
            + ", ".join(ctes) + ", " + judged_ctes() + " "
            "SELECT count(*) games_all, count(*) FILTER (WHERE m.recent) games_recent, "
            + ", ".join(cols) + " FROM m " + joins + " " + JUDGED_JOINS)


COVERAGE_SQL = _coverage_sql()
LAST_PASS_SQL = " UNION ALL ".join(
    "SELECT CAST('%s' AS text) lane, max(processed_at) at FROM %s" % (l, PROGRESS_TABLE[l]) for l in LANES)
SWITCHES_SQL = "SELECT key, value FROM runtime_settings WHERE key = ANY(CAST(:keys AS varchar[]))"
FIRST_FINDING_SQL = ("SELECT min(computed_at) FROM seat_evidence_findings "
                     "WHERE rules_rev = CAST(:rev AS varchar)")
# Findings of earlier rule sets are history: one count on the overview, and
# no other count or list of the page reads them (every finding read below
# carries `f.rules_rev = CAST(:rev AS varchar)`, the loaded revision).
# `n_loaded` (C8): every finding stored under the loaded revision, with no
# window: the overview's findings_all_time.
HISTORY_SQL = ("SELECT count(*) FILTER (WHERE rules_rev IS DISTINCT FROM CAST(:rev AS varchar)) n, "
               "count(DISTINCT rules_rev) FILTER (WHERE rules_rev IS DISTINCT FROM CAST(:rev AS varchar)) revs, "
               "count(*) FILTER (WHERE rules_rev = CAST(:rev AS varchar)) n_loaded "
               "FROM seat_evidence_findings")


def rule_grades(rs, held):
    """The overview's `checks`: loaded checks by grade, and `held` as given
    (build_overview gives 0: the server has no count of held checks)."""
    out = {g: 0 for g in GRADES}
    for r in (rs.rules if rs is not None else ()):
        out[rule_grade(r)] += 1
    out["held"] = held
    return out


def plugin_rows(rows, rules_by_id, orders):
    """One row per player a plugin finding marks (proof I: `marked is True`),
    with that player's OWN names (by_player, N2), most games first. `orders`
    is seat_orders(...)'s answer for `rows`."""
    acc = {}
    for r in rows:
        rule = rules_by_id.get(r["rule_id"])
        if not is_plugin_rule(rule):
            continue
        details = read_details(row_details(r))
        if details is None:
            continue
        state, marked, _w, _rec, plugin = about_of(rule, r, details, orders=orders)
        if state != "named" or plugin is None:
            continue
        for pid, s, n in ((r["player1_id"], r["s1"], r["n1"]), (r["player2_id"], r["s2"], r["n2"])):
            if str(pid) not in marked:
                continue
            a = acc.setdefault(str(pid), {"steam_id": s, "name": _cp_name(n), "names": [], "seen": set(),
                                          "games": set(), "first": None, "last": None})
            for nm in plugin["by_player"].get(str(pid), []):
                if nm not in a["seen"]:          # a set: the batch's names are gathered in linear work
                    a["seen"].add(nm)
                    a["names"].append(nm)
            a["games"].add(str(r["match_id"]))
            t = r.get("ended_at")
            if t is not None:
                a["first"] = t if a["first"] is None or t < a["first"] else a["first"]
                a["last"] = t if a["last"] is None or t > a["last"] else a["last"]
    out = []
    for a in acc.values():
        out.append({"steam_id": a["steam_id"], "name": a["name"], "names": a["names"],
                    "shown": names_shown(a["names"]),
                    "games": len(a["games"]), "first_at": _ae._iso(a["first"]),
                    "last_at": _ae._iso(a["last"])})
    out.sort(key=lambda x: (-x["games"], x["steam_id"] or ""))
    return out


async def overview_plugins(db, rs, since, now=None):
    """(plugin_rows over the loaded rule set's plugin findings of the window
    `since`..`now`, whether the bounded scan was full)."""
    if rs is None:
        return [], False
    rules_by_id = {r.id: r for r in rs.rules}
    ids = sorted(rid for rid, r in rules_by_id.items() if is_plugin_rule(r))
    if not ids:
        return [], False
    rows = await _cp_rows(db, PLUGIN_FINDINGS_SQL, {"rev": rs.rev, "rules": ids, "since": since,
                                                 "now": now or _cp_now(), "lim": BOUNDS["SITTING_SCAN"]})
    orders = await seat_orders(db, rows, rules_by_id)
    return plugin_rows(rows, rules_by_id, orders), len(rows) >= BOUNDS["SITTING_SCAN"]


async def build_overview(db, now=None):
    now = now or _cp_now()
    word, rs, reason = loaded_rules()
    loaded = rs is not None
    rev = rs.rev if loaded else None
    keys = []
    for lane in LANES:
        keys += [LANE_SWITCH[lane] + "_worker", LANE_SWITCH[lane] + "_accept"]
    sw = {r["key"]: str(r["value"]) for r in await _cp_rows(db, SWITCHES_SQL, {"keys": keys})}
    workers = {lane: {"worker": sw.get(LANE_SWITCH[lane] + "_worker") == "1",
                      "accept": sw.get(LANE_SWITCH[lane] + "_accept") == "1"} for lane in LANES}
    last = {r["lane"]: r["at"] for r in await _cp_rows(db, LAST_PASS_SQL)}
    last_any = max((v for v in last.values() if v is not None), default=None)
    on = loaded and any(w["worker"] for w in workers.values())
    rules = {"state": "loaded" if loaded else ("absent" if word == "absent" else "refused"),
             "rev": rev, "reason": None if loaded else reason, "checks": 0, "flags": 0, "notes": 0,
             "posting": 0, "first_finding_at": None}
    if loaded:
        rules["checks"] = len(rs.rules)
        rules["flags"] = sum(1 for r in rs.rules if r.effect == "flag")
        rules["notes"] = sum(1 for r in rs.rules if r.effect == "note")
        rules["posting"] = sum(1 for r in rs.rules if r.effect == "flag" and r.post)
        first = await _cp_rows(db, FIRST_FINDING_SQL, {"rev": rev})       # R2 22: held to the deadline
        rules["first_finding_at"] = _ae._iso(next(iter(first[0].values()), None) if first else None)
    running = [l for l in LANES if workers[l]["worker"]]
    if on:
        summary = ("Judging is ON: rule set %s is loaded; %d of 4 evidence workers run (%s)."
                   % (rev, len(running), ", ".join(running)))
    elif loaded:
        summary = "Judging is OFF: rule set %s is loaded but every evidence worker is switched off." % rev
    elif rules["state"] == "absent":
        summary = "Judging is OFF: no rule set is loaded, so nothing is judged."
    else:
        summary = "Judging is OFF: the rule set failed to load (%s), so nothing is judged." % (reason or "refused")
    days = BOUNDS["OVERVIEW_DAYS"]
    by_day = {r["day"]: r for r in await _cp_rows(db, DAYS_SQL, {"since": _since(days, now), "now": now,
                                                                 "rev": rev})}
    hist = (await _cp_rows(db, HISTORY_SQL, {"rev": rev}))
    hist = hist[0] if hist else {}
    history = {"findings": int(hist.get("n") or 0), "rule_sets": int(hist.get("revs") or 0),
               "words": "Findings of earlier rule sets; every other count and list on this page "
                        "reads the loaded rule set only."}
    findings_all_time = int(hist.get("n_loaded") or 0) if loaded else 0
    day_rows = []
    for d in _day_list(days, now):
        r = by_day.get(d) or {}
        day_rows.append({"day": d.isoformat(), "games_ended": int(r.get("games") or 0),
                         "judged": {l: int(r.get("j_" + l) or 0) for l in LANES},
                         "judged_any": int(r.get("j_any") or 0),
                         "findings": int(r.get("findings") or 0),
                         "flags_posted": int(r.get("flags") or 0)})
    cov = (await _cp_rows(db, COVERAGE_SQL, {"since": _since(30, now), "since_recent": _since(7, now),
                                             "now": now, "rev": rev}))
    c = cov[0] if cov else {}
    coverage = {}
    for label, win in (("7", "recent"), ("30", "all")):
        coverage[label] = {"games": int(c.get("games_" + win) or 0),
                           "judged_any": int(c.get("judged_any_" + win) or 0),
                           "lanes": {l: {k: int(c.get("%s_%s_%s" % (l, k, win)) or 0)
                                         for k in ("one", "both", "judged")} for l in LANES}}
    since = _seen_since(rev) if on else None
    # held: 0. A held check is left out of a rule set when it is built, so
    # the server holds no count of them.
    checks = rule_grades(rs, 0)
    plugins, plugins_capped = await overview_plugins(db, rs, _since(days, now), now)
    state, _rev = rules_words(word, rs)
    return {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev,
            "findings_all_time": findings_all_time,
            "findings_in_window": sum(d["findings"] for d in day_rows),
            "checks": checks, "plugins": plugins,
            "plugins_capped": plugins_capped,
            "judging": {"on": on, "summary": summary, "rules": rules, "workers": workers,
                        "last_pass_at": _ae._iso(last_any),
                        "last_pass_by_lane": {l: _ae._iso(last.get(l)) for l in LANES},
                        "pass_every_minutes": BOUNDS["PASS_EVERY_MINUTES"],
                        "on_since": _ae._iso(since),
                        "on_since_words": ("The api first saw this rule set loaded at this time "
                                           "(an api restart moves it later).") if since else None,
                        "held_checks": 0, "held_words": None},
            "modes": [dict(m) for m in CHEAT_PAGE_MODES],
            "days": day_rows, "coverage": coverage, "history": history}


@cheat_page_router.get(API_ROOT + "/overview", tags=["Admin"])
async def cheat_page_overview(request: _CpRequest, db: _CpAsyncSession = _CpDepends(_cp_get_db)):
    await page_read(request, db, "overview")
    return await build_overview(db)


# -- /cheats -----------------------------------------------------------------------

def _judged_sql():
    """Per lane: `n` the window's games judged under any revision, `n_rev`
    under the loaded one; `sitting` (C2), `any` (C4) and `games` rows."""
    parts = []
    for lane in LANES:
        parts.append("SELECT CAST('%s' AS text) lane, count(DISTINCT g.match_id) n, "
                     "(SELECT count(*) FROM j_%s) n_rev "
                     "FROM %s g JOIN m ON m.id = g.match_id WHERE g.evaluated_rev IS NOT NULL"
                     % (lane, lane, PROGRESS_TABLE[lane]))
    return ("WITH " + window_cte("m.id, m.player1_id, m.player2_id, m.ended_at") + ", "
            + judged_ctes() + ", " + SITTING_JUDGED + " "
            + " UNION ALL ".join(parts)
            + " UNION ALL SELECT CAST('sitting' AS text), count(*), count(*) FROM s_j"
            + " UNION ALL SELECT CAST('any' AS text), count(*), count(*) FROM m " + JUDGED_JOINS
            + " WHERE " + JUDGED_ANY
            + " UNION ALL SELECT CAST('games' AS text), count(*), count(*) FROM m")


JUDGED_SQL = _judged_sql()
# One statement for every count of /cheats over findings (C1, law 4): a row per
# loaded rule id (`kind` 'rule') and a row per cheat (`kind` 'cheat'), both from
# the same rows `fm`; a rule id outside the loaded set is `other` in games AND
# in findings. No row per (rule, game) pair leaves the database.
# A rule's `games` counts only the games of its own base (`in_base`): the games
# judged for it under the loaded revision, its lane's j_<lane> or, for a
# sitting check, s_j (`:bases` names each loaded rule id's base, rule_base). So
# games fired over games judged never passes 100. `n` (times fired), `players`
# and a cheat row's `n` count every finding of the window. A cheat row's `games`
# counts a game only when it is in the base of a check of that cheat with a finding
# on it (`in_base`): a rule id outside the loaded set, and a check that is not
# counted (build_cheats binds no base for it), count no game.
# R2 29: the sitting pass takes every game of the revision's WIDEST window in
# (seat_evidence._mark_dirty, horizon_days), but each sitting rule's statement
# reads only its own population, ended inside the rule's own window_days
# (review_measures.POP_BASE). So a sitting check's base is s_j inside its own
# window, `:wdays` (rule_window; null: the pass-wide base), and its games_judged
# are counted there too (the 'judged' rows). /player and /players take a
# finding's game as fired by the same test (in_base_test, Z5-i).
# R2 29 (W2): a sitting rule's population also carries its FILTERS
# (`filters` of the loaded rule, each a review_measures population entry: a
# join and a where over the match row `m`, review_measures._pop). `popf` holds
# each sitting-base game that passes each filter, by the registry's own join
# and where; `rf` holds each loaded rule id's filter names (:frids, :fnames,
# rule_filters). A game is in a check's base only when it passes every filter
# of that check (pop_filter_test).
def _population_filters():
    """[(name, join, where)] of every population filter the measures define
    (review_measures.REGISTRY, kind 'population'), sorted by name."""
    import review_measures as _rm
    out = []
    for name in sorted(n for n, e in _rm.REGISTRY.items() if e.kind == "population"):
        join, where = _rm.REGISTRY[name].data
        if "'" in name:
            raise ValueError("population filter name with a quote: " + name)
        out.append((name, join, where))
    return out


def _popf_cte():
    arms = ["SELECT CAST('%s' AS text) f, m.id FROM matches m %s WHERE m.id IN (SELECT id FROM s_j) AND (%s)"
            % (name, join, where) for name, join, where in _population_filters()]
    if not arms:
        arms = ["SELECT CAST(NULL AS text) f, CAST(NULL AS uuid) id WHERE false"]
    return "popf AS (" + "\n          UNION ALL ".join(arms) + ")"


BASE_CTES = (judged_ctes() + ",\n" + SITTING_JUDGED + ",\n"
             "base AS (" + " UNION ALL ".join("SELECT CAST('%s' AS text) b, id FROM j_%s" % (l, l) for l in LANES)
             + "\n         UNION ALL SELECT CAST('sitting' AS text), id FROM s_j),\n"
             "map AS (SELECT x.rule_id, x.cheat, x.base, x.wdays\n"
             "          FROM unnest(CAST(:rids AS varchar[]), CAST(:cheats AS varchar[]), CAST(:bases AS text[]),\n"
             "                      CAST(:wdays AS int[]))\n"
             "               AS x(rule_id, cheat, base, wdays)),\n"
             + _popf_cte() + ",\n"
             "rf AS (SELECT y.rule_id, y.f FROM unnest(CAST(:frids AS varchar[]), CAST(:fnames AS text[]))\n"
             "              AS y(rule_id, f))")


def pop_filter_test(rule_col, match_col):
    """True when the game passes every population filter of the rule (rf),
    by the filter's own test (popf). A rule with no filter: true."""
    return ("NOT EXISTS (SELECT 1 FROM rf WHERE rf.rule_id = %s AND NOT EXISTS "
            "(SELECT 1 FROM popf WHERE popf.f = rf.f AND popf.id = %s))" % (rule_col, match_col))


def in_base_test(rule_col, match_col, ended_col):
    """True when the finding (its rule id, game id and game end time) has its
    game in its check's own base: the check's lane's j_<lane>, or s_j inside
    a sitting check's own window and its own population filters. No base
    bound (a check that is not counted, a rule id outside the loaded set): no
    game."""
    return ("EXISTS (SELECT 1 FROM map JOIN base ON base.b = map.base "
            "WHERE map.rule_id = %s AND base.id = %s AND (map.wdays IS NULL OR %s > "
            "CAST(:now AS timestamptz) - make_interval(days => map.wdays)) AND %s)"
            % (rule_col, match_col, ended_col, pop_filter_test("map.rule_id", "base.id")))


RULE_STATS_SQL = """
WITH """ + window_cte("m.id, m.player1_id, m.player2_id, m.ended_at") + """,
""" + BASE_CTES + """,
fm AS (SELECT f.rule_id, COALESCE(map.cheat, 'other') cheat, f.match_id, f.computed_at,
              m.player1_id, m.player2_id,
              """ + in_base_test("f.rule_id", "f.match_id", "m.ended_at") + """ in_base
         FROM seat_evidence_findings f JOIN m ON m.id = f.match_id
         LEFT JOIN map ON map.rule_id = f.rule_id
        WHERE f.rules_rev = CAST(:rev AS varchar)),
pp AS (SELECT rule_id, player1_id p FROM fm UNION ALL SELECT rule_id, player2_id FROM fm),
pc AS (SELECT rule_id, count(DISTINCT p) players FROM pp GROUP BY rule_id)
SELECT CAST('rule' AS text) kind, fm.rule_id k, count(*) n,
       count(DISTINCT fm.match_id) FILTER (WHERE fm.in_base) games,
       max(fm.computed_at) last_at, max(pc.players) players
  FROM fm LEFT JOIN pc ON pc.rule_id = fm.rule_id
 GROUP BY fm.rule_id
UNION ALL
SELECT CAST('cheat' AS text), fm.cheat, count(*), count(DISTINCT fm.match_id) FILTER (WHERE fm.in_base),
       max(fm.computed_at),
       CAST(NULL AS bigint)
  FROM fm GROUP BY fm.cheat
UNION ALL
SELECT CAST('judged' AS text), map.rule_id, count(*), CAST(NULL AS bigint), CAST(NULL AS timestamptz),
       CAST(NULL AS bigint)
  FROM map JOIN s_j ON map.wdays IS NOT NULL JOIN m ON m.id = s_j.id
 WHERE m.ended_at > CAST(:now AS timestamptz) - make_interval(days => map.wdays)
   AND """ + pop_filter_test("map.rule_id", "s_j.id") + """
 GROUP BY map.rule_id"""
RULE_DAILY_SQL = """
SELECT f.rule_id, (m.ended_at AT TIME ZONE 'UTC')::date AS day, count(*) n
  FROM seat_evidence_findings f JOIN matches m ON m.id = f.match_id
 WHERE """ + WINDOW_GAME + """
   AND f.rules_rev = CAST(:rev AS varchar)
 GROUP BY f.rule_id, (m.ended_at AT TIME ZONE 'UTC')::date"""


def rule_base(rule):
    """The base of a check's rate, as JUDGED_SQL's rows name it: 'sitting'
    for a sitting check (C2), else the check's lane."""
    return "sitting" if rule.scope == "sitting" else rule_lane(rule)


def rule_window(rule):
    """A sitting rule's own window in days: `window_days` of the loaded rule
    (review_rules refuses a sitting rule without a positive one), else None
    (not a sitting rule, or no window given: the pass-wide base)."""
    sit = getattr(rule, "sitting", None) if rule.scope == "sitting" else None
    args = sit[1] if isinstance(sit, (tuple, list)) and len(sit) > 1 else None
    w = args.get("window_days") if isinstance(args, dict) else None
    return w if isinstance(w, int) and not isinstance(w, bool) and w > 0 else None


def rule_filters(rule):
    """A sitting rule's population filter names: `filters` of the loaded
    rule, as given (a name no population entry defines passes no game in
    popf), else []."""
    sit = getattr(rule, "sitting", None) if rule.scope == "sitting" else None
    args = sit[1] if isinstance(sit, (tuple, list)) and len(sit) > 1 else None
    f = args.get("filters") if isinstance(args, dict) else None
    return [str(x) for x in f] if isinstance(f, (list, tuple)) else []


def base_binds(rules_by_id):
    """The binds of BASE_CTES' `map`: per loaded rule id its cheat, its base
    (rule_base; none for a check that is not counted, so it counts no game)
    and its own window (rule_window); and of `rf`, one (rule id, filter name)
    pair per population filter of each loaded rule (rule_filters)."""
    rids = sorted(rules_by_id)
    pairs = [(x, f) for x in rids for f in rule_filters(rules_by_id[x])]
    return {"rids": rids, "cheats": [rule_cheat(rules_by_id[x]) for x in rids],
            "bases": [rule_base(rules_by_id[x]) if rules_by_id[x].effect == "flag" else None for x in rids],
            "wdays": [rule_window(rules_by_id[x]) for x in rids], "cursor": SITTING_CURSOR,
            "lag_s": sitting_lag_s(),
            "frids": [x for x, _f in pairs], "fnames": [f for _x, f in pairs]}


def sitting_key(dedup_key):
    """(lo, hi, day) of a sitting finding's key, or None unless the key has
    the form the sitting pass writes (review_rules.sitting_items:
    `"%s|%s|%s" % (lo, hi, d)`): two different ids in norm_pair's order
    (`str(a) < str(b)`), lower case as str(uuid) writes them, and a day that
    is a date written as str(date) does (seat_evidence.py selects `d` as a
    PostgreSQL date: YYYY-MM-DD). A key that fails its own form is no key."""
    parts = dedup_key.split("|") if isinstance(dedup_key, str) else []
    if len(parts) != 3:
        return None
    lo, hi, day = parts
    if " " in lo or not lo or not hi or lo == hi or not lo < hi or lo != lo.lower() or hi != hi.lower():
        return None
    for x in (lo, hi):                     # rm R24: each id a player id as str(uuid) writes it
        try:
            if str(_cp_uuid.UUID(x)) != x:
                return None
        except ValueError:
            return None
    try:
        if _dt.date.fromisoformat(day).isoformat() != day:
            return None
    except ValueError:
        return None
    return lo, hi, day


def sitting_subjects(dedup_key, details):
    """[(subject, opponent)] of a sitting finding's items, one per item, or []
    unless the key passes sitting_key (its own form: ids in the pass's order
    and letter form, a real day) and EVERY stored item is an object that says
    by a bool `subject_is_lo` whether its subject is the lower id. Card
    window findings (`card win ...`) name no player: []."""
    key = sitting_key(dedup_key)
    if key is None:
        return []
    lo, hi, _day = key
    items = details.get("items") if isinstance(details, dict) else None
    if not isinstance(items, list) or not items:
        return []
    out = []
    for it in items:
        if not (isinstance(it, dict) and isinstance(it.get("subject_is_lo"), bool)):
            return []
        out.append((lo, hi) if it["subject_is_lo"] else (hi, lo))
    return out


def marked_of(rule, dedup_key, details, pair=None):
    """(marked player ids, witness player ids) of a sitting finding by proof
    S, else (None, None): the rule is loaded and is a sitting rule whose kind
    has an `about` in SITTING_KINDS; the stored key names two different ids
    and every item says its subject (sitting_subjects); the list is not cut;
    and the key's two ids ARE `pair`, the two different players the answer
    shows for the finding: the set {lo, hi} equals the set of `pair`, both
    as strings, in the same letter form. A key naming anyone who is not one
    of the two shown players is not this game's evidence, whatever the kind.
    No pair, no proof."""
    about = SITTING_KINDS.get(sitting_kind(rule), {}).get("about") if rule is not None else None
    if about not in ("subject", "opponent") or pair is None:
        return None, None
    if not _uncut(details):
        return None, None
    pairs = sitting_subjects(dedup_key, details)
    if not pairs:
        return None, None
    if about == "opponent":
        marked, witness = {o for _s, o in pairs}, {s for s, _o in pairs}
    else:
        marked, witness = {s for s, _o in pairs}, set()
    shown = {str(p) for p in pair if p is not None}
    key_ids = {x for so in pairs for x in so}          # the key's lo and hi (each pair is (lo, hi) or (hi, lo))
    if len(shown) != 2 or key_ids != shown:
        return None, None
    return marked, witness - marked


async def _cheats_marked(db, rs, rules_by_id, since, now=None):
    """({rule id: steam ids a finding of it names}, {rule id: findings
    read}) over the window's findings of the counted checks that can name a
    player, at most SITTING_SCAN of them (newest first)."""
    ids = sorted(rid for rid, r in rules_by_id.items() if r.effect == "flag" and rule_names_players(r))
    if not ids:
        return {}, {}
    rows = await _cp_rows(db, CHEATS_NAMED_SQL, {"rev": rs.rev, "rules": ids, "since": since,
                                               "now": now or _cp_now(), "lim": BOUNDS["SITTING_SCAN"]})
    marked, read = {}, {}
    for it in await _finding_items(db, rows, rules_by_id, rs):
        rid = it["check"]["rule_id"]
        read[rid] = read.get(rid, 0) + 1
        for p in it["players"]:
            if p["marked"] is True and p["steam_id"]:
                marked.setdefault(rid, set()).add(p["steam_id"])
    return marked, read


async def build_cheats(db, days, now=None):
    now = now or _cp_now()
    word, rs, _reason = loaded_rules()
    state, rev = rules_words(word, rs)
    since = _since(days, now)
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    judged = {r["lane"]: r for r in await _cp_rows(db, JUDGED_SQL, {"since": since, "now": now, "rev": rev,
                                                                    "cursor": SITTING_CURSOR,
                                                                    "lag_s": sitting_lag_s()})}
    games_total = int((judged.get("games") or {}).get("n") or 0)
    stats, by_cheat, sit_judged = {}, {}, {}
    # a check that is not counted has no base (base_binds): its games_fired is null, so it counts no game
    for r in await _cp_rows(db, RULE_STATS_SQL, dict(base_binds(rules_by_id), since=since, now=now, rev=rev)):
        {"rule": stats, "cheat": by_cheat, "judged": sit_judged}[r["kind"]][r["k"]] = r
    daily_since = _since(BOUNDS["DAILY_DAYS"], now)
    daily = {}
    for r in await _cp_rows(db, RULE_DAILY_SQL, {"since": daily_since, "now": now, "rev": rev}):
        daily.setdefault(r["rule_id"], {})[r["day"]] = int(r["n"])
    days_old_first = list(reversed(_day_list(BOUNDS["DAILY_DAYS"], now)))
    marked, read = await _cheats_marked(db, rs, rules_by_id, since, now) if rs is not None else ({}, {})
    groups = {k: [] for k in CHEAT_KEYS}
    for rule in (rs.rules if rs is not None else ()):
        doc = rule_doc(rule)
        # C2: a sitting check's base is the sitting pass's own progress; RULE_STATS_SQL
        # counts games_fired inside the same base (rule_base)
        j = judged.get(rule_base(rule)) or {}
        n_judged, n_rev = int(j.get("n") or 0), int(j.get("n_rev") or 0)
        if rule_window(rule) is not None:
            # R2 29: a sitting check with its own window is judged on the pass's games inside it
            n_judged = n_rev = int((sit_judged.get(rule.id) or {}).get("n") or 0)
        s = stats.get(rule.id)
        counted = rule.effect == "flag"
        fired = int(s["n"]) if (s and counted) else (0 if counted else None)
        g = int(s["games"]) if (s and counted) else (0 if counted else None)
        names = counted and rule_names_players(rule)
        doc.update({
            "games_judged": n_judged,
            "games_judged_this_rule_set": n_rev,
            "times_fired": fired, "games_fired": g,
            # C1: games fired over the games judged under the LOADED revision
            "rate_pct": (round(100.0 * g / n_rev, 2) if (counted and n_rev) else None),
            "players_in_games": (int(s["players"] or 0) if (s and counted) else (0 if counted else None)),
            "players_marked": len(marked.get(rule.id, ())) if names else None,
            # C5: true when the bounded read held fewer of the check's findings than the window has
            "players_marked_partial": bool(names and read.get(rule.id, 0) < (fired or 0)),
            "last_fired": _ae._iso(s["last_at"]) if s else None,
            "little_data": n_rev < BOUNDS["LITTLE_DATA_GAMES"],
            "counted": counted,
            "counted_words": None if counted else (
                "A note is stored only as text inside a flag's finding, so how often it fires "
                "on its own is not recorded."),
            "daily": ([daily.get(rule.id, {}).get(d, 0) for d in days_old_first] if counted else None),
        })
        groups[doc["cheat"]].append(doc)
    # one rule set at a time: every row above is of the loaded revision;
    # earlier sets are the overview's history
    retired = []
    cheats = []
    for i, (key, name, words) in enumerate(CHEATS):
        c = by_cheat.get(key) or {}
        cheats.append({"key": key, "name": name, "order": i + 1, "words": words,
                       "games_fired": int(c.get("games") or 0), "findings": int(c.get("n") or 0),
                       "checks": groups[key]})
    return {"generated_at": _ae._iso(now), "days": days, "rules_rev": rev, "rules_state": state,
            "games_judged": {l: int((judged.get(l) or {}).get("n") or 0) for l in LANES},
            "games_judged_this_rule_set": {l: int((judged.get(l) or {}).get("n_rev") or 0) for l in LANES},
            "games_judged_any": int((judged.get("any") or {}).get("n") or 0),
            "games_judged_sitting": int((judged.get("sitting") or {}).get("n") or 0),
            "games_ended": games_total, "cheats": cheats, "retired": retired}


@cheat_page_router.get(API_ROOT + "/cheats", tags=["Admin"])
async def cheat_page_cheats(request: _CpRequest, db: _CpAsyncSession = _CpDepends(_cp_get_db)):
    await page_read(request, db, "cheats")
    return await build_cheats(db, _days(request, 30))


# -- findings: one shared item builder ------------------------------------------------

def _cp_big_digits():
    """rm R18: the shortest run of digits the process cannot convert to an
    int (Python's int_max_str_digits plus one), or None when it has no
    limit."""
    n = _cp_sys.get_int_max_str_digits() if hasattr(_cp_sys, "get_int_max_str_digits") else 0
    return n + 1 if n else None


def details_cols(col="f.details"):
    """The stored details as two columns (rm R18). The driver decodes a jsonb
    column itself, and a stored integer longer than the process can convert
    makes that decoding fail before any page code runs; such a value (any
    run of that many digits in its text, the test erring toward the text)
    is handed over as its text instead: `details` null and `details_text`
    the text, which row_details decodes. Every other row: `details` as the
    driver decodes it, `details_text` null."""
    n = _cp_big_digits()
    if n is None:
        return "%s details, CAST(NULL AS text) details_text" % col
    q, r = divmod(n, 255)                    # PostgreSQL takes a bound of at most 255 per repeat
    big = "CAST(%s AS text) ~ '([0-9]{255}){%d}[0-9]{%d}'" % (col, q, r)
    return ("CASE WHEN %s THEN NULL ELSE %s END details, CASE WHEN %s THEN CAST(%s AS text) END details_text"
            % (big, col, big, col))


def _cp_int_or_inf(s):
    try:
        return int(s)
    except ValueError:                       # longer than the process converts
        return float("-inf") if s.startswith("-") else float("inf")


def row_details(row):
    """A row's stored details as the driver hands a jsonb column over (one
    decoding: an object a dict, a string a str), from details_cols: the text
    of a value holding an integer too long to convert is decoded here once,
    that integer becoming a number that is not finite, which _cp_finite
    turns into None (shown as a number that cannot be shown); a text that
    cannot be decoded is None (unreadable)."""
    text = row.get("details_text")
    if isinstance(text, str):
        try:
            return _cp_json.loads(text, parse_int=_cp_int_or_inf)
        except ValueError:
            return None
    return row.get("details")


FINDINGS_SELECT = """
SELECT f.id, f.scope, f.domain, f.dedup_key, f.rule_id, f.rules_rev, f.match_id, """ + details_cols() + """,
       f.computed_at, f.changed_at, f.flag_id,
       m.ended_at, m.is_ranked, m.series_id, m.player1_id, m.player2_id, m.photon_room_id room,
       p1.steam_id s1, p1.display_name n1, p2.steam_id s2, p2.display_name n2,
       fm.created_at flag_created, fm.reviewed_at flag_reviewed, fm.flag_reason
  FROM seat_evidence_findings f
  LEFT JOIN matches m ON m.id = f.match_id
  LEFT JOIN players p1 ON p1.id = m.player1_id
  LEFT JOIN players p2 ON p2.id = m.player2_id
  LEFT JOIN flagged_matches fm ON fm.id = f.flag_id"""

# Every windowed finding statement takes the finding by its game (WINDOW_GAME
# on the joined match row, so a finding with no game row is in no window).
# R2 44: no `before` (null) puts no upper bound on the id, so every BIGSERIAL id is reachable.
FINDINGS_SQL = FINDINGS_SELECT + """
 WHERE (CAST(:before AS bigint) IS NULL OR f.id < CAST(:before AS bigint))
   AND f.rules_rev = CAST(:rev AS varchar)
   AND """ + WINDOW_GAME + """
   AND (CAST(:rules AS varchar[]) IS NULL OR f.rule_id = ANY(CAST(:rules AS varchar[])))
   AND (CAST(:not_rules AS varchar[]) IS NULL OR NOT (f.rule_id = ANY(CAST(:not_rules AS varchar[]))))
   AND (CAST(:pid AS uuid) IS NULL OR m.player1_id = CAST(:pid AS uuid) OR m.player2_id = CAST(:pid AS uuid))
   AND (CAST(:flags_only AS boolean) IS FALSE OR f.flag_id IS NOT NULL)
 ORDER BY f.id DESC
 LIMIT CAST(:lim AS int)"""

PLUGIN_FINDINGS_SQL = FINDINGS_SELECT + """
 WHERE f.rules_rev = CAST(:rev AS varchar)
   AND f.rule_id = ANY(CAST(:rules AS varchar[]))
   AND """ + WINDOW_GAME + """
 ORDER BY f.id DESC
 LIMIT CAST(:lim AS int)"""

# /cheats `players_marked` (C5): the window's findings of the checks that can
# name a player, newest first; law 1 is applied to each by finding_item.
CHEATS_NAMED_SQL = FINDINGS_SELECT + """
 WHERE f.rules_rev = CAST(:rev AS varchar)
   AND f.rule_id = ANY(CAST(:rules AS varchar[]))
   AND """ + WINDOW_GAME + """
 ORDER BY f.id DESC
 LIMIT CAST(:lim AS int)"""

GAME_FINDINGS_SQL = FINDINGS_SELECT + """
 WHERE f.match_id = CAST(:mid AS uuid)
   AND f.rules_rev = CAST(:rev AS varchar)
 ORDER BY f.id DESC
 LIMIT CAST(:lim AS int)"""
# C5: the game's whole count of findings (the list above is cut at GAME_FINDINGS)
GAME_FINDINGS_TOTAL_SQL = ("SELECT count(*) n FROM seat_evidence_findings f "
                           "WHERE f.match_id = CAST(:mid AS uuid) AND f.rules_rev = CAST(:rev AS varchar)")

# The player's games in the window, one arm per side (law 4: no OR join).
_PLAYER_WINDOW = ("pm AS ((SELECT m.id FROM matches m WHERE m.player1_id = CAST(:pid AS uuid) AND "
                  + WINDOW_GAME + ") UNION (SELECT m.id FROM matches m WHERE m.player2_id = "
                  "CAST(:pid AS uuid) AND " + WINDOW_GAME + "))")
# C5: every finding of the player's window games (bounded by SITTING_SCAN, the
# cut said by `totals_partial`), and their whole count.
# Each row says by `in_base` whether its game is in its check's own base (Z5-i:
# /player counts a cheat's games as /cheats does).
PLAYER_FINDINGS_SQL = ("WITH " + _PLAYER_WINDOW + ",\nm AS (SELECT m.id, m.player1_id, m.player2_id, m.ended_at "
                       "FROM matches m WHERE m.id IN (SELECT id FROM pm)),\n" + BASE_CTES + "\n"
                       "SELECT x.*, " + in_base_test("x.rule_id", "x.match_id", "x.ended_at") + " in_base FROM ("
                       + FINDINGS_SELECT + """
 WHERE f.match_id IN (SELECT id FROM pm)
   AND f.rules_rev = CAST(:rev AS varchar)
 ORDER BY f.id DESC
 LIMIT CAST(:lim AS int)) x
 ORDER BY x.id DESC""")
PLAYER_FINDINGS_TOTAL_SQL = ("WITH " + _PLAYER_WINDOW + " SELECT count(*) n FROM seat_evidence_findings f "
                             "WHERE f.match_id IN (SELECT id FROM pm) AND f.rules_rev = CAST(:rev AS varchar)")


def finding_lane(row):
    dom = row.get("domain") or "seat"
    if dom in ("card", "combat"):
        return dom
    if (row.get("dedup_key") or "").startswith(IDENTITY_PREFIX):
        return "identity_clock"
    return "seat"


SITTING_FRACTIONS = ("rate", "own_rate", "p")      # sitting output columns stored as fractions of one


def _cp_pct(v):
    """The ONE place a stored fraction becomes the percentage the page shows
    (numbers and sentences alike); None for anything but a number, and for
    a stored number that cannot be shown as one (an integer too large for a
    float, or a result that is not finite): the read still answers."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        out = round(100.0 * float(v), 1)
    except (OverflowError, ValueError, TypeError):
        return None
    return None if _cp_not_finite(out) else out


def _cp_not_finite(v):
    return isinstance(v, float) and (v != v or v in (float("inf"), float("-inf")))


def _cp_finite(v):
    """A decoded stored value with every number that is not finite (a stored
    1e400 or a 400-digit decimal decodes as inf) replaced by None, inside
    lists and objects too: no JSON answer can carry it, and no sentence shows
    it."""
    if _cp_not_finite(v):
        return None
    if isinstance(v, list):
        return [_cp_finite(x) for x in v]
    if isinstance(v, dict):
        return {k: _cp_finite(x) for k, x in v.items()}
    return v


def sitting_sentence(rule, item, names, day, points=True):
    """The plain sentence of one sitting item, read in the sense of its kind
    (`about`): rate_vs_own is about the subject; binomial_vs_own and
    step_ratio are about the opponent, the subject being the witness.
    `points` False (a finding that names nobody): the sentence does not say
    whom the item points at."""
    kind = sitting_kind(rule)
    if not kind or not isinstance(item, dict) or not isinstance(item.get("subject_is_lo"), bool):
        return None
    _e, args, _r = rule.sitting
    col = {c: lab for lab, c in (rule.show or ()) if isinstance(c, str)}

    def v(c):
        lab = col.get(c)
        return item.get(lab) if lab is not None else None
    a, b = names
    if kind == "sitting.rate_vs_own":
        num, den = args.get("num"), args.get("den")
        rate, own = _cp_pct(v("rate")), _cp_pct(v("own_rate"))
        if num == "side.shots_hit" and den == "side.shots_fired":
            head = "%s hit %s percent of their shots against %s on %s" % (
                a, "?" if rate is None else rate, b, day)
        else:
            head = "%s: %s per %s was %s percent against %s on %s" % (
                a, SIDE_WORDS.get(num, num), SIDE_WORDS.get(den, den), "?" if rate is None else rate, b, day)
        tail = ("; their own rate elsewhere is %s percent." % own) if own is not None else "."
        return head + tail
    if kind == "sitting.binomial_vs_own":
        succ = args.get("successes")
        what = "blocks" if succ == "side.blocks_successful" else SIDE_WORDS.get(succ, succ)
        s, t, p = v("successes"), v("trials"), _cp_pct(v("p"))
        counts = []
        if s is not None and t is not None:
            counts.append("%s of %s" % (s, t))
        if p is not None:
            counts.append("usually about %s percent" % p)
        par = (" (" + "; ".join(counts) + ")") if counts else ""
        shots = "%s's shots" % b if succ == "side.blocks_successful" else b
        head = "%s's %s worked far less often than usual against %s on %s%s." % (a, what, b, day, par)
        return head + (" This points at %s, not at %s." % (shots, a) if points else "")
    if kind == "sitting.step_ratio":
        steps = v("steps")
        return ("%s's record of %s on %s shows %s sudden step%s in %s per %s." % (
            a, b, day, "a" if steps in (None, 1) else steps, "" if steps in (None, 1) else "s",
            SIDE_WORDS.get(args.get("num"), args.get("num")),
            SIDE_WORDS.get(args.get("den"), args.get("den"))))
    return None


# -- plugin findings: name what was found ----------------------------------------------

# The three identity measures that list loaded plugins or patch owners
# (identity_clock_measures.py: plug_names, hp_owner_names, hp_all_owner_names).
NAME_MEASURES = ("ic.seat.plug_names", "ic.seat.hp_all_owner_names", "ic.seat.hp_owner_names")
# Public facts of the client: names every clean client carries, left out of
# a sentence. The mod's own id (plugin/Plugin.cs ModId), the BepInEx Harmony
# interop component, and the ids Harmony makes anew at every start.
MOD_PLUGIN_ID = "com.competitiverounds.mod"
INTEROP_ID = "org.bepinex.fixes.harmonyinterop"
HARMONY_AUTO_PREFIX = "harmony-auto-"
HASHED_PREFIX = "h:"
HASHED_CHARS = 12
HASHED_WORDS = "a plugin whose name the client did not send in clear"


def is_plugin_rule(rule):
    """A plugin check: its CONDITION (`when`) reads a name-list measure. A
    check that only shows names is not one (N3)."""
    if rule is None or getattr(rule, "sitting", None):
        return False
    return any(m in NAME_MEASURES for m in rule_measures(rule))


def _allowed_walk(node, out):
    if not isinstance(node, tuple) or not node:
        return
    k = node[0]
    if k in ("all", "any"):
        for x in node[1]:
            _allowed_walk(x, out)
    elif k == "not":
        _allowed_walk(node[1], out)
    elif k == "op":
        entry, args = node[1], node[2]
        named = {name: a for (name, _kind), a in zip(entry.args, args)}
        a, s = named.get("a"), named.get("set")
        if (isinstance(a, tuple) and a and a[0] == "m" and getattr(a[1], "name", None) in NAME_MEASURES
                and isinstance(s, tuple) and s and s[0] == "v" and isinstance(s[1], list)):
            names = {x for x in s[1] if isinstance(x, str)}
            m = a[1].name
            # rm R14: two tests of one measure allow a name only when BOTH list it
            out[m] = names if m not in out else (out[m] & names)


def rule_allowed_by_measure(rule):
    """{name measure: the names a plugin check's own test lists as allowed for
    THAT measure (a set it tests the measure against)}, read from the loaded
    rule at run time and never stored. A name the check allows for one
    measure is never said to be found in that measure's list; it says
    nothing about another measure's list (a patch owner the check allows is
    still found when it stands in the plugin list the check tests against
    another set). When several tests of the check read the same measure, a
    name is allowed for it only when EVERY one of those tests lists it (the
    intersection): a name one test allows can still be what fires another."""
    out = {}
    if rule is not None and not getattr(rule, "sitting", None):
        _allowed_walk(getattr(rule, "when", None), out)
    return out


def rule_allowed_names(rule):
    """Every name the check allows, over all its name measures (the union of
    rule_allowed_by_measure)."""
    return set().union(*rule_allowed_by_measure(rule).values())


def foreign_names(values, allowed=()):
    """The names in `values` that a clean client does not carry and the
    check does not allow, in order, each once. An empty name (nothing but
    white space) is no name: it is never found."""
    out, seen = [], set()
    for v in values or ():
        if (not isinstance(v, str) or not v.strip() or v in (MOD_PLUGIN_ID, INTEROP_ID)
                or v.startswith(HARMONY_AUTO_PREFIX) or v in allowed):
            continue
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def name_words(name):
    if name.startswith(HASHED_PREFIX) and len(name) == len(HASHED_PREFIX) + HASHED_CHARS:
        return HASHED_WORDS
    return name


def item_names(rule, items):
    """The foreign names a finding's stored items carry, or None when the
    check's shown values include none of the name measures (the details then
    do not carry the names: review_rules stores only the shown values)."""
    labels = [(lab, m.name) for lab, m in (getattr(rule, "show", None) or ())
              if getattr(m, "name", None) in NAME_MEASURES]
    if not labels:
        return None
    allowed = rule_allowed_by_measure(rule)
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        for lab, measure in labels:
            if isinstance(it.get(lab), list):
                for n in foreign_names(it[lab], allowed.get(measure, ())):
                    if n not in seen:
                        seen.add(n)
                        out.append(n)
    return out


def names_shown(names):
    out, seen = [], set()
    for n in names:
        w = name_words(n)
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def plugin_sentence(who, names):
    """`who`'s client had a plugin loaded that is not part of the mod: the
    names, each as stored (a name the client sent only as a digest is said
    so)."""
    shown = names_shown(names)
    if not shown:
        return ("%s client had a plugin loaded that is not part of the mod; its name is not in the "
                "stored finding." % who)
    if len(shown) == 1:
        return "%s client had a plugin loaded that is not part of the mod: %s." % (who, shown[0])
    return "%s client had plugins loaded that are not part of the mod: %s." % (who, ", ".join(shown))


def plugin_block(rule, items, order=None):
    """The `plugin` block of a plugin finding, or None for any other finding.
    Names come ONLY from the finding's own stored items (N1). `by_player`
    gives each player the names of the items whose index names that
    player's record (N2), and is filled only for a finding that proof I
    named (`order` is then its checked record order); [] otherwise. Keyed by
    player id here; finding_item gives the Steam ids."""
    if not is_plugin_rule(rule):
        return None
    names = item_names(rule, items) or []
    by, had = {}, {}
    if order:
        keys = index_keys(rule)
        for it in items:
            got = item_index(it, keys, len(order))
            if got is None:
                return None          # cannot happen after proof I; never guess
            pid = str(order[got[1]])
            own, seen = by.setdefault(pid, []), had.setdefault(pid, set())
            for n in item_names(rule, [it]) or []:
                if n not in seen:    # rm R35: a set per player, never a scan of the list
                    seen.add(n)
                    own.append(n)
    return {"names": names, "shown": names_shown(names), "source": "finding" if names else None,
            "by_player": by}


# Proof I's two statements. Each filters by the finding's key, pair and room
# (records) or key and pair (game rows) in SQL, with no row limit in front of
# the filter: the count of a game's records is the count of ALL its records.
_WANT_RECORDS = ("FROM unnest(CAST(:keys AS varchar[]), CAST(:rooms AS varchar[]), CAST(:los AS uuid[]), "
                 "CAST(:his AS uuid[])) AS w(k, room, lo, hi) ")
ORDER_SQL = {lane: ("SELECT e.id, e.stable_game_key k, e.seat_player_id seat, e.other_player_id other, "
                     "e.attach_key room " + _WANT_RECORDS +
                     "JOIN %s e ON e.stable_game_key = w.k AND e.attach_key = w.room "
                     " AND ((e.seat_player_id = w.lo AND e.other_player_id = w.hi) "
                     "   OR (e.seat_player_id = w.hi AND e.other_player_id = w.lo)) "
                     "ORDER BY e.id" % EVIDENCE_TABLE[lane])
             for lane in INDEX_MEASURE}


def game_key_of(lane, dedup_key):
    """(stable key, lo, hi) of a game finding's dedup key in `lane`
    (seat_evidence: `key|lo|hi`; identity_clock_evidence.ice_dedup_key: the
    same after its namespace), or None."""
    k = dedup_key or ""
    if lane == "identity_clock":
        if not k.startswith(IDENTITY_PREFIX):
            return None
        k = k[len(IDENTITY_PREFIX):]
    elif k.startswith(IDENTITY_PREFIX):
        return None
    parts = k.split("|")
    if len(parts) != 3 or not all(parts):
        return None
    return parts[0], parts[1], parts[2]


# Per finding id (`fid`): the lane's game row of the finding's key and pair, beside the finding's own
# rules_rev (`frev`), computed_at (`fat`) and domain (`fdom`), read in the read's one snapshot, so that
# proof (b) of checked_order stands on the stored finding whatever columns the read's own rows carry.
GAME_ROW_SQL = {"identity_clock": (
    "SELECT w.fid, g.stable_game_key k, CAST(g.pair_lo AS text) lo, CAST(g.pair_hi AS text) hi, "
    "g.records_n n, g.match_id mid, g.finalized_at fin, g.evaluated_rev ev, g.processed_at pat, "
    "f.rules_rev frev, f.computed_at fat, f.domain fdom "
    "FROM unnest(CAST(:fids AS bigint[]), CAST(:keys AS varchar[]), CAST(:los AS uuid[]), "
    "CAST(:his AS uuid[])) AS w(fid, k, lo, hi) JOIN seat_evidence_findings f ON f.id = w.fid "
    "JOIN identity_clock_games g ON g.stable_game_key = w.k "
    " AND ((g.pair_lo = w.lo AND g.pair_hi = w.hi) OR (g.pair_lo = w.hi AND g.pair_hi = w.lo))")}


def checked_order(lane, dedup_key, room, match_id, recs, games):
    """record_order, but [] (the finding then names nobody) unless (I4) the
    lane's game row of the finding's (key, lo, hi) is present and unique and
    belongs to this finding's match, and the list is proved to be the one
    the finding's own evaluation numbered. `games` are GAME_ROW_SQL's rows
    of this finding (each with the finding's frev, fat and fdom). A finding
    has ONE lane in the whole answer: the lookup refuses when the lane the
    answer shows for the stored row (finding_lane over its domain and key)
    is not `lane`, the loaded rule's lane."""
    return _checked(lane, dedup_key, room, match_id, record_index(recs), games)


def _checked(lane, dedup_key, room, match_id, rec_index, games):
    """checked_order over a batch's record_index and this finding's own game
    rows (seat_orders indexes the batch once)."""
    g = game_key_of(lane, dedup_key)
    if g is None or not room:
        return []
    rows = [r for r in games if (r.get("k"), str(r.get("lo")), str(r.get("hi"))) == g]
    if any(finding_lane({"domain": r.get("fdom"), "dedup_key": dedup_key}) != lane for r in rows):
        return []
    return proved_order(match_id, rows, list(rec_index.get((g[0], room, frozenset((g[1], g[2]))), ())))


def record_index(recs):
    """{(stable key, attach key, frozenset of the two seat ids): the seat
    player ids of those records in id order} for a batch of ORDER_SQL rows:
    one sort and one pass for the whole batch."""
    out = {}
    for r in sorted(recs, key=lambda x: x["id"]):
        out.setdefault((r["k"], r["room"], frozenset((str(r["seat"]), str(r["other"])))), []).append(str(r["seat"]))
    return out


def proved_order(match_id, rows, order):
    """`order` when one of two proofs holds, else []. The pass keeps a posted
    finding it no longer produces (identity_clock_evidence.py:644-647
    deletes only unposted ones) and writes records_n at every evaluation and
    with no rule set (:612-618, :649-656), so a count that agrees with the
    list now does not show the list is the one this finding's evaluation
    numbered.
    (a) ONE PLAYER: every record of the list carries the same seat player,
        so any index inside the list is that player.
    (b) LAST EVALUATION: the game row is final, its evaluated_rev equals the
        finding's rules_rev, the finding's computed_at EQUALS the row's
        processed_at (the pass writes both with now() in one transaction:
        seat_evidence.py:441, identity_clock_evidence.py:649; no pass
        touches a final row of the same revision, :578), and records_n (an
        int) equals the list's length now.
    `rows` must be exactly one game row, of this match."""
    if len(rows) != 1 or not order:
        return []
    row = rows[0]
    if row.get("mid") is None or match_id is None or str(row["mid"]) != str(match_id):
        return []
    if all(p == order[0] for p in order):
        return order
    n = row.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or n != len(order):
        return []
    if row.get("fin") is None:
        return []
    ev, frev = row.get("ev"), row.get("frev")
    if ev is None or frev is None or str(ev) != str(frev):
        return []
    pat, fat = row.get("pat"), row.get("fat")
    if pat is None or fat is None or pat != fat:
        return []
    return order


def record_order(lane, dedup_key, room, recs):
    """The seat player ids of a game's identity records in the order the
    identity pass evaluated them: the records of the finding's stable key
    and seat pair (rows ORDER BY id, identity_clock_evidence.py:585) whose own
    attach key is the match's room (attached_records, :597; ice_views keeps
    that order and icm_subjects numbers it). [] when unknown."""
    g = game_key_of(lane, dedup_key)
    if g is None or not room:
        return []
    return list(record_index(recs).get((g[0], room, frozenset((g[1], g[2]))), ()))


def _shown_pair(row):
    """The two player ids the answer shows for a finding: its match row is
    present with two different players whose player rows are present; else
    None (a finding whose game or player row is gone names nobody)."""
    if row.get("match_id") is None:
        return None
    p1, p2 = row.get("player1_id"), row.get("player2_id")
    if p1 is None or p2 is None or str(p1) == str(p2) or row.get("s1") is None or row.get("s2") is None:
        return None
    return str(p1), str(p2)


async def seat_orders(db, rows, rules_by_id):
    """{finding id: checked record order} for the game findings among `rows`
    whose check shows its lane's index measure and whose own key passes I3:
    the key parses to (key, lo, hi) and {lo, hi} is exactly the match's two
    players. Two statements per lane, each filtering by key and pair (and
    room; the game rows also by finding id) in SQL with no row limit (I4);
    the order is checked_order's. The batch is indexed once (record_index;
    game rows by finding id), so the work grows with the batch, not with
    its square."""
    want = {}
    for r in rows:
        rule = rules_by_id.get(r.get("rule_id"))
        if r.get("scope") != "game" or r.get("id") is None or not index_keys(rule):
            continue
        lane = rule_lane(rule)
        g = game_key_of(lane, r.get("dedup_key"))
        pair = _shown_pair(r)
        room = r.get("room")
        if g is None or pair is None or not isinstance(room, str) or not room or {g[1], g[2]} != set(pair):
            continue
        want.setdefault(lane, []).append((r, g, room))
    out = {}
    for lane, found in want.items():
        recs_w = sorted({(g[0], room) + tuple(sorted((g[1], g[2]))) for _r, g, room in found})
        games_w = sorted({(int(r["id"]), g[0]) + tuple(sorted((g[1], g[2]))) for r, g, _room in found})
        recs = await _cp_rows(db, ORDER_SQL[lane], {"keys": [w[0] for w in recs_w], "rooms": [w[1] for w in recs_w],
                                                   "los": [w[2] for w in recs_w], "his": [w[3] for w in recs_w]})
        games = await _cp_rows(db, GAME_ROW_SQL[lane], {"fids": [w[0] for w in games_w],
                                                       "keys": [w[1] for w in games_w],
                                                       "los": [w[2] for w in games_w],
                                                       "his": [w[3] for w in games_w]})
        rec_index = record_index(recs)
        by_fid = {}
        for x in games:
            by_fid.setdefault(x.get("fid"), []).append(x)
        for r, _g, room in found:
            fid = int(r["id"])
            out[fid] = _checked(lane, r["dedup_key"], room, r.get("match_id"), rec_index, by_fid.get(fid, []))
    return out


def read_details(raw):
    """A finding's stored details as a dict whose `items` is a list of
    objects (an ABSENT `items` key: []), or None when the stored shape cannot
    be read. The driver hands the jsonb column over decoded once already
    (SQLAlchemy's asyncpg codec: a stored object as a dict, a stored string
    as a str), and nothing here decodes it again: the value must be an
    object, so a string (even one holding object text), a number, a list or
    null cannot be read; nor can an `items` that is present and not a list
    (null included), or an item that is not an object. Every other value is
    tested for its type where it is used."""
    if not isinstance(raw, dict):
        return None
    if "items" not in raw:
        return dict(raw, items=[])
    items = raw["items"]
    if not isinstance(items, list) or not all(isinstance(it, dict) for it in items):
        return None
    return dict(raw, items=items)


def _str_notes(value):
    """The notes of a stored `notes` value: the strings of a list; nothing
    of any other shape."""
    return [n for n in value if isinstance(n, str)] if isinstance(value, list) else []


def about_of(rule, row, details, *, orders=None):
    """(about_state, marked, witness, recorders, plugin) of one finding, from
    read_details(...)'s dict. A finding names a player ONLY by proof S (a
    sitting finding: marked_of) or proof I (a game finding whose loaded rule
    shows its lane's index measure: index_about over seat_orders' checked
    order). Every other finding is "unknown": marked, witness and recorders
    None. "source" stays a word of the contract with no data path.
    `recorders`: the players whose records an index names (proof I)."""
    pair = _shown_pair(row)
    marked = witness = recorders = None
    order = None
    if pair is not None and rule is not None and isinstance(details, dict):
        if row.get("scope") == "sitting":
            # a finding has ONE lane: the lane the answer shows for the stored row (finding_lane, from the
            # row's own `domain`, which every statement feeding this function selects) must be the loaded
            # rule's lane; a row that does not carry its domain proves nothing
            if "domain" in row and finding_lane(row) == rule_lane(rule):
                marked, witness = marked_of(rule, row.get("dedup_key"), details, pair)
        elif row.get("scope") == "game" and orders is not None and row.get("id") is not None:
            order = orders.get(int(row["id"])) or []
            got = index_about(rule, details.get("items"), order, pair, details.get("truncated", _ABSENT))
            if got is not None:
                marked, witness, recorders = got
    items = details.get("items") if isinstance(details, dict) else []
    plugin = plugin_block(rule, items, order if (marked and recorders) else None)
    if plugin is not None and not plugin["names"]:
        # a plugin statement only from stored evidence: a stored name the check does not allow. A check
        # that merely reads a name measure makes none; the finding is an ordinary one.
        plugin = None
    if plugin is not None and marked:
        # ONE map: a plugin finding marks the players whose OWN records hold a found name (by_player; a seat
        # record's plugin list is its own client's, identity_clock_measures.icm_plug_names), whatever the
        # index key says; a player with no stored name of their own is neither marked nor given an entry.
        plugin["by_player"] = {p: ns for p, ns in plugin["by_player"].items() if ns}
        marked, witness = set(plugin["by_player"]), set()
    if not marked:
        return "unknown", None, None, None, plugin
    return "named", marked, witness or set(), recorders, plugin


UNREADABLE_SENTENCE = "This finding's stored details could not be read."


def finding_item(row, rules_by_id, rs, *, orders=None):
    """One finding as the page shows it (CONTRACT.md, /findings item).
    `orders` is seat_orders(...)'s answer, for findings that carry the seat
    index. A finding whose stored details cannot be read is still listed:
    `unreadable` true, no numbers, nobody named."""
    rule = rules_by_id.get(row["rule_id"])
    details = _cp_finite(read_details(row_details(row)))        # every decoded number finite, arrays included
    unreadable = details is None
    items = [] if unreadable else details["items"]
    units = rule_show_units(rule) if rule is not None else {}
    numbers = []
    for it in items:
        nums = []
        for k, val in it.items():
            if k in ("subject_is_lo", "notes") or k in INDEX_KEYS:   # never a number (CONTRACT v3)
                continue
            words, unit = units.get(k, (None, None))
            if unit == "percent":            # a sitting fraction, shown as the sentence shows it
                val = _cp_pct(val)
            elif _cp_not_finite(val):        # a stored 1e400 decodes as inf: no number JSON can carry
                val = None
            nums.append({"name": k, "label": words, "value": val, "unit": unit, "compare_to": None})
        numbers.append(nums)
    rendered = None
    if rule is not None and rs is not None and not unreadable:
        try:
            rendered = rs.render_line(rule, items)
        except Exception:
            rendered = None
    notes = [] if unreadable else _str_notes(details.get("notes"))
    for it in items:
        for n in _str_notes(it.get("notes")):
            if n not in notes:
                notes.append(n)
    if unreadable:
        state, marked, witness, recorders, plugin = "unknown", None, None, None, None
    else:
        state, marked, witness, recorders, plugin = about_of(rule, row, details, orders=orders)
    pid = {}
    players = []
    recorded_by = []
    if row.get("match_id") is not None and row.get("player1_id") is not None:
        for side, p, s, n in (("p1", row["player1_id"], row["s1"], row["n1"]),
                              ("p2", row["player2_id"], row["s2"], row["n2"])):
            pid[str(p)] = s
            role = None
            if marked is not None:
                role = "marked" if str(p) in marked else ("witness" if str(p) in (witness or ()) else None)
            players.append({"steam_id": s, "name": _cp_name(n), "side": side,
                            "marked": (str(p) in marked) if marked is not None else None, "role": role})
            if recorders and str(p) in recorders:
                recorded_by.append({"steam_id": s, "name": _cp_name(n), "side": side})
    if plugin is not None:
        plugin["by_player"] = [{"steam_id": pid.get(p), "names": names, "shown": names_shown(names)}
                               for p, names in sorted(plugin["by_player"].items(),
                                                      key=lambda kv: list(pid).index(kv[0]) if kv[0] in pid else 2)]
    sentence = rule_sentence(rule) if rule is not None else "A check of an older rule set."
    if rule is not None and row["scope"] == "sitting" and items:
        key = sitting_key(row["dedup_key"])          # a key that fails its own form gives no day
        day = key[2] if key is not None else "?"
        lines = []
        # ONE source: a line names a player only when proof S named the finding (`marked`, from the same
        # sitting_subjects); a finding that names nobody gets neutral words and no "points at" sentence.
        # Within a named finding a line names only a player the attribution names (role marked or
        # witness): a rate finding marks its subject alone, so its opponent is "the other player".
        named = marked is not None
        subjects = sitting_subjects(row["dedup_key"], details) if named else [(None, None)] * len(items)
        for it, (subj, opp) in zip(items, subjects):
            nm = {p: (pl["name"] or pl["steam_id"]) for p, pl in
                  ((k, next((x for x in players if x["steam_id"] == pid.get(k)), None)) for k in (subj, opp))
                  if pl is not None and p is not None and pl["role"] in ("marked", "witness")}
            first = "one player" if named else "One player"
            line = sitting_sentence(rule, it, (nm.get(subj, first), nm.get(opp, "the other player")), day,
                                    points=named)
            if line:
                lines.append(line)
        if lines:
            sentence = " ".join(lines)
    if plugin is not None:
        own = {b["steam_id"]: b["names"] for b in plugin["by_player"]}
        who = [pl for pl in players if pl["marked"] is True]
        sentence = " ".join(plugin_sentence((pl["name"] or pl["steam_id"]) + "'s", own.get(pl["steam_id"], []))
                            for pl in who) if who else \
            plugin_sentence("A", plugin["names"]).replace("A client", "A client in this game", 1)
    if unreadable:
        sentence = UNREADABLE_SENTENCE
    cheat = rule_cheat(rule) if rule is not None else "other"
    flag = None
    if row.get("flag_id") is not None:
        flag = {"id": str(row["flag_id"]), "created_at": _ae._iso(row.get("flag_created")),
                "reviewed_at": _ae._iso(row.get("flag_reviewed")), "reason": row.get("flag_reason")}
    game = None
    if row.get("match_id") is not None and row.get("ended_at") is not None:
        game = {"match_id": str(row["match_id"]), "code": _ae._code(row["match_id"]),
                "ended_at": _ae._iso(row["ended_at"]),
                "mode": "ranked_1v1" if row.get("is_ranked") else "casual_1v1",
                "series_id": str(row["series_id"]) if row.get("series_id") else None}
    return {"id": int(row["id"]), "found_at": _ae._iso(row["computed_at"]),
            "changed_at": _ae._iso(row["changed_at"]), "scope": row["scope"],
            "lane": finding_lane(row), "rules_rev": row["rules_rev"],
            "about_state": state, "recorded_by": recorded_by,
            "check": {"rule_id": row["rule_id"],
                      "label": rule_label(rule) if rule is not None else "Retired check",
                      "title": rule_title(rule),
                      "effect": rule.effect if rule is not None else None,
                      "grade": rule_grade(rule),
                      "cheat": cheat, "cheat_name": CHEAT_NAME[cheat], "known": rule is not None,
                      "about": rule_about(rule) if rule is not None else None},
            "sentence": sentence, "rendered": rendered, "numbers": numbers, "notes": notes,
            "truncated": (not unreadable) and not _uncut(details),
            "unreadable": unreadable, "game": game, "players": players,
            "plugin": plugin, "flag": flag}


def _rules_of_cheat(rs, cheat):
    """(rules, not_rules) bind values for a cheat filter: a named cheat is its
    rules; `other` is every rule id NOT mapped to one of the nine."""
    rules = rs.rules if rs is not None else ()
    if cheat == "other":
        return None, sorted(r.id for r in rules if rule_cheat(r) != "other") or None
    return sorted(r.id for r in rules if rule_cheat(r) == cheat) or [""], None


PLAYER_ID_SQL = "SELECT id, steam_id, display_name FROM players WHERE steam_id = :s AND deleted_at IS NULL"


async def _cp_player_id(db, steam):
    rows = await _cp_rows(db, PLAYER_ID_SQL, {"s": steam})       # R2 22: held to the deadline
    if not rows:
        raise _CpHTTPException(404, "not_found")
    return rows[0]


async def build_findings(db, request, now=None, args=None):
    """`args`: the handler's own cp_args values (parsed here when None)."""
    now = now or _cp_now()
    a = cp_read_args(request, "findings") if args is None else args
    days, limit, before, flags_only = a["days"], a["limit"], a["before"], a["flags_only"]
    cheat, rule, steam = a["cheat"], a["rule"], a["player"]
    _w, rs, _r = loaded_rules()
    state, rev = rules_words(_w, rs)
    rules, not_rules = (None, None)
    if cheat is not None:
        rules, not_rules = _rules_of_cheat(rs, cheat)
    if rule is not None:
        rules = [rule] if rules is None else [x for x in rules if x == rule] or [""]
    pid = str((await _cp_player_id(db, steam))["id"]) if steam else None
    rows = await _cp_rows(db, FINDINGS_SQL, {
        "before": before, "since": _since(days, now), "now": now, "rules": rules, "not_rules": not_rules,
        "pid": pid, "flags_only": bool(flags_only), "lim": limit + 1,
        "rev": rs.rev if rs is not None else None})
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    orders = await seat_orders(db, rows[:limit], rules_by_id)
    items = [finding_item(r, rules_by_id, rs, orders=orders) for r in rows[:limit]]
    return {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev, "limit": limit,
            "next_before": items[-1]["id"] if len(rows) > limit else None, "items": items}


@cheat_page_router.get(API_ROOT + "/findings", tags=["Admin"])
async def cheat_page_findings(request: _CpRequest, db: _CpAsyncSession = _CpDepends(_cp_get_db)):
    parsed = cp_args(request, "findings")
    await page_read_audited(request, db, "findings", parsed)
    return await build_findings(db, request, args=parsed[0])


# -- /game -------------------------------------------------------------------------

GAME_SQL = """
SELECT m.id, m.ended_at, m.is_ranked, m.series_id, m.player1_id, m.player2_id, m.photon_room_id,
       m.p1_rounds_won, m.p2_rounds_won,
       p1.steam_id s1, p1.display_name n1, p2.steam_id s2, p2.display_name n2
  FROM matches m
  LEFT JOIN players p1 ON p1.id = m.player1_id
  LEFT JOIN players p2 ON p2.id = m.player2_id
 WHERE m.id = CAST(:id AS uuid)"""


# The records shown per participant and lane in a game's columns (R2 25).
CP_GAME_RECORDS = 8


def _records_sql(lane):
    """The game's records in one lane, by the lane's own attachment (R2 24):
    a record is this game's when its lane's game row of (stable key, pair)
    names this match and the record's OWN attach key is this match's room.
    Each lane's pass stores in that row the match it attaches the key and
    pair to (the earliest ranked game of the records' attach keys and pair:
    seat_evidence.evaluate_one :569-582, card_evidence.evaluate_card_game
    :642-656, combat_evidence.evaluate_game :318-343,
    identity_clock_evidence.ice_evaluate_one :589-596 and :613-618), and
    evaluates against it only the records whose own key is its room
    (seat_evidence.attached_records :527-537; combat :333, :357-359). A
    record no game row attaches yet is in no game. Per participant (R2 25):
    each seat player's newest CP_GAME_RECORDS rows, with that player's whole
    count `n` computed before the limit. Newest first by receipt time, then
    by id (rm R37): the final order is the window's own, so records with one
    receipt time keep the newest by id first."""
    return ("SELECT x.seat_player_id, x.received_at, x.header_mod_version, x.conflict_at, x.n, x.id FROM ("
            "SELECT e.seat_player_id, e.received_at, e.header_mod_version, e.conflict_at, e.id, "
            "       row_number() OVER (PARTITION BY e.seat_player_id ORDER BY e.received_at DESC, e.id DESC) rn, "
            "       count(*) OVER (PARTITION BY e.seat_player_id) n "
            "  FROM %s e JOIN %s g ON g.stable_game_key = e.stable_game_key "
            "   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id) "
            "   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id) "
            " WHERE g.match_id = CAST(:id AS uuid) AND e.attach_key = CAST(:room AS varchar) "
            "   AND ((e.seat_player_id = CAST(:p1 AS uuid) AND e.other_player_id = CAST(:p2 AS uuid)) "
            "     OR (e.seat_player_id = CAST(:p2 AS uuid) AND e.other_player_id = CAST(:p1 AS uuid)))"
            ") x WHERE x.rn <= CAST(:lim AS int) ORDER BY x.seat_player_id, x.received_at DESC, x.id DESC"
            % (EVIDENCE_TABLE[lane], PROGRESS_TABLE[lane]))


# `full=1` follows at most CP_FULL_KEYS stable keys per lane, each of at most
# CP_FULL_PAIRS seat pairs in its evidence (R2 22): the full view's statement
# count is then bounded whatever the rows (CONTRACT-ADD-r2-G.txt).
CP_FULL_KEYS = 4
CP_FULL_PAIRS = 2


def _judged_game_sql(lane):
    """The lane's game rows that name the match, newest judged first. The
    first row is the game's `judged` entry when it carries an evaluated
    revision (C3: a row with none is "not judged"). Over every row before the
    limit: `loaded`, a row carries the loaded revision (R2 26, JUDGED_TEST,
    the overview's definition; false with no rule set loaded, :rev null),
    and `keys_total`, the rows (one per stable key: the match fixes the
    pair). Each row's `pairs` counts the seat pairs of its stable key's
    evidence, for full_follow (R2 22); the limit is CP_FULL_KEYS."""
    return ("SELECT g.stable_game_key k, g.evaluated_rev, g.finalized_at, g.processed_at, "
            "       COALESCE(bool_or(g.evaluated_rev = CAST(:rev AS varchar)) OVER (), false) loaded, "
            "       count(*) OVER () keys_total, "
            "       (SELECT count(*) FROM (SELECT DISTINCT LEAST(e.seat_player_id, e.other_player_id) lo, "
            "                                  GREATEST(e.seat_player_id, e.other_player_id) hi "
            "                             FROM %s e WHERE e.stable_game_key = g.stable_game_key) p) pairs "
            "  FROM %s g WHERE g.match_id = CAST(:id AS uuid) "
            " ORDER BY (g.evaluated_rev IS NULL), g.processed_at DESC NULLS LAST, g.stable_game_key "
            " LIMIT CAST(:lim AS int)"
            % (EVIDENCE_TABLE[lane], PROGRESS_TABLE[lane]))


# The game's flags (law 4): the newest GAME_FLAGS of them, and their whole
# count computed over every row before the limit.
GAME_FLAGS_SQL = """
SELECT f.id, f.flag_reason, f.created_at, f.reviewed_at, count(*) OVER () total
  FROM flagged_matches f
 WHERE f.match_id = CAST(:mid AS uuid)
 ORDER BY f.created_at DESC, f.id
 LIMIT CAST(:lim AS int)"""


def _cp_view_finite(node):
    """`node` with every number that is not finite, at any depth, as None
    (_cp_finite); everything else whole."""
    if isinstance(node, dict):
        return {k: _cp_view_finite(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_cp_view_finite(x) for x in node]
    return None if _cp_not_finite(node) else node


def _loaded_views(views, rev):
    """C6, `full=1`: the lane views (lane -> view) with each game entry's
    own `findings` list (view["games"][i]["findings"], where every admin
    view puts a game's findings) kept to the findings of the loaded revision
    (none when no rule set is loaded); an element that is not a finding
    object is left out. Only that list is cut (rm R29): a value named
    `findings` anywhere else, inside a finding's details, a record, a
    comparison or a view's own fields, is shown whole. A number that is not
    finite, anywhere in a view, is None (_cp_view_finite)."""
    out = {}
    for lane, view in views.items():
        if isinstance(view, dict) and isinstance(view.get("games"), list):
            view = dict(view, games=[
                dict(g, findings=[x for x in g["findings"]
                                  if isinstance(x, dict) and rev is not None and x.get("rules_rev") == rev])
                if isinstance(g, dict) and isinstance(g.get("findings"), list) else g
                for g in view["games"]])
        out[lane] = _cp_view_finite(view)
    return out


async def build_game(db, request, actor, now=None, args=None):
    """`args`: the handler's own cp_args values (parsed here when None)."""
    now = now or _cp_now()
    a = cp_read_args(request, "game") if args is None else args
    match_id = await _game_id(db, a["match_id"])
    g = (await _cp_rows(db, GAME_SQL, {"id": str(match_id)}))
    if not g:
        raise _CpHTTPException(404, "not_found")
    g = g[0]
    _w, rs, _r = loaded_rules()
    state, rev = rules_words(_w, rs)
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    rows = await _cp_rows(db, GAME_FINDINGS_SQL, {"mid": str(match_id), "lim": BOUNDS["GAME_FINDINGS"],
                                               "rev": rev})
    total = await _cp_rows(db, GAME_FINDINGS_TOTAL_SQL, {"mid": str(match_id), "rev": rev})
    findings_total = int(total[0]["n"]) if total else 0
    orders = await seat_orders(db, rows, rules_by_id)
    items = [finding_item(r, rules_by_id, rs, orders=orders) for r in rows]
    pids = [str(g["player1_id"]), str(g["player2_id"])]
    lanes_by_player = {p: {} for p in pids}
    for lane in LANES:
        recs = [] if g["player1_id"] is None or g["player2_id"] is None or not g["photon_room_id"] else \
            await _cp_rows(db, _records_sql(lane), {"id": str(match_id), "room": g["photon_room_id"],
                                                     "p1": pids[0], "p2": pids[1], "lim": CP_GAME_RECORDS})
        for p in pids:
            # R2 25: each column its own rows (newest first) and its own whole count
            mine = [x for x in recs if str(x["seat_player_id"]) == p]
            r = mine[0] if mine else None
            total = int(r["n"]) if r else 0
            lanes_by_player[p][lane] = {"record": total > 0,
                                        "received_at": _ae._iso(r["received_at"]) if r else None,
                                        "mod_version": r["header_mod_version"] if r else None,
                                        "conflict": bool(r and r["conflict_at"] is not None),
                                        "records_total": total,
                                        "records": [{"received_at": _ae._iso(x["received_at"]),
                                                     "mod_version": x["header_mod_version"],
                                                     "conflict": x["conflict_at"] is not None} for x in mine],
                                        "records_not_shown": total - len(mine)}
    judged, judged_lanes, follow = {}, {}, {}
    for lane in LANES:
        j = await _cp_rows(db, _judged_game_sql(lane), {"id": str(match_id), "rev": rev, "lim": CP_FULL_KEYS})
        top = j[0] if j and j[0]["evaluated_rev"] is not None else None
        judged[lane] = ({"rev": top["evaluated_rev"], "finalized_at": _ae._iso(top["finalized_at"]),
                         "processed_at": _ae._iso(top["processed_at"])} if top else None)
        # R2 26: judged under the LOADED rule set (the overview's JUDGED_TEST); none without one
        this_set = rev is not None and bool(j and j[0]["loaded"])
        judged_lanes[lane] = {"judged_this_rule_set": this_set,
                              "judged_rev": rev if this_set else (top["evaluated_rev"] if top else None)}
        follow[lane] = full_follow(j)
    columns, both = [], []
    sides = (("p1", g["s1"], g["n1"]), ("p2", g["s2"], g["n2"]))
    for side, s, n in sides:
        columns.append({"player": {"steam_id": s, "name": _cp_name(n), "side": side},
                        "findings": [], "witnessed": [], "lanes": lanes_by_player[pids[0 if side == "p1" else 1]]})
    for it in items:
        roles = {pl["side"]: pl["role"] for pl in it["players"]}
        if not any(pl["marked"] is not None for pl in it["players"]):
            both.append(it)
            continue
        for col in columns:
            role = roles.get(col["player"]["side"])
            if role == "marked":
                col["findings"].append(it)
            elif role == "witness":
                col["witnessed"].append(it)
    frows = await _cp_rows(db, GAME_FLAGS_SQL, {"mid": str(match_id), "lim": BOUNDS["GAME_FLAGS"]})
    flags = [{"id": str(f["id"]), "reason": f["flag_reason"], "created_at": _ae._iso(f["created_at"]),
              "reviewed_at": _ae._iso(f["reviewed_at"])} for f in frows]
    body = {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev,
            "game": {"match_id": str(match_id), "code": _ae._code(match_id), "ended_at": _ae._iso(g["ended_at"]),
                     "mode": "ranked_1v1" if g["is_ranked"] else "casual_1v1",
                     "series_id": str(g["series_id"]) if g["series_id"] else None,
                     "rounds": [g["p1_rounds_won"], g["p2_rounds_won"]]},
            "columns": columns, "both": both, "judged": judged, "judged_lanes": judged_lanes,
            "findings_total": findings_total,
            "flags": flags, "flags_total": int(frows[0]["total"]) if frows else 0}
    if a["full"]:
        # R2 12: a view shows only the game's own listed findings (each stored with this match id). The
        # lane views list GAME-scope rows by finding key alone, and (scope, finding key, rule id) is one
        # stored row (seat_evidence_findings_once), so both lookups below take the listed game-scope rows
        # only: a listed sitting row with the same finding key and rule id is another stored row, and
        # neither admits a view's entry nor lends it its id (rm R12, R13).
        game_rows = [r for r in rows if r.get("scope") == "game"]
        finding_keys = frozenset((r.get("dedup_key"), r.get("rule_id")) for r in game_rows)
        # C25: the page's own read decides whether a view shows a stored details value as readable
        ids_by_key = {(r.get("dedup_key"), r.get("rule_id")): int(r["id"]) for r in game_rows}
        unreadable_ids = frozenset(it["id"] for it in items if it["unreadable"])
        pair = tuple(sorted(pids))            # (lo, hi): canonical uuid text orders as PostgreSQL does
        body["views"] = _loaded_views(await lane_views(db, str(match_id), rs, g["photon_room_id"],
                                                       {g["s1"], g["s2"]}, follow, pair, finding_keys,
                                                       unreadable_ids=unreadable_ids, ids_by_key=ids_by_key), rev)
    return body


def view_finding_key(lane, key, lo, hi):
    """The finding key (dedup_key) under which `lane` stores the findings of
    the game (stable key, pair lo-hi): seat_evidence.evaluate_one :609,
    card_evidence.game_key, combat_evidence.dedup_key,
    identity_clock_evidence.ice_dedup_key."""
    import card_evidence as _cev
    import combat_evidence as _cbev
    import identity_clock_evidence as _ice
    if lane == "card":
        return _cev.game_key(key, lo, hi)
    if lane == "combat":
        return _cbev.dedup_key(key, lo, hi)
    if lane == "identity_clock":
        return _ice.ice_dedup_key(key, lo, hi)
    return "%s|%s|%s" % (key, lo, hi)


def _view_finding(x, fkey, unreadable_ids, ids_by_key):
    """One finding object of a lane view as the page shows it (C25): when the
    page's own finding for it (the game's listed finding with this (fkey,
    rule id), by its id) is unreadable, the view's entry is shown in the
    page's unreadable form, `details` None and `unreadable` true, whatever
    the view decoded from the stored value; any other entry as the view gave
    it."""
    if ids_by_key.get((fkey, x.get("rule_id"))) in unreadable_ids:
        return dict(x, details=None, unreadable=True)
    return x


def _only_findings(g, fkey, finding_keys, unreadable_ids=frozenset(), ids_by_key=None):
    """The game entry `g` with its own `findings` list (where every admin
    view puts a game's findings) kept to the finding objects whose (fkey,
    rule id) is one of `finding_keys`, each through _view_finding. Only that
    list is cut (rm R29): a value named `findings` inside a finding's
    details, a record or a comparison is shown whole."""
    ids_by_key = ids_by_key or {}
    if not isinstance(g.get("findings"), list):
        return g
    return dict(g, findings=[_view_finding(x, fkey, unreadable_ids, ids_by_key) for x in g["findings"]
                             if isinstance(x, dict) and (fkey, x.get("rule_id")) in finding_keys])


def game_only_view(view, match_id, room, steams, *, lane, pair, finding_keys, unreadable_ids=frozenset(),
                   ids_by_key=None):
    """One admin view cut to THIS game: its `games` entries attached to this
    match, and in each every list of records (`records`, combat's
    `other_attachment`) cut to the records of this pair (`steams`, the two
    Steam ids) whose attach key is this game's room. A view follows the
    stable key into every pair under it; the page shows only this game's.
    An entry with no match (its lane has no game row attaching it), and
    every entry of another match, is left out: a record is shown in exactly
    the game its lane attaches it to, the rule of the game's record columns
    (R2 24, _records_sql). In each kept entry every `findings` list keeps
    only the findings that are this game's (R2 12): (the entry's finding
    key in `lane` for its stable key and `pair` (lo, hi), rule id) in
    `finding_keys`, the keys of the game's own listed GAME-scope findings,
    each stored with this game's match id. A finding the view lists by its key alone
    whose stored match is another game is never shown. C25: each view
    decodes the stored details itself, so a kept finding whose page finding
    (`ids_by_key`: (finding key, rule id) -> the listed finding's id) is in
    `unreadable_ids` (the ids finding_item read as unreadable) is shown
    unreadable (_view_finding), in every lane."""
    if not isinstance(view, dict) or not isinstance(view.get("games"), list):
        return view

    def mine(x):
        return (isinstance(x, dict) and x.get("attach_key") == room
                and {x.get("seat_steam_id"), x.get("other_steam_id")} == steams)

    def record_lists(g):
        return [k for k, v in g.items()
                if isinstance(v, list) and any(isinstance(x, dict) and "seat_steam_id" in x for x in v)]
    keys = frozenset(finding_keys or ())
    kept = []
    for g in view["games"]:
        if not isinstance(g, dict) or g.get("match_id") is None:
            continue
        if str(g["match_id"]) != str(match_id):
            continue
        g = dict(g)
        for k in record_lists(g):
            g[k] = [x for x in g[k] if mine(x)]
        kept.append(_only_findings(g, view_finding_key(lane, g.get("stable_game_key"), pair[0], pair[1]), keys,
                                   frozenset(unreadable_ids or ()), ids_by_key))
    return dict(view, games=kept)


def full_follow(rows):
    """(keys, keys_total) of one lane under `full=1` (R2 22), from that lane's
    _judged_game_sql rows (at most CP_FULL_KEYS, the statement's limit): the
    stable keys whose evidence holds at most CP_FULL_PAIRS seat pairs, and
    the count of every key whose game row names the match."""
    return ([r["k"] for r in rows if int(r["pairs"]) <= CP_FULL_PAIRS],
            int(rows[0]["keys_total"]) if rows else 0)


# rm R28: the jsonb columns the four admin views decode themselves, each with
# json.loads on a str (seat_evidence._jsonv, combat_evidence._jsonv).
_CP_VIEW_JSONB = frozenset(("details", "payload", "measures", "sums", "record_faults"))


def _cp_view_value(v):
    """One _CP_VIEW_JSONB value as a lane view is handed it (rm R28). The
    driver hands a jsonb STRING over as a Python str, and the view decodes a
    str once more: a str that is not JSON text would raise there and end the
    whole lane. Such a str is handed over as its own JSON text, so the
    view's decode gives back the stored string; any other value unchanged."""
    if isinstance(v, str):
        try:
            _cp_json.loads(v)
        except (ValueError, RecursionError):
            return _cp_json.dumps(v)
    return v


def _cp_view_row(row):
    """A row read by column name, its _CP_VIEW_JSONB values through
    _cp_view_value (the row itself when none changes)."""
    fixed = {k: _cp_view_value(row[k]) for k in _CP_VIEW_JSONB if k in row}
    if all(fixed[k] is row[k] for k in fixed):
        return row
    return dict(row, **fixed)


class _CpViewMappings:
    """A result's rows by column name as a lane view reads them: each row
    through _cp_view_row."""

    def __init__(self, m):
        self._cp_m = m

    def all(self):
        return [_cp_view_row(r) for r in self._cp_m.all()]

    def fetchall(self):
        return self.all()

    def first(self):
        r = self._cp_m.first()
        return None if r is None else _cp_view_row(r)

    def one(self):
        return _cp_view_row(self._cp_m.one())

    def one_or_none(self):
        r = self._cp_m.one_or_none()
        return None if r is None else _cp_view_row(r)

    def __iter__(self):
        return (_cp_view_row(r) for r in self._cp_m)

    def __getattr__(self, name):
        return getattr(self._cp_m, name)


class _CpViewResult:
    """A statement's result as a lane view sees it: rows by column name
    (`mappings()`) through _CpViewMappings; anything else the result's own."""

    def __init__(self, res):
        self._cp_res = res

    def mappings(self):
        return _CpViewMappings(self._cp_res.mappings())

    def __getattr__(self, name):
        return getattr(self._cp_res, name)


class _CpDeadlineDb:
    """The read's session as the lane views see it: every statement a view
    sends is first held to the request deadline (cp_deadline_check), so a
    view cannot run on past it, and its result comes back as a
    _CpViewResult (rm R28); anything else is the session's own."""

    def __init__(self, db):
        self._cp_db = db

    async def execute(self, *args, **kwargs):
        cp_deadline_check(self._cp_db)
        out = await self._cp_db.execute(*args, **kwargs)
        cp_deadline_check(self._cp_db)          # rm R15: a statement that ends past it is not used
        return _CpViewResult(out)

    def __getattr__(self, name):
        return getattr(self._cp_db, name)


async def lane_views(db, match_id, rs, room, steams, follow, pair, finding_keys, unreadable_ids=frozenset(),
                     ids_by_key=None):
    """`full=1`: the four existing admin evidence views of this game
    (seat_evidence.admin_view, card_evidence.admin_view,
    combat_evidence.admin_view, identity_clock_evidence.ice_admin_view), each
    cut to this game by game_only_view (`pair`, `finding_keys`,
    `unreadable_ids` and `ids_by_key` as it takes them). Bounded (R2 22): `follow[lane]` is (keys, keys_total) of
    full_follow; a lane whose game rows name the match is read key by key
    (the view's stable-key read) for those keys only, at most CP_FULL_KEYS
    keys of at most CP_FULL_PAIRS pairs each (none of them followable: one
    read naming no key, for the view's own fields), and a lane with no such
    row by the view's match read, which then finds no key. Each lane view says
    `keys_total` and `keys_cut` (a key was not followed). Every statement a
    view sends is held to the request deadline (_CpDeadlineDb). A view that
    fails is `{"error": <class>}` and the others still run: each runs inside
    a savepoint, so a failed statement is undone to the savepoint and the
    read's own transaction and snapshot stay as they were. A statement cut
    by the statement time limit, and the deadline's 503, are never one
    view's error (R2 18): they end the read with 503 cheat_page_slow."""
    import card_evidence as _cev
    import combat_evidence as _cbev
    import identity_clock_evidence as _ice
    import seat_evidence as _sev
    vdb = _CpDeadlineDb(db)
    calls = {"seat": lambda **kw: _sev.admin_view(vdb, rs=rs, **kw),
             "card": lambda **kw: _cev.admin_view(vdb, rs=rs, **kw),
             "combat": lambda **kw: _cbev.admin_view(vdb, rs=rs, **kw),
             "identity_clock": lambda **kw: _ice.ice_admin_view(vdb, **kw)}
    out = {}
    for lane in LANES:
        keys, total = follow[lane]
        call = calls[lane]
        cp_deadline_check(db)
        try:
            async with db.begin_nested():
                if total == 0:
                    view = await call(match_id=match_id)
                elif not keys:
                    # rm R26: every key over the pair cap: the view's own fields (review_rules, labels,
                    # card's unregistered_by_day) from one stable-key read naming no key; each view then
                    # follows no key (its read by key matches no row), so no game entry comes back
                    view = await call(stable_game_key=None)
                else:
                    view = {"games": []}
                    for i, k in enumerate(keys):
                        part = await call(stable_game_key=k)
                        games = part.get("games") if isinstance(part, dict) else None
                        view = (dict(part, games=list(games or [])) if i == 0
                                else dict(view, games=view["games"] + list(games or [])))
            view = game_only_view(view, match_id, room, steams, lane=lane, pair=pair, finding_keys=finding_keys,
                                  unreadable_ids=unreadable_ids, ids_by_key=ids_by_key)
            out[lane] = dict(view, keys_total=total, keys_cut=len(keys) < total) if isinstance(view, dict) else view
        except _CpHTTPException:
            raise
        except Exception as exc:              # noqa: BLE001 -- one view cannot stop the others
            if cp_query_cancelled(exc):
                raise
            out[lane] = {"error": type(exc).__name__}
    return out


@cheat_page_router.get(API_ROOT + "/game", tags=["Admin"])
async def cheat_page_game(request: _CpRequest, db: _CpAsyncSession = _CpDepends(_cp_get_db)):
    parsed = cp_args(request, "game")
    actor = await page_read_audited(request, db, "game", parsed)
    return await build_game(db, request, actor, args=parsed[0])


# -- /player -----------------------------------------------------------------------

# The player's window games, games judged per lane under the loaded revision,
# and games judged in any lane (C4: games_judged_any).
PLAYER_GAMES_SQL = ("WITH " + _PLAYER_WINDOW + ", m AS (SELECT id FROM pm), " + judged_ctes() + " "
                    "SELECT CAST('games' AS text) lane, count(*) n FROM m"
                    + "".join(" UNION ALL SELECT CAST('%s' AS text), count(*) FROM j_%s" % (l, l) for l in LANES)
                    + " UNION ALL SELECT CAST('any' AS text), count(*) FROM m " + JUDGED_JOINS
                    + " WHERE " + JUDGED_ANY)
# Containment (`@>`), which the GIN index on player_steam_ids serves (law 4);
# `total` is the whole count before the limit. :steams (a one-element list) is
# left uncast on purpose: the server gives it the column's own array type,
# which is text[] where migration 027 made the table and varchar[] where the
# ORM did, and `@>` has no form across the two.
# R2 27: the player view has one clock. A flag counts in the window when ITS
# GAME ended in the window (the two bounds of WINDOW_GAME), never by the time
# the flag was posted: a flag whose game row is gone or has no end time is in
# no window, and (rm R16) neither is a flag on a game that is not ranked, the
# first test of WINDOW_GAME, which games_played takes too. A flag on a game
# that was later made invalid stays (an admin
# acted on that game) and says so: `game_valid` per row, `invalid_total` the
# count of such flags before the limit.
# The player's flags are taken first by containment alone (MATERIALIZED), so
# the array index serves them (law 4) before the game rows are joined.
PLAYER_FLAGS_SQL = """
WITH pf AS MATERIALIZED (
  SELECT f.id, f.match_id, f.flag_reason, f.created_at, f.reviewed_at
    FROM flagged_matches f
   WHERE f.player_steam_ids @> :steams)
SELECT pf.id, pf.match_id, pf.flag_reason, pf.created_at, pf.reviewed_at, count(*) OVER () total,
       (m.invalidated_at IS NULL) game_valid,
       count(*) FILTER (WHERE m.invalidated_at IS NOT NULL) OVER () invalid_total
  FROM pf
  JOIN matches m ON m.id = pf.match_id
 WHERE m.is_ranked IS TRUE
   AND m.ended_at >= CAST(:since AS timestamptz)
   AND m.ended_at <= CAST(:now AS timestamptz)
 ORDER BY pf.created_at DESC LIMIT CAST(:lim AS int)"""


SPLIT = ("named", "source", "unnamed")          # strongest first


def player_class(about_state, role):
    """How one finding counts for one player of its game (CONTRACT v3 item
    3): "named" when it names this player; "source" when it names nobody and
    was raised from this player's record; "unnamed" when it names nobody
    otherwise; None when it names the other player."""
    if about_state == "named":
        return "named" if role == "marked" else None
    if about_state == "source" and role == "source":
        return "source"
    return "unnamed"


def split_games(classes):
    """{"games_named", "games_source", "games_unnamed"} from {game: set of
    classes}: each game once, under its strongest class."""
    out = {"games_" + c: 0 for c in SPLIT}
    for cs in classes.values():
        for c in SPLIT:
            if c in cs:
                out["games_" + c] += 1
                break
    return out


BY_CHECK_MAX = 4


def by_check_rows(mine, check_games, rules_by_id):
    """A /players row's `by_check`: the checks whose findings name this
    player, with this player's games of each; the check that names players
    in the fewest games of the window first (then rule id), at most
    BY_CHECK_MAX. `mine` and `check_games` map rule id -> set of games."""
    out = []
    for rid in sorted(mine, key=lambda x: (len(check_games.get(x, ())), x))[:BY_CHECK_MAX]:
        rule = rules_by_id.get(rid)
        out.append({"rule_id": rid, "label": rule_label(rule) if rule is not None else "Retired check",
                    "grade": rule_grade(rule), "games": len(mine[rid])})
    return out


def players_order(p):
    """The /players order: games naming the player, then games raised from
    their record, then games where a finding names nobody; then findings."""
    return (-p["games_named"], -p["games_source"], -p["games_unnamed"], -p["findings"],
            p["steam_id"] or "")


def _class_of(it, steam):
    me = next((p for p in it["players"] if p["steam_id"] == steam), None)
    if me is None:
        return None
    return player_class(it.get("about_state"), me.get("role"))


def games_split(steam, items):
    classes = {}
    for it in items:
        c = _class_of(it, steam)
        if c is not None and it["game"]:
            classes.setdefault(it["game"]["match_id"], set()).add(c)
    return split_games(classes)


def _counts_for(player_id, steam, items, base_ids):
    """by cheat: findings and distinct games that count for this player (a
    finding that names the other player does not), split three ways. A game
    counts for a cheat only through a finding whose id is in `base_ids`, the
    findings whose game is in their check's own base (Z5-i: the cheats
    read's rule, in_base_test); every such finding still counts as a finding."""
    out = {k: {"findings": 0, "games": set(), "classes": {}} for k in CHEAT_KEYS}
    for it in items:
        cls = _class_of(it, steam)
        if cls is None:
            continue
        c = out[it["check"]["cheat"]]
        c["findings"] += 1
        if it["game"] and it["id"] in base_ids:
            c["games"].add(it["game"]["match_id"])
            c["classes"].setdefault(it["game"]["match_id"], set()).add(cls)
    return out


def _marks_with_plugin(it, steam):
    """A plugin finding that marks this player: `marked is True` (null is
    never a yes, N5)."""
    return it.get("plugin") is not None and any(
        p["steam_id"] == steam and p["marked"] is True for p in it["players"])


def player_plugins(steam, items):
    """What the player view puts FIRST: each set of plugin names found on
    this player's client (the player's OWN names: by_player, N2), with its
    games and the first and last day seen (game end days, UTC), newest last
    day first."""
    groups = {}
    for it in items:
        if not _marks_with_plugin(it, steam):
            continue
        own = next((b["names"] for b in it["plugin"].get("by_player") or () if b["steam_id"] == steam), [])
        me = next(p for p in it["players"] if p["steam_id"] == steam)
        key = tuple(own)
        g = groups.setdefault(key, {"names": list(key), "shown": names_shown(own),
                                    "sentence": plugin_sentence((me.get("name") or steam) + "'s", own),
                                    "games": set(), "days": set(), "finding_ids": []})
        g["finding_ids"].append(it["id"])
        if it["game"]:
            g["games"].add(it["game"]["match_id"])
            g["days"].add(it["game"]["ended_at"][:10])
    out = []
    for g in groups.values():
        days = sorted(g["days"])
        out.append({"names": g["names"], "shown": g["shown"], "sentence": g["sentence"],
                    "games": len(g["games"]), "first_day": days[0] if days else None,
                    "last_day": days[-1] if days else None, "finding_ids": g["finding_ids"]})
    out.sort(key=lambda g: (g["last_day"] or ""), reverse=True)
    return out


async def build_player(db, request, actor, now=None, args=None):
    """`args`: the handler's own cp_args values (parsed here when None)."""
    now = now or _cp_now()
    a = cp_read_args(request, "player") if args is None else args
    steam, days = a["id"], a["days"]
    p = await _cp_player_id(db, steam)
    since = _since(days, now)
    _w, rs, _r = loaded_rules()
    state, rev = rules_words(_w, rs)
    counts = {r["lane"]: int(r["n"] or 0) for r in await _cp_rows(db, PLAYER_GAMES_SQL,
                                                                  {"pid": str(p["id"]), "since": since,
                                                                   "now": now, "rev": rev})}
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    # C5: the totals, the named games and the plugin history read EVERY finding
    # of the player's window games (up to SITTING_SCAN, said by totals_partial);
    # only the list below is cut at PLAYER_FINDINGS.
    scan = BOUNDS["SITTING_SCAN"]
    rows = await _cp_rows(db, PLAYER_FINDINGS_SQL, dict(base_binds(rules_by_id), pid=str(p["id"]), since=since,
                                                        now=now, rev=rev, lim=scan + 1))
    totals_partial = len(rows) > scan
    rows = rows[:scan]
    total = await _cp_rows(db, PLAYER_FINDINGS_TOTAL_SQL, {"pid": str(p["id"]), "since": since, "now": now,
                                                          "rev": rev})
    findings_total = int(total[0]["n"]) if total else 0
    every = await _finding_items(db, rows, rules_by_id, rs)
    by = _counts_for(p["id"], steam, every, {r["id"] for r in rows if r.get("in_base") is True})
    split = games_split(steam, every)
    plugins = player_plugins(steam, every)
    # a plugin finding that marks this player stands first, then newest first
    items = sorted(every, key=lambda it: 0 if _marks_with_plugin(it, steam) else 1)[:BOUNDS["PLAYER_FINDINGS"]]
    frows = await _cp_rows(db, PLAYER_FLAGS_SQL, {"steams": [steam], "since": since, "now": now,
                                                 "lim": BOUNDS["PLAYER_FINDINGS"]})
    # C7: flagged_matches has no subject column (a row lists the game's
    # participants), so no flag is said to be about this player.
    flags = [{"id": str(f["id"]), "match_id": str(f["match_id"]) if f["match_id"] else None,
              "reason": f["flag_reason"], "created_at": _ae._iso(f["created_at"]),
              "reviewed_at": _ae._iso(f["reviewed_at"]), "about_this_player": None,
              "game_valid": f.get("game_valid") is True}
             for f in frows]
    body = {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev, "days": days,
            "player": {"steam_id": steam, "name": _cp_name(p["display_name"])},
            "games_played": counts.get("games", 0),
            "games_judged": {l: counts.get(l, 0) for l in LANES},
            "games_judged_any": counts.get("any", 0),
            "games_named": split["games_named"], "games_source": split["games_source"],
            "games_unnamed": split["games_unnamed"],
            "by_cheat": [dict({"key": k, "name": CHEAT_NAME[k], "findings": by[k]["findings"],
                               "games": len(by[k]["games"])}, **split_games(by[k]["classes"]))
                         for k in CHEAT_KEYS],
            "plugins": plugins,
            "findings": items,
            "findings_total": findings_total,
            "findings_capped": findings_total > len(items),
            "totals_partial": totals_partial,
            "flags": flags, "flags_total": int(frows[0]["total"]) if frows else 0,
            "flags_on_invalid_games": int(frows[0].get("invalid_total") or 0) if frows else 0}
    return body


@cheat_page_router.get(API_ROOT + "/player", tags=["Admin"])
async def cheat_page_player(request: _CpRequest, db: _CpAsyncSession = _CpDepends(_cp_get_db)):
    parsed = cp_args(request, "player")
    actor = await page_read_audited(request, db, "player", parsed)
    return await build_player(db, request, actor, args=parsed[0])


# -- /players ----------------------------------------------------------------------

# gp reads each side of a game by its own arm (law 4: no OR join over the
# window); the second arm leaves out a game with one player on both sides,
# which the first arm already counted.
PLAYERS_SQL = """
WITH """ + window_cte("m.id, m.player1_id, m.player2_id, m.photon_room_id, m.ended_at") + """,
""" + BASE_CTES + """,
f AS (SELECT f.id, f.rule_id, f.scope, f.domain, f.dedup_key, """ + details_cols() + """, f.flag_id, f.match_id,
             m.player1_id, m.player2_id, m.photon_room_id room,
             """ + in_base_test("f.rule_id", "f.match_id", "m.ended_at") + """ in_base
        FROM seat_evidence_findings f JOIN m ON m.id = f.match_id
       WHERE f.rules_rev = CAST(:rev AS varchar)),
fp AS (SELECT player1_id p FROM f UNION SELECT player2_id FROM f),
gp AS (SELECT x.p, count(*) games FROM (
         SELECT m.player1_id p FROM matches m
          WHERE m.player1_id IN (SELECT p FROM fp) AND """ + WINDOW_GAME + """
         UNION ALL
         SELECT m.player2_id FROM matches m
          WHERE m.player2_id IN (SELECT p FROM fp) AND m.player2_id IS DISTINCT FROM m.player1_id
            AND """ + WINDOW_GAME + """) x
        GROUP BY x.p)
SELECT f.id, f.rule_id, f.scope, f.domain, f.dedup_key, f.details, f.details_text, f.flag_id, f.match_id,
       f.player1_id, f.player2_id, f.room, f.in_base,
       p1.steam_id s1, p1.display_name n1, p2.steam_id s2, p2.display_name n2,
       g1.games g1, g2.games g2
  FROM f
  LEFT JOIN players p1 ON p1.id = f.player1_id
  LEFT JOIN players p2 ON p2.id = f.player2_id
  LEFT JOIN gp g1 ON g1.p = f.player1_id
  LEFT JOIN gp g2 ON g2.p = f.player2_id
 ORDER BY f.id DESC
 LIMIT CAST(:scan AS int)"""


async def build_players(db, request, now=None):
    now = now or _cp_now()
    days = _days(request, 30)
    limit = _int_arg(request, "limit", BOUNDS["PLAYERS_DEFAULT"], 1, BOUNDS["LIMIT_MAX"])
    _w, rs, _r = loaded_rules()
    state, rev = rules_words(_w, rs)
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    scan = BOUNDS["SITTING_SCAN"]
    rows = await _cp_rows(db, PLAYERS_SQL, dict(base_binds(rules_by_id), since=_since(days, now), now=now,
                                                scan=scan + 1, rev=rev))
    # rm R19: one row beyond the scan says whether the scan was cut (an older
    # finding of a player not in the list may then exist)
    scan_capped = len(rows) > scan
    rows = rows[:scan]
    orders = await seat_orders(db, rows, rules_by_id)
    acc = {}
    check_games = {}          # rule id -> games where a finding of it names a player
    for r in rows:
        rule = rules_by_id.get(r["rule_id"])
        cheat = rule_cheat(rule) if rule is not None else "other"
        details = read_details(row_details(r))
        # the finding's about state; `state` stays the rule set's word (rules_words)
        about, marked, witness = "unknown", None, None
        if details is not None:
            about, marked, witness, _rec, _plugin = about_of(rule, r, details, orders=orders)
        for pid, s, n, games in ((r["player1_id"], r["s1"], r["n1"], r["g1"]),
                                 (r["player2_id"], r["s2"], r["n2"], r["g2"])):
            role = ("marked" if marked and str(pid) in marked else
                    "witness" if witness and str(pid) in witness else None)
            cls = player_class(about, role)
            if cls is None:
                continue
            a = acc.setdefault(str(pid), {"steam_id": s, "name": _cp_name(n),
                                          "games_played": int(games or 0), "games": set(),
                                          "findings": set(), "flags": set(), "by_cheat": {}, "classes": {}})
            # R2 37: a finding counts once for a player, whatever the game's two columns hold
            a["findings"].add(r["id"])
            a["games"].add(str(r["match_id"]))
            a["classes"].setdefault(str(r["match_id"]), set()).add(cls)
            # Z5-i: a game counts for a check or a cheat only inside that check's own base
            # (in_base, the cheats read's rule); the check or cheat is still listed with its count
            fired = {str(r["match_id"])} if r.get("in_base") is True else set()
            if cls == "named":
                a.setdefault("by_check", {}).setdefault(r["rule_id"], set()).update(fired)
                check_games.setdefault(r["rule_id"], set()).update(fired)
            a["by_cheat"].setdefault(cheat, set()).update(fired)
            if r["flag_id"] is not None:
                a["flags"].add(str(r["flag_id"]))
    out = []
    for a in acc.values():
        gp = a["games_played"]
        out.append(dict({"steam_id": a["steam_id"], "name": a["name"], "games_played": gp,
                         "games_with_finding": len(a["games"]),
                         "pct": round(100.0 * len(a["games"]) / gp, 2) if gp else None,
                         "findings": len(a["findings"]), "flags": len(a["flags"]),
                         "by_cheat": {k: len(v) for k, v in sorted(a["by_cheat"].items(),
                                                                   key=lambda kv: CHEAT_KEYS.index(kv[0]))},
                         "by_check": by_check_rows(a.get("by_check") or {}, check_games, rules_by_id)},
                        **split_games(a["classes"])))
    out.sort(key=players_order)
    return {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev, "days": days,
            "limit": limit, "scan_capped": scan_capped, "players": out[:limit],
            # R2 45: the ranking reads one player beyond the limit, so a cut list says so;
            # rm R19: a cut scan may have left a player out, so it says so too
            "more": len(out) > limit or scan_capped}


@cheat_page_router.get(API_ROOT + "/players", tags=["Admin"])
async def cheat_page_players(request: _CpRequest, db: _CpAsyncSession = _CpDepends(_cp_get_db)):
    await page_read(request, db, "players")
    return await build_players(db, request)


# -- The operator command ------------------------------------------------------------

CP_CLI_ACCOUNT_SQL = "SELECT id, discord_id FROM players WHERE steam_id = :s AND deleted_at IS NULL"


async def _mint_cli(steam, hours):
    """The operator command's mint: the live account of `steam`, its linked
    Discord id (an account with none is refused), then account_admits, as
    the login and every read do. The token carries that Discord id."""
    from database import async_session
    async with async_session() as db:
        try:
            await cp_limits(db)                  # its first statement too runs under the reads' limits
            row = (await db.execute(_cp_text(CP_CLI_ACCOUNT_SQL), {"s": steam})).mappings().first()
            if row is None:
                print("refused: no live account for that steam id", file=_cp_sys.stderr)
                return 1
            account, d = str(row["id"]), row["discord_id"]
            if not _discord_id_ok(d):
                print("refused: that account has no linked Discord id", file=_cp_sys.stderr)
                return 1
            failed = await account_admits(db, account, steam, d)
        except Exception as exc:         # noqa: BLE001 -- every failed account statement is one refusal
            print("refused: the account check %s; no token is given" % _cli_cause(exc), file=_cp_sys.stderr)
            return 1
        if failed is not None:
            print("refused: that account is not admitted (%s)" % failed, file=_cp_sys.stderr)
            return 1
        try:
            token, exp = mint_token(account, steam, d, hours)
        except ValueError:
            print("refused: a token could not be made (mint_token refused: no signing key, or the hours)",
                  file=_cp_sys.stderr)
            return 1
        try:
            await audit_write(db, steam, "cheat_page_mint", {"via": "operator", "discord_id": d,
                                                             "hours": hours, "exp": exp})
        except Exception as exc:         # noqa: BLE001 -- any failed write is the one refusal below
            cut = (" (cut by the time limits: a lock held on its table, or a slow statement)"
                   if cp_query_cancelled(exc) else "")
            print("refused: the audit row could not be written, so no token is given" + cut, file=_cp_sys.stderr)
            return 1
    print(page_url(token))
    return 0


def _cli_cause(exc):
    """The operator command's stated cause of a failed statement: cut by the
    reads' limits (cp_query_cancelled), or failed, with its class name only
    (never the exception's text)."""
    if cp_query_cancelled(exc):
        return "was cut by the time limits (a lock held on its table, or a slow statement)"
    return "failed (%s)" % type(exc).__name__


def cli(argv):
    """`mint --steam ID [--hours N]`: print the page URL with its fragment."""
    import argparse
    ap = argparse.ArgumentParser(prog="admin_cheat_page")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mint")
    m.add_argument("--steam", required=True)
    m.add_argument("--hours", type=int, default=TOKEN_HOURS)
    a = ap.parse_args(argv)
    if not (a.steam.isascii() and a.steam.isdigit()) or not 1 <= a.hours <= TOKEN_HOURS_MAX:
        print("usage: mint --steam <digits> --hours 1..%d" % TOKEN_HOURS_MAX, file=_cp_sys.stderr)
        return 2
    import asyncio
    return asyncio.run(_mint_cli(a.steam, a.hours))


if __name__ == "__main__":
    _cp_sys.exit(cli(_cp_sys.argv[1:]))
