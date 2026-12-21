"""The cheat page's reads: what the review worker judged, as the Cheats tab in
the mod shows it to an admin.

What this module holds, in one place:

  * the six READS (READS), each a build_* function that builds the JSON body
    of one answer. No route is mounted here: the caller (the tab's door)
    verifies the admin and passes that admin's steam id as the ACTOR.
    `page_read` (the reads of no target) and `page_read_audited` (the reads
    of one game, one player or the findings of one player) take that actor
    as an argument; the second writes the read's audit row (`page_audit`,
    action cheat_tab_read, via "cheat_tab"), committed before any row of the
    target is read (else 503 `audit_unavailable`, or 503 `cheat_page_slow`
    when it cannot be written within the time limits). Then one REPEATABLE
    READ, READ ONLY transaction with a statement time limit, in which the
    whole answer is read (a statement cut by the limit is 503
    `cheat_page_slow`).
  * the PUBLIC table from measure name to cheat and plain words. Measures are
    public code (review_measures, card_measures, combat_measures,
    identity_clock_measures). Rule levels are NOT here: they come from the
    loaded rule set at run time (review_rules.current_rules()) and are shown
    to the admin only, never written into a file.

Judging covers ranked 1v1 games only; /overview says so in its data.

Every query is bounded (a limit with a ceiling, `days` one of BOUNDS["DAYS"])
and binds typed parameters. No LATERAL join (asyncpg): CTEs only. A read of one game, of
one player, or of the findings filtered to one player writes one admin_actions
row (page_audit).
"""

from __future__ import annotations

# Every module-level name is this module's own (an underscore alias): the
# route gate folds each import line that binds a name a route reaches into
# that route's fingerprint (main.py:36), so a shared name here would move
# every route's fingerprint.
import datetime as _dt
import json as _cp_json
import logging as _cp_logging
import re as _cp_re
import time as _cp_time
import uuid as _cp_uuid

from fastapi import HTTPException as _CpHTTPException, Request as _CpRequest
from sqlalchemy import text as _cp_text

import admin_evidence as _ae

_cp_log = _cp_logging.getLogger("admin_cheat_page")

# -- Paths and bounds ----------------------------------------------------------

READS = ("overview", "cheats", "findings", "game", "player", "players")

CP_SLOW = "cheat_page_slow"
CP_AUDIT_REFUSED = "audit_unavailable"

# The one statement time limit of a read's snapshot transaction (begin_snapshot),
# in milliseconds; a statement cut by it answers 503 cheat_page_slow.
CP_STATEMENT_TIMEOUT_MS = 5000
# The one deadline of a whole read (R2 22), in milliseconds from the start of
# its snapshot (begin_snapshot): a statement due past it is not sent, and the
# read answers 503 cheat_page_slow (cp_deadline_check); so does a read whose
# last work ends past it (cp_whole).
CP_REQUEST_MS = 15000
CP_CANCELLED_SQLSTATE = "57014"          # PostgreSQL query_canceled (statement_timeout)
CP_LOCK_SQLSTATE = "55P03"               # PostgreSQL lock_not_available (lock_timeout)

# page_read_audited: the reads that can name one game or one player, and the
# query parameters that name it. A request that sends one of them (non-empty)
# gets its audit row before any row is read. The findings read has no game
# filter; its player filter names one player.
CP_TARGETS = {"game": ("match_id",), "player": ("id",), "findings": ("player",)}
CP_ASKED_MAX = 16                        # parameters kept in an audit row's "asked"
CP_ASKED_CHARS = 64                      # characters kept of each name and value
CP_ASKED_OTHERS = "others"               # "asked"'s list of the query names that have no key of their own: [[name, value], ...]

BOUNDS = {
    "DAYS": (1, 7, 30),              # the windows a read takes; any other `days` is 400
    "OVERVIEW_DAYS": 30,
    "DAILY_DAYS": 30,
    "LIMIT_MAX": 100,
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
    ("other", "Other checks", "Checks their author declared as not tied to one cheat."),
    # round rx, P1(b): a finding whose rule has no declared cheat for its rule set revision
    ("unlabelled", "Unlabelled", "Checks whose author has not declared a cheat for this rule set."),
)
CHEAT_KEYS = tuple(c[0] for c in CHEATS)
CHEAT_NAME = {c[0]: c[1] for c in CHEATS}
UNLABELLED = "unlabelled"
# The keys an author may declare in rule_cheat (migration 447): every key but `unlabelled`.
DECLARED_KEYS = tuple(k for k in CHEAT_KEYS if k != UNLABELLED)

# Measure name (or name prefix) -> (plain words, unit). Public: names and
# meanings only, never a level. The words are one line naming what the
# measure's code computes; no row files a check under a cheat (round rx: a
# finding files under the cheat its rule's author declared, rule_cheat).
#
# Every registered measure has an entry of its own, so that a rule is never
# described by words written for another measure. The one group left is
# `b2.refill.`; a name nothing matches is (None, None), and the page then
# says it has no words for it. A test lists every registered measure with
# its words and is red for one without its own entry.
_GUN_FIELDS = (
    # field, words, unit
    ("mag", "the magazine size", "count"),
    ("rt", "the base reload time", "ms"),
    ("rta", "the reload time added by cards", "ms"),
    ("rtm", "the reload time multiplier", "per mille"),
    ("rexp", "the stated reload time", "ms"),
    ("as", "the base time between shots", "ms"),
    ("mult", "the attack speed multiplier", "per mille"),
    ("cexp", "the stated time between shots", "ms"),
    ("nproj", "the bullets per shot", "count"),
    ("bursts", "the shots per burst", "count"),
    ("tbb", "the time between the shots of a burst", "ms"),
    ("regen", "the ammunition regeneration value", "per mille"),
    ("auto", "whether the gun reloads by itself (1 yes, 0 no)", None),
    ("refresh", "whether damage refreshes the gun (1 yes, 0 no)", None),
    ("charge", "whether the gun charges its shot (1 yes, 0 no)", None),
    ("lock", "whether the gun is locked to its default (1 yes, 0 no)", None),
    ("spr", "the spread of the shots", "milliradians"),
    ("tmpl", "the number of bullet kinds the gun fires", "count"),
)
_SHOT_TOTALS = (
    # field, cheat, words, unit; {who} = the recording player or the other one
    ("cycles", "magazines fired by {who}", "count"),
    ("volleys", "volleys fired by {who} (one press can fire several bullets)", "count"),
    ("units", "ammunition used by {who}", "count"),
    ("noammo", "bullets of {who} that use no ammunition", "count"),
    ("separate", "bullets of {who} from a separate gun, such as a card's", "count"),
    ("gate", "shots of {who} that passed the game's own firing check", "count"),
    ("emit", "attacks {who} sent to the other game", "count"),
    ("atk_msg", "attack messages received from {who}", "count"),
    ("atk_noinit", "attacks of {who} that started no bullet", "count"),
    ("inits_rl", "bullets of {who} started while the empty gun was reloading", "count"),
    ("why_over_mag", "magazines of {who} with more shots than the magazine and its regeneration hold",
     "count"),
    # CloseCycle bit 2: the emptied magazine's shots during the reload went beyond the burst tail the gun
    # allows (a permitted tail shot of the same burst sets no bit)
    ("why_in_reload", "magazines of {who} whose shots during the reload went beyond the burst tail the gun allows",
     "count"),
    ("why_short_gap", "reloads of {who} followed by a shot sooner than the stated reload time",
     "count"),
    ("why_found_reloading", "magazines of {who} in which a shot found the gun reloading", "count"),
    ("why_gate_reloading",
     "magazines of {who} in which a shot passed the firing check while the gun was reloading", "count"),
    ("sum_excess", "shots of {who} beyond the magazine and its regeneration, over the game", "count"),
    # CombatEvidenceCore CloseCycle: the first gap after the magazine emptied, at any magazine end; with no
    # emptied magazine the row holds W gap_none (MEASURE_DEFAULT: no_data)
    ("gap_minus_rexp_min",
     "the shortest time from {who}'s emptied magazine to the next volley, minus the stated reload time", "ms"),
    ("cx_n", "magazines of {who} marked for any reason", "count"),
    ("cx_volleys", "volleys of {who} in the marked magazines", "count"),
    ("cx_units", "ammunition used by {who} in the marked magazines", "count"),
    ("rf_idle", "refills of {who} with no magazine in use", "count"),
)
# Totals a record never counts for that gun: a record counts the attacks a
# player sends (emit, gate) only for its own player's gun, and the attack
# messages it receives (atk_msg) only for the other player's gun
# (CombatEvidenceCore.cs, the account's Own flag).
_SHOT_ZERO = {
    ("tot_s", "atk_msg"): "attack messages received from this player, always 0 here (the other player's record "
                          "counts them)",
    ("tot_o", "emit"): "attacks the other player sent, always 0 here (only their own record counts them)",
    ("tot_o", "gate"): "shots of the other player that passed the firing check, always 0 here (only their own "
                       "record counts them)",
}
_COST_WORDS = (
    ("calls", "times the recording code ran", "count"),
    ("total_us", "the total time the recording code took", "microseconds"),
    ("max_us", "the longest runs of the recording code, added up", "microseconds"),
    ("faults", "errors inside the recording code", "count"),
)
_LIST_WORDS = (
    ("tb", "the time totals per point"), ("rx_s", "this player's reactions"), ("rx_o", "the other player's reactions"),
    ("gun_s", "this player's gun values"), ("gun_o", "the other player's gun values"),
    ("ivl_s", "this player's times between shots"), ("ivl_o", "the other player's times between shots"),
    ("cx_s", "this player's marked magazines"), ("cx_o", "the other player's marked magazines"),
    ("sh_s", "this player's shots"), ("sh_o", "the other player's shots"),
    ("p3top", "the largest bullet differences"), ("p3tb", "target bounces"), ("p3ht", "the largest homing turns"),
    ("b5_s", "this player's blocks"), ("b5_o", "the other player's blocks"), ("b5_h", "hit decisions"),
    ("b5_c", "shots that reached this player"), ("b5_r", "refused block presses"),
    ("push_s", "pushes on this player"), ("push_o", "pushes on the other player"),
    ("vchg", "changes to a bullet's flight"), ("bsel", "bounce targets"),
    ("ch_s", "the hit timings on this player"), ("ch_o", "the hit timings on the other player"),
    ("bd_s", "this player's deaths"), ("bd_o", "the other player's deaths"),
)
_LOST_WORDS = (
    ("mask", "bullets whose steering was not read"), ("aim", "aim samples"), ("res", "bullet comparisons"),
    ("pack", "bullet update packets"), ("vol_s", "this player's volleys"), ("vol_o", "the other player's volleys"),
    ("wait", "pushes waiting for their result"), ("c_unpaired", "hit messages with no matching contact"),
    ("c_outside", "hit messages whose contact was already matched"), ("push_expired", "hits whose push never came"),
    ("force_unkeyed", "pushes with no matching hit"), ("unkeyed", "events with no matching bullet or press"),
    ("ray_full", "sight checks with too many objects in the way"),
    ("res_mask_unknown", "bullet comparisons with unknown steering"),
    ("res_incomparable", "bullet comparisons across a map edge bounce"),
    ("mask_unscanned", "bullets gone before their steering was read"),
)

MEASURES = (
    # seat evidence (review_measures.py); "the other player's game" is the
    # record's opponent, "this player" the one whose game sent the record
    ("seat.index", "which of the two records this is", None),
    ("seat.record_conflict", "two different records sent for one player", None),
    # the registry tuple holds the dll file's digest (empty unless the file was read) and has release and beta rows
    ("seat.build_registered",
     "whether the stated mod build and its file digest are registered (release or beta)", None),
    ("seat.build_version", "the mod version the record states", None),
    ("seat.build_variant", "the kind of mod build the record states", None),
    ("seat.build_commit", "the source revision the mod build states", None),
    ("seat.build_header_match",
     "whether the record and the request it came with state the same mod version", None),
    ("seat.build_relayed_match",
     "whether the mod build (version, kind and source revision) the other player's game saw is the one the record "
     "states", None),
    ("seat.build_differs",
     "in what the stated mod build differs from what the server and the other player saw", None),
    ("seat.dll_state", "whether the mod could read its own file", None),
    ("seat.compat", "the mod's own check for other plugins", None),
    ("seat.published_hits", "hits the other player's game published", "count"),
    # SeatEvidence.cs HitEnter: imp[2] counts distinct bullets of unblocked hits; dec[0] and imp[0] count every hit
    ("seat.observed_hits", "distinct bullets this player's game saw hit this player unblocked", "count"),
    ("seat.decided_hits", "hits on the other player that this player's game decided, blocked ones included",
     "count"),
    ("seat.other_received_hits",
     "hits from this player that the other player's game recorded, blocked ones included", "count"),
    ("seat.published_fps", "the frame rate the other player's game published", "frames per second"),
    ("seat.cadence_interval_median", "the middle time between the other player's network updates", "ms"),
    # both are [this player's rounds won, the other player's rounds won]
    ("seat.rounds_recorded", "the rounds won as the record holds them: this player's, then the other's",
     "count"),
    ("seat.rounds_match", "the rounds won in the game's result: this player's, then the other's", "count"),
    # blocks_case_*: only blocks followed by a hit that went through (review_measures.classify_blocks); a and b
    # need the hit in the other player's sent list and the block in its received list (_shooter_case): a = the
    # block arrived after that game decided the hit, b = it arrived no later and did not start
    ("seat.blocks_case_a_late",
     "this player's blocks followed by a hit that went through, which reached the other game late, after it decided "
     "the hit", "count"),
    ("seat.blocks_case_b",
     "this player's blocks followed by a hit that went through, which the other game had by the hit decision and "
     "did not start", "count"),
    ("seat.blocks_case_c",
     "this player's blocks during which the other player's game let a hit through", "count"),
    ("seat.shooter_block_faults",
     "this player's right-click blocks the other player's game received and did not start", "count"),
    # review_measures.blocks_missing: window-opening blocks only; a block within the in-flight span before this
    # player's latest sent-block or received-hit stamp is left out (that stamp, not the game's end), and a
    # received list with omissions gives 0
    ("seat.blocks_unrecorded_by_other",
     "window-opening blocks the other record lacks, bar any in flight at this player's latest sent block or "
     "received hit", "count"),
    ("game.age_sum_buckets", "time slots in which the network delay could be compared", "count"),
    # age_sum: per time slot the two directions added; the value is the MIDDLE over the slots (review_measures.age_sum)
    ("game.age_sum_min_median",
     "the middle, over the time slots, of each slot's lowest network delay, both ways added", "ms"),
    ("game.age_sum_median",
     "the middle, over the time slots, of each slot's middle network delay, both ways added", "ms"),
    ("game.age_sum_budget", "the network delay the two players' pings allow", "ms"),
    ("game.age_sum_excess", "the network delay between the two players beyond what their pings allow",
     "ms"),
    ("game.drift_first", "the other player's clock rate measured by the first player's game",
     "hundredths of a ppm"),
    ("game.drift_second", "the other player's clock rate measured by the second player's game",
     "hundredths of a ppm"),
    ("game.drift_sum", "the two clock rate measurements added (two honest clocks give about zero)",
     "hundredths of a ppm"),
    ("game.drift_sign", "how to read the sign of the clock rate", None),
    # card evidence (card_measures.py)
) + tuple(
    ("b4.rar.%s.%s" % (part, rar), words % rar, "count" if part != "dev" else "standard deviations")
    # card_measures: the rarity sums run over counted hands only (a hand left out adds nothing)
    for part, words in (("obs", "%s cards offered in counted hands"),
                        ("exp", "%s cards the game's draw should offer in counted hands"),
                        ("var", "the normal spread (variance) of %s cards offered in counted hands"),
                        ("dev", "%s cards offered in counted hands against what the game's draw should offer"))
    for rar in ("common", "uncommon", "rare")
) + (
    ("b4.rar.games", "games counted for the card rarities, games whose hands were all left out included",
     "count"),
    ("b4.rar.hands", "offered hands counted for the card rarities", "count"),
    ("b4.rar.slots", "offered cards counted for the card rarities", "count"),
    ("b4.rar.notrun", "offered hands left out of the card rarities", "count"),
    ("b4.rar.meas", "whether the card rarities come from the other player's record", None),
    ("b4.rar.paired", "whether both players' records cover the card rarities", None),
    ("b4.hand.recorder", "which record the offered hand comes from", None),
    ("b4.hand.meas", "the seat whose offered hand is measured", None),
    ("b4.hand.phase", "the number of the pick phase", None),
    ("b4.hand.deal", "which deal of its pick phase the hand is", None),
    ("b4.hand.n", "the number of cards in the offered hand", "count"),
    ("b4.hand.n_exp", "the number of card places the game stated", "count"),
    ("b4.hand.n_reg", "the number of card places the released game has", "count"),
    ("b4.hand.size", "whether the offered hand has another size than the game states (1 yes, 0 no)",
     None),
    ("b4.hand.unres", "offered cards that are not in the recorded card list", "count"),
    ("b4.hand.notpool", "offered cards whose place, name or rarity does not match the game's card pool",
     "count"),
    ("b4.hand.dup", "copies of a card offered again in one hand, after its first", "count"),
    ("b4.hand.heldrej", "offered cards the held-card rule should have refused", "count"),
    ("b4.hand.w0", "offered cards of a rarity the draw never gives", "count"),
    # card_measures: spx = created minus shown (either sign, other players' cards left out); spo =
    # int(bool(sp)): 1 when the record's created-card list of the hand holds an entry, whatever the hand
    ("b4.hand.spx", "cards created for the hand minus the cards in it", "count"),
    ("b4.hand.spo",
     "whether the hand's created-card list in the record is not empty (1 yes, 0 no)", None),
    ("b4.hand.ds0", "whether someone other than the picker created a card or sent the pick (1 yes, 0 no)",
     None),
    ("b4.hand.picked", "whether a card was picked from the hand (1 yes, 0 no)", None),
    ("b4.hand.notrun", "card checks that could not run on the hand", "count"),
    ("b4.hand.eligible", "whether the hand can be counted for the card rarities (1 yes, 0 no)", None),
    ("b4.pick.out", "whether the picked card was not in the offered hand (1 yes, 0 no)", None),
    ("b4.pick.slot", "whether the stated place of the pick is not the picked card's (1 yes, 0 no)",
     None),
    ("b4.pick.who", "whether the pick names another player than the hand's (1 yes, 0 no)", None),
    ("b4.ph.recorder", "which record the pick phase comes from", None),
    ("b4.ph.phase", "the number of the pick phase", None),
    ("b4.ph.role", "the player whose pick phase it is", None),
    ("b4.ph.last", "whether it is the last recorded pick phase (1 yes, 0 no)", None),
    ("b4.ph.dvp", "hands dealt in a pick phase, minus the picks it allows", "count"),
    ("b4.ph.picker", "whether a pick phase opened for the wrong player (1 yes, 0 no)", None),
    # card_measures _phase_rows: not done and not exempt; a record stating a cut game exempts its last phase
    ("b4.ph.notdone",
     "whether a pick phase is recorded unfinished, except the last phase of a record that states a cut game "
     "(1 yes, 0 no)", None),
    ("b4.rec.index", "which card record this is", None),
    ("b4.rec.inc", "what the card record says it is missing", None),
    ("b4.rec.conflict", "two different card records sent for one player (1 yes, 0 no)", None),
    ("b4.rec.unreg", "whether the record's card pool is one the server does not know (1 yes, 0 no)", None),
    ("b4.rec.census", "whether the server knows the record's card pool in full (1 yes, 0 no)", None),
    ("b4.rec.hands", "offered hands in the card record", "count"),
    ("b4.rec.cut", "whether the game ended before its result (1 yes, 0 no)", None),
    ("b4.rec.notrun_hands", "offered hands that some card check could not run on", "count"),
    ("b4.rec.uncovered", "parts of the card record that are not complete", "count"),
    ("b4.app.unpaired", "cards added in play without a recorded pick", "count"),
    ("b4.app.offline", "cards added through the game's offline path", "count"),
    ("b4.sc.rule", "whether the record's Same Cards setting differs from the series' (1 yes, 0 no)", None),
    ("b4.sc.norule", "cards marked as shared in a series without Same Cards", "count"),
    ("b4.sc.open", "Same Cards opening cards that differ between the two players", "count"),
    ("b4.sc.k", "later Same Cards cards that differ between the two players without a reason", "count"),
    ("b4.report.picks.self.rec", "this player's recorded picks missing from the game report", "count"),
    ("b4.report.picks.self.rep", "this player's cards in the game report with no recorded pick",
     "count"),
    ("b4.report.picks.meas.rec", "the other player's recorded picks missing from the game report",
     "count"),
    ("b4.report.picks.meas.rep", "the other player's cards in the game report with no recorded pick",
     "count"),
    ("b4.game.records", "card records of the game", "count"),
    ("b4.game.paired", "whether both players sent a card record (1 yes, 0 no)", None),
    # a hand pairs by its deal and the same view id in both records (card_measures.card_view)
    ("b4.pair.n", "hands both players recorded under the same view id", "count"),
    ("b4.pair.unpair", "hands that could not be paired: recorded by one player only, or without the same "
     "view id", "count"),
    ("b4.pair.phase", "the number of the pick phase both players recorded", None),
    ("b4.pair.deal", "which deal of its pick phase both players recorded", None),
    ("b4.pair.slot", "cards of one hand that differ between the two records", "count"),
    ("b4.pair.pick", "whether the two records name different picks (1 yes, 0 no)", None),
    ("b4.pair.held", "whether the two records name different held cards (1 yes, 0 no)", None),
    ("b4.pair.spawn", "whether the two records count different numbers of created cards (1 yes, 0 no)",
     None),
    # combat evidence (combat_measures.py)
    ("b1.react.first", "the time from the other player coming into sight to the first shot", "ms"),
    ("b1.react.aim_on", "the time from the other player coming into sight to the aim being on them", "ms"),
    ("b1.react.err", "the aim's error when the other player came into sight", "milliradians"),
    ("b1.react.account", "whose record the reaction comes from", None),
    ("b1.hist.compatible", "whether the two records' aim counts can be compared", None),
    ("b1.hist.meas_volleys", "volleys with an aim reading in the other player's record", "count"),
    ("b1.hist.self_volleys", "volleys with an aim reading in the shooter's own record", "count"),
    # combat_measures SPEC a1sum: per set n (samples), mean and sd (milliradians), no_sight (samples): mixed units
    ("rec.a1sum",
     "aim error summaries of this player's aim and the other player's aim at them (samples, average, spread, "
     "unsighted)", None),
    ("b2.cycle.account", "whose record the magazine comes from", None),
    ("b2.cycle.pid0", "the first bullet of the magazine", None),
    ("b2.cycle.partner_absent", "which record lacks the magazine", None),
    ("b2.cycle.end", "how the magazine ended", None),
    ("b2.cycle.units", "ammunition used from one magazine", "count"),
    ("b2.cycle.mag_plus_regen", "the magazine size plus the ammunition regained", "count"),
    ("b2.cycle.excess", "ammunition used beyond the magazine and its regeneration", "count"),
    ("b2.cycle.regen", "ammunition regained during the magazine", "count"),
    ("b2.cycle.regen_stated", "ammunition regained as the record states it", "count"),
    ("b2.cycle.tail", "ammunition the empty gun still allows, such as the rest of a burst", "count"),
    # combat_measures W["why"]: bits of unrelated reasons (1 over the magazine; 2, 4, 8, 16 reload reasons)
    ("b2.cycle.why",
     "why the magazine was marked: a code adding 1 for too many shots and 2, 4, 8 or 16 for reload reasons", None),
    ("b2.cycle.in_rl", "ammunition used after the magazine ran out, while the gun was reloading",
     "count"),
    ("b2.cycle.gap_first", "the time from the magazine's last shot to the next volley", "ms"),
    ("b2.cycle.gap_second", "the time from the magazine's last shot to the second volley after it",
     "ms"),
    ("b2.cycle.gap_third", "the time from the magazine's last shot to the third volley after it",
     "ms"),
    ("b2.cycle.rexp", "the gun's stated reload time", "ms"),
    ("b2.shot.d_ammo", "the ammunition left at a shot, the shooter's record minus the other's",
     "count"),
    ("b2.shot.d_reloading", "whether the gun was reloading at a shot, the shooter's record minus the"
     " other's", None),
    # the counter is -1 on a gun that is not reloading, and the difference takes that -1 in
    ("b2.shot.d_counter",
     "the reload time left at a shot (-1 when not reloading), the shooter's record minus the other's", "ms"),
    ("b2.shot.d_first", "the first-bullet-of-its-volley mark (1 yes, 0 no), the shooter's record minus the"
     " other's", None),
    ("b2.shot.absent", "which of the two records lacks a shot", None),
    # combat_measures W["fl"]: bits of unrelated facts, one of them a reload state: no one cheat
    ("b2.shot.owner_gate_flags",
     "how the shot was fired: a code adding 1 forced, 2 ammunition used, 4 reloading, 8 no ammunition, 16 other gun",
     None),
    ("b2.shot.owner_since", "the time since the shooter's previous attack", "ms"),
) + tuple(
    ("b2.stat.%s.%s" % (part, f), words + whose, unit)
    for part, whose in (("self", " in the shooter's own record"), ("meas", " in the other player's record"))
    for f, words, unit in _GUN_FIELDS
) + tuple(
    ("b2.stat.d_" + f, words + ", the shooter's record minus the other's", unit)
    for f, words, unit in _GUN_FIELDS
) + (
    ("b2.stat.fields_differing", "the names of the gun values on which the two records differ", None),
    ("b2.ivl.gmin", "the shortest time between two volleys", "ms"),
    ("b2.ivl.vmax", "the most volleys inside one stated time between shots", "count"),
    ("b2.ivl.cexp_min", "the shortest stated time between shots", "ms"),
    ("b2.ivl.vexp", "the volleys the gun allows inside one stated time between shots", "count"),
    ("b2.ivl.refreshes", "times a card refreshed the gun", "count"),
    ("b2.ivl.account", "whose record the times between shots come from", None),
    ("b2.refill.", "a reload against the gun's stated reload time", "ms"),
    ("b2.refill.self_rl_g", "the reload time in the shooter's record, on the game clock", "ms"),
    ("b2.refill.self_rl_s", "the reload time in the shooter's record, on the shared server clock",
     "ms"),
    ("b2.refill.self_rl_r", "the reload time in the shooter's record, in real time", "ms"),
    ("b2.refill.meas_rl_g", "the reload time in the other player's record, on the game clock", "ms"),
    ("b2.refill.meas_rl_s",
     "the reload time in the other player's record, on the shared server clock", "ms"),
    ("b2.refill.meas_rl_r", "the reload time in the other player's record, in real time", "ms"),
    # combat_measures refill pair: each d_ is the shooter's value minus the other record's
    ("b2.refill.d_rl_g",
     "the reload time on the game clock, the shooter's record minus the other's", "ms"),
    ("b2.refill.d_rl_s",
     "the reload time on the shared server clock, the shooter's record minus the other's", "ms"),
    ("b2.refill.d_rl_r", "the reload time in real time, the shooter's record minus the other's",
     "ms"),
    ("b2.refill.d_st_end",
     "the end stamp of a refill entry, which a point's end can close too, the shooter's record minus the other's", "ms"),
    ("b2.refill.owner_only_units", "ammunition refilled only in the shooter's own record", "count"),
    ("b2.refill.meas_only_units", "ammunition refilled only in the other player's record", "count"),
    ("b2.regen.amt", "ammunition regained at once", "count"),
    # the gun's mark moves on a shot, a refill, a regain or a redraw (CombatEvidence Mark), not on regains only
    ("b2.regen.gap_g",
     "the time from the gun's previous shot, refill, regain or redraw to regained ammunition, on the game clock", "ms"),
    ("b2.regen.gap_s",
     "the time from the gun's previous shot, refill, regain or redraw to regained ammunition, on the server clock",
     "ms"),
    ("b2.regen.gap_r",
     "the time from the gun's previous shot, refill, regain or redraw to regained ammunition, in real time", "ms"),
    ("b2.regen.stream_whole", "whether every regain of ammunition was recorded", None),
    ("b2.atk.d_count", "attacks the shooter sent, minus attacks the other player's game received",
     "count"),
    ("b2.totals.d_units", "ammunition used over the game, the shooter's record minus the other's",
     "count"),
    ("b2.direction.case", "whether the two records of the shots agree", None),
    ("b2.direction.differs_by", "in what the two records of the shots differ", None),
    ("b3.top.d_perp", "how far a bullet was to the side of the path the game gives it",
     "hundredths of a map unit"),
    ("b3.top.d_along", "how far a bullet was ahead on the path the game gives it",
     "hundredths of a map unit"),
    ("b3.top.ang", "the angle between a bullet's flight and the one the game gives it", "milliradians"),
    ("b3.top.mask", "the cards that can steer the bullet (a code)", None),
    ("b3.top.speed", "the bullet's speed", "hundredths of a map unit per second"),
    ("b3.top.dt", "the time between the two states of the bullet that were compared", "ms"),
    # combat_measures W["cause"]: bits of unrelated causes, most of them the game's own physics: no one cheat
    ("b3.vchange.cause",
     "what changed a bullet's flight in the shooter's game: a code adding causes, most of them the game's physics",
     None),
    ("b3.vchange.turn_mrad", "how far a bullet turned at a change in the shooter's game", "milliradians"),
    ("b3.bounce.target", "whom a bouncing bullet chose as its target", None),
    ("b3.bounce.nearer", "which player was nearer to the bounce", None),
    ("b3.bounce.meas_gap", "the time from a bounce to the bullet's next recorded flight, in the other player's"
     " record", "ms"),
    ("b3.tb.gap", "the time from a bounce to the bullet's next recorded flight, new direction or not", "ms"),
    ("b3.tb.min_gap", "the shortest time from a bounce to the bullet's next recorded flight, new direction or not",
     "ms"),
    ("b3.tb.has_retarget", "whether the bullet took a new direction after the bounce (1 yes, 0 no)", None),
    # combat_measures bounce replay: `me` is the measuring record's own player, whatever the bounce's target
    ("b3.tb.ang_to_me",
     "the angle between a bounced bullet's new direction and the player whose record this is", "milliradians"),
    ("b3.hm.ratio_pm", "one homing bullet's largest turn, against the turn its cards allow", "per mille"),
    ("b3.hm.max_ratio_pm", "the largest turn of a homing bullet, against the turn its cards allow",
     "per mille"),
    ("b3.hm.hist", "updates of homing bullets counted by how much the bullet turned", "count"),
    ("b3.hm.packages", "updates received for the homing bullet", "count"),
    ("b3.counts",
     "the record's counters about the other player's bullets: seen, steered, hits checked, bounces, updates, dropped",
     None),
    ("b5.contact.since_c", "the time from a block to the shot that reached the blocking player", "ms"),
    ("b5.contact.since_ms",
     "the time from a block to the hit decision, as the shooter's game saw the block", "ms"),
    ("b5.contact.own_since", "the time from a block to the hit message, in the blocking player's game",
     "ms"),
    ("b5.contact.pred_since",
     "the time from a block to the hit decision, corrected for the network delay", "ms"),
    ("b5.contact.contact_to_decision", "the time from the shot reaching the player to the hit decision",
     "ms"),
    ("b5.pair.d_open", "the start of a block, the shooter's record minus the blocking player's", "ms"),
    ("b5.pair.d_len", "the length of a block, the shooter's record minus the blocking player's", "ms"),
    ("b5.pair.d_len_g",
     "the length of a block on the game clock, the shooter's record minus the blocking player's", "ms"),
    # combat_measures blocks: fb is the sum of the two games' frame COUNTS (fr), and d_pred -/+ fb
    ("b5.pair.d_pred_lo",
     "the start of a block minus the expected start, less the frame counts of the two games", "ms"),
    ("b5.pair.d_pred_hi",
     "the start of a block minus the expected start, plus the frame counts of the two games", "ms"),
    ("b5.pair.frame_bound", "the frame counts of the two games during a block, added", "count"),
    ("b5.refused.since_prev", "the time since the last block at a press the game refused", "ms"),
    ("b5.refused.cd", "the block's cooldown at a press the game refused", "ms"),
    ("b5.ctl.cd", "the block's cooldown", "ms"),
    ("b5.ctl.gap_prev", "the time since the last block", "ms"),
    ("b5.ctl.len_g", "the length of a block on the game clock", "ms"),
    ("b5.ctl.reopen", "whether a block started again while it was up (1 yes, 0 no)", None),
    ("b5.ctl.scale_pm", "the game's speed at a block", "per mille"),
    ("b5.ctl.press", "the key press of a block, against its sending", "ms"),
    ("b5.ctl.fr", "frames a block was up", "count"),
    ("b5.ctl.cd_c", "the block's cooldown in the shooter's game", "ms"),
    ("b5.ctl.gap_prev_s", "the time since the last block, in the shooter's game", "ms"),
    ("b5.ctl.len_cg", "the length of a block on the shooter's game clock", "ms"),
    ("b5.ctl.started", "whether a block started in the shooter's game (1 yes, 0 no)", None),
    ("b5.ctl.reopen_c", "whether a block started again while it was up in the shooter's game (1 yes, 0 no)",
     None),
    ("b5.ctl.ta", "the time a block took to reach the shooter's game", "ms"),
    ("b5.ctl.o_pred", "the expected start of a block, against its sending", "ms"),
    ("b5.push.d_fx", "the sideways push of a hit, one record minus the other", "hundredths"),
    ("b5.push.d_fy", "the upward push of a hit, one record minus the other", "hundredths"),
    ("b5.push.d_vax", "the sideways speed after a push, one record minus the other",
     "hundredths of a map unit per second"),
    ("b5.push.d_vay", "the upward speed after a push, one record minus the other",
     "hundredths of a map unit per second"),
    ("b5.push.mass", "the mass of the pushed player", "hundredths"),
    ("b5.chain.msg_transit", "the time a hit message took to arrive", "ms"),
    ("b5.chain.dmg_transit", "the time a damage message took to arrive", "ms"),
    ("b5.chain.decision_to_screen", "the time from a hit decision to the hit on the other screen", "ms"),
    ("b5.chain.hp_to_frame", "the time from the health change to the frame that showed it", "ms"),
    ("tb.point.game_real", "the game clock against real time (1000 is equal)", "per mille"),
    ("tb.point.srv_real", "the shared server clock against real time (1000 is equal)", "per mille"),
    ("tb.point.base", "the game's base speed (1000 is normal)", "per mille"),
    ("tb.point.game", "the length of a point on the game clock", "ms"),
    ("tb.point.srv", "the length of a point on the shared server clock", "ms"),
    ("tb.point.slow", "the time a point ran in the game's slow motion", "ms"),
    ("tb.point.ramp", "the time a point ran while the game's speed was changing", "ms"),
    ("tb.point.clamp", "the time a point lost to frames longer than the game allows", "ms"),
    ("tb.point.real", "the length of a point in real time", "ms"),
    ("tb.point.frames", "the frames of a point", "count"),
    ("tb.point.dt_med_us", "the middle frame length of a point", "microseconds"),
    ("tb.point.dt_max_us", "the longest frame of a point", "microseconds"),
    ("tb.point.ps", "the start of the point on the shared server clock", "ms"),
    ("death.boundary.cause", "what a death was recorded as (a code)", None),
    ("death.boundary.edge", "the map edge a player died at (a code)", None),
    ("death.boundary.recent_hits", "hits listed just before a death", "count"),
    ("death.boundary.d_px", "the place of a death, one record minus the other", "hundredths of a map unit"),
    ("death.boundary.push_unlisted", "hits just before a death that have no recorded push", "count"),
    ("rec.b5_tot.own_blocks", "this player's blocks", "count"),
    ("rec.b5_tot.other_blocks", "the other player's blocks that arrived", "count"),
    ("rec.b5_tot.own_refused", "this player's block presses the game refused", "count"),
    ("rec.b5_tot.own_gaps_below_cd", "this player's blocks sooner than the block's cooldown", "count"),
    ("rec.b5_tot.other_gaps_below_cd", "the other player's blocks sooner than the block's cooldown",
     "count"),
    ("rec.b5_tot.copy_starts_failed",
     "the other player's blocks that arrived and did not start in this player's game", "count"),
    ("rec.b5_tot.contacts", "shots that reached the player, blocked or not", "count"),
    ("rec.b5_tot.contacts_in_own_window", "shots that arrived just after the player's own block",
     "count"),
) + tuple(
    ("rec.%s.%s" % (key, f), _SHOT_ZERO.get((key, f)) or words.replace("{who}", who), unit)
    for key, who in (("tot_s", "this player"), ("tot_o", "the other player"))
    for f, words, unit in _SHOT_TOTALS
) + (
    ("rec.tb_tot.game", "the game's length on the game clock", "ms"),
    ("rec.tb_tot.srv", "the game's length on the shared server clock", "ms"),
    ("rec.tb_tot.slow", "the time the game ran in slow motion", "ms"),
    ("rec.tb_tot.ramp", "the time the game ran while its speed was changing", "ms"),
    ("rec.tb_tot.clamp", "the time the game lost to frames longer than it allows", "ms"),
    ("rec.tb_tot.base_changes", "changes of the game's base speed", "count"),
    ("rec.tb_tot.real", "the game's length in real time", "ms"),
    ("rec.tb_tot.frames", "the frames of the game", "count"),
    ("rec.tb_tot.points", "the points of the game", "count"),
    ("rec.p3n.seen", "the other player's bullets seen", "count"),
    ("rec.p3n.steer", "the other player's bullets with a card that steers them", "count"),
    ("rec.p3n.hits_checked", "the other player's hits the record counted as compared, the comparison run or not",
     "count"),
    # CombatEvidence.cs P3n[3] and P3n[4] count each bounce (EdgeBounceBody, TargetBounceBody), not each bullet
    ("rec.p3n.edge", "bounces of the other player's bullets at the map's edge, each bounce counted", "count"),
    ("rec.p3n.target", "bounces of the other player's bullets toward a target, each bounce counted", "count"),
    ("rec.p3n.sync", "updates received for the other player's bullets", "count"),
    ("rec.p3n.evicted", "the other player's bullets followed no longer, to make room", "count"),
    ("rec.p3self.own", "this player's own bullets", "count"),
    ("rec.p3self.steer_a", "this player's bullets with homing", "count"),
    ("rec.p3self.steer_b", "this player's bullets with target bounce", "count"),
    ("rec.p3self.steer_c", "this player's bullets with a map edge bounce", "count"),
    ("rec.p3self.steer_d", "this player's bullets steered by remote", "count"),
    ("rec.p3self.steer_e", "this player's bullets that dodge", "count"),
    ("rec.p3self.steer_f", "this player's bullets with a flight pattern of their own, such as a wave",
     "count"),
    ("rec.p3self.steer_g", "this player's bullets that drill through walls", "count"),
    ("rec.p3self.steer_h", "this player's bullets that speed up", "count"),
    ("rec.p3self.own_target_bounces", "target bounces of this player's own bullets", "count"),
    ("rec.r_tot.push_own", "pushes on this player", "count"),
    ("rec.r_tot.push_other", "pushes on the other player", "count"),
    ("rec.r_tot.vchg", "changes to the flight of this player's bullets", "count"),
    ("rec.r_tot.bsel", "bounce targets chosen for this player's bullets", "count"),
    ("rec.r_tot.chain_own", "hits on this player followed from message to screen", "count"),
    ("rec.r_tot.chain_other", "hits on the other player followed from decision to message", "count"),
    ("rec.r_tot.death_own", "this player's deaths", "count"),
    ("rec.r_tot.death_other", "the other player's deaths", "count"),
    ("rec.a1_tot.b5_h", "hit decisions on the other player", "count"),
    ("rec.a1_tot.rx_on_s", "times the other player came into this player's sight", "count"),
    ("rec.a1_tot.rx_on_o", "times this player came into the other player's sight", "count"),
    ("rec.a1_tot.rx_samples", "sight checks made", "count"),
    ("rec.l_hat", "the one-way network delay, half the middle ping", "ms"),
    ("rec.frame_p50_us", "the middle frame length", "microseconds"),
    ("rec.caps", "which parts the combat record holds (a code)", None),
    ("rec.t0", "the start of the game on the shared server clock", "ms"),
    ("rec.t0_src", "where the start of the game was read from", None),
    ("rec.listed", "the entries in each list of the combat record", "count"),
    ("rec.faults", "faults found in the combat record", None),
) + tuple(
    ("rec.%s.%s" % (key, f), words, unit) for key in ("cost", "cost_a1") for f, words, unit in _COST_WORDS
) + tuple(
    ("rec.omitted." + key, "entries left out of the record: " + words, "count") for key, words in _LIST_WORDS
) + tuple(
    ("rec.drop." + key, "readings the recording code lost: " + words, "count") for key, words in _LOST_WORDS
) + (
    # identity, clock and connection (identity_clock_measures.py). "This
    # player" is the one whose game sent the record; rpc_, gclk_, tdg_, cad_
    # and chain_ measure the OTHER player's game (OTHER_PLAYER_MEASURES)
    ("ic.seat.index", "which of the two records this is", None),
    ("ic.seat.record_conflict", "two different identity records sent for one player", None),
    ("ic.seat.conn_class", "the kind of address range the connection came from", None),
    ("ic.seat.conn_ranges", "the address range list the connection was read with", None),
    ("ic.seat.build_registered",
     "whether the stated mod build and its file digest are registered (release or beta)", None),
    ("ic.seat.build_source", "the list (release or beta) the stated mod build is registered in",
     None),
    ("ic.seat.build_header_match",
     "whether the record and the request it came with state the same mod version", None),
    ("ic.seat.build_relayed_match",
     "whether the mod build (version, kind and source revision) the other player's game saw is the one the record "
     "states", None),
    ("ic.seat.chk_runs", "times the mod checked for other plugins", "count"),
    ("ic.seat.chk_findings", "checks that found another plugin", "count"),
    ("ic.seat.chk_not_run", "plugin checks that could not run", "count"),
    ("ic.seat.chk_boots", "plugin checks made at the start of the game program", "count"),
    ("ic.seat.chk_first_change_moment", "when a plugin check first gave another result", None),
    ("ic.seat.proc_not_run_total", "plugin checks that could not run since the game program started",
     "count"),
    ("ic.seat.proc_findings_total",
     "checks that found another plugin since the game program started", "count"),
    # identity_clock_measures: len and names of the record's plug list, as the client listed it
    ("ic.seat.plug_count", "entries in the record's list of loaded plugins", "count"),
    ("ic.seat.plug_names", "the names in the record's list of loaded plugins", None),
    ("ic.seat.asm_total", "code files loaded into the game", "count"),
    ("ic.seat.asm_dynamic", "code files made while the game ran", "count"),
    ("ic.seat.asm_added", "code files loaded after the game began", "count"),
    ("ic.seat.asm_removed", "code files gone since the game began", "count"),
    ("ic.seat.asm_origin_other", "code files loaded from outside the game's folders", "count"),
    ("ic.seat.asm_origin_none", "code files loaded from no file", "count"),
    ("ic.seat.asm_origin_unreadable", "code files whose place could not be read", "count"),
    ("ic.seat.asm_names", "the names of the listed code files", None),
    ("ic.seat.asm_omitted", "code files left out of the record's list", "count"),
    ("ic.seat.gdig_listed", "game and loader files in the record", "count"),
    ("ic.seat.gdig_ok", "game and loader files the mod could read", "count"),
    # icm_gdig_not_ok: every state but ok (no file, read failed, not yet read)
    ("ic.seat.gdig_not_ok",
     "game and loader files the mod has no reading of: missing, failed to read, or not read yet", "count"),
    ("ic.seat.gdig_unregistered", "game and loader files that are not a known version", "count"),
    ("ic.seat.aload_disk_state", "whether the game's loaded main file could be found on disk",
     None),
    ("ic.seat.aload_mvid_differs", "whether the game's loaded main file differs from the one on"
     " disk", None),
    ("ic.seat.ldir_plugins_state", "whether the plugin folder could be read", None),
    ("ic.seat.ldir_plugins_files", "DLL files the survey counted in the plugin folder", "count"),
    ("ic.seat.ldir_patchers_state", "whether the patcher folder could be read", None),
    ("ic.seat.ldir_patchers_files", "DLL files the survey counted in the patcher folder", "count"),
    ("ic.seat.ldir_truncated", "whether a folder's file list was cut short", None),
    # rec hp: one entry per method of the mod's dependency list (IdentityClockCore.Patches); hp_all covers all
    ("ic.seat.hp_foreign_methods",
     "game functions the mod depends on that code other than the mod changed", "count"),
    ("ic.seat.hp_owner_names",
     "the names of other code that changed game functions the mod depends on", None),
    ("ic.seat.hp_all_patched", "game functions changed by any code, the mod included", "count"),
    ("ic.seat.hp_all_owner_names", "the names in the record's list of code that changed game functions",
     None),
    ("ic.seat.rpc_names", "the names in the record's list of network calls received from the other player",
     None),
    ("ic.seat.rpc_total",
     "network calls received from the other player, summed over the record's list of call names", "count"),
    # IdentityClockEvidence: SerChanges counts the update (serialization) rate leaving its start value
    ("ic.seat.send_cfg_changes",
     "changes of the network update rate away from its start value during the game", "count"),
    ("ic.seat.ser_rate_start", "the network update rate at the start of the game", "per second"),
    ("ic.seat.ser_rate_end", "the network update rate at the end of the game", "per second"),
    ("ic.seat.gclk_rate_ppm", "the other player's game clock against this player's real clock", "ppm"),
    ("ic.seat.gclk_pairs", "readings of the other player's game clock", "count"),
    ("ic.seat.gclk_span_ms", "how long the other player's game clock was read", "ms"),
    # IdentityClockCore.Package: tdg counts only updates while the other player moved, with a positive stamp gap
    ("ic.seat.tdg_n", "the other player's updates with a time reading, while they moved", "count"),
    ("ic.seat.tdg_sat",
     "the other player's updates while they moved whose stated time step is at its limit", "count"),
    ("ic.seat.tdg_unexplained_share",
     "the share of the other player's moving updates in the record's gap bins from the check's cut bin up (1 is all)",
     None),
    ("ic.seat.cad_step_ratio",
     "the largest change in the time between the other player's updates (2 is double)", "times"),
    ("ic.seat.cad_step_bucket", "when the time between the other player's updates changed the most", None),
    ("ic.seat.fit_sw_ppm", "this player's real clock against the server's clock", "ppm"),
    ("ic.seat.fit_unity_ppm", "this player's game clock against the server's clock", "ppm"),
    ("ic.seat.fit_photon_ppm", "this player's shared network clock against the server's clock", "ppm"),
    ("ic.seat.chain_other_game_ppm",
     "the other player's game clock against the server's clock, through this player's real clock", "ppm"),
) + tuple(
    ("ic.seat.fit_%s_%s" % (clock, part), words % name, unit)
    for clock, name in (("sw", "real clock"), ("unity", "game clock"), ("photon", "shared network clock"))
    for part, words, unit in (
        ("err_ppm", "how exact the reading of this player's %s is", "ppm"),
        ("points", "readings of this player's %s at the server", "count"),
        ("span_ms", "how long this player's %s was read at the server", "ms"))
) + (
    ("ic.seat.post_clock", "the state of the clock stamp the record first came with", None),
    ("ic.seat.points_unpaired", "points that began without a shared start time", "count"),
    ("ic.seat.points_over_cap", "points beyond the number the record holds", "count"),
    ("ic.seat.cost_faults", "errors inside the recording code", "count"),
    ("ic.seat.omitted", "entries left out of the identity record", "count"),
    ("ic.point.seat", "which player the point's times are about", None),
    ("ic.point.index", "the number of the point", None),
    ("ic.point.paired", "whether both players recorded the point", None),
    # icm_pt_release_pair: in position as the other record saw it, minus release as the player's own record states
    ("ic.point.release_seen_minus_stated",
     "when the other record saw the player in position, minus when their own record says they could move", "ms"),
    ("ic.point.input_seen_minus_stated",
     "the player's first input of a point, the other record minus their own", "ms"),
    ("ic.point.shot_seen_minus_stated",
     "the player's first shot of a point, the other record minus their own", "ms"),
    ("ic.point.inpos_expected", "when the player should be in position at a point's start", "ms"),
    ("ic.point.inpos_late", "how late the player was in position at a point's start", "ms"),
    ("ic.point.input_after_inpos", "the time from being in position to the first input", "ms"),
    ("ic.point.move_after_inpos", "the time from being in position to the first movement", "ms"),
    # IdentityClockCore.PointPkg: first aim change and first movement are read only once the player is in position
    ("ic.point.seen_aim_first",
     "the first aim movement once in position, from a point's start, as the other game saw it", "ms"),
    ("ic.point.seen_shot_first", "the first shot after a point's start, as the other game saw it", "ms"),
    ("ic.point.seen_in_first", "the first input after a point's start, as the other game saw it", "ms"),
    ("ic.point.seen_move_first",
     "the first movement once in position, from a point's start, as the other game saw it", "ms"),
    # IdentityClockCore.PointPkg reads in-position and first input BEFORE the update that sets them: td_* include
    # the update that put the player in position, gap_max and n_pk the update with their first input
    ("ic.point.seen_td_max",
     "the longest time step the player's updates stated in a point, through the update that put them in position",
     "ms"),
    ("ic.point.seen_td_sat",
     "updates of a point whose stated time step is at its limit, through the update that put the player in position",
     "count"),
    ("ic.point.seen_gap_max",
     "the longest time between the player's updates in a point, through the one with their first input", "ms"),
    ("ic.point.seen_n_pk", "the player's updates received in a point, through the one with their first input",
     "count"),
    ("ic.point.seen_dist_start",
     "the player's distance from their start position at the first update of the point the other game received",
     "hundredths of a map unit"),
    ("ic.point.seen_pub_fps", "the frame rate the player's game published", "frames per second"),
    ("ic.point.own_map_wait", "the time the player's game waited for the map", "ms"),
    ("ic.point.own_rel", "when the player's game let them move at a point's start", "ms"),
    ("ic.point.own_mv_t", "the length of the move to the start position, as the player's game states it",
     "ms"),
    ("ic.point.own_mv_frames", "the frames of the move to the start position", "count"),
    ("ic.point.own_mv_ft_max_us", "the longest frame of the move to the start position", "microseconds"),
    ("ic.point.seen_ps_age", "how old the point's start message was in the other game", "ms"),
    ("ic.point.own_ps_age", "how old the point's start message was in the player's game", "ms"),
    ("ic.point.input_arrival_lag", "the time the first input took to arrive", "ms"),
    ("ic.point.wall_minus_game",
     "from release to the end of a point, the real time minus the game clock time", "ms"),
)

# The identity measures that a player's record holds about the OTHER player's
# game (identity_clock_measures.py marks them OTHER-SEAT-MEASURED). They come
# from the recording player's record all the same (measure_records).
OTHER_PLAYER_MEASURES = ("ic.seat.rpc_", "ic.seat.gclk_", "ic.seat.tdg_", "ic.seat.cad_", "ic.seat.chain_")

# Sitting checks (review_measures sitting operators) read match rows by side.
SIDE_WORDS = {
    "side.shots_fired": "shots",
    "side.shots_hit": "shots that hit",
    "side.blocks_activated": "right-click blocks",
    "side.blocks_successful": "right-click blocks that stopped a shot",
    "side.opponent_ping_avg": "the opponent's average ping",
    "row.duration_s": "the game's length",
    "reporter.observed_batches": "network updates received from the other player",
}
# `about`: whose play the check is about. "subject" = the stored subject;
# "opponent" = the other player (the stored subject is then the witness).
# {num} and {den}: the SIDE_WORDS of the two things the check counts.
SITTING_KINDS = {
    "sitting.rate_vs_own": {
        "about": "subject",
        "words": ("a player's {num} out of their {den} against one opponent on one day, compared with their own "
                  "rate in their other games")},
    # binomial_vs_own keeps a sitting whose z-score is at or below the rule set's level (review_measures
    # sit_binomial_vs_own); how far below usual that is depends on the level, so the words say "below", never "far"
    "sitting.binomial_vs_own": {
        "about": "opponent",
        "words": ("a player's {num} out of their {den} against one opponent on one day, against their own usual "
                  "rate (a z-score at or below the check's level); a low rate points at the opponent's game, not "
                  "at this player")},
    # step_ratio keeps a game where the average of {num}/{den} over that game and the games after it, divided by
    # the average over the games before it, is outside the check's [low, high] (review_measures sit_step_ratio);
    # the accepted bounds may leave a ratio of 1 outside, so the words say what the bound tests, not "a change"
    "sitting.step_ratio": {
        "about": "opponent",
        "words": ("{num} compared with {den} on one day: at a game, the average over that game and the games "
                  "after it divided by the average over the games before it, tested against the check's range")},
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
    """(words, unit) of one measure name by the longest prefix; a sitting
    check's side, row or reporter entry by SIDE_WORDS."""
    if name in SIDE_WORDS:
        return SIDE_WORDS[name], SIDE_UNITS.get(name, "count")
    best = None
    for prefix, words, unit in MEASURES:
        if name == prefix or (name.startswith(prefix) and (best is None or len(prefix) > len(best[0]))):
            if name == prefix:
                return words, unit
            best = (prefix, words, unit)
    if best is None:
        return None, None
    return best[1], best[2]


# -- Measures as data (round rx, P2) ----------------------------------------------
#
# Every value a finding shows goes out as a measure object (finding_item:
# {name, label, measure, value, unit, state, cap, subset, inputs_state}).
# Its STATE is computed at read from the stored finding and, where the record
# it came from is identified (proof I) and still holds the list, from that
# record:
#   measured    the value is what was measured
#   at_cap      the value is a lower bound: the list it was read from was cut
#               (its count before any filtering reached its cap, the record
#               counts entries left out, the byte budget trimmed it, a survey
#               stopped at its file cap)
#   no_data     nothing was measured: no value, the collector's default where
#               the stored records cannot tell it from a measured value
#               (DEFAULT_PRESENCE), a list the record no longer keeps
#               (purged), or a capped measure read from a record list whose
#               record is not identified and whose own value does not show
#               the list's cover (nothing shows the cap was reached)
#   unreadable  the stored number could not be read
MEASURE_STATES = ("measured", "at_cap", "no_data", "unreadable")

# CAP: measure -> (C, form, source). The value is read from a list the record
# keeps at most C entries of (or a survey that stops at C files).
#   count     counts every entry of the list: the value is the list's count
#   filtered  counts the entries that pass a test (the count before the test
#             decides, never the value)
#   names     a name list built from the list (at_cap: a subset)
#   sum       adds a field over the entries
#   from      any other value derived from the list (a share, a ratio, a first
#             change): measured, with the list's coverage as inputs_state
# source: the identity record's list that decides, as a key of the record, or
# (key, index) for a list inside a fixed array, or ("ldir", part) for a folder
# survey; None when no stored record is read for the measure.
MEASURE_CAP = {
    # identity_clock_evidence.RECORD_SPEC: plug 16, chk 32, asm 200, gdig 24, hp 48, hp_all owners 16,
    # rpc_o 64, cost 16, cad_b 360, tdg bins 32; IdentityClockCore.FILES_MAX 512 per folder survey
    "ic.seat.plug_count": (16, "count", "plug"), "ic.seat.plug_names": (16, "names", "plug"),
    "ic.seat.chk_runs": (32, "count", "chk"), "ic.seat.chk_findings": (32, "filtered", "chk"),
    "ic.seat.chk_not_run": (32, "filtered", "chk"), "ic.seat.chk_boots": (32, "filtered", "chk"),
    "ic.seat.chk_first_change_moment": (32, "from", "chk"),
    "ic.seat.asm_names": (200, "names", "asm"), "ic.seat.asm_origin_other": (200, "filtered", "asm"),
    "ic.seat.asm_origin_none": (200, "filtered", "asm"), "ic.seat.asm_origin_unreadable": (200, "filtered", "asm"),
    "ic.seat.gdig_listed": (24, "count", "gdig"), "ic.seat.gdig_ok": (24, "filtered", "gdig"),
    "ic.seat.gdig_not_ok": (24, "filtered", "gdig"), "ic.seat.gdig_unregistered": (24, "filtered", "gdig"),
    "ic.seat.hp_foreign_methods": (48, "filtered", "hp"), "ic.seat.hp_owner_names": (48, "names", "hp"),
    "ic.seat.hp_all_owner_names": (16, "names", ("hp_all", 2)),
    "ic.seat.rpc_names": (64, "names", "rpc_o"), "ic.seat.rpc_total": (64, "sum", "rpc_o"),
    "ic.seat.cost_faults": (16, "sum", "cost"),
    "ic.seat.cad_step_ratio": (360, "from", "cad_b"), "ic.seat.cad_step_bucket": (360, "from", "cad_b"),
    "ic.seat.tdg_unexplained_share": (32, "from", ("tdg", 2)),
    "ic.seat.ldir_plugins_files": (512, "count", ("ldir", "plugins")),
    "ic.seat.ldir_patchers_files": (512, "count", ("ldir", "patchers")),
    # seat_evidence.RECORD_SPEC: blk_sent, blk_recv, hit_recv at most LIST_CAP (160) each
    "seat.blocks_unrecorded_by_other": (160, "filtered", None),
    # card_measures W["caps"]: sl 16 (a hand's slots), ap 64, hd 40, ph 40
    "b4.hand.dup": (16, "filtered", None), "b4.hand.unres": (16, "filtered", None),
    "b4.hand.notpool": (16, "filtered", None), "b4.hand.w0": (16, "filtered", None),
    "b4.hand.heldrej": (16, "filtered", None),
    "b4.app.unpaired": (64, "filtered", None), "b4.app.offline": (64, "filtered", None),
    "b4.rec.hands": (40, "count", None), "b4.rec.notrun_hands": (40, "filtered", None),
    "b4.ph.last": (40, "from", None),
    # combat_measures W["recent_hits"]: a death keeps its 3 most recent hits
    "death.boundary.recent_hits": (3, "count", None), "death.boundary.push_unlisted": (3, "filtered", None),
}
# The identity lists the record's byte budget trims (identity_clock_evidence.IC_TRIM, pinned by a test): a list
# of these can be cut below its cap, counted in the record's `omit`.
IC_TRIMMED = ("asm", "cad_b", "rpc_o", "hp", "ldir")
# Name measures whose value IS their record list, sorted (identity_clock_measures icm_plug_names,
# icm_hp_all_owner_names), of a list the byte budget never trims: its own length decides.
NAMES_ARE_THE_LIST = ("ic.seat.plug_names", "ic.seat.hp_all_owner_names")
# DEFAULT: measure -> (the value its collector writes when nothing was
# measured, PRESENCE). A value equal to the default goes out as no_data only
# when the stored records cannot tell it from a measured value: PRESENCE is
# None when nothing stored can (the reason is on the row), else a key of
# DEFAULT_PRESENCE, whose test over the records the value came from shows
# that the collector ran and wrote the field; when it holds, the default is a
# measured value.
MEASURE_DEFAULT = {
    # combat_measures W["gap_none"]: no magazine emptied; no combat record is read for a finding
    "rec.tot_s.gap_minus_rexp_min": (-600001, None),
    "rec.tot_o.gap_minus_rexp_min": (-600001, None),
    # CombatEvidence.cs: the measuring player's position unavailable leaves the angle 0 (the presence bit is owed
    # to the next client release with the rule-set batch); no combat record is read for a finding
    "b3.tb.ang_to_me": (0, None),
    # SeatEvidenceCore.Drift: fewer than two points give a rate of 0, and the record's drift keeps the count
    "game.drift_first": (0, "seat_pair_drift"), "game.drift_second": (0, "seat_pair_drift"),
    "game.drift_sum": (0, "seat_pair_drift"),
    # SeatEvidenceCore.Percentile of an empty gap list is 0; the record keeps no count of the gaps
    "seat.cadence_interval_median": (0, None),
    # review_measures.blocks_missing writes 0 when the received list is cut or the player has no stamp
    "seat.blocks_unrecorded_by_other": (0, "seat_pair_blocks"),
    # IdentityClockEvidence.cs: an unread rate (-1) is clamped into the wire's 0..1000; the record keeps nothing
    # else of the read
    "ic.seat.ser_rate_start": (0, None), "ic.seat.ser_rate_end": (0, None),
    # IdentityClockCore: no clock pair read gives a span of 0, and the record's gclk keeps the pair count
    "ic.seat.gclk_span_ms": (0, "ic_gclk_pairs"),
    # CardDrawEvidenceCore: the dealer's role unknown; -1 is no role code
    "b4.ph.role": (-1, None),
}
# Positions inside the records the presence tests read (pinned by tests against their specs):
# seat_evidence.RECORD_SPEC "drift" = [rate, points, jumps]; identity_clock_measures.ICM_FIELDS["gclk"] =
# (rate_cppm, pairs, span_ms).
SEAT_DRIFT_POINTS_AT = 1
GCLK_PAIRS_AT = 1


def _count_at(v, i):
    return v[i] if isinstance(v, list) and len(v) > i and _is_count(v[i]) else None


def _seat_list_whole(r, key):
    """True when seat record `r` keeps its list `key` and counts none of it left out."""
    omit = r.get("omit") if isinstance(r, dict) else None
    return (isinstance(r, dict) and isinstance(r.get(key), list) and isinstance(omit, dict)
            and _whole(omit.get(key)) and omit.get(key) == 0)


def _pair_blocks(rec, pair):
    """Both seat records keep whole block lists (sent and received), and each
    has a sent block or a received hit: blocks_missing then reached its count
    whichever record is the measured seat, and the count is of a whole list."""
    return pair is not None and len(pair) == 2 and all(
        _seat_list_whole(r, "blk_sent") and _seat_list_whole(r, "blk_recv") and isinstance(r.get("hit_recv"), list)
        and (len(r["blk_sent"]) + len(r["hit_recv"])) > 0 for r in pair)


def _pair_drift(rec, pair):
    """Both seat records' drift fits have two or more points (a fit over
    distinct buckets then has a slope; the rate it wrote is measured)."""
    return pair is not None and len(pair) == 2 and all(
        isinstance(r, dict) and (_count_at(r.get("drift"), SEAT_DRIFT_POINTS_AT) or 0) >= 2 for r in pair)


def _ic_gclk_pairs(rec, pair):
    """The identity record (proof I) read at least one clock pair."""
    return isinstance(rec, dict) and (_count_at(rec.get("gclk"), GCLK_PAIRS_AT) or 0) >= 1


# PRESENCE key -> (plain words of what shows a measurement, its test over (rec, pair)): `rec` the identity record
# proof I names, `pair` the finding's two seat records (seat_orders' pair read), each None when not read.
DEFAULT_PRESENCE = {
    "seat_pair_blocks": ("both players' records keep whole block lists and each has a block or hit stamp",
                         _pair_blocks),
    "seat_pair_drift": ("both players' records fitted their clock drift over two or more points", _pair_drift),
    "ic_gclk_pairs": ("the player's record read at least one clock pair", _ic_gclk_pairs),
}
# The measures whose state reads the finding's two seat records.
PAIR_MEASURES = tuple(sorted(n for n, (_d, pr) in MEASURE_DEFAULT.items() if pr in ("seat_pair_blocks",
                                                                                    "seat_pair_drift")))
# Readers whose code reads a no-data value but never returns it (why, per row).
MEASURE_DEFAULT_READ = {
    "b3.top.mask": "an unscanned mask (WA mask_unknown) answers no value",
    "b4.hand.picked": "compares the pick with W pk_none; the value is 1 or 0",
}
# Readers whose code counts or sums something that is no kept list (why, per row).
MEASURE_UNCAPPED = {
    "b1.hist.meas_volleys": "adds a histogram's bins; no value when its set is marked incomplete",
    "b1.hist.self_volleys": "adds a histogram's bins; no value when its set is marked incomplete",
    "b2.refill.owner_only_units": "no value when either record's event list is incomplete",
    "b2.refill.meas_only_units": "no value when either record's event list is incomplete",
    "b4.hand.notrun": "counts the hand checks that did not run",
    "b4.rec.uncovered": "counts the record's coverage facts that are not whole",
    "ic.point.inpos_late": "the length only tests that the rung is inside the recorded ladder",
    "ic.point.input_after_inpos": "the length only tests that the rung is inside the recorded ladder",
    "ic.point.move_after_inpos": "the length only tests that the rung is inside the recorded ladder",
    "ic.point.release_seen_minus_stated": "the length only tests that the rung is inside the recorded ladder",
    "ic.seat.omitted": "adds the record's own counts of entries left out",
    "ic.seat.asm_omitted": "reads the record's own count of entries left out, not the list",
}
# The identity lists a purge removes (identity_clock_evidence.ICE_PURGED_LISTS, pinned by a test) and the
# measures read from them: once the record no longer keeps the list, the measure is no_data ("not kept").
IC_PURGED = ("asm", "ldir", "hp", "rpc_o", "cad_b", "pt_s", "pt_o")
PURGED_SOURCE = {"ic.seat.asm_": "asm", "ic.seat.ldir_": "ldir", "ic.seat.hp_foreign_methods": "hp",
                 "ic.seat.hp_owner_names": "hp", "ic.seat.rpc_": "rpc_o", "ic.seat.cad_": "cad_b",
                 "ic.point.": ("pt_s", "pt_o")}


def measure_cap(name):
    """(C, form, source) of a measure's CAP row, or None."""
    return MEASURE_CAP.get(name)


def measure_default(name):
    """The collector default of a measure's DEFAULT row, or None."""
    got = MEASURE_DEFAULT.get(name)
    return None if got is None else got[0]


def default_presence_words(name):
    """The plain words of what shows a measurement of a measure's default, or
    None (no DEFAULT row, or the records cannot tell: the default is no_data)."""
    got = MEASURE_DEFAULT.get(name)
    return None if got is None or got[1] is None else DEFAULT_PRESENCE[got[1]][0]


def _cap_doc(name):
    got = measure_cap(name)
    return None if got is None else {"max": got[0], "form": got[1]}


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_count(v):
    return _whole(v) and v >= 0


def _purged_key(name):
    for prefix, key in PURGED_SOURCE.items():
        if name.startswith(prefix):
            return key
    return None


def list_cover(rec, source, cap):
    """"whole" or "at_cap" of the list `source` of a decoded identity
    record `rec` (a dict), against `cap`: at_cap when its count
    before any filtering reached the cap, the record counts entries of it
    left out (`omit`, the byte budget included), or a folder survey says it
    stopped (its truncated bit, or the file count at the cap). A source the
    record does not hold, or holds in a shape that cannot be read: at_cap
    (the weaker claim; a purged list is measure_value's no_data first)."""
    omit = rec.get("omit") if isinstance(rec.get("omit"), dict) else {}
    if isinstance(source, tuple) and source[0] == "ldir":
        part = rec.get("ldir")
        part = part.get(source[1]) if isinstance(part, dict) else None
        if not isinstance(part, list) or len(part) < 3 or not _is_count(part[1]):
            return "at_cap"
        return "at_cap" if part[2] or part[1] >= cap else "whole"
    key, idx = (source, None) if isinstance(source, str) else source
    lst = rec.get(key)
    if idx is not None:
        lst = lst[idx] if isinstance(lst, list) and len(lst) > idx else None
    if not isinstance(lst, list):
        return "at_cap"
    n_omit = omit.get(key, 0) if key in IC_TRIMMED else 0
    if not _is_count(n_omit) or n_omit > 0 or len(lst) >= cap:
        return "at_cap"
    return "whole"


def _number_unreadable(v):
    """True for a stored value that is, or holds, a number no float can hold
    (a 400-digit integer) or one that is not finite."""
    if isinstance(v, list):
        return any(_number_unreadable(x) for x in v)
    if isinstance(v, dict):
        return any(_number_unreadable(x) for x in v.values())
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        f = float(v)
    except (OverflowError, ValueError):
        return True
    return _cp_not_finite(f)


def _readable_part(v):
    """`v` with every number _number_unreadable finds replaced by None,
    inside lists and objects too (a bare number: None)."""
    if isinstance(v, list):
        return [_readable_part(x) for x in v]
    if isinstance(v, dict):
        return {k: _readable_part(x) for k, x in v.items()}
    return None if _number_unreadable(v) else v


def measure_value(name, raw, rec=None, pair=None):
    """(value, state, cap, subset, inputs_state) of one stored value of
    measure `name`. `rec` is the decoded identity record the value came from
    when proof I identifies it (and the read holds it), else None; `pair` the
    finding's two decoded seat records when seat_orders read them (a check
    showing a PAIR_MEASURES measure), else None."""
    if raw is None or raw is _ABSENT:
        return None, "no_data", None, False, None
    if _number_unreadable(raw):
        # a list or an object keeps its readable parts (r2 XS C7); the state says a part could not be read
        return _readable_part(raw), "unreadable", None, False, None
    dflt = MEASURE_DEFAULT.get(name)
    if dflt is not None and _whole(raw) and raw == dflt[0]:
        if dflt[1] is None or not DEFAULT_PRESENCE[dflt[1]][1](rec, pair):
            return None, "no_data", None, False, None          # the records cannot tell it from a measurement
    pk = _purged_key(name)
    if pk is not None and isinstance(rec, dict) and all(k not in rec for k in ((pk,) if isinstance(pk, str) else pk)):
        return None, "no_data", None, False, None              # the record no longer keeps the list
    got = measure_cap(name)
    if got is None:
        return raw, "measured", None, False, None
    c, form, source = got
    if name == "seat.blocks_unrecorded_by_other" and _pair_blocks(rec, pair):
        cover = "whole"             # both records keep every block entry: the count is of whole lists
    elif isinstance(rec, dict) and source is not None:
        cover = list_cover(rec, source, c)
    elif form == "count" and _is_count(raw) and raw >= c:
        cover = "at_cap"            # the value itself shows its list reached the cap
    elif form == "count" and _is_count(raw) and (source is None or (isinstance(source, str)
                                                                    and source not in IC_TRIMMED)):
        cover = "whole"             # the value is the count of a list no budget trims
    elif name in NAMES_ARE_THE_LIST and isinstance(raw, list):
        cover = "at_cap" if len(raw) >= c else "whole"      # the value is the (uncut-by-budget) list itself
    elif source is None:
        cover = "at_cap"            # no stored record keeps the list: the value is read as a lower bound
    else:
        cover = None                # its record is not identified and the value does not show the cover
    if form == "from":
        return raw, "measured", c, False, cover or "no_data"
    if cover is None:
        return None, "no_data", None, False, None
    state = "at_cap" if cover == "at_cap" else "measured"
    return raw, state, c, form == "names" and state == "at_cap", None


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
        words = measure_info(node[1].name)[0]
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


# -- Filing: the cheat the rule's author declared (round rx, P1(b)) -----------------
#
# A finding files under rule_cheat.cheat for its (rules_rev, rule_id)
# (migration 447, filled by its import function from the private mapping kept
# beside the rule set). Nothing is inferred from a rule's condition, its
# measures or its codes. A finding whose pair has no row, or a row whose cheat
# is not a declared key, files under `unlabelled`: counted and filterable like
# any cheat. Every read takes the declaration of the loaded revision in its
# one snapshot (declared_cheats).
RULE_CHEAT_TABLE_SQL = "SELECT to_regclass('rule_cheat') IS NOT NULL t"
RULE_CHEAT_SQL = "SELECT rule_id, cheat FROM rule_cheat WHERE rules_rev = CAST(:rev AS text)"


async def declared_cheats(db, rev):
    """{rule id: declared cheat key} of revision `rev` (only rows whose cheat
    is a declared key); {} with no revision or before migration 447 made the
    table (every finding is then unlabelled)."""
    if rev is None:
        return {}
    have = await _cp_rows(db, RULE_CHEAT_TABLE_SQL)
    if not have or not have[0].get("t"):
        return {}
    out = {}
    for r in await _cp_rows(db, RULE_CHEAT_SQL, {"rev": rev}):
        if r.get("cheat") in DECLARED_KEYS and isinstance(r.get("rule_id"), str):
            out[r["rule_id"]] = r["cheat"]
    return out


def filed_cheat(declared, rule_id):
    """The key a finding of `rule_id` files under: its declared cheat, else
    `unlabelled`."""
    return (declared or {}).get(rule_id) or UNLABELLED


def rule_about(rule):
    kind = sitting_kind(rule)
    return SITTING_KINDS.get(kind, {}).get("about") if kind else None


def rule_sentence(rule):
    """One plain sentence of what the check looks at."""
    kind = sitting_kind(rule)
    if kind:
        _e, args, _r = rule.sitting
        num = SIDE_WORDS.get(args.get("successes") or args.get("num") or "", "plays")
        den = SIDE_WORDS.get(args.get("trials") or args.get("den") or "", "plays")
        words = SITTING_KINDS.get(kind, {}).get("words", kind).replace("{num}", num).replace("{den}", den)
        return "Looks at " + words + "."
    words = []
    for n in rule_measures(rule):
        w = measure_info(n)[0]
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
                # binomial_vs_own fires at a z at or below the rule set's level, which may be 0 or above: the
                # label claims no direction (the item's own sentence says below only when it is)
                "sitting.binomial_vs_own": "Day result against own usual",
                "sitting.step_ratio": "Ratio of game averages in one day"}.get(kind, kind)
        return base + (" (" + side + ")" if side else "")
    # the words of the first measure the test reads that has words
    worded = [w for w, _u in (measure_info(n) for n in rule_measures(rule)) if w]
    if worded:
        w = worded[0]
        return w[0].upper() + w[1:]
    return "Check " + str(rule.id)


def note_words(rule):
    """Why a check is not counted, or None for a flag (counted). A sitting
    note is stored as a finding of its own (seat_evidence.sitting_pass writes
    the rows of every sitting rule); every other note is stored only as text
    inside the flags of its game (review_rules.evaluate_game and its
    siblings, card_evidence)."""
    if rule.effect == "flag":
        return None
    if sitting_kind(rule):
        # RULE_STATS_SQL's cheat row counts every stored finding of the loaded rule set (fm), the note's
        # included, among those outside the base (in_base_test: a note has no base); its rule row is
        # shown only for a flag (build_cheats: counted)
        return ("A sitting note is stored as a finding of its own: it is counted in its cheat's total of "
                "findings, among the findings outside the base, but this check's own times fired, games "
                "and rate are not counted here.")
    return "A note is stored only as text inside a flag's finding, so how often it fires on its own is not recorded."


def rule_lane(rule):
    return SCOPE_LANE.get(getattr(rule, "scope", None), "seat")


def rule_show_units(rule):
    """label -> (words, unit) of the numbers a rule shows."""
    out = {}
    for label, target in getattr(rule, "show", None) or ():
        if isinstance(target, str):          # a sitting output column
            out[label] = (target.replace("_", " "), SITTING_UNITS.get(target))
        else:
            words, unit = measure_info(getattr(target, "name", ""))
            out[label] = (words, unit)
    return out


def rule_show_measures(rule):
    """label -> the measure name a rule shows under it (a sitting output
    column has none)."""
    out = {}
    for label, target in getattr(rule, "show", None) or ():
        name = getattr(target, "name", None)
        if isinstance(name, str):
            out[label] = name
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


def rule_read_measures(rule):
    """Every measure a rule reads: those of its test (rule_measures), then
    those it shows and stores (rule_show_measures), in order, without
    repeats (rx line 2: a shown measure is evidence the finding holds). The
    record index a check shows under an index key (INDEX_KEYS) says whose
    record the item is, not what it measured: it is not listed."""
    out = list(rule_measures(rule))
    for lab, n in rule_show_measures(rule).items():
        if n not in out and lab not in INDEX_KEYS:
            out.append(n)
    return out


def rule_doc(rule, declared=None):
    """Everything the page says about one loaded rule (no counts);
    `declared` is declared_cheats(...) of the loaded revision."""
    return {"rule_id": rule.id, "label": rule_label(rule), "title": rule_title(rule), "lane": rule_lane(rule),
            "grade": rule_grade(rule), "grade_words": GRADE_WORDS[rule_grade(rule)],
            "index_keys": list(index_keys(rule)),
            "scope": rule.scope, "effect": rule.effect, "posts": bool(rule.post),
            "post_since": _ae._iso(rule.post_since), "cheat": filed_cheat(declared, rule.id),
            "about": rule_about(rule), "sentence": rule_sentence(rule), "line": rule_line(rule),
            "condition": rule_condition(rule),
            "measures": [{"name": n, "words": measure_info(n)[0], "unit": measure_info(n)[1],
                          "cap": _cap_doc(n), "default": measure_default(n),
                          "default_measured_when": default_presence_words(n)}
                         for n in rule_read_measures(rule)]}


def loaded_rules():
    """(state word, ruleset or None, reason) of the rule set published now."""
    import review_rules as _rr
    st = _rr.current_rules()
    return st.word, st.ruleset, st.reason


# The active revision's authority row (seat_evidence.ACTIVE_KEY, pinned by a test): the ONE revision whose
# workers judge. The tab reads it inside the read's snapshot, beside the receipts (SITTING_JUDGED reads the
# reconciled review_cursor there) and rule_cheat.
ACTIVE_RULES_KEY = "review_active_rev"
ACTIVE_RULES_SQL = "SELECT value FROM runtime_settings WHERE key = CAST(:k AS varchar)"
INACTIVE = "inactive"        # the word active_rules gives when this process's set is not the active one


def _active_rev_of(rows):
    """The revision an authority row names (its "rev" text), or None: no row, or one that cannot be read."""
    if not rows:
        return None
    try:
        v = _cp_json.loads(str(rows[0].get("value")))
    except ValueError:
        return None
    rev = v.get("rev") if isinstance(v, dict) else None
    return rev if isinstance(rev, str) and rev else None


async def active_rules(db):
    """(state word, ruleset or None, reason) of the revision the tab shows, read in the read's snapshot
    (ruling R4): the revision the authority row names. This process's loaded set supplies the checks' words
    only when it IS that revision; otherwise the tab shows no rule set (INACTIVE, the reason naming the
    active revision, or saying none is active), and so counts and lists nothing as judged. The process's own
    loaded revision never decides which revision the tab reads."""
    active = _active_rev_of(await _cp_rows(db, ACTIVE_RULES_SQL, {"k": ACTIVE_RULES_KEY}))
    word, rs, reason = loaded_rules()
    if rs is None:
        return word, None, reason
    if active is None:
        return INACTIVE, None, "no rule set is active (no worker has claimed one)"
    if active != rs.rev:
        return INACTIVE, None, "rule set %s is active; this server has %s loaded" % (active, rs.rev)
    return word, rs, reason


_CP_SEEN = {}       # rule set revision -> when this process first saw it loaded


def _seen_since(rev):
    if rev is None:
        return None
    if rev not in _CP_SEEN:
        _CP_SEEN[rev] = _dt.datetime.now(_dt.timezone.utc)
    return _CP_SEEN[rev]


async def cp_limits(db):
    """The reads' two limits for the open transaction only (SET LOCAL; the
    session begins one when none is open): statement_timeout and
    lock_timeout, each CP_STATEMENT_TIMEOUT_MS. The audit row's write runs
    under them, as the caller's own authorization statements may."""
    await db.execute(_cp_text("SET LOCAL statement_timeout = %d" % int(CP_STATEMENT_TIMEOUT_MS)))
    await db.execute(_cp_text("SET LOCAL lock_timeout = %d" % int(CP_STATEMENT_TIMEOUT_MS)))


def _cp_clip(value):
    return str(value)[:CP_ASKED_CHARS]


def _cp_key_form(name):
    """The key a query name becomes in the stored row: cut (_cp_clip), then every NUL replaced as
    cp_audit_details replaces it. Two names of one form would be one key of the row."""
    return _cp_clip(name).replace("\x00", CP_NUL_STAND_IN)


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
    the text sent, never as a parsed value. Then every other query
    parameter, as text, up to CP_ASKED_MAX parameters, each name and text
    value cut to CP_ASKED_CHARS, at its own key; one that cannot have a key
    of its own is a [name, value] pair of the list under CP_ASKED_OTHERS, in
    the query's order (rv V5). `refused` is the detail of the 400 the read answers (its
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
    # rv V5 (CONTRACT.md v4 lane b: "asked": {<query parameter>: <value as
    # text>}): every other query parameter is kept at its own key, its name
    # and value cut. Only a parameter that cannot have a key of its own goes,
    # as one [name, value] pair in the query's order, into the list under
    # CP_ASKED_OTHERS: a repeat of a name already kept, a name equal to a kept
    # one once both are cut or once a NUL is replaced (cp_audit_details), and
    # the name CP_ASKED_OTHERS itself. So no value is merged into another's.
    used, kept, others = frozenset(asked), len(asked), []
    taken = {_cp_key_form(k) for k in asked} | {CP_ASKED_OTHERS}
    for k, v in request.query_params.multi_items():
        if k in used:
            continue
        if kept >= CP_ASKED_MAX:                # parameters are counted, not names
            break
        kept += 1
        name, form = _cp_clip(k), _cp_key_form(k)
        if form in taken:
            others.append([name, _cp_clip(v)])
        else:
            taken.add(form)
            asked[name] = _cp_clip(v)
    if others:
        asked[CP_ASKED_OTHERS] = others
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
    """A read's last step before its build: end the open transaction and start the one in which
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


def cp_whole(db, body):
    """The last step of every build function: the read's deadline once more,
    then the body. What ends after the last statement's own test (the
    release of a lane view's savepoint, the work that renders the rows) is
    held to the deadline here, so a read that ends past it is never 200."""
    cp_deadline_check(db)
    return body


async def page_audit(request: _CpRequest, db, read, actor, parsed=None):
    """The audit step of a read of one game or one player: when the request names its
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
    details = {"via": CP_AUDIT_VIA, "shape": read, "asked": asked}
    if refused is not None:
        details["refused"] = refused
    await audit(db, actor, CP_AUDIT_ACTION, details, t_steam=t_steam, t_match=t_match)


async def page_read(request: _CpRequest, db, read, actor):
    """The reads that name no game and no player (overview, cheats,
    players), after the caller has verified `actor` (the admin's steam id):
    begin_snapshot. Nothing here reaches the audit row. Returns `actor`."""
    if read in CP_TARGETS:
        raise ValueError("page_read: the read %r names a target; it enters by page_read_audited" % (read,))
    await begin_snapshot(db)
    return actor


async def page_read_audited(request: _CpRequest, db, read, actor, parsed=None):
    """The reads of one game, one player or the findings of one player
    (CP_TARGETS), after the caller has verified `actor` (the admin's steam
    id): the audit row with that actor (page_audit, from `parsed`, the
    handler's own cp_args(request, read)), the read's 400 when its parsing
    refused an argument, then begin_snapshot, in that order. The handler
    hands the SAME parsed values to its builder, so the row records what the
    read uses. Returns `actor`."""
    if read not in CP_TARGETS:
        raise ValueError("page_read_audited: the read %r names no target; it enters by page_read" % (read,))
    parsed = cp_args(request, read) if parsed is None else parsed
    await page_audit(request, db, read, actor, parsed)
    if parsed[1] is not None:
        raise parsed[1]
    await begin_snapshot(db)
    return actor


# -- Audit -----------------------------------------------------------------------

CP_AUDIT_ACTION = "cheat_tab_read"      # admin_actions.action of a read's audit row
CP_AUDIT_VIA = "cheat_tab"            # its details' "via"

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
    raised again, unlogged, for the caller to say the refusal (audit)."""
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
    """audit_write for a read; a failed write is logged and is 503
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
    """The ONE reader of `days`: one of BOUNDS["DAYS"], else 400; `default`
    when absent or empty."""
    days = _int_arg(request, "days", default, min(BOUNDS["DAYS"]), max(BOUNDS["DAYS"]))
    if days not in BOUNDS["DAYS"]:
        raise _CpHTTPException(400, "bad_argument (days)")
    return days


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
               ("days", lambda r: _days(r, 30))),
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
    starts) and the steps outside a read's snapshot (cp_limits,
    audit_write);
    test_admin_cheat_page_r2_G.py pins that list. rm R15: the deadline is
    tested again once the rows are read, so a statement that ends past it
    is never used."""
    cp_deadline_check(db)                       # R2 22: before each statement
    rows = [dict(r) for r in (await db.execute(_cp_text(sql), params or {})).mappings().all()]
    cp_deadline_check(db)                       # rm R15: and after it
    return rows


# -- Statements cut by the time limits ------------------------------------------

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
# The sitting checks' judged games (rv, the judged base): the sitting pass writes a receipt for a game
# under a sitting rule (review_judged: revision, rule, game) inside that rule's own savepoint, with its
# findings, for each game the rule's own population admitted in its final state (seat_evidence
# .sitting_pass, sitting_targets). `rj` is the receipts of the loaded revision's sitting rules (:srids)
# for the window's games, while the cursor names that revision; a sitting check's base is its OWN
# receipts (base_binds maps its base to 'sitting:' and its id). `s_j` is the games every loaded sitting
# rule has a receipt for (the intersection); SITTING_ANY the games any has one for (the distinct union).
# review_seen.seen_at is not read, and whether a sitting is still waiting is not part of the count.
SITTING_CURSOR = "sittings"      # seat_evidence.CURSOR (pinned by a test)
SITTING_JUDGED = (
    "rj AS (SELECT j.rule_id, j.match_id id FROM review_judged j "
    " WHERE j.rules_rev = CAST(:rev AS varchar) AND j.match_id IN (SELECT id FROM m) "
    "   AND j.rule_id = ANY(CAST(:srids AS varchar[])) "
    "   AND EXISTS (SELECT 1 FROM review_cursor c WHERE c.name = CAST(:cursor AS varchar) "
    "                 AND c.rules_rev = CAST(:rev AS varchar))), "
    "s_j AS (SELECT id FROM rj GROUP BY id "
    "         HAVING count(DISTINCT rule_id) = cardinality(CAST(:srids AS varchar[])))")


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
    declared = await declared_cheats(db, rs.rev if rs is not None else None)
    return [finding_item(r, rules_by_id, rs, orders=orders, declared=declared) for r in rows]


# -- /overview -------------------------------------------------------------------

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
FIRST_FINDING_SQL = ("SELECT min(computed_at) FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) live_findings "
                     "WHERE rules_rev = CAST(:rev AS varchar)")
# Findings of earlier rule sets are history: one count on the overview, and
# no other count or list of the page reads them (every finding read below
# carries `f.rules_rev = CAST(:rev AS varchar)`, the loaded revision).
# `n_loaded` (C8): every finding stored under the loaded revision, with no
# window: the overview's findings_all_time.
HISTORY_SQL = ("SELECT count(*) FILTER (WHERE rules_rev IS DISTINCT FROM CAST(:rev AS varchar)) n, "
               "count(DISTINCT rules_rev) FILTER (WHERE rules_rev IS DISTINCT FROM CAST(:rev AS varchar)) revs, "
               "count(*) FILTER (WHERE rules_rev = CAST(:rev AS varchar)) n_loaded "
               "FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) live_findings")


def rule_grades(rs, held):
    """The overview's `checks`: loaded checks by grade, and `held` as given
    (build_overview gives 0: the server has no count of held checks)."""
    out = {g: 0 for g in GRADES}
    for r in (rs.rules if rs is not None else ()):
        out[rule_grade(r)] += 1
    out["held"] = held
    return out


def plugin_rows(rows, rules_by_id, orders):
    """One row per player whose OWN record, as proof I orders the records,
    holds a stored name of a plugin finding (by_player, N2), with those
    names, most games first. A plugin list never marks a player (round rw,
    M1): the row says whose record listed the names. `orders` is
    seat_orders(...)'s answer for `rows`."""
    acc = {}
    for r in rows:
        rule = rules_by_id.get(r["rule_id"])
        if not is_plugin_rule(rule):
            continue
        details = read_details(row_details(r))
        if details is None:
            continue
        _state, _marked, _w, _rec, plugin = about_of(rule, r, details, orders=orders)
        if plugin is None:
            continue
        for pid, s, n in ((r["player1_id"], r["s1"], r["n1"]), (r["player2_id"], r["s2"], r["n2"])):
            if not plugin["by_player"].get(str(pid)):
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


def plugin_scan_rules(rules_by_id):
    """The rule ids whose findings the overview's plugin scan reads, sorted:
    every plugin check (its test reads a name list) that shows a name list
    (item_names: only shown values are stored), whatever else it reads and
    whatever cheat its author declared (rx 33: a mixed clock-or-plugin check
    that stores a foreign name is on the overview as in the player's view)."""
    return sorted(rid for rid, r in rules_by_id.items() if is_plugin_rule(r) and item_names(r, []) is not None)


def plugin_scan_binds(rules_by_id, ids):
    """PLUGIN_FINDINGS_SQL's name binds: one (rule id, label) row per name
    list each scanned check shows, and one (rule id, label, name) row per name
    the check allows for that list's measure (rule_allowed_by_measure), so
    the statement keeps only findings that store a foreign name (rx 32)."""
    lr, ll, ar, al, an = [], [], [], [], []
    for rid in ids:
        rule = rules_by_id[rid]
        allowed = rule_allowed_by_measure(rule)
        for lab, m in (getattr(rule, "show", None) or ()):
            if getattr(m, "name", None) in NAME_MEASURES:
                lr.append(rid)
                ll.append(lab)
                for n in sorted(allowed.get(m.name, ())):
                    ar.append(rid)
                    al.append(lab)
                    an.append(n)
    return {"lrids": lr, "llabs": ll, "arids": ar, "alabs": al, "anames": an,
            "pub": [MOD_PLUGIN_ID, INTEROP_ID], "auto": HARMONY_AUTO_PREFIX}


async def overview_plugins(db, rs, since, now=None):
    """(plugin_rows over the loaded rule set's plugin findings of the window
    `since`..`now` (plugin_scan_rules) that store a foreign name
    (plugin_scan_binds), whether the bounded scan was full)."""
    if rs is None:
        return [], False
    rules_by_id = {r.id: r for r in rs.rules}
    ids = plugin_scan_rules(rules_by_id)
    if not ids:
        return [], False
    rows = await _cp_rows(db, PLUGIN_FINDINGS_SQL, dict(plugin_scan_binds(rules_by_id, ids), **{
        "rev": rs.rev, "rules": ids, "since": since, "now": now or _cp_now(), "lim": BOUNDS["SITTING_SCAN"]}))
    orders = await seat_orders(db, rows, rules_by_id)
    return plugin_rows(rows, rules_by_id, orders), len(rows) >= BOUNDS["SITTING_SCAN"]


def _in_and_out(n, n_in, name="findings"):
    """{"<name>_in_base", "<name>_outside_base"}: of `n` findings, those whose
    game is in their own check's base (in_base_test) and the rest."""
    n, n_in = int(n or 0), int(n_in or 0)
    return {name + "_in_base": n_in, name + "_outside_base": n - n_in}


async def build_overview(db, now=None):
    now = now or _cp_now()
    word, rs, reason = await active_rules(db)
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
    elif word == INACTIVE:
        summary = "This page shows no rule set: %s." % reason
    else:
        summary = "Judging is OFF: the rule set failed to load (%s), so nothing is judged." % (reason or "refused")
    days = BOUNDS["OVERVIEW_DAYS"]
    by_day = {r["day"]: r for r in await _cp_rows(
        db, DAYS_SQL, dict(base_binds({r.id: r for r in rs.rules} if loaded else {}), since=_since(days, now),
                           now=now, rev=rev))}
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
                         "games_judged_all": int(r.get("j_all") or 0),
                         "findings": int(r.get("findings") or 0), **_in_and_out(r.get("findings"), r.get("n_in")),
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
    body = {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev,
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
    return cp_whole(db, body)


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
# the same rows `fm`; a finding files under its rule id's declared cheat (`dc`),
# or `unlabelled` when its rule id has none (round rx, P1(b)). No row per (rule,
# game) pair leaves the database.
# A rule's `games` counts only the games of its own base (`in_base`): the games
# judged for it under the loaded revision, its lane's j_<lane> or, for a
# sitting check, its own receipts (rj; `:bases` names each loaded rule id's
# base, rule_base, and `map` turns a sitting base into 'sitting:' and the id). So
# games fired over games judged never passes 100. `n` (times fired), `players`
# and a cheat row's `n` count every finding of the window. A cheat row's `games`
# counts a game only when it is in the base of a check of that cheat with a finding
# on it (`in_base`): a rule id outside the loaded set, and a check that is not
# counted (build_cheats binds no base for it), count no game.
# rv (the judged base): a sitting check's receipts hold only the games its own
# window and its own population filters admitted when it ran (seat_evidence
# .sitting_targets), so base_binds binds no window (`:wdays` null) and no filter
# (`rf` empty) for it: neither is applied again to today's match row. The
# 'judged' rows count each sitting check's own receipts. `popf` and `rf` stay
# in the statement with nothing bound. /player and /players take a finding's
# game as fired by the same test (in_base_test, Z5-i).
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
             + "\n         UNION ALL SELECT 'sitting:' || rule_id, id FROM rj),\n"
             # rv: a sitting check's base is its own receipts ('sitting:' and its id)
             "map AS (SELECT x.rule_id, x.cheat,\n"
             "               CASE WHEN x.base = 'sitting' THEN 'sitting:' || x.rule_id ELSE x.base END base,\n"
             "               x.wdays, x.jbase\n"
             "          FROM unnest(CAST(:rids AS varchar[]), CAST(:cheats AS varchar[]), CAST(:bases AS text[]),\n"
             "                      CAST(:wdays AS int[]), CAST(:jbases AS text[]))\n"
             "               AS x(rule_id, cheat, base, wdays, jbase)),\n"
             + _popf_cte() + ",\n"
             "rf AS (SELECT y.rule_id, y.f FROM unnest(CAST(:frids AS varchar[]), CAST(:fnames AS text[]))\n"
             "              AS y(rule_id, f)),\n"
             # round rx, P1(b): the loaded revision's declared cheat per rule id (declared_cheats); a finding of
             # a rule id with no row files under unlabelled
             "dc AS (SELECT d.rule_id, d.cheat FROM unnest(CAST(:dcrids AS varchar[]), CAST(:dccheats AS text[]))\n"
             "              AS d(rule_id, cheat))")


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


# rt, lane SV: the games judged by a sitting check of the loaded rule set (in
# its own window and filters), beside BASE_CTES; with the four lanes'
# progress, the games judged by anything (JUDGED_ALL): `games_judged_all`.
# ru U8: a check judges a game whether it flags or only notes, so `jbase`
# (every loaded rule's base, its effect aside; base_binds) decides here, not
# `base` (bound only for a counted check). JUDGED_ALL over SITTING_ANY is the
# one computation of games_judged_all: the overview (DAYS_SQL), the cheats
# read (RULE_STATS_SQL's 'all' row) and the player read (PLAYER_GAMES_SQL).
# rv: a game any loaded sitting check has a receipt for (the distinct union of their own receipts).
SITTING_ANY = ("s_any AS (SELECT DISTINCT rj.id FROM map JOIN rj ON rj.rule_id = map.rule_id "
               "WHERE map.jbase = 'sitting')")
JUDGED_ALL = "(" + JUDGED_ANY + " OR s_any.id IS NOT NULL)"
JUDGED_ALL_JOINS = JUDGED_JOINS + " LEFT JOIN s_any ON s_any.id = m.id"


def _days_sql():
    """The overview's rows, one per UTC day. `n_in`: the day's findings whose
    game is in their own check's base (in_base_test)."""
    counts = ", ".join("count(j_%s.id) j_%s" % (l, l) for l in LANES)
    return ("WITH " + window_cte("m.id, m.player1_id, m.player2_id, m.ended_at, "
                                 "(m.ended_at AT TIME ZONE 'UTC')::date AS day") + ", "
            + BASE_CTES + ", " + SITTING_ANY + ", "
            "fd AS (SELECT f.match_id id, count(*) n, count(*) FILTER (WHERE f.flag_id IS NOT NULL) nf, "
            "              count(*) FILTER (WHERE " + in_base_test("f.rule_id", "f.match_id", "m.ended_at") + ") n_in "
            "        FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f JOIN m ON m.id = f.match_id "
            "       WHERE f.rules_rev = CAST(:rev AS varchar) GROUP BY f.match_id) "
            "SELECT m.day, count(*) games, " + counts + ", "
            "count(*) FILTER (WHERE " + JUDGED_ANY + ") j_any, "
            "count(*) FILTER (WHERE " + JUDGED_ALL + ") j_all, "
            "COALESCE(sum(fd.n), 0) findings, COALESCE(sum(fd.nf), 0) flags, COALESCE(sum(fd.n_in), 0) n_in "
            "FROM m " + JUDGED_ALL_JOINS + " LEFT JOIN fd ON fd.id = m.id GROUP BY m.day")


DAYS_SQL = _days_sql()
# `n_in`: of `n`, the findings whose game is in their own check's base. The
# 'cheat_judged' rows: per cheat, the distinct games in the base of at least
# one of its counted checks (`games` of a cheat row is a part of them); the
# 'all' row: the games judged by anything (JUDGED_ALL).
RULE_STATS_SQL = """
WITH """ + window_cte("m.id, m.player1_id, m.player2_id, m.ended_at") + """,
""" + BASE_CTES + """,
fm AS (SELECT f.rule_id, COALESCE(dc.cheat, 'unlabelled') cheat, f.match_id, f.computed_at,
              m.player1_id, m.player2_id,
              """ + in_base_test("f.rule_id", "f.match_id", "m.ended_at") + """ in_base
         FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f JOIN m ON m.id = f.match_id
         LEFT JOIN dc ON dc.rule_id = f.rule_id
        WHERE f.rules_rev = CAST(:rev AS varchar)),
""" + SITTING_ANY + """,
pp AS (SELECT rule_id, player1_id p FROM fm UNION ALL SELECT rule_id, player2_id FROM fm),
pc AS (SELECT rule_id, count(DISTINCT p) players FROM pp GROUP BY rule_id)
SELECT CAST('rule' AS text) kind, fm.rule_id k, count(*) n,
       count(DISTINCT fm.match_id) FILTER (WHERE fm.in_base) games,
       max(fm.computed_at) last_at, max(pc.players) players,
       count(*) FILTER (WHERE fm.in_base) n_in
  FROM fm LEFT JOIN pc ON pc.rule_id = fm.rule_id
 GROUP BY fm.rule_id
UNION ALL
SELECT CAST('cheat' AS text), fm.cheat, count(*), count(DISTINCT fm.match_id) FILTER (WHERE fm.in_base),
       max(fm.computed_at),
       CAST(NULL AS bigint), count(*) FILTER (WHERE fm.in_base)
  FROM fm GROUP BY fm.cheat
UNION ALL
SELECT CAST('judged' AS text), map.rule_id, count(*), CAST(NULL AS bigint), CAST(NULL AS timestamptz),
       CAST(NULL AS bigint), CAST(NULL AS bigint)
  FROM map JOIN rj ON rj.rule_id = map.rule_id
 WHERE map.jbase = 'sitting'
 GROUP BY map.rule_id
UNION ALL
SELECT CAST('cheat_judged' AS text), map.cheat, count(DISTINCT base.id), CAST(NULL AS bigint),
       CAST(NULL AS timestamptz), CAST(NULL AS bigint), CAST(NULL AS bigint)
  FROM map JOIN base ON base.b = map.base JOIN m ON m.id = base.id
 WHERE (map.wdays IS NULL OR m.ended_at > CAST(:now AS timestamptz) - make_interval(days => map.wdays))
   AND """ + pop_filter_test("map.rule_id", "base.id") + """
 GROUP BY map.cheat
UNION ALL
SELECT CAST('all' AS text), CAST('all' AS text), count(*), CAST(NULL AS bigint), CAST(NULL AS timestamptz),
       CAST(NULL AS bigint), CAST(NULL AS bigint)
  FROM m """ + JUDGED_ALL_JOINS + """
 WHERE """ + JUDGED_ALL
RULE_DAILY_SQL = """
SELECT f.rule_id, (m.ended_at AT TIME ZONE 'UTC')::date AS day, count(*) n
  FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f JOIN matches m ON m.id = f.match_id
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


def base_binds(rules_by_id, declared=None):
    """The binds of BASE_CTES' `map`: per loaded rule id its declared cheat (filed_cheat over `declared`,
    declared_cheats of the loaded revision), its base
    (rule_base; none for a check that is not counted, so it counts no game)
    and its own window (rule_window); `jbases` its base whatever its effect
    (ru U8: what it judged, SITTING_ANY); and of `rf`, one (rule id, filter
    name) pair per population filter of each loaded rule (rule_filters)."""
    rids = sorted(rules_by_id)
    # rv (the judged base): a sitting check's base is its own receipts, which already hold only the games
    # its own window and filters admitted when it ran, so no window and no filter is applied again here
    # (a corrected match row never credits a check that skipped the game)
    dc = sorted((declared or {}).items())
    return {"rids": rids, "cheats": [filed_cheat(declared, x) for x in rids],
            "dcrids": [k for k, _c in dc], "dccheats": [c for _k, c in dc],
            "bases": [rule_base(rules_by_id[x]) if rules_by_id[x].effect == "flag" else None for x in rids],
            "wdays": [None for _x in rids], "cursor": SITTING_CURSOR,
            "jbases": [rule_base(rules_by_id[x]) for x in rids],
            "srids": sitting_rule_ids(rules_by_id),
            "frids": [], "fnames": []}


def sitting_rule_ids(rules_by_id):
    """The loaded sitting rules' ids, sorted (SITTING_JUDGED's :srids)."""
    return sorted(x for x, r in rules_by_id.items() if r.scope == "sitting")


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
    word, rs, _reason = await active_rules(db)
    state, rev = rules_words(word, rs)
    since = _since(days, now)
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    declared = await declared_cheats(db, rev)
    judged = {r["lane"]: r for r in await _cp_rows(db, JUDGED_SQL, {"since": since, "now": now, "rev": rev,
                                                                    "cursor": SITTING_CURSOR,
                                                                    "srids": sitting_rule_ids(rules_by_id)})}
    games_total = int((judged.get("games") or {}).get("n") or 0)
    stats, by_cheat, sit_judged, cheat_judged, judged_all = {}, {}, {}, {}, {}
    # a check that is not counted has no base (base_binds): its games_fired is null, so it counts no game
    for r in await _cp_rows(db, RULE_STATS_SQL, dict(base_binds(rules_by_id, declared), since=since, now=now, rev=rev)):
        {"rule": stats, "cheat": by_cheat, "judged": sit_judged, "cheat_judged": cheat_judged,
         "all": judged_all}[r["kind"]][r["k"]] = r
    daily_since = _since(BOUNDS["DAILY_DAYS"], now)
    daily = {}
    for r in await _cp_rows(db, RULE_DAILY_SQL, {"since": daily_since, "now": now, "rev": rev}):
        daily.setdefault(r["rule_id"], {})[r["day"]] = int(r["n"])
    days_old_first = list(reversed(_day_list(BOUNDS["DAILY_DAYS"], now)))
    marked, read = await _cheats_marked(db, rs, rules_by_id, since, now) if rs is not None else ({}, {})
    groups = {k: [] for k in CHEAT_KEYS}
    for rule in (rs.rules if rs is not None else ()):
        doc = rule_doc(rule, declared)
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
            **(_in_and_out(fired, (s or {}).get("n_in"), "times_fired") if counted
               else {"times_fired_in_base": None, "times_fired_outside_base": None}),
            # C1: games fired over the games judged under the LOADED revision
            "rate_pct": (round(100.0 * g / n_rev, 2) if (counted and n_rev) else None),
            "players_in_games": (int(s["players"] or 0) if (s and counted) else (0 if counted else None)),
            "players_marked": len(marked.get(rule.id, ())) if names else None,
            # C5: true when the bounded read held fewer of the check's findings than the window has
            "players_marked_partial": bool(names and read.get(rule.id, 0) < (fired or 0)),
            "last_fired": _ae._iso(s["last_at"]) if s else None,
            "little_data": n_rev < BOUNDS["LITTLE_DATA_GAMES"],
            "counted": counted,
            "counted_words": note_words(rule),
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
                       **_in_and_out(c.get("n"), c.get("n_in")),
                       "games_judged_by_checks": int((cheat_judged.get(key) or {}).get("n") or 0),
                       "checks": groups[key]})
    body = {"generated_at": _ae._iso(now), "days": days, "rules_rev": rev, "rules_state": state,
            "games_judged": {l: int((judged.get(l) or {}).get("n") or 0) for l in LANES},
            "games_judged_this_rule_set": {l: int((judged.get(l) or {}).get("n_rev") or 0) for l in LANES},
            "games_judged_any": int((judged.get("any") or {}).get("n") or 0),
            "games_judged_sitting": int((judged.get("sitting") or {}).get("n") or 0),
            "games_judged_all": int((judged_all.get("all") or {}).get("n") or 0),
            "games_ended": games_total, "cheats": cheats, "retired": retired}
    return cp_whole(db, body)


# -- findings: one shared item builder ------------------------------------------------

def details_cols(col="f.details"):
    """The stored details as two columns (rm R18, rt T11): `details` null,
    `details_text` the value's own JSON text, which row_details decodes. The
    driver decodes a jsonb column before any page code runs, and fails on an
    integer longer than the process converts; a text it only hands over. No
    test of the value's digits is made, so the statement is the same
    whatever the process's conversion limit."""
    return "CAST(NULL AS jsonb) details, CAST(%s AS text) details_text" % col


def _cp_int_or_inf(s):
    try:
        return int(s)
    except ValueError:                       # longer than the process converts
        return float("-inf") if s.startswith("-") else float("inf")


def _cp_decoded(text):
    """The ONE decoding of a stored JSON value's own text: (value, True), an
    integer too long to convert becoming a number that is not finite (which
    _cp_finite and _cp_view_finite turn into None: a number that cannot be
    shown); (None, False) for a text that cannot be decoded."""
    try:
        return _cp_json.loads(text), True
    except RecursionError:
        return None, False
    except ValueError:
        pass
    try:
        return _cp_json.loads(text, parse_int=_cp_int_or_inf), True
    except (ValueError, RecursionError):
        return None, False


def row_details(row):
    """A row's stored details decoded once (an object a dict, a string a
    str), from details_cols' text (_cp_decoded); a text that cannot be
    decoded is None (unreadable). A row without the text: its `details`."""
    text = row.get("details_text")
    if isinstance(text, str):
        return _cp_decoded(text)[0]
    return row.get("details")


FINDINGS_SELECT = """
SELECT f.id, f.scope, f.domain, f.dedup_key, f.rule_id, f.rules_rev, f.match_id, """ + details_cols() + """,
       f.computed_at, f.changed_at, f.flag_id,
       m.ended_at, m.is_ranked, m.series_id, m.player1_id, m.player2_id, m.photon_room_id room,
       p1.steam_id s1, p1.display_name n1, p2.steam_id s2, p2.display_name n2,
       fm.created_at flag_created, fm.reviewed_at flag_reviewed, fm.flag_reason
  FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f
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

# rx 32: only findings whose stored items hold, under a name list the check shows (pl), a non-blank string
# that no clean client carries (`pub`, the `auto` prefix) and the check does not allow for that list (al):
# foreign_names in SQL, so findings without a foreign name never fill the bounded scan.
PLUGIN_FINDINGS_SQL = FINDINGS_SELECT + """
 WHERE f.rules_rev = CAST(:rev AS varchar)
   AND f.rule_id = ANY(CAST(:rules AS varchar[]))
   AND """ + WINDOW_GAME + """
   AND jsonb_typeof(f.details) = 'object' AND jsonb_typeof(f.details -> 'items') = 'array'
   AND EXISTS (
       SELECT 1
         FROM unnest(CAST(:lrids AS varchar[]), CAST(:llabs AS text[])) AS pl(rule_id, lab)
         JOIN jsonb_array_elements(f.details -> 'items') AS it(v) ON true
         JOIN jsonb_array_elements(CASE WHEN jsonb_typeof(it.v) = 'object'
                                             AND jsonb_typeof(it.v -> pl.lab) = 'array'
                                        THEN it.v -> pl.lab ELSE CAST('[]' AS jsonb) END) AS e(x) ON true
        WHERE pl.rule_id = f.rule_id
          AND jsonb_typeof(e.x) = 'string'
          AND (e.x #>> '{}') ~ '\\S'
          AND NOT ((e.x #>> '{}') = ANY(CAST(:pub AS text[])))
          AND NOT starts_with(e.x #>> '{}', CAST(:auto AS text))
          AND NOT EXISTS (SELECT 1 FROM unnest(CAST(:arids AS varchar[]), CAST(:alabs AS text[]),
                                               CAST(:anames AS text[])) AS al(rule_id, lab, name)
                           WHERE al.rule_id = pl.rule_id AND al.lab = pl.lab AND al.name = (e.x #>> '{}')))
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
GAME_FINDINGS_TOTAL_SQL = ("SELECT count(*) n FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f "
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
PLAYER_FINDINGS_TOTAL_SQL = ("WITH " + _PLAYER_WINDOW + ",\nm AS (SELECT m.id, m.player1_id, m.player2_id, "
                             "m.ended_at FROM matches m WHERE m.id IN (SELECT id FROM pm)),\n" + BASE_CTES + "\n"
                             "SELECT count(*) n, count(*) FILTER (WHERE "
                             + in_base_test("f.rule_id", "f.match_id", "m.ended_at") + ") n_in "
                             "FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f JOIN m ON m.id = f.match_id "
                             "WHERE f.rules_rev = CAST(:rev AS varchar)")


def finding_lane(row):
    dom = row.get("domain") or "seat"
    if dom in ("card", "combat"):
        return dom
    if (row.get("dedup_key") or "").startswith(IDENTITY_PREFIX):
        return "identity_clock"
    return "seat"


SITTING_FRACTIONS = ("rate", "own_rate", "p")      # sitting output columns stored as fractions of one
SITTING_COUNTS = ("successes", "trials", "steps")   # sitting output columns stored as counts
# A sitting column's unit: a fraction goes out as stored, every digit kept (rx 22: never rounded here).
SITTING_UNITS = {"rate": "fraction", "own_rate": "fraction", "p": "fraction", "successes": "count",
                 "trials": "count", "steps": "count"}


def _cp_not_finite(v):
    return isinstance(v, float) and (v != v or v in (float("inf"), float("-inf")))


def _cp_lost(v):
    """True when a decoded stored value is, or holds, a number that is not
    finite (what _cp_finite takes out): the stored number could not be read."""
    if _cp_not_finite(v):
        return True
    if isinstance(v, list):
        return any(_cp_lost(x) for x in v)
    if isinstance(v, dict):
        return any(_cp_lost(x) for x in v.values())
    return False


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


TOO_LARGE_WORDS = "a stored number of this item could not be read"


def sitting_value(col, raw):
    """(value, state) of one stored sitting column: THE one check of a
    sitting number, used by the item's measures and its sentence alike
    (rx 23, 37). Absent or null: no_data. A bool or any other non-number, a
    number no float can hold or one not finite, a fraction outside 0..1, a
    count that is not a whole number of at least 0: unreadable (value None).
    Else the stored value, measured, unrounded."""
    if raw is _ABSENT or raw is None:
        return None, "no_data"
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or _number_unreadable(raw):
        return None, "unreadable"
    if col in SITTING_FRACTIONS and not 0 <= raw <= 1:
        return None, "unreadable"
    if col in SITTING_COUNTS and not _is_count(raw):
        return None, "unreadable"
    return raw, "measured"


def sitting_values(rule, item):
    """{column: (value, state)} of one stored sitting item, by the rule's
    shown columns (sitting_value over each)."""
    out = {}
    for lab, c in (getattr(rule, "show", None) or ()):
        if isinstance(c, str):
            out[c] = sitting_value(c, item.get(lab, _ABSENT) if isinstance(item, dict) else _ABSENT)
    return out


def _half_unit(p):
    """Half a unit in the last decimal place the stored fraction `p` holds
    (its shortest decimal form), as an exact fraction; 0 for a whole number
    (0 or 1, exact)."""
    from decimal import Decimal
    from fractions import Fraction
    if _whole(p):
        return Fraction(0)
    exp = Decimal(repr(float(p))).as_tuple().exponent
    return Fraction(1, 2 * 10 ** -exp) if exp < 0 else Fraction(10 ** exp, 2)


def binomial_direction(s, t, p, z):
    """-1, 0 or 1: whether a binomial sitting's successes `s` of `t` trials
    are below, at or above its usual rate, or None when the stored numbers
    cannot tell. The arguments are sitting_value's values (None for one not
    measured). The day's rate s/t against the stored p, EXACTLY; the stored p
    may be a rounding of the rate the check used, so when s/t lies within
    half a unit of p's last stored decimal (rx 21) the counts cannot tell,
    and the sign of the stored z (built on the unrounded rate) decides; a z
    whose sign disagrees with a direction the counts do tell: None (V30)."""
    from fractions import Fraction
    # the stored z decides only when it is a finite number (rx judgement 4): an absent, non-finite or
    # non-numeric z gives no direction where the counts cannot tell
    zs = (z > 0) - (z < 0) if isinstance(z, (int, float)) and not isinstance(z, bool) and not _number_unreadable(z) \
        else None
    if s is None or t is None or p is None or not t > 0 or s > t:
        return zs
    d = Fraction(s) / Fraction(t) - Fraction(p)
    h = _half_unit(p)
    if d == 0 and h == 0:
        c = 0
    elif abs(d) <= h:
        return zs
    else:
        c = 1 if d > 0 else -1
    return c if zs is None or zs == c else None


def sitting_sentence(rule, item, names, day, points=True):
    """The plain sentence of one sitting item, read in the sense of its kind
    (`about`): rate_vs_own is about the subject; binomial_vs_own and
    step_ratio are about the opponent, the subject being the witness. It
    carries no measured number (round rx, P2: the item's measures carry
    them); a binomial item says a direction only when binomial_direction
    proves it from the item's checked values. `points` False (a finding that
    names nobody): the sentence does not say whom the item points at."""
    kind = sitting_kind(rule)
    if not kind or not isinstance(item, dict) or not isinstance(item.get("subject_is_lo"), bool):
        return None
    _e, args, _r = rule.sitting
    vals = sitting_values(rule, item)
    lost = any(st == "unreadable" for _v, st in vals.values())
    note = " (" + TOO_LARGE_WORDS + ")" if lost else ""
    a, b = names
    if kind == "sitting.rate_vs_own":
        num, den = args.get("num"), args.get("den")
        return "%s: %s out of their %s against %s on %s, compared with their own rate in their other games%s." % (
            a, SIDE_WORDS.get(num, num), SIDE_WORDS.get(den, den), b, day, note)
    if kind == "sitting.binomial_vs_own":
        succ = args.get("successes")
        what = "right-click blocks" if succ == "side.blocks_successful" else SIDE_WORDS.get(succ, succ)
        s, t, p, z = (vals.get(c, (None, "no_data"))[0] for c in ("successes", "trials", "p", "z"))
        # a stored number that could not be read stops the direction (V32); the check keeps a z at or below
        # the rule set's level, which may be 0 or above: only a sitting proved below usual is said to be below
        sign = None if lost else binomial_direction(s, t, p, z)
        how = {-1: "worked less often than usual", 0: "worked as often as usual",
               1: "worked more often than usual"}.get(sign, "were counted against their usual rate")
        shots = "%s's shots" % b if succ == "side.blocks_successful" else b
        head = "%s's %s %s against %s on %s%s." % (a, what, how, b, day, note)
        return head + (" This points at %s, not at %s." % (shots, a) if points and sign == -1 else "")
    if kind == "sitting.step_ratio":
        # sit_step_ratio keeps a game where post/pre is outside [low, high]; the accepted bounds may hold 1
        # (low above 1, or high below 1), so equal averages can fire: the words say what the bound tests
        return ("%s's record of %s on %s shows at least one game at which, in %s per %s, the average over that "
                "game and the games after it, divided by the average over the games before it, was outside the "
                "check's range%s." % (a, b, day, SIDE_WORDS.get(args.get("num"), args.get("num")),
                                      SIDE_WORDS.get(args.get("den"), args.get("den")), note))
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


def plugin_sentence(who, names, subset=False):
    """`who`'s client had a plugin loaded that is not part of the mod: the
    names, each as stored (a name the client sent only as a digest is said
    so). `subset`: the names come from a list that was cut, so they are
    said to be among the plugins ("including")."""
    shown = names_shown(names)
    if not shown:
        return ("%s client had a plugin loaded that is not part of the mod; its name is not in the "
                "stored finding." % who)
    inc = "including " if subset else ""
    if len(shown) == 1 and not subset:
        return "%s client had a plugin loaded that is not part of the mod: %s." % (who, shown[0])
    return "%s client had plugins loaded that are not part of the mod: %s%s." % (who, inc, ", ".join(shown))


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
# rx P2: the record itself (its own text, decoded once by row_details' rule) for the states of its values
ORDER_SQL = {lane: ("SELECT e.id, e.stable_game_key k, e.seat_player_id seat, e.other_player_id other, "
                     "e.attach_key room, CAST(e.payload AS text) ptext " + _WANT_RECORDS +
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
    "CAST(:his AS uuid[])) AS w(fid, k, lo, hi) JOIN (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f ON f.id = w.fid "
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
    out = _Orders()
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
        texts = record_texts(recs)
        by_fid = {}
        for x in games:
            by_fid.setdefault(x.get("fid"), []).append(x)
        for r, g, room in found:
            fid = int(r["id"])
            out[fid] = _checked(lane, r["dedup_key"], room, r.get("match_id"), rec_index, by_fid.get(fid, []))
            if out[fid]:
                out.recs[fid] = texts.get((g[0], room, frozenset((g[1], g[2]))), [])
    await _pair_records(db, rows, rules_by_id, out)
    return out


# The two seat records of a seat-lane game finding, for the states of its PAIR_MEASURES values. A seat record is
# one per (key, seat player) (seat_evidence_one_per_seat) and is never rewritten but by the purge, which takes
# its lists out; so the game's two records, both received no later than the finding was computed, are the two
# the evaluation read (a value it stored needed both: review_measures, pair_other / two).
PAIR_RECORDS_SQL = (
    "SELECT e.stable_game_key k, CAST(e.seat_player_id AS text) seat, CAST(e.other_player_id AS text) other, "
    "e.received_at rat, CAST(e.payload AS text) ptext "
    "FROM unnest(CAST(:keys AS varchar[]), CAST(:los AS uuid[]), CAST(:his AS uuid[])) AS w(k, lo, hi) "
    "JOIN seat_evidence e ON e.stable_game_key = w.k "
    " AND ((e.seat_player_id = w.lo AND e.other_player_id = w.hi) "
    "   OR (e.seat_player_id = w.hi AND e.other_player_id = w.lo)) "
    "ORDER BY e.id")


def _pair_wanted(row, rules_by_id):
    """(key, lo, hi) of a seat-lane game finding whose check shows a
    PAIR_MEASURES measure, else None."""
    rule = rules_by_id.get(row.get("rule_id"))
    if rule is None or row.get("scope") != "game" or row.get("id") is None or rule_lane(rule) != "seat":
        return None
    if finding_lane(row) != "seat":
        return None
    if not any(n in PAIR_MEASURES for n in rule_show_measures(rule).values()):
        return None
    return game_key_of("seat", row.get("dedup_key"))


def pair_of(found, computed_at):
    """The two decoded seat records of one finding from PAIR_RECORDS_SQL's
    rows `found` of its (key, pair), or None: exactly two records, of the
    pair's two seats, each received no later than `computed_at`, each text a
    JSON object."""
    if len(found) != 2 or len({r["seat"] for r in found}) != 2 or computed_at is None:
        return None
    out = []
    for r in found:
        if r.get("rat") is None or r["rat"] > computed_at:
            return None
        got = _cp_decoded(r["ptext"])[0] if isinstance(r.get("ptext"), str) else None
        if not isinstance(got, dict):
            return None
        out.append(got)
    return out


async def _pair_records(db, rows, rules_by_id, out):
    """Fill `out.pair` {finding id: pair_of(...)} for the findings among
    `rows` that _pair_wanted names: one statement for the batch."""
    want = {}
    for r in rows:
        g = _pair_wanted(r, rules_by_id)
        if g is not None:
            want[int(r["id"])] = (g, r.get("computed_at"))
    if not want:
        return
    keys = sorted({(g[0],) + tuple(sorted((g[1], g[2]))) for g, _t in want.values()})
    got = await _cp_rows(db, PAIR_RECORDS_SQL, {"keys": [w[0] for w in keys], "los": [w[1] for w in keys],
                                                "his": [w[2] for w in keys]})
    by = {}
    for x in got:
        by.setdefault((x["k"], frozenset((x["seat"], x["other"]))), []).append(x)
    for fid, (g, at) in want.items():
        out.pair[fid] = pair_of(by.get((g[0], frozenset((g[1], g[2]))), []), at)


class _Orders(dict):
    """seat_orders' answer: {finding id: checked record order}, and `recs`
    {finding id: the decoded records in that order (a dict, or None for a
    record whose text cannot be read)} for each finding with a proven order;
    `pair` {finding id: its two decoded seat records or None} for the
    seat-lane findings _pair_wanted names."""

    def __init__(self):
        super().__init__()
        self.recs = {}
        self.pair = {}


def record_texts(recs):
    """record_index's keys -> the records' decoded payloads in id order."""
    out = {}
    for r in sorted(recs, key=lambda x: x["id"]):
        text = r.get("ptext")
        got = _cp_decoded(text)[0] if isinstance(text, str) else None
        out.setdefault((r["k"], r["room"], frozenset((str(r["seat"]), str(r["other"])))), []).append(
            got if isinstance(got, dict) else None)
    return out


def read_details(raw):
    """A finding's stored details as a dict whose `items` is a list of
    objects (an ABSENT `items` key: []), or None when the stored shape cannot
    be read. row_details has decoded the stored text once already (a stored
    object as a dict, a stored string as a str), and nothing here decodes it
    again: the value must be an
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
    `recorders`: the players whose records an index names (proof I).
    The players named are ONLY those the finding's own fields name (round rw,
    M1): a plugin list, stored or read by the check, never marks a player;
    `plugin` shows each stored name with the record that holds it."""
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
    plugin = plugin_block(rule, items, order if recorders else None)
    if plugin is not None and not plugin["names"]:
        # a plugin statement only from stored evidence: a stored name the check does not allow. A check
        # that merely reads a name measure makes none; the finding is an ordinary one.
        plugin = None
    if plugin is not None:
        # each stored name beside the record that holds it (by_player, proof I's record order); a record
        # with no stored name of its own gets no entry. Nobody is marked by it.
        plugin["by_player"] = {p: ns for p, ns in plugin["by_player"].items() if ns}
    if not marked:
        return "unknown", None, None, None, plugin
    return "named", marked, witness or set(), recorders, plugin


UNREADABLE_SENTENCE = "This finding's stored details could not be read."
RECORD_NOT_NAMED = "record not named"
# rx 38: identity seat measures whose value is not this record's own observation. The server observes the
# connection and the clock stamp a record came with (identity_clock_evidence stores them beside the record);
# the relayed build is what the OTHER client's record relayed, compared with this record's stated build.
SERVER_OBSERVED = ("ic.seat.conn_class", "ic.seat.conn_ranges", "ic.seat.post_clock")
SERVER_WORDS = "observed by the server"
RELAYED_BY_OTHER = ("ic.seat.build_relayed_match",)
RELAYED_WORDS = "this record's stated build against the build the other client's record relayed"


def measure_records(rule, recorded_by, players=()):
    """Per measure the rule reads in its test or shows (rule_read_measures),
    which client's record it came from, where the record says so: an
    identity seat measure (`ic.seat.`) is read from the record at the item's
    index (identity_clock_measures: ctx.r), so it came from the records proof
    I named (`recorded_by`, the finding's own index fields); a relayed build
    came from those records AND the other client's (RELAYED_BY_OTHER); a
    server observation from no client's record (SERVER_OBSERVED). Every
    other measure, or any measure of a finding no index names, is "record
    not named". `players` are the finding's two players ({steam_id, name,
    side})."""
    out = []
    own = {r["steam_id"] for r in recorded_by or ()}
    for n in (rule_read_measures(rule) if rule is not None else ()):
        words = measure_info(n)[0]
        if n in SERVER_OBSERVED:
            out.append({"name": n, "words": words, "records": [], "record_words": SERVER_WORDS})
            continue
        recs = list(recorded_by) if (recorded_by and n.startswith("ic.seat.")) else []
        rw = None if recs else RECORD_NOT_NAMED
        if recs and n in RELAYED_BY_OTHER:
            recs += [{"steam_id": p["steam_id"], "name": p["name"], "side": p["side"]}
                     for p in players if p["steam_id"] not in own]
            rw = RELAYED_WORDS
        out.append({"name": n, "words": words, "records": recs, "record_words": rw})
    return out


def item_record(recs, item, keys):
    """The decoded identity record an item's index names (proof I), from
    seat_orders' records of the finding (`recs`, in the order the pass
    numbered them), or None (no index, no proven order, no record read)."""
    if not recs or not keys:
        return None
    got = item_index(item, keys, len(recs))
    return recs[got[1]] if got is not None else None


def finding_item(row, rules_by_id, rs, *, orders=None, declared=None):
    """One finding as the page shows it (CONTRACT.md, /findings item; the rx
    fields of TAB-CONTRACT.md). `orders` is seat_orders(...)'s answer, for
    findings that carry the seat index; `declared` is declared_cheats(...)
    of the loaded revision (the finding files under its rule's declared
    cheat, else unlabelled). A finding whose stored details cannot be read is
    still listed: `unreadable` true, no numbers, nobody named."""
    rule = rules_by_id.get(row["rule_id"])
    raw = read_details(row_details(row))
    details = _cp_finite(raw)        # every decoded number finite, arrays included
    unreadable = details is None
    items = [] if unreadable else details["items"]
    # V32: each value's state is decided once from the STORED item (measure_value, sitting_value): a stored
    # number that cannot be read is unreadable there, marks its item, and stops the item's direction words
    raw_items = [] if unreadable else raw["items"]
    units = rule_show_units(rule) if rule is not None else {}
    shown = rule_show_measures(rule) if rule is not None else {}
    cols = {lab: c for lab, c in (getattr(rule, "show", None) or ()) if isinstance(c, str)} if rule else {}
    fid = int(row["id"])
    proven = orders.get(fid) if orders is not None else None
    recs = (getattr(orders, "recs", None) or {}).get(fid) if proven else None
    pair = (getattr(orders, "pair", None) or {}).get(fid)
    keys = index_keys(rule) if rule is not None else ()
    numbers, unreadable_items, name_cut = [], [], False
    for i, rit in enumerate(raw_items):
        rec = item_record(recs, rit, keys)
        nums = []
        for k, val in rit.items():
            if k in ("subject_is_lo", "notes") or k in INDEX_KEYS:   # never a number (CONTRACT v3)
                continue
            words, unit = units.get(k, (None, None))
            if k in cols:
                value, state = sitting_value(cols[k], val)
                cap, subset, inputs = None, False, None
            else:
                value, state, cap, subset, inputs = measure_value(shown.get(k, ""), val, rec, pair)
            nums.append({"name": k, "label": words, "measure": shown.get(k), "value": value, "unit": unit,
                         "state": state, "cap": cap, "subset": subset, "inputs_state": inputs})
            if shown.get(k) in NAME_MEASURES and state == "at_cap":
                name_cut = True
            if state == "unreadable" and i not in unreadable_items:
                unreadable_items.append(i)
        numbers.append(nums)
    notes = [] if unreadable else _str_notes(details.get("notes"))
    had = set(notes)                         # rt T15: a set, never a scan of the list
    for it in items:
        for n in _str_notes(it.get("notes")):
            if n not in had:
                had.add(n)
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
        plugin["subset"] = name_cut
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
        for it, (subj, opp) in zip(raw_items, subjects):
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
        # the record that holds each name says whose client listed it (by_player); no player is marked by it
        own = {b["steam_id"]: b["names"] for b in plugin["by_player"]}
        who = [pl for pl in players if own.get(pl["steam_id"])]
        sentence = " ".join(plugin_sentence((pl["name"] or pl["steam_id"]) + "'s", own[pl["steam_id"]], name_cut)
                            for pl in who) if who else \
            plugin_sentence("A", plugin["names"], name_cut).replace("A client", "A client in this game", 1)
    if unreadable:
        sentence = UNREADABLE_SENTENCE
    cheat = filed_cheat(declared, row["rule_id"])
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
    return {"id": fid, "found_at": _ae._iso(row["computed_at"]),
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
            "measure_records": measure_records(rule, recorded_by, players),
            "sentence": sentence, "numbers": numbers, "notes": notes,
            "unreadable_items": unreadable_items,
            "truncated": (not unreadable) and not _uncut(details),
            "unreadable": unreadable, "game": game, "players": players,
            "plugin": plugin, "flag": flag}


def _rules_of_cheat(declared, cheat):
    """(rules, not_rules) bind values for a cheat filter over the loaded
    revision's declarations (declared_cheats): a declared key is the rule ids
    declared under it; `unlabelled` is every rule id with no declaration (no
    exclusion at all when nothing is declared)."""
    declared = declared or {}
    if cheat == UNLABELLED:
        return None, sorted(declared) or None
    return sorted(r for r, c in declared.items() if c == cheat) or [""], None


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
    _w, rs, _r = await active_rules(db)
    state, rev = rules_words(_w, rs)
    rules, not_rules = (None, None)
    declared = await declared_cheats(db, rs.rev if rs is not None else None)
    if cheat is not None:
        rules, not_rules = _rules_of_cheat(declared, cheat)
    if rule is not None:
        rules = [rule] if rules is None else [x for x in rules if x == rule] or [""]
    pid = str((await _cp_player_id(db, steam))["id"]) if steam else None
    rows = await _cp_rows(db, FINDINGS_SQL, {
        "before": before, "since": _since(days, now), "now": now, "rules": rules, "not_rules": not_rules,
        "pid": pid, "flags_only": bool(flags_only), "lim": limit + 1,
        "rev": rs.rev if rs is not None else None})
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    orders = await seat_orders(db, rows[:limit], rules_by_id)
    items = [finding_item(r, rules_by_id, rs, orders=orders, declared=declared) for r in rows[:limit]]
    body = {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev, "limit": limit,
            "next_before": items[-1]["id"] if len(rows) > limit else None, "items": items}
    return cp_whole(db, body)


# -- /game -------------------------------------------------------------------------

# `game_valid`: the match row was not made invalid (as PLAYER_FLAGS_SQL says it
# per flag). A game that was is still read.
GAME_SQL = """
SELECT m.id, m.ended_at, m.is_ranked, m.series_id, m.player1_id, m.player2_id, m.photon_room_id,
       (m.invalidated_at IS NULL) game_valid,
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
    _w, rs, _r = await active_rules(db)
    state, rev = rules_words(_w, rs)
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    rows = await _cp_rows(db, GAME_FINDINGS_SQL, {"mid": str(match_id), "lim": BOUNDS["GAME_FINDINGS"],
                                               "rev": rev})
    total = await _cp_rows(db, GAME_FINDINGS_TOTAL_SQL, {"mid": str(match_id), "rev": rev})
    findings_total = int(total[0]["n"]) if total else 0
    orders = await seat_orders(db, rows, rules_by_id)
    declared = await declared_cheats(db, rs.rev if rs is not None else None)
    items = [finding_item(r, rules_by_id, rs, orders=orders, declared=declared) for r in rows]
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
                     "rounds": [g["p1_rounds_won"], g["p2_rounds_won"]],
                     "game_valid": g.get("game_valid") is True},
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
    return cp_whole(db, body)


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


def _se_keep_records(g, lane, keep):
    import seat_evidence as _se
    return _se.keep_records(g, lane, keep)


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
            if k == "records":
                # rw V6: the records cut with every position the view names (seat_evidence.keep_records)
                g = _se_keep_records(g, lane, [i for i, x in enumerate(g[k]) if mine(x)])
            else:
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


# rm R28, rt T10, T13, T14: the jsonb columns the four admin views select and
# decode themselves (json.loads on a str: seat_evidence._jsonv,
# combat_evidence._jsonv). The page asks for each as its own JSON text
# (_cp_view_as_text) and decodes it once (_cp_decoded), so the driver decodes none.
# `census` (card_pool_registry) is not evidence: card_evidence.register_census
# is its one writer and stores only a dump card_measures.census_from_dump took.
_CP_VIEW_JSONB = ("details", "measures", "payload", "record_faults", "sums")
_CP_VIEW_TEXT = "cp_text_"               # the prefix of such a column's name while it is text
_CP_VIEW_COL = _cp_re.compile(r"(?<![\w.:'])((?:[a-z]\w*\.)?(%s))(?=\s*,|\s+FROM\b)" % "|".join(_CP_VIEW_JSONB))
_CP_VIEW_ASIDE = "cheat page, set aside: "   # + a record's id: its attach key while a view is built without it
CP_ASIDE_ONE = 4                         # up to this many records of one game, each is left out alone first
_CP_SHAPE_ERRORS = (TypeError, LookupError, AttributeError, ValueError, ArithmeticError)


# ru U3 U10 U11, rw (the pairing class: V3 W24-W28): each record of the full
# view is read ONE BY ONE, against its own lane's ONE shape check for a stored
# record, before any view is built: a record with a fault is set aside alone,
# whatever the other record holds. The pass and the lane's own admin view ask
# the same function (seat_evidence.record_fault and its siblings, see there):
# every key of the layout present (the retention purge's lists all or none),
# no other key, every value inside its own field check, and the lane's
# cross-field rules. A number where a list belongs (pt_s = 0) is a fault:
# unreadable, never an empty list.
def cp_record_fault(lane, rec):
    """The first fault of the stored record `rec` of `lane` (its lane's one
    shape check), or None; a lane with no record check answers None."""
    import card_evidence as _cev
    import combat_evidence as _cbev
    import identity_clock_evidence as _ice
    import seat_evidence as _se
    check = {"seat": _se.record_fault, "identity_clock": _ice.ice_record_fault,
             "card": _cev.card_record_fault, "combat": _cbev.combat_record_fault}.get(lane)
    return None if check is None else check(rec)


def _cp_view_as_text(sql):
    """A view's SELECT with every _CP_VIEW_JSONB column of its select list
    asked for as text, under the name _CP_VIEW_TEXT + column; any other
    statement as it is."""
    if not sql.lstrip().startswith("SELECT "):
        return sql
    head, sep, tail = sql.partition(" FROM ")
    return _CP_VIEW_COL.sub(r"CAST(\1 AS text) %s\2" % _CP_VIEW_TEXT, head + sep) + tail


class _CpViewMappings:
    """A result's rows by column name as a lane view reads them: each row
    through the session's view_row, a row it leaves out not there."""

    def __init__(self, m, vdb):
        self._cp_m = m
        self._cp_vdb = vdb

    def all(self):
        return [r for r in map(self._cp_vdb.view_row, self._cp_m.all()) if r is not None]

    def fetchall(self):
        return self.all()

    def first(self):
        r = self._cp_m.first()
        return None if r is None else self._cp_vdb.view_row(r)

    def one(self):
        return self._cp_vdb.view_row(self._cp_m.one())

    def one_or_none(self):
        r = self._cp_m.one_or_none()
        return None if r is None else self._cp_vdb.view_row(r)

    def __iter__(self):
        return iter([r for r in map(self._cp_vdb.view_row, self._cp_m) if r is not None])

    def __getattr__(self, name):
        return getattr(self._cp_m, name)


class _CpViewResult:
    """A statement's result as a lane view sees it: rows by column name
    (`mappings()`) through _CpViewMappings; anything else the result's own."""

    def __init__(self, res, vdb):
        self._cp_res = res
        self._cp_vdb = vdb

    def mappings(self):
        return _CpViewMappings(self._cp_res.mappings(), self._cp_vdb)

    def __getattr__(self, name):
        return getattr(self._cp_res, name)


class _CpDeadlineDb:
    """The read's session as the lane views see it. Every statement a view
    sends is first held to the request deadline (cp_deadline_check), so a
    view cannot run on past it, and asks for its stored JSON as text
    (_cp_view_as_text); its rows come back through view_row. `pair`: the two
    player ids of the game. Anything else is the session's own."""

    def __init__(self, db, pair=()):
        self._cp_db = db
        self._cp_pair = {str(p) for p in pair}
        self.lane = None                     # the lane whose view runs (lane_views): its records' field checks
        self.start(())

    def start(self, aside):
        """Before one view is built: the ids of the records to build it
        without."""
        self.aside = frozenset(aside)
        self.held = []                       # ids of this game's pair's records the view was handed
        self.held_other = []                 # ids of another pair's
        self.out = {}                        # marked attach key -> the row of a record set aside
        self.order = []                      # (id, stored attach key, seat player id) of this pair's records, as read

    async def execute(self, clause, *args, **kwargs):
        cp_deadline_check(self._cp_db)
        sql = getattr(clause, "text", None)
        if isinstance(sql, str):
            asked = _cp_view_as_text(sql)
            clause = clause if asked == sql else _cp_text(asked)
        out = await self._cp_db.execute(clause, *args, **kwargs)
        cp_deadline_check(self._cp_db)          # rm R15: a statement that ends past it is not used
        return _CpViewResult(out, self)

    def view_row(self, row):
        """One row as a view is handed it. Its stored JSON is decoded once
        here; a stored STRING goes on as its own JSON text, because the view
        decodes a str once more, and comes out of that as the stored string
        (the text null stays the text null). A record (a row of an evidence
        table: payload, id, attach key and both seats) whose payload is not
        an object or has a field outside its lane's own check
        (cp_record_fault, ru U3), or whose id is in `aside`, is SET ASIDE: the view gets it
        under an attach key of no room, so it lists the record and compares
        the others without it (every view compares only the records whose
        attach key is the match's room), and _cp_asides puts it back; one of
        another pair, which the page never shows, is left out (None). A
        payload that is not an object, in a row that is no record, is null."""
        done = None
        for name in _CP_VIEW_JSONB:
            own_text = name + "_text"                # a view that reads the column as text itself (seat_evidence.stored_json)
            if _CP_VIEW_TEXT + name in row:
                value = row[_CP_VIEW_TEXT + name]
                value = _cp_decoded(value)[0] if isinstance(value, str) else value
            elif own_text in row:
                raw = row[own_text]
                value = _cp_decoded(raw)[0] if isinstance(raw, str) else raw
                done = dict(row) if done is None else done
                # the view decodes this text once: it gets the page's own decoding, re-encoded
                done[own_text] = None if raw is None else _cp_json.dumps(value)
            elif name in row:
                value = row[name]
            else:
                continue
            done = dict(row) if done is None else done
            done.pop(_CP_VIEW_TEXT + name, None)
            done[name] = value
        if done is None:
            return row
        if "payload" in done:
            mine = not self._cp_pair or self._cp_pair == {str(done.get("seat_player_id")),
                                                          str(done.get("other_player_id"))}
            if not all(k in done for k in ("id", "attach_key", "seat_player_id", "other_player_id")):
                done["payload"] = done["payload"] if isinstance(done["payload"], dict) else None
            elif done["id"] not in self.aside and cp_record_fault(self.lane, done["payload"]) is None:
                (self.held if mine else self.held_other).append(done["id"])
                if mine:
                    self.order.append((done["id"], done["attach_key"], done["seat_player_id"]))
            else:
                if not mine:
                    return None
                self.order.append((done["id"], done["attach_key"], done["seat_player_id"]))
                mark = _CP_VIEW_ASIDE + str(done["id"])
                self.out[mark] = dict(done)
                done["attach_key"] = mark
        for name in _CP_VIEW_JSONB:
            if isinstance(done.get(name), str):
                done[name] = _cp_json.dumps(done[name])
        return done

    def __getattr__(self, name):
        return getattr(self._cp_db, name)


def _cp_asides(view, out, room, lane=None, order=()):
    """The view with every record set aside (`out`, _CpDeadlineDb.out) back
    under its own attach key, its `record` the stored value as it is and
    `record_unreadable` true: the comparison was made without it. Every
    record keeps its own index (ru U10): `order` holds this pair's records as
    the view read them, (id, stored attach key), so this game's records are
    those whose stored key is `room`, in that order. Combat lists a record
    set aside under `other_attachment`; it goes back to `records` at its own
    index when its own key is the game's. rv U10 V27 V28, rw W25: the seat,
    identity and card views move the positions they computed over the records
    they compared to each record's index in their own `records` themselves
    (seat_evidence.seat_record_positions and its siblings), where a record set
    aside already stands in its place; combat's rows name their record by
    `seats`."""
    if not isinstance(view, dict):
        return view
    if not out:
        return view
    ids_room = list(dict.fromkeys(i for i, ak, _seat in order if ak == room))

    def own(x, row):
        x = dict(x, attach_key=row["attach_key"], record=row["payload"], record_unreadable=True)
        if x.get("names_the_match") is not None:
            x["names_the_match"] = row["attach_key"] == room
        return x

    games = []
    for g in view.get("games") or []:
        g = dict(g)
        back = []                                # combat: (own index, entry) of each record that goes back
        for x in list(g.get("other_attachment") or []):
            mark = x.get("attach_key") if isinstance(x, dict) else None
            if mark in out and out[mark]["attach_key"] == g.get("attach_key"):
                row = out[mark]
                g["other_attachment"] = [y for y in g["other_attachment"] if y is not x]
                at = ids_room.index(row["id"]) if row["id"] in ids_room else len(ids_room)
                back.append((at, dict({k: v for k, v in own(x, row).items() if k != "not_run"},
                                      conflict_kind=row.get("conflict_kind"), payload_bytes=row.get("payload_bytes"),
                                      lists_purged=row.get("lists_purged_at") is not None)))
        for name in ("records", "other_attachment"):
            if isinstance(g.get(name), list):
                g[name] = [own(x, out[x["attach_key"]]) if isinstance(x, dict) and x.get("attach_key") in out else x
                           for x in g[name]]
        if back:
            recs = list(g.get("records") or [])
            for at, entry in sorted(back, key=lambda t: t[0]):
                recs.insert(at, entry)
            g["records"] = recs
        games.append(g)
    return dict(view, games=games)


async def _cp_view_call(vdb, call, room, **kw):
    """One view over one key, or one match. rt T13: a stored value of the
    wrong JSON type costs its own record, never the lane. A payload that is
    not an object is set aside as it is read (view_row). When the view still
    fails on a value's shape (_CP_SHAPE_ERRORS: a wrong type INSIDE a
    payload), it is built again without the other pairs' records (the page
    shows none of them), then without each of the game's own in turn (up to
    CP_ASIDE_ONE of them): when exactly one of those builds stands, the
    record it left out is the wrong one. ru U3: every record was first read
    alone against its own lane's field checks (view_row, cp_record_fault), so
    one outside them is already set aside by itself; when each record can be
    read alone but the view fails with all of them, nothing says which is
    wrong and no record is marked for it: a failure no record explains, a cut
    statement and any database error are raised."""
    async def build(aside):
        vdb.start(aside)
        try:
            return _cp_asides(await call(**kw), vdb.out, room, vdb.lane, vdb.order), None
        except _CP_SHAPE_ERRORS as exc:
            if cp_query_cancelled(exc):
                raise
            return None, exc

    view, first = await build(())
    if first is None:
        return view
    others, mine = tuple(dict.fromkeys(vdb.held_other)), tuple(dict.fromkeys(vdb.held))
    if others:
        view, exc = await build(others)
        if exc is None:
            return view
    stood = []
    if len(mine) <= CP_ASIDE_ONE:
        for i in mine:
            view, exc = await build(others + (i,))
            if exc is None:
                stood.append(view)
        if len(stood) == 1:
            return stood[0]
    raise first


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
    view's error (R2 18): they end the read with 503 cheat_page_slow.
    `records_unreadable` counts the game's records whose stored value could
    not be used (_cp_view_call): each is listed with `record_unreadable`."""
    import card_evidence as _cev
    import combat_evidence as _cbev
    import identity_clock_evidence as _ice
    import seat_evidence as _sev
    vdb = _CpDeadlineDb(db, pair)
    calls = {"seat": lambda **kw: _sev.admin_view(vdb, rs=rs, **kw),
             "card": lambda **kw: _cev.admin_view(vdb, rs=rs, **kw),
             "combat": lambda **kw: _cbev.admin_view(vdb, rs=rs, **kw),
             "identity_clock": lambda **kw: _ice.ice_admin_view(vdb, **kw)}
    out = {}
    for lane in LANES:
        keys, total = follow[lane]
        call = calls[lane]
        vdb.lane = lane                       # ru U3: whose field checks read this view's records
        cp_deadline_check(db)
        try:
            async with db.begin_nested():
                if total == 0:
                    view = await _cp_view_call(vdb, call, room, match_id=match_id)
                elif not keys:
                    # rm R26: every key over the pair cap: the view's own fields (review_rules, labels,
                    # card's unregistered_by_day) from one stable-key read naming no key; each view then
                    # follows no key (its read by key matches no row), so no game entry comes back
                    view = await _cp_view_call(vdb, call, room, stable_game_key=None)
                else:
                    view = {"games": []}
                    for i, k in enumerate(keys):
                        part = await _cp_view_call(vdb, call, room, stable_game_key=k)
                        games = part.get("games") if isinstance(part, dict) else None
                        view = (dict(part, games=list(games or [])) if i == 0
                                else dict(view, games=view["games"] + list(games or [])))
            view = game_only_view(view, match_id, room, steams, lane=lane, pair=pair, finding_keys=finding_keys,
                                  unreadable_ids=unreadable_ids, ids_by_key=ids_by_key)
            if isinstance(view, dict):
                view = dict(view, keys_total=total, keys_cut=len(keys) < total, records_unreadable=sum(
                    1 for g in view.get("games") or [] if isinstance(g, dict)
                    for x in g.get("records") or [] if isinstance(x, dict) and x.get("record_unreadable")))
            out[lane] = view
        except _CpHTTPException:
            raise
        except Exception as exc:              # noqa: BLE001 -- one view cannot stop the others
            if cp_query_cancelled(exc):
                raise
            out[lane] = {"error": type(exc).__name__}
    return out


# -- /player -----------------------------------------------------------------------

# The player's window games, games judged per lane under the loaded revision,
# games judged in any lane (C4: games_judged_any), and games judged by anything,
# the sitting checks included (JUDGED_ALL: games_judged_all).
PLAYER_GAMES_SQL = ("WITH " + _PLAYER_WINDOW + ",\nm AS (SELECT m.id, m.player1_id, m.player2_id, m.ended_at "
                    "FROM matches m WHERE m.id IN (SELECT id FROM pm)),\n" + BASE_CTES + ",\n" + SITTING_ANY + "\n"
                    "SELECT CAST('games' AS text) lane, count(*) n FROM m"
                    + "".join(" UNION ALL SELECT CAST('%s' AS text), count(*) FROM j_%s" % (l, l) for l in LANES)
                    + " UNION ALL SELECT CAST('any' AS text), count(*) FROM m " + JUDGED_JOINS
                    + " WHERE " + JUDGED_ANY
                    + " UNION ALL SELECT CAST('all' AS text), count(*) FROM m " + JUDGED_ALL_JOINS
                    + " WHERE " + JUDGED_ALL)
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
 ORDER BY pf.created_at DESC, pf.id LIMIT CAST(:lim AS int)"""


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
    out = {k: {"findings": 0, "in_base": 0, "games": set(), "classes": {}} for k in CHEAT_KEYS}
    for it in items:
        cls = _class_of(it, steam)
        if cls is None:
            continue
        c = out[it["check"]["cheat"]]
        c["findings"] += 1
        c["in_base"] += 1 if it["id"] in base_ids else 0
        if it["game"] and it["id"] in base_ids:
            c["games"].add(it["game"]["match_id"])
            c["classes"].setdefault(it["game"]["match_id"], set()).add(cls)
    return out


def _marks_with_plugin(it, steam):
    """A plugin finding whose stored names this player's OWN record listed
    (by_player, as proof I ordered the records). Round rw (M1): a plugin
    list is record content and never marks a player, so the finding's
    `marked` is not read here."""
    plugin = it.get("plugin")
    return plugin is not None and any(
        b.get("steam_id") == steam and b.get("names") for b in plugin.get("by_player") or ())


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
        g = groups.setdefault(key, {"names": list(key), "shown": names_shown(own), "who": me.get("name") or steam,
                                    "subset": False, "games": set(), "days": set(), "finding_ids": []})
        g["subset"] = g["subset"] or bool(it["plugin"].get("subset"))     # rx: a cut list in any of its findings
        g["finding_ids"].append(it["id"])
        if it["game"]:
            g["games"].add(it["game"]["match_id"])
            g["days"].add(it["game"]["ended_at"][:10])
    out = []
    for g in groups.values():
        days = sorted(g["days"])
        out.append({"names": g["names"], "shown": g["shown"], "subset": g["subset"],
                    "sentence": plugin_sentence(g["who"] + "'s", g["names"], g["subset"]),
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
    _w, rs, _r = await active_rules(db)
    state, rev = rules_words(_w, rs)
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    binds = dict(base_binds(rules_by_id), pid=str(p["id"]), since=since, now=now, rev=rev)
    counts = {r["lane"]: int(r["n"] or 0) for r in await _cp_rows(db, PLAYER_GAMES_SQL, binds)}
    # C5: the totals, the named games and the plugin history read EVERY finding
    # of the player's window games (up to SITTING_SCAN, said by totals_partial);
    # only the list below is cut at PLAYER_FINDINGS.
    scan = BOUNDS["SITTING_SCAN"]
    rows = await _cp_rows(db, PLAYER_FINDINGS_SQL, dict(binds, lim=scan + 1))
    totals_partial = len(rows) > scan
    rows = rows[:scan]
    total = await _cp_rows(db, PLAYER_FINDINGS_TOTAL_SQL, binds)
    findings_total = int(total[0]["n"]) if total else 0
    every = await _finding_items(db, rows, rules_by_id, rs)
    by = _counts_for(p["id"], steam, every, {r["id"] for r in rows if r.get("in_base") is True})
    split = games_split(steam, every)
    plugins = player_plugins(steam, every)
    # a plugin finding whose names this player's own record listed stands first, then newest first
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
            "games_judged_all": counts.get("all", 0),
            "games_named": split["games_named"], "games_source": split["games_source"],
            "games_unnamed": split["games_unnamed"],
            "by_cheat": [dict({"key": k, "name": CHEAT_NAME[k], "findings": by[k]["findings"],
                               "games": len(by[k]["games"])}, **split_games(by[k]["classes"]),
                              **_in_and_out(by[k]["findings"], by[k]["in_base"]))
                         for k in CHEAT_KEYS],
            "plugins": plugins,
            "findings": items,
            "findings_total": findings_total,
            **_in_and_out(findings_total, total[0].get("n_in") if total else 0),
            "findings_capped": findings_total > len(items),
            "totals_partial": totals_partial,
            "flags": flags, "flags_total": int(frows[0]["total"]) if frows else 0,
            "flags_on_invalid_games": int(frows[0].get("invalid_total") or 0) if frows else 0}
    return cp_whole(db, body)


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
        FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f JOIN m ON m.id = f.match_id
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
    _w, rs, _r = await active_rules(db)
    state, rev = rules_words(_w, rs)
    rules_by_id = {r.id: r for r in rs.rules} if rs is not None else {}
    scan = BOUNDS["SITTING_SCAN"]
    declared = await declared_cheats(db, rev)
    rows = await _cp_rows(db, PLAYERS_SQL, dict(base_binds(rules_by_id, declared), since=_since(days, now), now=now,
                                                scan=scan + 1, rev=rev))
    # rm R19: one row beyond the scan says whether the scan was cut (an older
    # finding of a player the scan did not find may then exist)
    scan_capped = len(rows) > scan
    rows = rows[:scan]
    orders = await seat_orders(db, rows, rules_by_id)
    acc = {}
    check_games = {}          # rule id -> games where a finding of it names a player
    for r in rows:
        rule = rules_by_id.get(r["rule_id"])
        cheat = filed_cheat(declared, r["rule_id"])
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
                                          "findings": set(), "in_base": set(), "flags": set(), "by_cheat": {},
                                          "classes": {}})
            # R2 37: a finding counts once for a player, whatever the game's two columns hold
            a["findings"].add(r["id"])
            if r.get("in_base") is True:
                a["in_base"].add(r["id"])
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
                         **_in_and_out(len(a["findings"]), len(a["in_base"])),
                         "by_cheat": {k: len(v) for k, v in sorted(a["by_cheat"].items(),
                                                                   key=lambda kv: CHEAT_KEYS.index(kv[0]))},
                         "by_check": by_check_rows(a.get("by_check") or {}, check_games, rules_by_id)},
                        **split_games(a["classes"])))
    out.sort(key=players_order)
    body = {"generated_at": _ae._iso(now), "rules_state": state, "rules_rev": rev, "days": days,
            "limit": limit, "scan_capped": scan_capped, "players": out[:limit],
            # rt T12, T26: two facts, apart. `players_total` is every eligible player the scan
            # found, and `more` says the list leaves out one of THEM; `scan_capped` says the scan
            # was cut, so there may be others it did not find
            "players_total": len(out), "more": len(out) > limit}
    return cp_whole(db, body)
