"""The cheat page's word table (admin_cheat_page.MEASURES) and the filing of a
check under a cheat.

EVERY registered measure is written out here with its cheat, its words and its
unit, so a measure that is added without words of its own, or whose words or
filing move, turns a test red. No database. Rules here are MADE UP; no level
of the real private rule store appears in this file."""

import pytest

import admin_cheat_page as cp
import card_measures  # noqa: F401  (registers its measures)
import combat_measures  # noqa: F401
import identity_clock_measures  # noqa: F401
import review_measures as rm
from test_admin_cheat_page import _cmp, _Rule, _sitting


def _registered():
    return {n for n, e in rm.REGISTRY.items() if e.kind == "measure"}


# -- every registered measure ------------------------------------------------------------

def test_wd_every_registered_measure_has_an_entry_of_its_own():
    names = _registered()
    assert len(names) > 400
    own = [m[0] for m in cp.MEASURES]
    assert len(own) == len(set(own)), "a name stands twice in the table"
    # a name served only by a group's words is listed here: those words were written for something else
    assert sorted(names - set(own)) == []
    # and nothing in the table but the one group is the name of no measure
    assert sorted(set(own) - names) == ["b2.refill."]


def test_wd_every_measure_has_the_cheat_words_and_unit_written_here():
    want = {name: (cheat, words, unit) for name, cheat, words, unit in WORDS}
    assert len(want) == len(WORDS)
    assert sorted(_registered() ^ set(want)) == []
    wrong = {n: (cp.measure_info(n), w) for n, w in want.items() if cp.measure_info(n) != w}
    assert wrong == {}


def test_wd_words_are_plain_and_differ_from_measure_to_measure():
    seen = {}
    for name in sorted(_registered()):
        _cheat, words, _unit = cp.measure_info(name)
        assert words and words == words.strip() and len(words) <= 120, name
        assert not any(c in words for c in "_{}|<>") and not words.endswith("."), name
        seen.setdefault(words, []).append(name)
    # two measures may share words only when both lanes hold the same reading
    assert sorted(v for v in seen.values() if len(v) > 1) == SAME_WORDS


# -- what the measures of the audit say and where they are filed ---------------------------

@pytest.mark.parametrize("name, cheat, part", [
    # how long messages travel is no block timing
    ("game.age_sum_excess", "game_speed", "network delay"),
    ("game.age_sum_median", "game_speed", "network delay"),
    # the other player's game did not honour the block: not the blocking player's cheat
    ("seat.blocks_case_a_late", "other", "late, after it decided the hit"),
    ("seat.blocks_case_b", "other", "did not start"),
    ("seat.blocks_case_c", "other", "the other player's game let a hit through"),
    ("seat.shooter_block_faults", "other", "the other player's game received and did not start"),
    ("rec.b5_tot.contacts", "other", "blocked or not"),
    ("rec.b5_tot.contacts_in_own_window", "auto_block", "just after the player's own block"),
    # the aim's error is read when the other player comes into sight, not at the shot
    ("b1.react.err", "aimbot", "came into sight"),
    ("b1.hist.meas_volleys", "other", "volleys"),
    ("b1.hist.self_volleys", "other", "volleys"),
    ("b2.cycle.in_rl", "instant_reload", "while the gun was reloading"),
    ("b2.cycle.gap_first", "instant_reload", "from the magazine's last shot"),
    ("b4.hand.heldrej", "extra_cards", "should have refused"),
    ("b4.hand.deal", "other", "which deal"),
    # what the record says about the OTHER player
    ("seat.published_fps", "other", "the other player's game"),
    ("seat.cadence_interval_median", "other", "the other player's network updates"),
    ("seat.decided_hits", "other", "on the other player"),
    ("ic.seat.chain_other_game_ppm", "game_speed", "the other player's game clock"),
    ("ic.seat.rpc_total", "modified_client", "received from the other player"),
])
def test_wd_an_audited_measure_says_what_it_measures(name, cheat, part):
    got = cp.measure_info(name)
    assert got[0] == cheat and part in got[1], got


def test_wd_the_clock_rates_are_not_given_in_milliseconds():
    assert {cp.measure_info("game.drift_" + x)[2] for x in ("first", "second", "sum")} == {"hundredths of a ppm"}
    assert cp.measure_info("ic.seat.fit_unity_ppm")[2] == "ppm"


# -- the filing of a check --------------------------------------------------------------------

def test_wd_a_guard_on_a_sample_or_a_record_state_does_not_file_the_check():
    # round rw (M1 ruling): samples, stated values and states are context measures and never file
    rule = _Rule(when=("all", [_cmp("b1.react.first", "lt", 7), _cmp("b2.cycle.rexp", "gt", 1),
                               _cmp("b1.hist.compatible", "eq", 1), _cmp("rec.tot_s.volleys", "gt", 3)]))
    assert cp.rule_cheat(rule) == "aimbot" and cp.rule_cheats_read(rule) == ["aimbot"]
    card = _Rule(scope="card", when=("all", [_cmp("b4.hand.deal", "gt", 1), _cmp("b4.ph.phase", "gt", 1),
                                            _cmp("b4.hand.picked", "eq", 1), _cmp("b4.hand.w0", "gt", 0)]))
    assert cp.rule_cheat(card) == "card_draw" and cp.rule_cheats_read(card) == ["card_draw"]
    # a disagreement of the two records is evidence of its own (other): beside a reload time it is several
    rule = _Rule(when=("all", [_cmp("b2.refill.d_rl_g", "lt", 7), _cmp("b2.shot.d_first", "eq", 0),
                               _cmp("b2.cycle.mag_plus_regen", "gt", 1), _cmp("b2.stat.self.mag", "gt", 1)]))
    assert cp.rule_cheat(rule) == "several" and cp.rule_cheats_read(rule) == ["instant_reload", "other"]
    # controls: the conditions alone file under their own cheats
    assert cp.rule_cheat(_Rule(when=_cmp("b1.react.first", "lt", 7))) == "aimbot"
    assert cp.rule_cheat(_Rule(scope="card", when=_cmp("b4.hand.w0", "gt", 0))) == "card_draw"


def test_wd_a_stated_cheat_wins_and_a_word_that_is_no_cheat_does_not():
    rule = _Rule(when=("all", [_cmp("b1.react.first", "lt", 7), _cmp("b2.cycle.excess", "gt", 1)]))
    assert cp.rule_cheat(rule) == "several"               # two cheats' measures: no order decides
    rule.raw["cheat"] = "extra_shots"
    assert cp.rule_cheat(rule) == "extra_shots"
    rule.raw["cheat"] = "no_such_cheat"
    assert cp.rule_cheat(rule) == "several"
    rule.raw["cheat"] = ["extra_shots"]
    assert cp.rule_cheat(rule) == "several"
    sit = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    sit.raw["cheat"] = "other"
    assert cp.rule_cheat(sit) == "other"


def _identity(measure, *keys):
    return _Rule(scope="identity", when=_cmp(measure, "gt", 1),
                 show=[(k, rm.Entry("measure", "ic.seat.index")) for k in keys])


@pytest.mark.parametrize("measure, cheat", [
    ("ic.seat.rpc_total", "modified_client"), ("ic.seat.gclk_rate_ppm", "game_speed"),
    ("ic.seat.tdg_unexplained_share", "game_speed"), ("ic.seat.cad_step_ratio", "game_speed"),
    ("ic.seat.chain_other_game_ppm", "game_speed")])
def test_wd_an_identity_check_files_by_its_measure_whoever_it_names(measure, cheat):
    # round rw (M1): the filing reads the measure's cheat only, never which player the index key names
    assert cp.index_keys(_identity(measure, "seat")) == ("seat",)
    assert cp.rule_cheat(_identity(measure, "seat")) == cheat
    assert cp.rule_cheat(_identity(measure, "witness")) == cheat
    assert cp.rule_cheat(_identity(measure)) == cheat
    # and the recorder's own client still files a check that names the recorder
    assert cp.rule_cheat(_identity("ic.seat.asm_added", "seat")) == "modified_client"
    assert cp.rule_cheat(_identity("ic.seat.fit_unity_ppm", "seat")) == "game_speed"


# -- sitting checks -------------------------------------------------------------------------

def test_wd_a_sitting_check_names_its_rate_and_its_cheat():
    hit = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    blk = _sitting("sitting.rate_vs_own", num="side.blocks_successful", den="side.blocks_activated")
    assert (cp.rule_cheat(hit), cp.rule_cheat(blk)) == ("aimbot", "auto_block")
    assert cp.rule_sentence(hit) == (
        "Looks at a player's shots that hit out of their shots against one opponent on one day, compared with "
        "their own rate in their other games.")
    assert cp.rule_sentence(blk) == (
        "Looks at a player's right-click blocks that stopped a shot out of their right-click blocks against one "
        "opponent on one day, compared with their own rate in their other games.")


def test_wd_blocks_that_stop_working_against_one_opponent_are_filed_by_the_opponents_game():
    low = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    assert cp.rule_about(low) == "opponent" and cp.rule_cheat(low) == "modified_client"
    assert cp.rule_sentence(low) == (
        "Looks at a player's right-click blocks that stopped a shot out of their right-click blocks against one "
        "opponent on one day, against their own usual rate (a z-score at or below the check's level); a low rate "
        "points at the opponent's game, not at this player.")
    # a low hit rate shows no aimbot of either player
    miss = _sitting("sitting.binomial_vs_own", successes="side.shots_hit", trials="side.shots_fired")
    assert cp.rule_cheat(miss) == "other"


def test_wd_a_step_check_says_what_changed():
    step = _sitting("sitting.step_ratio", num="reporter.observed_batches", den="row.duration_s")
    assert cp.rule_cheat(step) == "game_speed"
    assert cp.rule_sentence(step) == (
        "Looks at network updates received from the other player compared with the game's length on one day: at a "
        "game, the average over that game and the games after it divided by the average over the games before it, "
        "tested against the check's range.")


def test_wd_every_sitting_sentence_is_filled():
    for kind in cp.SITTING_KINDS:
        rule = _sitting(kind)
        assert "{" not in cp.rule_sentence(rule) and "  " not in cp.rule_sentence(rule)
    assert all(w == w.strip() and w for w in cp.SIDE_WORDS.values())
    assert cp.SIDE_WORDS["side.blocks_activated"] == "right-click blocks"


# -- the written list ----------------------------------------------------------------------

# (measure, cheat, words, unit)
WORDS = (
    ("seat.index", "other", "which of the two records this is", None),
    ("seat.record_conflict", "other", "two different records sent for one player", None),
    ("seat.build_registered", "modified_client",
     "whether the stated mod build and its file digest are registered (release or beta)", None),
    ("seat.build_version", "modified_client", "the mod version the record states", None),
    ("seat.build_variant", "modified_client", "the kind of mod build the record states", None),
    ("seat.build_commit", "modified_client", "the source revision the mod build states", None),
    ("seat.dll_state", "modified_client", "whether the mod could read its own file", None),
    ("seat.compat", "modified_client", "the mod's own check for other plugins", None),
    ("seat.build_header_match", "modified_client",
     "whether the record and the request it came with state the same mod version", None),
    ("seat.build_relayed_match", "modified_client",
     "whether the mod build (version, kind and source revision) the other player's game saw is the one the record "
     "states", None),
    ("seat.build_differs", "modified_client",
     "in what the stated mod build differs from what the server and the other player saw", None),
    ("seat.published_hits", "other", "hits the other player's game published", "count"),
    ("seat.observed_hits", "other", "distinct bullets this player's game saw hit this player unblocked", "count"),
    ("seat.published_fps", "other", "the frame rate the other player's game published", "frames per second"),
    ("seat.cadence_interval_median", "other", "the middle time between the other player's network updates", "ms"),
    ("seat.rounds_recorded", "other", "the rounds won as the record holds them: this player's, then the other's",
     "count"),
    ("seat.rounds_match", "other", "the rounds won in the game's result: this player's, then the other's", "count"),
    ("seat.decided_hits", "other", "hits on the other player that this player's game decided, blocked ones included",
     "count"),
    ("seat.other_received_hits", "other",
     "hits from this player that the other player's game recorded, blocked ones included", "count"),
    ("seat.blocks_case_a_late", "other",
     "this player's blocks followed by a hit that went through, which reached the other game late, after it decided "
     "the hit", "count"),
    ("seat.blocks_case_b", "other",
     "this player's blocks followed by a hit that went through, which the other game had by the hit decision and "
     "did not start", "count"),
    ("seat.blocks_case_c", "other",
     "this player's blocks during which the other player's game let a hit through", "count"),
    ("seat.shooter_block_faults", "other",
     "this player's right-click blocks the other player's game received and did not start", "count"),
    ("seat.blocks_unrecorded_by_other", "other",
     "window-opening blocks the other record lacks, except any in flight at this player's last stamp; 0 if it omits "
     "some", "count"),
    ("game.age_sum_buckets", "other", "time slots in which the network delay could be compared", "count"),
    ("game.age_sum_min_median", "game_speed",
     "the middle, over the time slots, of each slot's lowest network delay, both ways added", "ms"),
    ("game.age_sum_median", "game_speed",
     "the middle, over the time slots, of each slot's middle network delay, both ways added", "ms"),
    ("game.age_sum_budget", "other", "the network delay the two players' pings allow", "ms"),
    ("game.age_sum_excess", "game_speed",
     "the network delay between the two players beyond what their pings allow", "ms"),
    ("game.drift_first", "game_speed",
     "the other player's clock rate measured by the first player's game", "hundredths of a ppm"),
    ("game.drift_second", "game_speed",
     "the other player's clock rate measured by the second player's game", "hundredths of a ppm"),
    ("game.drift_sum", "game_speed",
     "the two clock rate measurements added (two honest clocks give about zero)", "hundredths of a ppm"),
    ("game.drift_sign", "other", "how to read the sign of the clock rate", None),
    ("b4.hand.recorder", "other", "which record the offered hand comes from", None),
    ("b4.hand.meas", "other", "the seat whose offered hand is measured", None),
    ("b4.hand.phase", "other", "the number of the pick phase", None),
    ("b4.hand.deal", "other", "which deal of its pick phase the hand is", None),
    ("b4.hand.n", "extra_cards", "the number of cards in the offered hand", "count"),
    ("b4.hand.n_exp", "other", "the number of card places the game stated", "count"),
    ("b4.hand.n_reg", "other", "the number of card places the released game has", "count"),
    ("b4.hand.size", "extra_cards",
     "whether the offered hand has another size than the game states (1 yes, 0 no)", None),
    ("b4.hand.unres", "card_draw", "offered cards that are not in the recorded card list", "count"),
    ("b4.hand.notpool", "card_draw", "offered cards whose place, name or rarity does not match the game's card pool",
     "count"),
    ("b4.hand.dup", "extra_cards", "copies of a card offered again in one hand, after its first", "count"),
    ("b4.hand.heldrej", "extra_cards", "offered cards the held-card rule should have refused", "count"),
    ("b4.hand.w0", "card_draw", "offered cards of a rarity the draw never gives", "count"),
    ("b4.hand.spx", "extra_cards", "cards created for the hand minus the cards in it", "count"),
    ("b4.hand.spo", "extra_cards",
     "whether the hand's created-card list in the record is not empty (1 yes, 0 no)", None),
    ("b4.hand.ds0", "other",
     "whether someone other than the picker created a card or sent the pick (1 yes, 0 no)", None),
    ("b4.pick.out", "extra_cards", "whether the picked card was not in the offered hand (1 yes, 0 no)", None),
    ("b4.pick.slot", "extra_cards",
     "whether the stated place of the pick is not the picked card's (1 yes, 0 no)", None),
    ("b4.pick.who", "extra_cards", "whether the pick names another player than the hand's (1 yes, 0 no)", None),
    ("b4.hand.picked", "other", "whether a card was picked from the hand (1 yes, 0 no)", None),
    ("b4.hand.notrun", "other", "card checks that could not run on the hand", "count"),
    ("b4.hand.eligible", "other", "whether the hand can be counted for the card rarities (1 yes, 0 no)", None),
    ("b4.ph.recorder", "other", "which record the pick phase comes from", None),
    ("b4.ph.phase", "other", "the number of the pick phase", None),
    ("b4.ph.role", "other", "the player whose pick phase it is", None),
    ("b4.ph.last", "other", "whether it is the last recorded pick phase (1 yes, 0 no)", None),
    ("b4.ph.dvp", "extra_cards", "hands dealt in a pick phase, minus the picks it allows", "count"),
    ("b4.ph.picker", "extra_cards", "whether a pick phase opened for the wrong player (1 yes, 0 no)", None),
    ("b4.ph.notdone", "extra_cards",
     "whether a pick phase is recorded unfinished, except the last phase of a record that states a cut game "
     "(1 yes, 0 no)", None),
    ("b4.rec.index", "other", "which card record this is", None),
    ("b4.rec.inc", "other", "what the card record says it is missing", None),
    ("b4.rec.conflict", "other", "two different card records sent for one player (1 yes, 0 no)", None),
    ("b4.rec.unreg", "other", "whether the record's card pool is one the server does not know (1 yes, 0 no)", None),
    ("b4.rec.census", "other", "whether the server knows the record's card pool in full (1 yes, 0 no)", None),
    ("b4.rec.hands", "other", "offered hands in the card record", "count"),
    ("b4.rec.cut", "other", "whether the game ended before its result (1 yes, 0 no)", None),
    ("b4.rec.notrun_hands", "other", "offered hands that some card check could not run on", "count"),
    ("b4.rec.uncovered", "other", "parts of the card record that are not complete", "count"),
    ("b4.app.unpaired", "extra_cards", "cards added in play without a recorded pick", "count"),
    ("b4.app.offline", "other", "cards added through the game's offline path", "count"),
    ("b4.sc.rule", "other", "whether the record's Same Cards setting differs from the series' (1 yes, 0 no)", None),
    ("b4.report.picks.self.rec", "extra_cards", "this player's recorded picks missing from the game report", "count"),
    ("b4.report.picks.self.rep", "extra_cards",
     "this player's cards in the game report with no recorded pick", "count"),
    ("b4.report.picks.meas.rec", "extra_cards",
     "the other player's recorded picks missing from the game report", "count"),
    ("b4.report.picks.meas.rep", "extra_cards",
     "the other player's cards in the game report with no recorded pick", "count"),
    ("b4.game.records", "other", "card records of the game", "count"),
    ("b4.game.paired", "other", "whether both players sent a card record (1 yes, 0 no)", None),
    ("b4.pair.n", "other", "hands both players recorded under the same view id", "count"),
    ("b4.pair.unpair", "other", "hands that could not be paired: recorded by one player only, or without the same "
     "view id", "count"),
    ("b4.sc.norule", "other", "cards marked as shared in a series without Same Cards", "count"),
    ("b4.sc.open", "other", "Same Cards opening cards that differ between the two players", "count"),
    ("b4.sc.k", "other", "later Same Cards cards that differ between the two players without a reason", "count"),
    ("b4.pair.phase", "other", "the number of the pick phase both players recorded", None),
    ("b4.pair.deal", "other", "which deal of its pick phase both players recorded", None),
    ("b4.pair.slot", "extra_cards", "cards of one hand that differ between the two records", "count"),
    ("b4.pair.pick", "extra_cards", "whether the two records name different picks (1 yes, 0 no)", None),
    ("b4.pair.spawn", "extra_cards",
     "whether the two records count different numbers of created cards (1 yes, 0 no)", None),
    ("b4.pair.held", "extra_cards", "whether the two records name different held cards (1 yes, 0 no)", None),
    ("b4.rar.games", "other", "games counted for the card rarities, games whose hands were all left out included",
     "count"),
    ("b4.rar.hands", "other", "offered hands counted for the card rarities", "count"),
    ("b4.rar.slots", "other", "offered cards counted for the card rarities", "count"),
    ("b4.rar.notrun", "other", "offered hands left out of the card rarities", "count"),
    ("b4.rar.meas", "other", "whether the card rarities come from the other player's record", None),
    ("b4.rar.paired", "other", "whether both players' records cover the card rarities", None),
    ("b4.rar.obs.common", "card_draw", "common cards offered in counted hands", "count"),
    ("b4.rar.obs.uncommon", "card_draw", "uncommon cards offered in counted hands", "count"),
    ("b4.rar.obs.rare", "card_draw", "rare cards offered in counted hands", "count"),
    ("b4.rar.exp.common", "card_draw", "common cards the game's draw should offer in counted hands", "count"),
    ("b4.rar.exp.uncommon", "card_draw", "uncommon cards the game's draw should offer in counted hands", "count"),
    ("b4.rar.exp.rare", "card_draw", "rare cards the game's draw should offer in counted hands", "count"),
    ("b4.rar.var.common", "card_draw", "the normal spread (variance) of common cards offered in counted hands",
     "count"),
    ("b4.rar.var.uncommon", "card_draw", "the normal spread (variance) of uncommon cards offered in counted hands",
     "count"),
    ("b4.rar.var.rare", "card_draw", "the normal spread (variance) of rare cards offered in counted hands", "count"),
    ("b4.rar.dev.common", "card_draw",
     "common cards offered in counted hands against what the game's draw should offer", "standard deviations"),
    ("b4.rar.dev.uncommon", "card_draw",
     "uncommon cards offered in counted hands against what the game's draw should offer", "standard deviations"),
    ("b4.rar.dev.rare", "card_draw",
     "rare cards offered in counted hands against what the game's draw should offer", "standard deviations"),
    ("b2.cycle.account", "other", "whose record the magazine comes from", None),
    ("b2.cycle.units", "extra_shots", "ammunition used from one magazine", "count"),
    ("b2.cycle.mag_plus_regen", "other", "the magazine size plus the ammunition regained", "count"),
    ("b2.cycle.in_rl", "instant_reload",
     "ammunition used after the magazine ran out, while the gun was reloading", "count"),
    ("b2.cycle.tail", "other", "ammunition the empty gun still allows, such as the rest of a burst", "count"),
    ("b2.cycle.gap_first", "instant_reload", "the time from the magazine's last shot to the next volley", "ms"),
    ("b2.cycle.gap_second", "instant_reload",
     "the time from the magazine's last shot to the second volley after it", "ms"),
    ("b2.cycle.gap_third", "instant_reload",
     "the time from the magazine's last shot to the third volley after it", "ms"),
    ("b2.cycle.rexp", "other", "the gun's stated reload time", "ms"),
    ("b2.cycle.why", "other",
     "why the magazine was marked: a code adding 1 for too many shots and 2, 4, 8 or 16 for reload reasons", None),
    ("b2.cycle.end", "other", "how the magazine ended", None),
    ("b2.cycle.excess", "extra_shots", "ammunition used beyond the magazine and its regeneration", "count"),
    ("b2.cycle.regen", "other", "ammunition regained during the magazine", "count"),
    ("b2.cycle.regen_stated", "other", "ammunition regained as the record states it", "count"),
    ("b2.shot.d_ammo", "extra_shots", "the ammunition left at a shot, the shooter's record minus the other's", "count"),
    ("b2.shot.d_reloading", "instant_reload",
     "whether the gun was reloading at a shot, the shooter's record minus the other's", None),
    ("b2.shot.d_counter", "instant_reload",
     "the reload time left at a shot (-1 when not reloading), the shooter's record minus the other's", "ms"),
    ("b2.shot.d_first", "other", "the first-bullet-of-its-volley mark (1 yes, 0 no), the shooter's record minus the"
     " other's", None),
    ("b2.cycle.pid0", "other", "the first bullet of the magazine", None),
    ("b2.cycle.partner_absent", "other", "which record lacks the magazine", None),
    ("b2.shot.absent", "extra_shots", "which of the two records lacks a shot", None),
    ("b2.shot.owner_gate_flags", "other",
     "how the shot was fired: a code adding 1 forced, 2 ammunition used, 4 reloading, 8 no ammunition, 16 other gun",
     None),
    ("b2.shot.owner_since", "extra_shots", "the time since the shooter's previous attack", "ms"),
    ("b2.stat.d_mag", "extra_shots", "the magazine size, the shooter's record minus the other's", "count"),
    ("b2.stat.d_rexp", "instant_reload", "the stated reload time, the shooter's record minus the other's", "ms"),
    ("b2.stat.d_rtm", "instant_reload",
     "the reload time multiplier, the shooter's record minus the other's", "per mille"),
    ("b2.stat.d_cexp", "extra_shots", "the stated time between shots, the shooter's record minus the other's", "ms"),
    ("b2.stat.d_regen", "instant_reload",
     "the ammunition regeneration value, the shooter's record minus the other's", "per mille"),
    ("b2.stat.d_auto", "instant_reload",
     "whether the gun reloads by itself (1 yes, 0 no), the shooter's record minus the other's", None),
    ("b2.stat.fields_differing", "other", "the names of the gun values on which the two records differ", None),
    ("b2.refill.self_rl_g", "instant_reload", "the reload time in the shooter's record, on the game clock", "ms"),
    ("b2.refill.self_rl_s", "instant_reload",
     "the reload time in the shooter's record, on the shared server clock", "ms"),
    ("b2.refill.self_rl_r", "instant_reload", "the reload time in the shooter's record, in real time", "ms"),
    ("b2.refill.meas_rl_g", "instant_reload", "the reload time in the other player's record, on the game clock", "ms"),
    ("b2.refill.meas_rl_s", "instant_reload",
     "the reload time in the other player's record, on the shared server clock", "ms"),
    ("b2.refill.meas_rl_r", "instant_reload", "the reload time in the other player's record, in real time", "ms"),
    ("b2.refill.d_rl_g", "instant_reload",
     "the reload time on the game clock, the shooter's record minus the other's", "ms"),
    ("b2.refill.d_rl_s", "instant_reload",
     "the reload time on the shared server clock, the shooter's record minus the other's", "ms"),
    ("b2.refill.d_rl_r", "instant_reload",
     "the reload time in real time, the shooter's record minus the other's", "ms"),
    ("b2.refill.d_st_end", "instant_reload",
     "the end stamp of a refill entry, which a point's end can close too, the shooter's record minus the other's", "ms"),
    ("b2.refill.owner_only_units", "instant_reload", "ammunition refilled only in the shooter's own record", "count"),
    ("b2.refill.meas_only_units", "instant_reload", "ammunition refilled only in the other player's record", "count"),
    ("b2.regen.amt", "instant_reload", "ammunition regained at once", "count"),
    ("b2.regen.gap_g", "instant_reload",
     "the time from the gun's previous shot, refill, regain or redraw to regained ammunition, on the game clock", "ms"),
    ("b2.regen.gap_s", "instant_reload",
     "the time from the gun's previous shot, refill, regain or redraw to regained ammunition, on the server clock",
     "ms"),
    ("b2.regen.gap_r", "instant_reload",
     "the time from the gun's previous shot, refill, regain or redraw to regained ammunition, in real time", "ms"),
    ("b2.regen.stream_whole", "other", "whether every regain of ammunition was recorded", None),
    ("b2.atk.d_count", "extra_shots",
     "attacks the shooter sent, minus attacks the other player's game received", "count"),
    ("b2.direction.case", "other", "whether the two records of the shots agree", None),
    ("b2.direction.differs_by", "other", "in what the two records of the shots differ", None),
    ("b2.totals.d_units", "extra_shots",
     "ammunition used over the game, the shooter's record minus the other's", "count"),
    ("tb.point.game_real", "game_speed", "the game clock against real time (1000 is equal)", "per mille"),
    ("tb.point.srv_real", "game_speed", "the shared server clock against real time (1000 is equal)", "per mille"),
    ("tb.point.base", "game_speed", "the game's base speed (1000 is normal)", "per mille"),
    ("b5.pair.d_open", "other", "the start of a block, the shooter's record minus the blocking player's", "ms"),
    ("b5.pair.d_len", "other", "the length of a block, the shooter's record minus the blocking player's", "ms"),
    ("b5.pair.d_pred_lo", "other",
     "the start of a block minus the expected start, less the frame counts of the two games", "ms"),
    ("b5.pair.d_pred_hi", "other",
     "the start of a block minus the expected start, plus the frame counts of the two games", "ms"),
    ("b5.contact.since_c", "auto_block", "the time from a block to the shot that reached the blocking player", "ms"),
    ("b5.contact.since_ms", "auto_block",
     "the time from a block to the hit decision, as the shooter's game saw the block", "ms"),
    ("b5.contact.own_since", "auto_block",
     "the time from a block to the hit message, in the blocking player's game", "ms"),
    ("b3.top.d_perp", "aimbot",
     "how far a bullet was to the side of the path the game gives it", "hundredths of a map unit"),
    ("b3.top.mask", "other", "the cards that can steer the bullet (a code)", None),
    ("b3.top.speed", "other", "the bullet's speed", "hundredths of a map unit per second"),
    ("b1.hist.compatible", "other", "whether the two records' aim counts can be compared", None),
    ("b1.hist.meas_volleys", "other", "volleys with an aim reading in the other player's record", "count"),
    ("b1.hist.self_volleys", "other", "volleys with an aim reading in the shooter's own record", "count"),
    ("b5.push.d_fx", "other", "the sideways push of a hit, one record minus the other", "hundredths"),
    ("b5.push.d_fy", "other", "the upward push of a hit, one record minus the other", "hundredths"),
    ("b5.push.d_vax", "other",
     "the sideways speed after a push, one record minus the other", "hundredths of a map unit per second"),
    ("b5.push.d_vay", "other",
     "the upward speed after a push, one record minus the other", "hundredths of a map unit per second"),
    ("b5.push.mass", "other", "the mass of the pushed player", "hundredths"),
    ("b3.vchange.cause", "other",
     "what changed a bullet's flight in the shooter's game: a code adding causes, most of them the game's physics",
     None),
    ("b3.vchange.turn_mrad", "aimbot", "how far a bullet turned at a change in the shooter's game", "milliradians"),
    ("b3.bounce.target", "aimbot", "whom a bouncing bullet chose as its target", None),
    ("b3.bounce.nearer", "other", "which player was nearer to the bounce", None),
    ("b5.chain.msg_transit", "game_speed", "the time a hit message took to arrive", "ms"),
    ("b5.chain.dmg_transit", "game_speed", "the time a damage message took to arrive", "ms"),
    ("b5.chain.decision_to_screen", "game_speed", "the time from a hit decision to the hit on the other screen", "ms"),
    ("b5.chain.hp_to_frame", "other", "the time from the health change to the frame that showed it", "ms"),
    ("death.boundary.cause", "other", "what a death was recorded as (a code)", None),
    ("death.boundary.edge", "other", "the map edge a player died at (a code)", None),
    ("death.boundary.recent_hits", "other", "hits listed just before a death", "count"),
    ("death.boundary.d_px", "other", "the place of a death, one record minus the other", "hundredths of a map unit"),
    ("tb.point.slow", "game_speed", "the time a point ran in the game's slow motion", "ms"),
    ("tb.point.ramp", "game_speed", "the time a point ran while the game's speed was changing", "ms"),
    ("tb.point.clamp", "game_speed", "the time a point lost to frames longer than the game allows", "ms"),
    ("tb.point.frames", "other", "the frames of a point", "count"),
    ("tb.point.dt_med_us", "other", "the middle frame length of a point", "microseconds"),
    ("tb.point.dt_max_us", "other", "the longest frame of a point", "microseconds"),
    ("tb.point.real", "other", "the length of a point in real time", "ms"),
    ("tb.point.game", "game_speed", "the length of a point on the game clock", "ms"),
    ("tb.point.srv", "game_speed", "the length of a point on the shared server clock", "ms"),
    ("tb.point.ps", "other", "the start of the point on the shared server clock", "ms"),
    ("b5.ctl.cd", "other", "the block's cooldown", "ms"),
    ("b5.ctl.gap_prev", "other", "the time since the last block", "ms"),
    ("b5.ctl.len_g", "other", "the length of a block on the game clock", "ms"),
    ("b5.ctl.reopen", "other", "whether a block started again while it was up (1 yes, 0 no)", None),
    ("b5.ctl.scale_pm", "other", "the game's speed at a block", "per mille"),
    ("b5.ctl.press", "other", "the key press of a block, against its sending", "ms"),
    ("b5.ctl.fr", "other", "frames a block was up", "count"),
    ("b5.ctl.cd_c", "other", "the block's cooldown in the shooter's game", "ms"),
    ("b5.ctl.gap_prev_s", "other", "the time since the last block, in the shooter's game", "ms"),
    ("b5.ctl.len_cg", "other", "the length of a block on the shooter's game clock", "ms"),
    ("b5.ctl.started", "other", "whether a block started in the shooter's game (1 yes, 0 no)", None),
    ("b5.ctl.reopen_c", "other",
     "whether a block started again while it was up in the shooter's game (1 yes, 0 no)", None),
    ("b5.ctl.ta", "other", "the time a block took to reach the shooter's game", "ms"),
    ("b5.ctl.o_pred", "other", "the expected start of a block, against its sending", "ms"),
    ("b5.pair.d_len_g", "other",
     "the length of a block on the game clock, the shooter's record minus the blocking player's", "ms"),
    ("b5.pair.frame_bound", "other", "the frame counts of the two games during a block, added", "count"),
    ("b5.contact.pred_since", "auto_block",
     "the time from a block to the hit decision, corrected for the network delay", "ms"),
    ("b5.contact.contact_to_decision", "other", "the time from the shot reaching the player to the hit decision", "ms"),
    ("b5.refused.since_prev", "other", "the time since the last block at a press the game refused", "ms"),
    ("b5.refused.cd", "other", "the block's cooldown at a press the game refused", "ms"),
    ("b1.react.aim_on", "aimbot", "the time from the other player coming into sight to the aim being on them", "ms"),
    ("b1.react.first", "aimbot", "the time from the other player coming into sight to the first shot", "ms"),
    ("b1.react.err", "aimbot", "the aim's error when the other player came into sight", "milliradians"),
    ("b1.react.account", "other", "whose record the reaction comes from", None),
    ("b2.ivl.gmin", "extra_shots", "the shortest time between two volleys", "ms"),
    ("b2.ivl.cexp_min", "other", "the shortest stated time between shots", "ms"),
    ("b2.ivl.vmax", "extra_shots", "the most volleys inside one stated time between shots", "count"),
    ("b2.ivl.vexp", "other", "the volleys the gun allows inside one stated time between shots", "count"),
    ("b2.ivl.refreshes", "other", "times a card refreshed the gun", "count"),
    ("b2.ivl.account", "other", "whose record the times between shots come from", None),
    ("b3.tb.gap", "aimbot", "the time from a bounce to the bullet's next recorded flight, new direction or not", "ms"),
    ("b3.tb.has_retarget", "aimbot", "whether the bullet took a new direction after the bounce (1 yes, 0 no)", None),
    ("b3.tb.ang_to_me", "aimbot",
     "the angle between a bounced bullet's new direction and the player whose record this is", "milliradians"),
    ("b3.hm.ratio_pm", "aimbot", "one homing bullet's largest turn, against the turn its cards allow", "per mille"),
    ("b3.hm.packages", "other", "updates received for the homing bullet", "count"),
    ("b3.top.d_along", "aimbot",
     "how far a bullet was ahead on the path the game gives it", "hundredths of a map unit"),
    ("b3.top.ang", "aimbot", "the angle between a bullet's flight and the one the game gives it", "milliradians"),
    ("b3.top.dt", "other", "the time between the two states of the bullet that were compared", "ms"),
    ("rec.tb_tot.real", "other", "the game's length in real time", "ms"),
    ("rec.tb_tot.game", "game_speed", "the game's length on the game clock", "ms"),
    ("rec.tb_tot.srv", "game_speed", "the game's length on the shared server clock", "ms"),
    ("rec.tb_tot.frames", "other", "the frames of the game", "count"),
    ("rec.tb_tot.slow", "game_speed", "the time the game ran in slow motion", "ms"),
    ("rec.tb_tot.ramp", "game_speed", "the time the game ran while its speed was changing", "ms"),
    ("rec.tb_tot.clamp", "game_speed", "the time the game lost to frames longer than it allows", "ms"),
    ("rec.tb_tot.base_changes", "game_speed", "changes of the game's base speed", "count"),
    ("rec.tb_tot.points", "other", "the points of the game", "count"),
    ("rec.tot_s.cycles", "other", "magazines fired by this player", "count"),
    ("rec.tot_s.volleys", "other", "volleys fired by this player (one press can fire several bullets)", "count"),
    ("rec.tot_s.units", "other", "ammunition used by this player", "count"),
    ("rec.tot_s.noammo", "other", "bullets of this player that use no ammunition", "count"),
    ("rec.tot_s.separate", "other", "bullets of this player from a separate gun, such as a card's", "count"),
    ("rec.tot_s.gate", "other", "shots of this player that passed the game's own firing check", "count"),
    ("rec.tot_s.emit", "other", "attacks this player sent to the other game", "count"),
    ("rec.tot_s.atk_msg", "other", "attack messages received from this player, always 0 here (the other player's "
     "record counts them)", "count"),
    ("rec.tot_s.atk_noinit", "other", "attacks of this player that started no bullet", "count"),
    ("rec.tot_s.inits_rl", "instant_reload",
     "bullets of this player started while the empty gun was reloading", "count"),
    ("rec.tot_s.why_over_mag", "extra_shots",
     "magazines of this player with more shots than the magazine and its regeneration hold", "count"),
    ("rec.tot_s.why_in_reload", "instant_reload",
     "magazines of this player with shots after the magazine ran out, while the gun was reloading", "count"),
    ("rec.tot_s.why_short_gap", "instant_reload",
     "reloads of this player followed by a shot sooner than the stated reload time", "count"),
    ("rec.tot_s.why_found_reloading", "instant_reload",
     "magazines of this player in which a shot found the gun reloading", "count"),
    ("rec.tot_s.why_gate_reloading", "instant_reload",
     "magazines of this player in which a shot passed the firing check while the gun was reloading", "count"),
    ("rec.tot_s.sum_excess", "extra_shots",
     "shots of this player beyond the magazine and its regeneration, over the game", "count"),
    ("rec.tot_s.gap_minus_rexp_min", "instant_reload",
     "the shortest time from this player's emptied magazine to the next volley, minus the stated reload time", "ms"),
    ("rec.tot_s.cx_n", "other", "magazines of this player marked for any reason", "count"),
    ("rec.tot_s.cx_volleys", "other", "volleys of this player in the marked magazines", "count"),
    ("rec.tot_s.cx_units", "other", "ammunition used by this player in the marked magazines", "count"),
    ("rec.tot_s.rf_idle", "other", "refills of this player with no magazine in use", "count"),
    ("rec.tot_o.cycles", "other", "magazines fired by the other player", "count"),
    ("rec.tot_o.volleys", "other", "volleys fired by the other player (one press can fire several bullets)", "count"),
    ("rec.tot_o.units", "other", "ammunition used by the other player", "count"),
    ("rec.tot_o.noammo", "other", "bullets of the other player that use no ammunition", "count"),
    ("rec.tot_o.separate", "other", "bullets of the other player from a separate gun, such as a card's", "count"),
    ("rec.tot_o.gate", "other", "shots of the other player that passed the firing check, always 0 here (only their "
     "own record counts them)", "count"),
    ("rec.tot_o.emit", "other", "attacks the other player sent, always 0 here (only their own record counts them)",
     "count"),
    ("rec.tot_o.atk_msg", "other", "attack messages received from the other player", "count"),
    ("rec.tot_o.atk_noinit", "other", "attacks of the other player that started no bullet", "count"),
    ("rec.tot_o.inits_rl", "instant_reload",
     "bullets of the other player started while the empty gun was reloading", "count"),
    ("rec.tot_o.why_over_mag", "extra_shots",
     "magazines of the other player with more shots than the magazine and its regeneration hold", "count"),
    ("rec.tot_o.why_in_reload", "instant_reload",
     "magazines of the other player with shots after the magazine ran out, while the gun was reloading", "count"),
    ("rec.tot_o.why_short_gap", "instant_reload",
     "reloads of the other player followed by a shot sooner than the stated reload time", "count"),
    ("rec.tot_o.why_found_reloading", "instant_reload",
     "magazines of the other player in which a shot found the gun reloading", "count"),
    ("rec.tot_o.why_gate_reloading", "instant_reload",
     "magazines of the other player in which a shot passed the firing check while the gun was reloading", "count"),
    ("rec.tot_o.sum_excess", "extra_shots",
     "shots of the other player beyond the magazine and its regeneration, over the game", "count"),
    ("rec.tot_o.gap_minus_rexp_min", "instant_reload",
     "the shortest time from the other player's emptied magazine to the next volley, minus the stated reload time",
     "ms"),
    ("rec.tot_o.cx_n", "other", "magazines of the other player marked for any reason", "count"),
    ("rec.tot_o.cx_volleys", "other", "volleys of the other player in the marked magazines", "count"),
    ("rec.tot_o.cx_units", "other", "ammunition used by the other player in the marked magazines", "count"),
    ("rec.tot_o.rf_idle", "other", "refills of the other player with no magazine in use", "count"),
    ("rec.p3n.seen", "other", "the other player's bullets seen", "count"),
    ("rec.p3n.steer", "other", "the other player's bullets with a card that steers them", "count"),
    ("rec.p3n.hits_checked", "other", "the other player's hits the record counted as compared, the comparison run or not",
     "count"),
    ("rec.p3n.edge", "other", "bounces of the other player's bullets at the map's edge, each bounce counted", "count"),
    ("rec.p3n.target", "other", "bounces of the other player's bullets toward a target, each bounce counted", "count"),
    ("rec.p3n.sync", "other", "updates received for the other player's bullets", "count"),
    ("rec.p3n.evicted", "other", "the other player's bullets followed no longer, to make room", "count"),
    ("rec.p3self.own", "other", "this player's own bullets", "count"),
    ("rec.p3self.steer_a", "other", "this player's bullets with homing", "count"),
    ("rec.p3self.steer_b", "other", "this player's bullets with target bounce", "count"),
    ("rec.p3self.steer_c", "other", "this player's bullets with a map edge bounce", "count"),
    ("rec.p3self.steer_d", "other", "this player's bullets steered by remote", "count"),
    ("rec.p3self.steer_e", "other", "this player's bullets that dodge", "count"),
    ("rec.p3self.steer_f", "other",
     "this player's bullets with a flight pattern of their own, such as a wave", "count"),
    ("rec.p3self.steer_g", "other", "this player's bullets that drill through walls", "count"),
    ("rec.p3self.steer_h", "other", "this player's bullets that speed up", "count"),
    ("rec.p3self.own_target_bounces", "other", "target bounces of this player's own bullets", "count"),
    ("rec.b5_tot.own_blocks", "other", "this player's blocks", "count"),
    ("rec.b5_tot.other_blocks", "other", "the other player's blocks that arrived", "count"),
    ("rec.b5_tot.own_refused", "other", "this player's block presses the game refused", "count"),
    ("rec.b5_tot.own_gaps_below_cd", "other", "this player's blocks sooner than the block's cooldown", "count"),
    ("rec.b5_tot.other_gaps_below_cd", "other", "the other player's blocks sooner than the block's cooldown", "count"),
    ("rec.b5_tot.copy_starts_failed", "other",
     "the other player's blocks that arrived and did not start in this player's game", "count"),
    ("rec.b5_tot.contacts", "other", "shots that reached the player, blocked or not", "count"),
    ("rec.b5_tot.contacts_in_own_window", "auto_block",
     "shots that arrived just after the player's own block", "count"),
    ("rec.r_tot.push_own", "other", "pushes on this player", "count"),
    ("rec.r_tot.push_other", "other", "pushes on the other player", "count"),
    ("rec.r_tot.vchg", "other", "changes to the flight of this player's bullets", "count"),
    ("rec.r_tot.bsel", "other", "bounce targets chosen for this player's bullets", "count"),
    ("rec.r_tot.chain_own", "other", "hits on this player followed from message to screen", "count"),
    ("rec.r_tot.chain_other", "other", "hits on the other player followed from decision to message", "count"),
    ("rec.r_tot.death_own", "other", "this player's deaths", "count"),
    ("rec.r_tot.death_other", "other", "the other player's deaths", "count"),
    ("rec.cost.calls", "other", "times the recording code ran", "count"),
    ("rec.cost.total_us", "other", "the total time the recording code took", "microseconds"),
    ("rec.cost.max_us", "other", "the longest runs of the recording code, added up", "microseconds"),
    ("rec.cost.faults", "other", "errors inside the recording code", "count"),
    ("rec.omitted.tb", "other", "entries left out of the record: the time totals per point", "count"),
    ("rec.omitted.rx_s", "other", "entries left out of the record: this player's reactions", "count"),
    ("rec.omitted.rx_o", "other", "entries left out of the record: the other player's reactions", "count"),
    ("rec.omitted.gun_s", "other", "entries left out of the record: this player's gun values", "count"),
    ("rec.omitted.gun_o", "other", "entries left out of the record: the other player's gun values", "count"),
    ("rec.omitted.ivl_s", "other", "entries left out of the record: this player's times between shots", "count"),
    ("rec.omitted.ivl_o", "other", "entries left out of the record: the other player's times between shots", "count"),
    ("rec.omitted.cx_s", "other", "entries left out of the record: this player's marked magazines", "count"),
    ("rec.omitted.cx_o", "other", "entries left out of the record: the other player's marked magazines", "count"),
    ("rec.omitted.sh_s", "other", "entries left out of the record: this player's shots", "count"),
    ("rec.omitted.sh_o", "other", "entries left out of the record: the other player's shots", "count"),
    ("rec.omitted.p3top", "other", "entries left out of the record: the largest bullet differences", "count"),
    ("rec.omitted.p3tb", "other", "entries left out of the record: target bounces", "count"),
    ("rec.omitted.p3ht", "other", "entries left out of the record: the largest homing turns", "count"),
    ("rec.omitted.b5_s", "other", "entries left out of the record: this player's blocks", "count"),
    ("rec.omitted.b5_o", "other", "entries left out of the record: the other player's blocks", "count"),
    ("rec.omitted.b5_h", "other", "entries left out of the record: hit decisions", "count"),
    ("rec.omitted.b5_c", "other", "entries left out of the record: shots that reached this player", "count"),
    ("rec.omitted.b5_r", "other", "entries left out of the record: refused block presses", "count"),
    ("rec.omitted.push_s", "other", "entries left out of the record: pushes on this player", "count"),
    ("rec.omitted.push_o", "other", "entries left out of the record: pushes on the other player", "count"),
    ("rec.omitted.vchg", "other", "entries left out of the record: changes to a bullet's flight", "count"),
    ("rec.omitted.bsel", "other", "entries left out of the record: bounce targets", "count"),
    ("rec.omitted.ch_s", "other", "entries left out of the record: the hit timings on this player", "count"),
    ("rec.omitted.ch_o", "other", "entries left out of the record: the hit timings on the other player", "count"),
    ("rec.omitted.bd_s", "other", "entries left out of the record: this player's deaths", "count"),
    ("rec.omitted.bd_o", "other", "entries left out of the record: the other player's deaths", "count"),
    ("rec.frame_p50_us", "other", "the middle frame length", "microseconds"),
    ("rec.caps", "other", "which parts the combat record holds (a code)", None),
    ("rec.t0", "other", "the start of the game on the shared server clock", "ms"),
    ("rec.t0_src", "other", "where the start of the game was read from", None),
    ("b2.stat.self.mag", "other", "the magazine size in the shooter's own record", "count"),
    ("b2.stat.meas.mag", "other", "the magazine size in the other player's record", "count"),
    ("b2.stat.self.rt", "other", "the base reload time in the shooter's own record", "ms"),
    ("b2.stat.meas.rt", "other", "the base reload time in the other player's record", "ms"),
    ("b2.stat.d_rt", "instant_reload", "the base reload time, the shooter's record minus the other's", "ms"),
    ("b2.stat.self.rta", "other", "the reload time added by cards in the shooter's own record", "ms"),
    ("b2.stat.meas.rta", "other", "the reload time added by cards in the other player's record", "ms"),
    ("b2.stat.d_rta", "instant_reload", "the reload time added by cards, the shooter's record minus the other's", "ms"),
    ("b2.stat.self.rtm", "other", "the reload time multiplier in the shooter's own record", "per mille"),
    ("b2.stat.meas.rtm", "other", "the reload time multiplier in the other player's record", "per mille"),
    ("b2.stat.self.rexp", "other", "the stated reload time in the shooter's own record", "ms"),
    ("b2.stat.meas.rexp", "other", "the stated reload time in the other player's record", "ms"),
    ("b2.stat.self.as", "other", "the base time between shots in the shooter's own record", "ms"),
    ("b2.stat.meas.as", "other", "the base time between shots in the other player's record", "ms"),
    ("b2.stat.d_as", "extra_shots", "the base time between shots, the shooter's record minus the other's", "ms"),
    ("b2.stat.self.mult", "other", "the attack speed multiplier in the shooter's own record", "per mille"),
    ("b2.stat.meas.mult", "other", "the attack speed multiplier in the other player's record", "per mille"),
    ("b2.stat.d_mult", "extra_shots",
     "the attack speed multiplier, the shooter's record minus the other's", "per mille"),
    ("b2.stat.self.cexp", "other", "the stated time between shots in the shooter's own record", "ms"),
    ("b2.stat.meas.cexp", "other", "the stated time between shots in the other player's record", "ms"),
    ("b2.stat.self.nproj", "other", "the bullets per shot in the shooter's own record", "count"),
    ("b2.stat.meas.nproj", "other", "the bullets per shot in the other player's record", "count"),
    ("b2.stat.d_nproj", "extra_shots", "the bullets per shot, the shooter's record minus the other's", "count"),
    ("b2.stat.self.bursts", "other", "the shots per burst in the shooter's own record", "count"),
    ("b2.stat.meas.bursts", "other", "the shots per burst in the other player's record", "count"),
    ("b2.stat.d_bursts", "extra_shots", "the shots per burst, the shooter's record minus the other's", "count"),
    ("b2.stat.self.tbb", "other", "the time between the shots of a burst in the shooter's own record", "ms"),
    ("b2.stat.meas.tbb", "other", "the time between the shots of a burst in the other player's record", "ms"),
    ("b2.stat.d_tbb", "extra_shots",
     "the time between the shots of a burst, the shooter's record minus the other's", "ms"),
    ("b2.stat.self.regen", "other", "the ammunition regeneration value in the shooter's own record", "per mille"),
    ("b2.stat.meas.regen", "other", "the ammunition regeneration value in the other player's record", "per mille"),
    ("b2.stat.self.auto", "other", "whether the gun reloads by itself (1 yes, 0 no) in the shooter's own record", None),
    ("b2.stat.meas.auto", "other",
     "whether the gun reloads by itself (1 yes, 0 no) in the other player's record", None),
    ("b2.stat.self.refresh", "other",
     "whether damage refreshes the gun (1 yes, 0 no) in the shooter's own record", None),
    ("b2.stat.meas.refresh", "other",
     "whether damage refreshes the gun (1 yes, 0 no) in the other player's record", None),
    ("b2.stat.d_refresh", "other",
     "whether damage refreshes the gun (1 yes, 0 no), the shooter's record minus the other's", None),
    ("b2.stat.self.charge", "other",
     "whether the gun charges its shot (1 yes, 0 no) in the shooter's own record", None),
    ("b2.stat.meas.charge", "other",
     "whether the gun charges its shot (1 yes, 0 no) in the other player's record", None),
    ("b2.stat.d_charge", "other",
     "whether the gun charges its shot (1 yes, 0 no), the shooter's record minus the other's", None),
    ("b2.stat.self.lock", "other",
     "whether the gun is locked to its default (1 yes, 0 no) in the shooter's own record", None),
    ("b2.stat.meas.lock", "other",
     "whether the gun is locked to its default (1 yes, 0 no) in the other player's record", None),
    ("b2.stat.d_lock", "other",
     "whether the gun is locked to its default (1 yes, 0 no), the shooter's record minus the other's", None),
    ("b2.stat.self.spr", "other", "the spread of the shots in the shooter's own record", "milliradians"),
    ("b2.stat.meas.spr", "other", "the spread of the shots in the other player's record", "milliradians"),
    ("b2.stat.d_spr", "other", "the spread of the shots, the shooter's record minus the other's", "milliradians"),
    ("b2.stat.self.tmpl", "other", "the number of bullet kinds the gun fires in the shooter's own record", "count"),
    ("b2.stat.meas.tmpl", "other", "the number of bullet kinds the gun fires in the other player's record", "count"),
    ("b2.stat.d_tmpl", "other",
     "the number of bullet kinds the gun fires, the shooter's record minus the other's", "count"),
    ("rec.l_hat", "other", "the one-way network delay, half the middle ping", "ms"),
    ("rec.drop.mask", "other", "readings the recording code lost: bullets whose steering was not read", "count"),
    ("rec.drop.aim", "other", "readings the recording code lost: aim samples", "count"),
    ("rec.drop.res", "other", "readings the recording code lost: bullet comparisons", "count"),
    ("rec.drop.pack", "other", "readings the recording code lost: bullet update packets", "count"),
    ("rec.drop.vol_s", "other", "readings the recording code lost: this player's volleys", "count"),
    ("rec.drop.vol_o", "other", "readings the recording code lost: the other player's volleys", "count"),
    ("rec.drop.wait", "other", "readings the recording code lost: pushes waiting for their result", "count"),
    ("rec.drop.c_unpaired", "other",
     "readings the recording code lost: hit messages with no matching contact", "count"),
    ("rec.drop.c_outside", "other",
     "readings the recording code lost: hit messages whose contact was already matched", "count"),
    ("rec.drop.push_expired", "other", "readings the recording code lost: hits whose push never came", "count"),
    ("rec.drop.force_unkeyed", "other", "readings the recording code lost: pushes with no matching hit", "count"),
    ("rec.drop.unkeyed", "other", "readings the recording code lost: events with no matching bullet or press", "count"),
    ("rec.drop.ray_full", "other",
     "readings the recording code lost: sight checks with too many objects in the way", "count"),
    ("rec.drop.res_mask_unknown", "other",
     "readings the recording code lost: bullet comparisons with unknown steering", "count"),
    ("rec.drop.res_incomparable", "other",
     "readings the recording code lost: bullet comparisons across a map edge bounce", "count"),
    ("rec.drop.mask_unscanned", "other",
     "readings the recording code lost: bullets gone before their steering was read", "count"),
    ("rec.a1_tot.b5_h", "other", "hit decisions on the other player", "count"),
    ("rec.a1_tot.rx_on_s", "other", "times the other player came into this player's sight", "count"),
    ("rec.a1_tot.rx_on_o", "other", "times this player came into the other player's sight", "count"),
    ("rec.a1_tot.rx_samples", "other", "sight checks made", "count"),
    ("rec.cost_a1.calls", "other", "times the recording code ran", "count"),
    ("rec.cost_a1.total_us", "other", "the total time the recording code took", "microseconds"),
    ("rec.cost_a1.max_us", "other", "the longest runs of the recording code, added up", "microseconds"),
    ("rec.cost_a1.faults", "other", "errors inside the recording code", "count"),
    ("rec.listed", "other", "the entries in each list of the combat record", "count"),
    ("rec.a1sum", "aimbot",
     "aim error summaries of this player's aim and the other player's aim at them (samples, average, spread, "
     "unsighted)", None),
    ("rec.faults", "other", "faults found in the combat record", None),
    ("b3.tb.min_gap", "aimbot", "the shortest time from a bounce to the bullet's next recorded flight, new direction or not",
     "ms"),
    ("b3.hm.max_ratio_pm", "aimbot",
     "the largest turn of a homing bullet, against the turn its cards allow", "per mille"),
    ("b3.hm.hist", "aimbot", "updates of homing bullets counted by how much the bullet turned", "count"),
    ("b3.counts", "other",
     "the record's counters about the other player's bullets: seen, steered, hits checked, bounces, updates, dropped",
     None),
    ("b3.bounce.meas_gap", "aimbot",
     "the time from a bounce to the bullet's next recorded flight, in the other player's record", "ms"),
    ("death.boundary.push_unlisted", "other", "hits just before a death that have no recorded push", "count"),
    ("ic.seat.index", "other", "which of the two records this is", None),
    ("ic.seat.record_conflict", "other", "two different identity records sent for one player", None),
    ("ic.seat.build_registered", "modified_client",
     "whether the stated mod build and its file digest are registered (release or beta)", None),
    ("ic.seat.build_source", "modified_client", "the list (release or beta) the stated mod build is registered in",
     None),
    ("ic.seat.build_header_match", "modified_client",
     "whether the record and the request it came with state the same mod version", None),
    ("ic.seat.build_relayed_match", "modified_client",
     "whether the mod build (version, kind and source revision) the other player's game saw is the one the record "
     "states", None),
    ("ic.seat.chk_runs", "other", "times the mod checked for other plugins", "count"),
    ("ic.seat.chk_findings", "modified_client", "checks that found another plugin", "count"),
    ("ic.seat.chk_not_run", "other", "plugin checks that could not run", "count"),
    ("ic.seat.chk_boots", "other", "plugin checks made at the start of the game program", "count"),
    ("ic.seat.chk_first_change_moment", "modified_client", "when a plugin check first gave another result", None),
    ("ic.seat.proc_not_run_total", "other", "plugin checks that could not run since the game program started", "count"),
    ("ic.seat.proc_findings_total", "modified_client",
     "checks that found another plugin since the game program started", "count"),
    ("ic.seat.plug_count", "modified_client", "entries in the record's list of loaded plugins", "count"),
    ("ic.seat.plug_names", "modified_client", "the names in the record's list of loaded plugins", None),
    ("ic.seat.asm_total", "modified_client", "code files loaded into the game", "count"),
    ("ic.seat.asm_dynamic", "modified_client", "code files made while the game ran", "count"),
    ("ic.seat.asm_added", "modified_client", "code files loaded after the game began", "count"),
    ("ic.seat.asm_removed", "modified_client", "code files gone since the game began", "count"),
    ("ic.seat.asm_origin_other", "modified_client", "code files loaded from outside the game's folders", "count"),
    ("ic.seat.asm_origin_none", "modified_client", "code files loaded from no file", "count"),
    ("ic.seat.asm_origin_unreadable", "modified_client", "code files whose place could not be read", "count"),
    ("ic.seat.asm_names", "modified_client", "the names of the listed code files", None),
    ("ic.seat.asm_omitted", "other", "code files left out of the record's list", "count"),
    ("ic.seat.gdig_listed", "other", "game and loader files in the record", "count"),
    ("ic.seat.gdig_ok", "other", "game and loader files the mod could read", "count"),
    ("ic.seat.gdig_not_ok", "modified_client",
     "game and loader files the mod has no reading of: missing, failed to read, or not read yet", "count"),
    ("ic.seat.gdig_unregistered", "modified_client", "game and loader files that are not a known version", "count"),
    ("ic.seat.aload_disk_state", "modified_client", "whether the game's loaded main file could be found on disk", None),
    ("ic.seat.aload_mvid_differs", "modified_client",
     "whether the game's loaded main file differs from the one on disk", None),
    ("ic.seat.ldir_plugins_state", "modified_client", "whether the plugin folder could be read", None),
    ("ic.seat.ldir_plugins_files", "modified_client", "DLL files the survey counted in the plugin folder", "count"),
    ("ic.seat.ldir_patchers_state", "modified_client", "whether the patcher folder could be read", None),
    ("ic.seat.ldir_patchers_files", "modified_client", "DLL files the survey counted in the patcher folder", "count"),
    ("ic.seat.ldir_truncated", "other", "whether a folder's file list was cut short", None),
    ("ic.seat.hp_foreign_methods", "modified_client",
     "game functions the mod depends on that code other than the mod changed", "count"),
    ("ic.seat.hp_owner_names", "modified_client",
     "the names of other code that changed game functions the mod depends on", None),
    ("ic.seat.hp_all_patched", "modified_client", "game functions changed by any code, the mod included", "count"),
    ("ic.seat.hp_all_owner_names", "modified_client", "the names in the record's list of code that changed game functions",
     None),
    ("ic.seat.rpc_names", "modified_client", "the names in the record's list of network calls received from the other player",
     None),
    ("ic.seat.rpc_total", "modified_client",
     "network calls received from the other player, summed over the record's list of call names", "count"),
    ("ic.seat.send_cfg_changes", "modified_client",
     "changes of the network update rate away from its start value during the game", "count"),
    ("ic.seat.ser_rate_start", "game_speed", "the network update rate at the start of the game", "per second"),
    ("ic.seat.ser_rate_end", "game_speed", "the network update rate at the end of the game", "per second"),
    ("ic.seat.gclk_rate_ppm", "game_speed", "the other player's game clock against this player's real clock", "ppm"),
    ("ic.seat.gclk_pairs", "other", "readings of the other player's game clock", "count"),
    ("ic.seat.gclk_span_ms", "other", "how long the other player's game clock was read", "ms"),
    ("ic.seat.tdg_n", "other", "the other player's updates with a time reading, while they moved", "count"),
    ("ic.seat.tdg_sat", "other",
     "the other player's updates while they moved whose stated time step is at its limit", "count"),
    ("ic.seat.tdg_unexplained_share", "game_speed",
     "the share of the other player's moving updates in the record's gap bins from the check's cut bin up (1 is all)",
     None),
    ("ic.seat.cad_step_ratio", "game_speed",
     "the largest change in the time between the other player's updates (2 is double)", "times"),
    ("ic.seat.cad_step_bucket", "other", "when the time between the other player's updates changed the most", None),
    ("ic.seat.fit_sw_ppm", "game_speed", "this player's real clock against the server's clock", "ppm"),
    ("ic.seat.fit_sw_err_ppm", "other", "how exact the reading of this player's real clock is", "ppm"),
    ("ic.seat.fit_sw_points", "other", "readings of this player's real clock at the server", "count"),
    ("ic.seat.fit_sw_span_ms", "other", "how long this player's real clock was read at the server", "ms"),
    ("ic.seat.fit_unity_ppm", "game_speed", "this player's game clock against the server's clock", "ppm"),
    ("ic.seat.fit_unity_err_ppm", "other", "how exact the reading of this player's game clock is", "ppm"),
    ("ic.seat.fit_unity_points", "other", "readings of this player's game clock at the server", "count"),
    ("ic.seat.fit_unity_span_ms", "other", "how long this player's game clock was read at the server", "ms"),
    ("ic.seat.fit_photon_ppm", "game_speed", "this player's shared network clock against the server's clock", "ppm"),
    ("ic.seat.fit_photon_err_ppm", "other", "how exact the reading of this player's shared network clock is", "ppm"),
    ("ic.seat.fit_photon_points", "other", "readings of this player's shared network clock at the server", "count"),
    ("ic.seat.fit_photon_span_ms", "other", "how long this player's shared network clock was read at the server", "ms"),
    ("ic.seat.chain_other_game_ppm", "game_speed",
     "the other player's game clock against the server's clock, through this player's real clock", "ppm"),
    ("ic.seat.post_clock", "other", "the state of the clock stamp the record first came with", None),
    ("ic.seat.conn_class", "vpn_shared", "the kind of address range the connection came from", None),
    ("ic.seat.conn_ranges", "other", "the address range list the connection was read with", None),
    ("ic.seat.points_unpaired", "other", "points that began without a shared start time", "count"),
    ("ic.seat.points_over_cap", "other", "points beyond the number the record holds", "count"),
    ("ic.seat.cost_faults", "other", "errors inside the recording code", "count"),
    ("ic.seat.omitted", "other", "entries left out of the identity record", "count"),
    ("ic.point.seat", "other", "which player the point's times are about", None),
    ("ic.point.index", "other", "the number of the point", None),
    ("ic.point.paired", "other", "whether both players recorded the point", None),
    ("ic.point.release_seen_minus_stated", "game_speed",
     "when the other record saw the player in position, minus when their own record says they could move", "ms"),
    ("ic.point.input_seen_minus_stated", "game_speed",
     "the player's first input of a point, the other record minus their own", "ms"),
    ("ic.point.shot_seen_minus_stated", "game_speed",
     "the player's first shot of a point, the other record minus their own", "ms"),
    ("ic.point.inpos_expected", "other", "when the player should be in position at a point's start", "ms"),
    ("ic.point.inpos_late", "game_speed", "how late the player was in position at a point's start", "ms"),
    ("ic.point.input_after_inpos", "game_speed", "the time from being in position to the first input", "ms"),
    ("ic.point.move_after_inpos", "game_speed", "the time from being in position to the first movement", "ms"),
    ("ic.point.seen_aim_first", "game_speed",
     "the first aim movement once in position, from a point's start, as the other game saw it", "ms"),
    ("ic.point.seen_shot_first", "game_speed", "the first shot after a point's start, as the other game saw it", "ms"),
    ("ic.point.seen_in_first", "game_speed", "the first input after a point's start, as the other game saw it", "ms"),
    ("ic.point.seen_move_first", "game_speed",
     "the first movement once in position, from a point's start, as the other game saw it", "ms"),
    ("ic.point.seen_td_max", "other",
     "the longest time step the player's updates stated in a point, through the update that put them in position",
     "ms"),
    ("ic.point.seen_td_sat", "other",
     "updates of a point whose stated time step is at its limit, through the update that put the player in position",
     "count"),
    ("ic.point.seen_gap_max", "other",
     "the longest time between the player's updates in a point, through the one with their first input", "ms"),
    ("ic.point.seen_n_pk", "other", "the player's updates received in a point, through the one with their first input",
     "count"),
    ("ic.point.seen_dist_start", "other",
     "the player's distance from their start position at the first update of the point the other game received",
     "hundredths of a map unit"),
    ("ic.point.seen_pub_fps", "other", "the frame rate the player's game published", "frames per second"),
    ("ic.point.own_map_wait", "game_speed", "the time the player's game waited for the map", "ms"),
    ("ic.point.own_rel", "game_speed", "when the player's game let them move at a point's start", "ms"),
    ("ic.point.own_mv_frames", "other", "the frames of the move to the start position", "count"),
    ("ic.point.own_mv_ft_max_us", "other", "the longest frame of the move to the start position", "microseconds"),
    ("ic.point.own_mv_t", "game_speed",
     "the length of the move to the start position, as the player's game states it", "ms"),
    ("ic.point.seen_ps_age", "other", "how old the point's start message was in the other game", "ms"),
    ("ic.point.own_ps_age", "other", "how old the point's start message was in the player's game", "ms"),
    ("ic.point.input_arrival_lag", "other", "the time the first input took to arrive", "ms"),
    ("ic.point.wall_minus_game", "game_speed",
     "from release to the end of a point, the real time minus the game clock time", "ms"),
)

# the same reading, held by two lanes or two lists
SAME_WORDS = [
    ["b4.hand.phase", "b4.ph.phase"],
    ["ic.seat.build_header_match", "seat.build_header_match"],
    ["ic.seat.build_registered", "seat.build_registered"],
    ["ic.seat.build_relayed_match", "seat.build_relayed_match"],
    ["ic.seat.cost_faults", "rec.cost.faults", "rec.cost_a1.faults"],
    ["ic.seat.index", "seat.index"],
    ["rec.cost.calls", "rec.cost_a1.calls"],
    ["rec.cost.max_us", "rec.cost_a1.max_us"],
    ["rec.cost.total_us", "rec.cost_a1.total_us"],
]
