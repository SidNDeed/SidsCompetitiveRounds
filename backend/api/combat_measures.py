"""Combat evidence: the public description of one ranked game's combat records.

What this module holds, on the server side, in one place:

  * the WIRE LAYOUT of the combat record: the one record bound, every list
    cap, every field's bounds, the budgeter's tiers (COMBAT_WIRE, pinned by
    the no-tunables guard);
  * the reference byte BUDGETER and its maximum-width proof (the client must
    produce byte-identical output; a shared fixture set pins it);
  * the CYCLE REBUILD of each gun from that gun's shot and refill stream;
  * the PAIRING of the two seats' records of one game and one canonical seat
    pair, with what one record alone can and cannot show;
  * the public MEASURES over that pairing, registered in the review
    vocabulary with per-entry semantic fingerprints;
  * the reference INTEGRATOR of an unsteered projectile and the residual
    encoding the bullet-path evidence uses;
  * the descriptive SECTIONS a seat fills only when the whole room carries
    the capability (the `caps` bits): each push applied by a hit, the owner's
    own changes of its projectiles' velocity and target-bounce selections,
    the chain of a hit from the shooter's decision to the victim's screen,
    and each boundary death with the hits that preceded it. A section the
    record did not fill reads NOT-RUN (not collected), never empty-and-fine.

Everything here DESCRIBES. The comparisons it makes (rounds fired beyond a
magazine and its regeneration, a refill sooner than the stated reload) are
the game's own rule arithmetic, used to label a cycle and to decide what a
full record keeps; none of them opens a review item. Which description meets
which operator, at what value and with what words, is a rules revision that
is not part of this repository. A measure whose input is missing, trimmed,
or of an incompatible measurement version answers None and the view names
the reason (NOT-RUN); it never answers zero and never passes.
"""

from __future__ import annotations

import json
import math
import struct
from collections import Counter

import review_measures as rm

# The wire layout. Field tuples are (name, lowest, highest); every value on
# the wire is an integer inside its bounds, every string ASCII. Kinds:
#   int, enum            a scalar
#   row                  one fixed-length integer array
#   rows                 a fixed number of fixed-length integer arrays
#   hist                 a fixed-length integer array (histogram bins)
#   list                 at most `cap` rows; `tier` names the budgeter tier
#                        (zero: never trimmed, only truncated to its cap)
#   groups               at most `cap` cycle groups [header, shots, regens]
#   omit                 entries removed per list, keys in list order
COMBAT_WIRE = {
    "contract": 1,
    "schema": 1,
    "consts_known": (1,),
    "record_max_bytes": 16384,
    "seat_hourly_cap": 40,
    "sign_prefix": "combat-evidence:v1:",
    "collectors": 13,
    "gap_count": 3,
    "group_parts": 3,
    "spec": (
        ("schema", ("int", 1, 1)),
        ("consts", ("int", 1, 999)),
        ("caps", ("int", 0, 15)),
        ("t0", ("int", -2147483648, 2147483647)),
        ("t0_src", ("enum", ("m", "o"))),
        ("frame_p50_us", ("int", 0, 1000000)),
        ("cost", ("rows", 13, (("calls", 0, 99999999), ("total_us", 0, 2147483647),
                               ("max_us", 0, 99999999), ("faults", 0, 99999999)))),
        ("l_hat", ("int", -1, 600000)),
        ("tb_tot", ("row", (("real", 0, 99999999), ("game", 0, 99999999),
                            ("srv", -99999999, 99999999), ("frames", 0, 99999999),
                            ("slow", 0, 99999999), ("ramp", 0, 99999999), ("clamp", 0, 99999999),
                            ("base_changes", 0, 9999), ("points", 0, 9999)))),
        ("tb", ("list", 27, 3, (("pt", 0, 99), ("ps", -2147483648, 2147483647),
                                ("real", 0, 3600000), ("game", 0, 3600000),
                                ("srv", -3600000, 3600000), ("frames", 0, 1000000),
                                ("slow", 0, 3600000), ("ramp", 0, 3600000), ("clamp", 0, 3600000),
                                ("dt_med_us", 0, 9999999), ("dt_max_us", 0, 99999999),
                                ("base", 0, 10000)))),
        ("a1s", ("hist", 16, 0, 99999)),
        ("a1p", ("hist", 16, 0, 99999)),
        ("a1m", ("hist", 16, 0, 99999)),
        ("a1n", ("hist", 16, 0, 99999)),
        ("a1sum", ("rows", 4, (("n", 0, 99999), ("mean", -3142, 3142), ("sd", 0, 3142),
                               ("no_sight", 0, 99999)))),
        ("rx_s", ("list", 48, 1, (("onset", -2147483648, 2147483647), ("aim_on", -1, 600000),
                                  ("first", -1, 600000), ("err", 0, 3142)))),
        ("rx_o", ("list", 48, 1, (("onset", -2147483648, 2147483647), ("aim_on", -1, 600000),
                                  ("first", -1, 600000), ("err", 0, 3142)))),
        ("gun_s", ("list", 10, 0, (("pt", 0, 99), ("mag", 1, 90), ("rt", 0, 600000),
                                   ("rta", -600000, 600000), ("rtm", 0, 1000000), ("rexp", 0, 600000),
                                   ("as", 0, 600000), ("mult", 0, 1000000), ("cexp", 0, 600000),
                                   ("nproj", 0, 999), ("bursts", 0, 999), ("tbb", 0, 600000),
                                   ("regen", 0, 1000000), ("auto", 0, 1), ("refresh", 0, 1),
                                   ("charge", 0, 1), ("lock", 0, 1), ("spr", 0, 3142),
                                   ("tmpl", 1, 99)))),
        ("gun_o", ("list", 10, 0, (("pt", 0, 99), ("mag", 1, 90), ("rt", 0, 600000),
                                   ("rta", -600000, 600000), ("rtm", 0, 1000000), ("rexp", 0, 600000),
                                   ("as", 0, 600000), ("mult", 0, 1000000), ("cexp", 0, 600000),
                                   ("nproj", 0, 999), ("bursts", 0, 999), ("tbb", 0, 600000),
                                   ("regen", 0, 1000000), ("auto", 0, 1), ("refresh", 0, 1),
                                   ("charge", 0, 1), ("lock", 0, 1), ("spr", 0, 3142),
                                   ("tmpl", 1, 99)))),
        ("tot_s", ("row", (("cycles", 0, 99999), ("volleys", 0, 9999999), ("units", 0, 9999999),
                           ("noammo", 0, 9999999), ("separate", 0, 9999999), ("gate", 0, 9999999),
                           ("emit", 0, 9999999), ("atk_msg", 0, 9999999), ("atk_noinit", 0, 9999999),
                           ("inits_rl", 0, 9999999), ("why_over_mag", 0, 99999),
                           ("why_in_reload", 0, 99999), ("why_short_gap", 0, 99999),
                           ("why_found_reloading", 0, 99999), ("why_gate_reloading", 0, 99999),
                           ("sum_excess", 0, 9999999), ("gap_minus_rexp_min", -600001, 600000),
                           ("cx_n", 0, 99999), ("cx_volleys", 0, 9999999), ("cx_units", 0, 9999999),
                           ("rf_idle", 0, 99999)))),
        ("tot_o", ("row", (("cycles", 0, 99999), ("volleys", 0, 9999999), ("units", 0, 9999999),
                           ("noammo", 0, 9999999), ("separate", 0, 9999999), ("gate", 0, 9999999),
                           ("emit", 0, 9999999), ("atk_msg", 0, 9999999), ("atk_noinit", 0, 9999999),
                           ("inits_rl", 0, 9999999), ("why_over_mag", 0, 99999),
                           ("why_in_reload", 0, 99999), ("why_short_gap", 0, 99999),
                           ("why_found_reloading", 0, 99999), ("why_gate_reloading", 0, 99999),
                           ("sum_excess", 0, 9999999), ("gap_minus_rexp_min", -600001, 600000),
                           ("cx_n", 0, 99999), ("cx_volleys", 0, 9999999), ("cx_units", 0, 9999999),
                           ("rf_idle", 0, 99999)))),
        ("ivl_s", ("list", 27, 0, (("pt", 0, 99), ("gmin", -1, 600000), ("cexp_min", -1, 600000),
                                   ("vmax", 0, 9999), ("vexp", 0, 9999), ("refreshes", 0, 9999)))),
        ("ivl_o", ("list", 27, 0, (("pt", 0, 99), ("gmin", -1, 600000), ("cexp_min", -1, 600000),
                                   ("vmax", 0, 9999), ("vexp", 0, 9999), ("refreshes", 0, 9999)))),
        ("cx_s", ("list", 24, 0, (("s0", -2147483648, 2147483647), ("units", 0, 9999),
                                  ("vol", 0, 9999), ("mag", 1, 90), ("regen", 0, 9999),
                                  ("exh", -1, 600000), ("in_rl", 0, 9999), ("tail", 0, 9999),
                                  ("gap_first", -1, 600000), ("gap_second", -1, 600000),
                                  ("gap_third", -1, 600000), ("rexp", 0, 600000), ("end", 0, 4),
                                  ("why", 0, 31)))),
        ("cx_o", ("list", 24, 0, (("s0", -2147483648, 2147483647), ("units", 0, 9999),
                                  ("vol", 0, 9999), ("mag", 1, 90), ("regen", 0, 9999),
                                  ("exh", -1, 600000), ("in_rl", 0, 9999), ("tail", 0, 9999),
                                  ("gap_first", -1, 600000), ("gap_second", -1, 600000),
                                  ("gap_third", -1, 600000), ("rexp", 0, 600000), ("end", 0, 4),
                                  ("why", 0, 31)))),
        ("sh_s", ("groups", 160, 3,
                  (("s0", -2147483648, 2147483647), ("pid0", 0, 2147483647), ("n", 1, 99999),
                   ("pt", 0, 99), ("end", 0, 4), ("src", 0, 2), ("amt", -1, 999),
                   ("st_end", -2147483648, 2147483647), ("rl_g", -1, 600000), ("rl_s", -1, 600000),
                   ("rl_r", -1, 600000), ("rg", 0, 99999), ("nrg", 0, 99999)),
                  32,
                  (("dpid", -2147483647, 2147483647), ("dt", -600000, 600000),
                   ("ammo_before", -999, 999), ("reloading", 0, 1), ("counter", -1, 600000),
                   ("rep", -1, 999), ("since", -1, 600000), ("fl", 0, 31)),
                  32,
                  (("k", 0, 99999), ("amt", 1, 999), ("st", -2147483648, 2147483647),
                   ("gap_g", -1, 600000), ("gap_s", -1, 600000), ("gap_r", -1, 600000)))),
        ("sh_o", ("groups", 160, 3,
                  (("s0", -2147483648, 2147483647), ("pid0", 0, 2147483647), ("n", 1, 99999),
                   ("pt", 0, 99), ("end", 0, 4), ("src", 0, 2), ("amt", -1, 999),
                   ("st_end", -2147483648, 2147483647), ("rl_g", -1, 600000), ("rl_s", -1, 600000),
                   ("rl_r", -1, 600000), ("rg", 0, 99999), ("nrg", 0, 99999)),
                  32,
                  (("dpid", -2147483647, 2147483647), ("dt", -600000, 600000),
                   ("ammo_before", -999, 999), ("reloading", 0, 1), ("counter", -1, 600000),
                   ("am", -1, 600000)),
                  32,
                  (("k", 0, 99999), ("amt", 1, 999), ("st", -2147483648, 2147483647),
                   ("gap_g", -1, 600000), ("gap_s", -1, 600000), ("gap_r", -1, 600000)))),
        ("p3n", ("row", (("seen", 0, 9999999), ("steer", 0, 9999999), ("hits_checked", 0, 9999999),
                         ("edge", 0, 9999999), ("target", 0, 9999999), ("sync", 0, 9999999),
                         ("evicted", 0, 9999999)))),
        ("p3dp0", ("hist", 14, 0, 99999)),
        ("p3an0", ("hist", 14, 0, 99999)),
        ("p3dp1", ("hist", 14, 0, 99999)),
        ("p3an1", ("hist", 14, 0, 99999)),
        ("p3hm", ("hist", 10, 0, 99999)),
        ("p3self", ("row", (("own", 0, 9999999), ("steer_a", 0, 9999999), ("steer_b", 0, 9999999),
                            ("steer_c", 0, 9999999), ("steer_d", 0, 9999999),
                            ("steer_e", 0, 9999999), ("steer_f", 0, 9999999),
                            ("steer_g", 0, 9999999), ("steer_h", 0, 9999999),
                            ("own_target_bounces", 0, 9999999)))),
        ("p3top", ("list", 32, 1, (("pid", 0, 2147483647), ("s_rel", -2147483648, 2147483647),
                                   ("d_perp", 0, 9999999), ("d_along", -9999999, 9999999),
                                   ("ang", 0, 3142), ("dt", 0, 600000), ("speed", 0, 999999),
                                   ("mask", 0, 255)))),
        ("p3tb", ("list", 32, 1, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                  ("s_rel", -2147483648, 2147483647),
                                  ("gap", -1, 600000), ("has_retarget", 0, 1), ("ang_to_me", 0, 3142)))),
        ("p3ht", ("list", 16, 1, (("pid", 0, 2147483647), ("s_rel", -2147483648, 2147483647),
                                  ("ratio_pm", 0, 99999), ("n", 0, 99999)))),
        ("b5_tot", ("row", (("own_blocks", 0, 9999999), ("other_blocks", 0, 9999999),
                            ("own_refused", 0, 9999999), ("own_gaps_below_cd", 0, 9999999),
                            ("other_gaps_below_cd", 0, 9999999), ("copy_starts_failed", 0, 9999999),
                            ("contacts", 0, 9999999), ("contacts_in_own_window", 0, 9999999)))),
        ("b5_s", ("list", 80, 2, (("tb", -2147483648, 2147483647), ("kind", 0, 9), ("ord", 0, 255),
                                  ("press", -600000, 600000), ("open", -600000, 600000),
                                  ("len", -1, 600000), ("len_g", -1, 600000), ("reopen", 0, 1),
                                  ("scale_pm", 0, 10000), ("cd", 0, 600000), ("gap_prev", -1, 600000),
                                  ("fr", 0, 60000)))),
        ("b5_o", ("list", 80, 2, (("tb", -2147483648, 2147483647), ("kind", 0, 9), ("ord", 0, 255),
                                  ("ta", -600000, 600000), ("open_c", -600000, 600000),
                                  ("started", 0, 1), ("len_c", -1, 600000), ("len_cg", -1, 600000),
                                  ("reopen_c", 0, 1), ("o_pred", -600000, 600000), ("cd_c", 0, 600000),
                                  ("gap_prev_s", -1, 600000), ("fr", 0, 60000)))),
        ("b5_h", ("list", 80, 1, (("path", 0, 1), ("stamp", -2147483648, 2147483647),
                                  ("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                  ("cord", 0, 255), ("ord", 0, 255), ("since_ms", -1, 600000),
                                  ("pred_since", -600000, 600000)))),
        ("b5_c", ("list", 64, 2, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                  ("cord", 0, 255), ("tc", -2147483648, 2147483647),
                                  ("since_c", -1, 600000), ("h_stamp", -2147483648, 2147483647),
                                  ("own_since", -2, 600000)))),
        ("b5_r", ("list", 32, 2, (("rel", -2147483648, 2147483647), ("since_prev", -1, 600000),
                                  ("cd", 0, 600000)))),
        ("r_tot", ("row", (("push_own", 0, 9999999), ("push_other", 0, 9999999),
                           ("vchg", 0, 9999999), ("bsel", 0, 9999999), ("chain_own", 0, 9999999),
                           ("chain_other", 0, 9999999), ("death_own", 0, 9999),
                           ("death_other", 0, 9999)))),
        ("push_s", ("list", 64, 2, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                    ("cord", 0, 255), ("tc", -2147483648, 2147483647),
                                    ("fx", -99999999, 99999999), ("fy", -99999999, 99999999),
                                    ("mass", 0, 99999999),
                                    ("vbx", -9999999, 9999999), ("vby", -9999999, 9999999),
                                    ("vax", -9999999, 9999999), ("vay", -9999999, 9999999),
                                    ("pbx", -9999999, 9999999), ("pby", -9999999, 9999999),
                                    ("pax", -9999999, 9999999), ("pay", -9999999, 9999999)))),
        ("push_o", ("list", 64, 2, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                    ("cord", 0, 255), ("tc", -2147483648, 2147483647),
                                    ("fx", -99999999, 99999999), ("fy", -99999999, 99999999),
                                    ("mass", 0, 99999999),
                                    ("vbx", -9999999, 9999999), ("vby", -9999999, 9999999),
                                    ("vax", -9999999, 9999999), ("vay", -9999999, 9999999),
                                    ("pbx", -9999999, 9999999), ("pby", -9999999, 9999999),
                                    ("pax", -9999999, 9999999), ("pay", -9999999, 9999999)))),
        ("vchg", ("list", 96, 1, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                  ("stamp", -2147483648, 2147483647), ("cause", 1, 63),
                                  ("ovx", -9999999, 9999999), ("ovy", -9999999, 9999999),
                                  ("nvx", -9999999, 9999999), ("nvy", -9999999, 9999999)))),
        ("bsel", ("list", 32, 1, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                  ("stamp", -2147483648, 2147483647), ("target", 0, 2),
                                  ("d_self", -1, 9999999), ("los_self", -1, 1),
                                  ("d_other", -1, 9999999), ("los_other", -1, 1)))),
        ("ch_s", ("list", 64, 2, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                  ("cord", 0, 255), ("t_rcv", -2147483648, 2147483647),
                                  ("t_dmg_rcv", -2147483648, 2147483647),
                                  ("t_hp", -2147483648, 2147483647),
                                  ("t_frame", -2147483648, 2147483647), ("hp_d", -99999, 99999)))),
        ("ch_o", ("list", 64, 2, (("pid", 0, 2147483647), ("s_init", -2147483648, 2147483647),
                                  ("cord", 0, 255), ("t_dec", -2147483648, 2147483647),
                                  ("t_msg", -2147483648, 2147483647),
                                  ("t_dmg", -2147483648, 2147483647)))),
        ("bd_s", ("list", 16, 2, (("ord", 0, 255), ("stamp", -2147483648, 2147483647),
                                  ("cause", 0, 3), ("edge", 0, 4),
                                  ("px", -9999999, 9999999), ("py", -9999999, 9999999),
                                  ("vx", -9999999, 9999999), ("vy", -9999999, 9999999),
                                  ("h1_pid", -1, 2147483647), ("h1_s_init", -2147483648, 2147483647),
                                  ("h1_cord", -1, 255), ("h1_age", -1, 600000),
                                  ("h2_pid", -1, 2147483647), ("h2_s_init", -2147483648, 2147483647),
                                  ("h2_cord", -1, 255), ("h2_age", -1, 600000),
                                  ("h3_pid", -1, 2147483647), ("h3_s_init", -2147483648, 2147483647),
                                  ("h3_cord", -1, 255), ("h3_age", -1, 600000)))),
        ("bd_o", ("list", 16, 2, (("ord", 0, 255), ("stamp", -2147483648, 2147483647),
                                  ("cause", 0, 3), ("edge", 0, 4),
                                  ("px", -9999999, 9999999), ("py", -9999999, 9999999),
                                  ("vx", -9999999, 9999999), ("vy", -9999999, 9999999),
                                  ("h1_pid", -1, 2147483647), ("h1_s_init", -2147483648, 2147483647),
                                  ("h1_cord", -1, 255), ("h1_age", -1, 600000),
                                  ("h2_pid", -1, 2147483647), ("h2_s_init", -2147483648, 2147483647),
                                  ("h2_cord", -1, 255), ("h2_age", -1, 600000),
                                  ("h3_pid", -1, 2147483647), ("h3_s_init", -2147483648, 2147483647),
                                  ("h3_cord", -1, 255), ("h3_age", -1, 600000)))),
        ("omit", ("omit", 0, 9999999)),
    ),
    "tier_order": (("b5_h", "rx_o", "rx_s", "p3tb", "p3top", "p3ht", "vchg", "bsel"),
                   ("b5_r", "b5_o", "b5_s", "b5_c", "ch_o", "ch_s", "push_o", "push_s",
                    "bd_o", "bd_s"),
                   ("tb", "sh_s", "sh_o")),
    "caps": {"push": 1, "vchg": 2, "chain": 4, "death": 8},
    "sections": (("push", (("push_s", "push_own"), ("push_o", "push_other"))),
                 ("vchg", (("vchg", "vchg"), ("bsel", "bsel"))),
                 ("chain", (("ch_s", "chain_own"), ("ch_o", "chain_other"))),
                 ("death", (("bd_s", "death_own"), ("bd_o", "death_other")))),
    "cause": {"collider": 1, "surface": 2, "gravity": 4, "steering": 8, "retarget": 16,
              "destruction": 32},
    "death_cause": {"unknown": 0, "out_of_bounds": 1, "damage": 2, "other": 3},
    "edge": {"none": 0, "left": 1, "right": 2, "top": 3, "bottom": 4},
    "bounce_target": {"none": 0, "self": 1, "other": 2},
    "recent_hits": 3,
    "protect": (("sh_s", "cx_s"), ("sh_o", "cx_o")),
    "end": {"point": 0, "timer": 1, "automatic": 2, "external": 3, "redraw": 4},
    "src": {"none": 0, "card": 1, "revive": 2},
    "regen_kind": 5,
    "why": {"over_mag": 1, "in_reload": 2, "short_gap": 4, "found_reloading": 8,
            "gate_reloading": 16},
    "fl": {"forced": 1, "use_ammo": 2, "reloading": 4, "no_ammo_init": 8, "separate": 16},
    "gap_none": -600001,
    "own_since_none": -2,
    "steer_bits": {"homing": 1, "target_bounce": 2, "edge_bounce": 4, "remote": 8, "dodge": 16,
                   "local": 32, "drill": 64, "accelerate": 128},
    "move": {"dt_clamp": 0.02, "speed_floor": 2.0},
    "homing": {"force_scale": 0.025, "cone_deg": 70.0},
    "bounce": {"wait_s": 0.1, "nudge": 0.1, "comp_scale": 0.012, "comp_pow": 2.06},
    "centi": 100,
}

# The first wire amendment (the client lane's wire amendment document): two
# capability bits above the four section bits, three never-trimmed keys
# written after `omit`, and two widened bounds (the caps value, a `p3top`
# mask that was never scanned). A record whose caps lack the amendment bit
# is the layout above exactly, key for key and byte for byte. `marks` names,
# per loss counter of the `drop` row, the inputs a non-zero count leaves
# incomplete: a list or histogram key, or `key.part` for one field of a
# list (its row for `pack` is replaced where the marks are read, below).
# `counted` gives three lists their never-trimmed whole-game totals.
# Pinned by the sha256 of its literal value, as the layout is.
COMBAT_WIRE_A1 = {
    "caps": {"reaction": 16, "amendment": 32},
    "caps_hi": 63,
    "keys": ("drop", "a1_tot", "cost_a1"),
    "drop": ("mask", "aim", "res", "pack", "vol_s", "vol_o", "wait", "c_unpaired", "c_outside",
             "push_expired", "force_unkeyed", "unkeyed", "ray_full", "res_mask_unknown",
             "res_incomparable", "mask_unscanned"),
    "totals": ("b5_h", "rx_on_s", "rx_on_o", "rx_samples"),
    "count": (0, 9999999),
    "cost_rows": 8,
    # The second revision, section (f): the fields an amended record's rows of four
    # lists carry after the layout's own, in order. The chain's force stage
    # (receipt on the victim's list, creation on the shooter's, bounded as the
    # damage stage's), and a death's three most recent force identities,
    # newest first, bounded as a recent hit's except the projectile id, whose
    # lowest value is the unkeyed mark, and the sender (0 this seat, 1 the
    # other, -1 an empty slot).
    "widened": (
        ("ch_s", (("t_frc_rcv", -2147483648, 2147483647),)),
        ("ch_o", (("t_frc", -2147483648, 2147483647),)),
        ("bd_s", (("f1_pid", -2, 2147483647), ("f1_s_init", -2147483648, 2147483647),
                  ("f1_cord", -1, 255), ("f1_snd", -1, 1), ("f1_age", -1, 600000),
                  ("f2_pid", -2, 2147483647), ("f2_s_init", -2147483648, 2147483647),
                  ("f2_cord", -1, 255), ("f2_snd", -1, 1), ("f2_age", -1, 600000),
                  ("f3_pid", -2, 2147483647), ("f3_s_init", -2147483648, 2147483647),
                  ("f3_cord", -1, 255), ("f3_snd", -1, 1), ("f3_age", -1, 600000))),
        ("bd_o", (("f1_pid", -2, 2147483647), ("f1_s_init", -2147483648, 2147483647),
                  ("f1_cord", -1, 255), ("f1_snd", -1, 1), ("f1_age", -1, 600000),
                  ("f2_pid", -2, 2147483647), ("f2_s_init", -2147483648, 2147483647),
                  ("f2_cord", -1, 255), ("f2_snd", -1, 1), ("f2_age", -1, 600000),
                  ("f3_pid", -2, 2147483647), ("f3_s_init", -2147483648, 2147483647),
                  ("f3_cord", -1, 255), ("f3_snd", -1, 1), ("f3_age", -1, 600000))),
    ),
    "force_slots": 3,
    "force_parts": ("pid", "s_init", "cord", "snd", "age"),
    "force_unkeyed": -2,
    "force_empty": (-1, 0, -1, -1, -1),
    "force_sender": {"self": 0, "other": 1},
    # The push collector produces the chain's force stage and the death's
    # force identities: an amended record claiming either section without
    # the push section is inconsistent.
    "requires": (("chain", "push"), ("death", "push")),
    "mask_unknown": -1,
    "chain_none": -1,
    "counted": (("b5_h", "b5_h"), ("rx_s", "rx_on_s"), ("rx_o", "rx_on_o")),
    "reaction_lists": ("rx_s", "rx_o"),
    "sight_counter": "ray_full",
    "marks": (
        ("mask", ("p3top.mask", "p3dp1", "p3an1")),
        ("aim", ("a1s", "a1p", "a1sum")),
        ("res", ("p3dp0", "p3an0", "p3dp1", "p3an1", "p3top")),
        ("pack", ("p3dp0", "p3an0", "p3dp1", "p3an1")),
        ("vol_s", ("a1n", "a1m", "rx_s.first")),
        ("vol_o", ("a1n", "a1m", "rx_o.first")),
        ("wait", ("push_s.after", "push_o.after")),
        ("c_unpaired", ("b5_c.own_since",)),
        ("c_outside", ("b5_c.own_since",)),
        ("push_expired", ("push_s", "push_o")),
        ("force_unkeyed", ("push_s", "push_o")),
        ("unkeyed", ("push_s", "push_o", "ch_s", "ch_o", "vchg")),
        ("ray_full", ("bsel.los", "rx_s", "rx_o")),
        ("res_mask_unknown", ("p3dp1", "p3an1", "p3top.steering")),
        ("res_incomparable", ("p3dp0", "p3an0", "p3dp1", "p3an1", "p3top")),
        ("mask_unscanned", ("p3top.mask",)),
    ),
}

# The second wire amendment: the health of a dying player. One capability bit
# above the first amendment's, valid only
# beside the first amendment's own bit: without that bit the caps bound stays the
# layout's, so the health bit alone is refused as `caps`. A record that carries it
# has death rows with four more fields after the first amendment's fifteen, in
# order: this seat's count of the dying player's health and maximum health at the
# start of this seat's handling of the death (centi; all of int32, the lowest value
# being the no-value mark: a count that was not finite or out of range; nothing is
# clamped), whether this seat's own damage call sent the death (0 or 1), and the
# death's kind (0 the game's death, 1 a death with a revive left). The values are
# the seat's own word, stored as sent; no reader of the death rows changes its
# answer on them. A record without the bit is checked exactly as before. Pinned by
# the sha256 of its literal value, as the layout and the first amendment are.
COMBAT_WIRE_A2 = {
    "caps": {"health": 64},
    "caps_hi": 127,
    "widened": (
        ("bd_s", (("hp", -2147483648, 2147483647), ("hp_max", -2147483648, 2147483647),
                  ("sent_here", 0, 1), ("kind", 0, 1))),
        ("bd_o", (("hp", -2147483648, 2147483647), ("hp_max", -2147483648, 2147483647),
                  ("sent_here", 0, 1), ("kind", 0, 1))),
    ),
    "no_value": -2147483648,
    "kind": {"die": 0, "phoenix": 1},
}

# The third wire amendment: the aim error without the game's own upward term,
# the source of each block and of each absorbed bullet, how far back the own
# positions reached, and the ordinary velocity runs. One capability bit
# above the second amendment's, valid only beside the first amendment's own bit
# (without that bit the caps bound stays the layout's) and with or without the
# health bit. A record that carries it has more never-trimmed keys, in the
# order of `keys`, after the first amendment's: per aim set a histogram over the
# layout's own bins, per aim set a summary row, one row of counts by source, and
# one row of `totals`.
# `sets` names each set of the first two keys beside the layout's set taken from
# the same samples: a loss counter that marks that set marks this one as well.
# The two are different angles and are never added together. `counts` are the
# summary's two counts; its other fields are angles and stand for nothing in a
# set without a sample.
# `short` names, per set of the other seat's volleys, the total that counts the
# samples whose span began before the oldest own position kept. `span` is that
# span (one-way delays, milliseconds more) and `kept_before` the positions, one a
# frame, a record without the bit was made with. Neither is reckoned with: they
# are lengths of a whole game, and the samples of such a record were not counted.
# `runs`: under the bit the velocity list and its whole-game count hold every run
# but the ordinary ones (the game's own move step alone), counted in `plain` beside
# the largest turn of one; `most` is where a client's whole-game count ends.
# The bit also says that the reaction sampler had one pace to keep. A frame longer than `paced_frame_us`
# broke it: the median frame is asked of a record, and of each copied row the longest of its own point
# as well. The measurement version stays. Pinned by its literal's sha256.
COMBAT_WIRE_A3 = {
    "caps": {"aim_source": 128},
    "caps_hi": 255,
    "keys": ("a2h", "a2sum", "bsrc", "a3_tot"),
    "rows": 4,
    "sets": (("a2s", "a1s"), ("a2p", "a1p"), ("a2m", "a1m"), ("a2n", "a1n")),
    "bins": 16,
    "bin": (0, 99999),
    "summary": (("n", 0, 99999), ("mean", -3142, 3142), ("sd", 0, 3142),
                ("up_mean", -3142, 3142), ("up_sd", 0, 3142), ("skip", 0, 99999)),
    "counts": ("n", "skip"),
    "sources": (("right", 0, 99999), ("echo", 0, 99999), ("charge", 0, 99999),
                ("card", 0, 99999), ("revive", 0, 99999),
                ("abs_right", 0, 99999), ("abs_echo", 0, 99999), ("abs_charge", 0, 99999),
                ("abs_card", 0, 99999), ("abs_revive", 0, 99999), ("abs_unsure", 0, 99999)),
    "totals": (("a1m_short", 0, 99999), ("a1n_short", 0, 99999),
               ("plain", 0, 9999999), ("plain_turn", 0, 3142)),
    "short": (("a1m", "a1m_short"), ("a1n", "a1n_short")),
    "span": (("a1m", 2, 0), ("a1n", 3, 100)),
    "kept_before": 64, "paced_frame_us": 34000,
    "runs": {"list": "vchg", "count": ("r_tot", "vchg"), "plain": "plain", "turn": "plain_turn", "most": 9999},
}

W = COMBAT_WIRE
SPEC = dict(W["spec"])
KEYS = tuple(k for k, _s in W["spec"])
LISTS = tuple(k for k, s in W["spec"] if s[0] in ("list", "groups"))
OMIT_KEYS = LISTS
RECORD_MAX_BYTES = W["record_max_bytes"]
PER_MILLE = 1000
# The constants below decide nothing on their own; each is pinned BY VALUE in
# backend/tools/review_guard.py (PINNED), so a changed value is refused there.
SEATS = 2                            # the two seats of a game
GROUP_SEPARATORS = 2                 # the byte proof: the comma after a protected group and the one after its point
HOMING_CLAMP = 1                     # the pull toward the target is clamped to unit length (the reference's bound)
BOUNCE_WAIT_S = 0.10000000149011612  # the wire's bounce wait rounded to single precision; a unit test holds it to the wire
OPEN_NEVER = 600000                  # what a block row holds as its opening where the block never opened or was never
                                     # sent: the layout's highest value, on both sides; a unit test holds it to the layout


class Refusal(Exception):
    """A record outside the layout: `field` names the first key that failed."""

    def __init__(self, field: str):
        super().__init__(field)
        self.field = field


def _fields(spec):
    kind = spec[0]
    if kind == "row":
        return spec[1]
    if kind == "rows":
        return spec[2]
    if kind == "list":
        return spec[3]
    return ()


def _index(fields):
    return {f[0]: i for i, f in enumerate(fields)}


IX = {k: _index(_fields(s)) for k, s in W["spec"]}
HDR = _index(SPEC["sh_s"][3])
SHOT = {"s": _index(SPEC["sh_s"][5]), "o": _index(SPEC["sh_o"][5])}
REGEN = _index(SPEC["sh_s"][7])
GUN = IX["gun_s"]
TOT = IX["tot_s"]
CX = IX["cx_s"]
TB = IX["tb"]
# A point's number ends here: the client counts on through every game of a room and
# writes no higher one, so a row with it is of that point or of any later one.
POINT_LAST = SPEC["tb"][3][TB["pt"]][2]
END = W["end"]
WHY = W["why"]
FL = W["fl"]

# The amendment's names, all read from its pinned value.
WA = COMBAT_WIRE_A1
CAPS_RX = WA["caps"]["reaction"]
CAPS_AMEND = WA["caps"]["amendment"]
A1_KEYS = WA["keys"]
DROP_KEY, TOTAL_KEY, COST_A1_KEY = A1_KEYS
DROP_FIELDS = WA["drop"]
TOTAL_FIELDS = WA["totals"]
A1_COUNTED = dict(WA["counted"])
RX_LISTS = WA["reaction_lists"]
MASK_UNKNOWN = WA["mask_unknown"]
# The marks as this server reads them: the pinned table's, except for a lost package. A
# package is one update of a bullet's velocity, and the client works out only the turn of a
# homing bullet from it (SyncRead, DrainPackages). In a client that does not mark the gap the
# turn after a lost package is measured over the whole gap and comes out too high; in one that
# does, that turn is missing. The four residual lists the pinned row names come from the hit
# messages (HitBody, DrainResiduals), which count their own losses in `res`: a lost package
# takes nothing from them. The row stays in the pinned table and is read nowhere else.
HOMING_INPUTS = ("p3hm", "p3ht")
A1_MARKS = dict(WA["marks"], pack=HOMING_INPUTS)
# `p3top` under the amendment: the mask's lowest value is the never-scanned one.
P3TOP_AMENDED = tuple((f[0], MASK_UNKNOWN, f[2]) if f[0] == "mask" else f for f in SPEC["p3top"][3])
# The second revision (section f): the four lists whose amended rows are wider, their
# full amended field lists, and the force identity slots of a death row.
A1_WIDENED = dict(WA["widened"])
AMENDED_FIELDS = {k: tuple(SPEC[k][3]) + tuple(extra) for k, extra in WA["widened"]}
IX_A1 = {k: _index(f) for k, f in AMENDED_FIELDS.items()}
FORCE_SLOTS = WA["force_slots"]
FORCE_PARTS = WA["force_parts"]
FORCE_UNKEYED = WA["force_unkeyed"]
FORCE_EMPTY = tuple(WA["force_empty"])
FORCE_SENDER = {v: k for k, v in WA["force_sender"].items()}
A1_REQUIRES = WA["requires"]
DEATH_LISTS = tuple(k for k, _c in dict(W["sections"])["death"])

# The second amendment's names, all read from its pinned value. Its fields follow
# the first amendment's, so the first amendment's index is unchanged.
WA2 = COMBAT_WIRE_A2
CAPS_HEALTH = WA2["caps"]["health"]
HEALTH_NONE = WA2["no_value"]
HEALTH_KIND = dict(WA2["kind"])
A2_WIDENED = dict(WA2["widened"])
A2_FIELDS = {k: AMENDED_FIELDS[k] + tuple(extra) for k, extra in WA2["widened"]}
IX_A2 = {k: _index(f) for k, f in A2_FIELDS.items()}

# The third amendment's names, all read from its pinned value.
WA3 = COMBAT_WIRE_A3
CAPS_AIM_SOURCE = WA3["caps"]["aim_source"]
A3_KEYS = WA3["keys"]
LEVEL_HIST_KEY, LEVEL_SUM_KEY, BLOCK_SOURCE_KEY, A3_TOTAL_KEY = A3_KEYS
A3_SETS = WA3["sets"]
RUN_LIST, RUN_COUNT = WA3["runs"]["list"], WA3["runs"]["count"]
PLAIN_RUNS, PLAIN_TURN, RUNS_MOST = WA3["runs"]["plain"], WA3["runs"]["turn"], WA3["runs"]["most"]


def fields_of(key, amend, health):
    """The field list of list `key`'s rows: the layout's own, or with
    `amend` the amended one (the second revision) for the four widened lists,
    and with `health` (the second amendment) the two death lists' rows with
    its four fields after those."""
    if health and key in A2_FIELDS:
        return A2_FIELDS[key]
    if amend and key in AMENDED_FIELDS:
        return AMENDED_FIELDS[key]
    if amend and key == "p3top":
        return P3TOP_AMENDED
    return SPEC[key][3]


def force_slots(row, key) -> list:
    """The force identity slots of one amended death row of list `key`,
    newest first, as (pid, s_init, cord, snd, age) tuples."""
    ix = IX_A1[key]
    return [tuple(row[ix["f%d_%s" % (i + 1, part)]] for part in FORCE_PARTS)
            for i in range(FORCE_SLOTS)]


def _forces_ok(row, key) -> bool:
    """A slot whose projectile id is the empty mark is exactly the empty slot."""
    return all(s == FORCE_EMPTY for s in force_slots(row, key) if s[0] == FORCE_EMPTY[0])


def amended(rec) -> bool:
    """Whether a record carries the amendment (its caps carry the amendment
    bit). Every other record is checked and budgeted exactly as the layout
    above says."""
    c = rec.get("caps") if isinstance(rec, dict) else None
    return isinstance(c, int) and not isinstance(c, bool) and bool(c & CAPS_AMEND)


def health_rows(rec) -> bool:
    """Whether a record carries the second amendment: its caps carry the
    health bit beside the first amendment's bit. Its death rows then carry
    the four health fields; every other record is checked as before (a
    health bit without the first amendment's is refused at `caps`)."""
    return amended(rec) and bool(rec["caps"] & CAPS_HEALTH)


def aim_source(rec) -> bool:
    """Whether a record carries the third amendment: its caps carry the aim
    and source bit beside the first amendment's bit. The bit alone is refused
    at `caps`."""
    return amended(rec) and bool(rec["caps"] & CAPS_AIM_SOURCE)


def added_keys(rec) -> tuple:
    """The keys a record carries after `omit`, in order: the first amendment's
    under its bit, then the third's under its own. None for any other record."""
    return (A1_KEYS if amended(rec) else ()) + (A3_KEYS if aim_source(rec) else ())


def wire_keys(rec) -> tuple:
    """Every key of a record, in the order it is written and checked."""
    return KEYS + added_keys(rec)


def has_rx(rec) -> bool:
    """Whether the reaction sampler ran for this record (the reaction bit).
    Without it the reaction lists are NOT-COLLECTED, whatever they hold."""
    return rec is not None and bool(rec["caps"] & CAPS_RX)


# -- shape ------------------------------------------------------------------------

def _int_ok(v, lo, hi) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _row_ok(v, fields) -> bool:
    return (isinstance(v, list) and len(v) == len(fields)
            and all(_int_ok(x, f[1], f[2]) for x, f in zip(v, fields)))


def _group_ok(g, spec) -> bool:
    if not (isinstance(g, list) and len(g) == W["group_parts"]):
        return False
    hdr, shots, regens = g
    if not _row_ok(hdr, spec[3]):
        return False
    if not (isinstance(shots, list) and 0 < len(shots) <= spec[4]
            and all(_row_ok(x, spec[5]) for x in shots)):
        return False
    if not (isinstance(regens, list) and len(regens) <= spec[6]
            and all(_row_ok(x, spec[7]) for x in regens)):
        return False
    n, nrg = hdr[HDR["n"]], hdr[HDR["nrg"]]
    ks = [r[REGEN["k"]] for r in regens]
    return len(shots) <= n and len(regens) <= nrg and ks == sorted(ks) and all(k <= n for k in ks)


def _caps_hi(key, amend, health):
    """The highest value of int key `key`: the caps bound each amendment
    widens (the second's only beside the first's), else the layout's."""
    if key == "caps" and health:
        return WA2["caps_hi"]
    if key == "caps" and amend:
        return WA["caps_hi"]
    return SPEC[key][2]


def check_field(key, v, amend, health=False) -> bool:
    """Whether `v` is inside the layout's bounds for `key`; `amend` widens
    the two bounds the amendment widens (the caps value, the `p3top` mask),
    and `health` the caps value again and the death rows (the second
    amendment's four fields)."""
    s = SPEC[key]
    kind = s[0]
    if kind == "int":
        return _int_ok(v, s[1], _caps_hi(key, amend, health))
    if kind == "enum":
        return isinstance(v, str) and v in s[1]
    if kind == "row":
        return _row_ok(v, s[1])
    if kind == "rows":
        return isinstance(v, list) and len(v) == s[1] and all(_row_ok(x, s[2]) for x in v)
    if kind == "hist":
        return isinstance(v, list) and len(v) == s[1] and all(_int_ok(x, s[2], s[3]) for x in v)
    if kind == "list":
        fields = fields_of(key, amend, health)
        if not (isinstance(v, list) and len(v) <= s[1] and all(_row_ok(x, fields) for x in v)):
            return False
        return not (amend and key in DEATH_LISTS) or all(_forces_ok(x, key) for x in v)
    if kind == "groups":
        return isinstance(v, list) and len(v) <= s[1] and all(_group_ok(g, s) for g in v)
    if kind == "omit":
        return (isinstance(v, dict) and list(v.keys()) == list(OMIT_KEYS)
                and all(_int_ok(v[k], s[1], s[2]) for k in OMIT_KEYS))
    return False


def _count_row_ok(v, n) -> bool:
    lo, hi = WA["count"]
    return isinstance(v, list) and len(v) == n and all(_int_ok(x, lo, hi) for x in v)


def aim_caps_ok(v) -> bool:
    """Whether `v` is inside the caps bound of a record of the third amendment.
    check_field does not know this bound: a caller that checks a caps value
    without the record's added keys refuses the third amendment's bit."""
    return _int_ok(v, CAPS_AIM_SOURCE, WA3["caps_hi"])


def _level_hists_ok(v) -> bool:
    lo, hi = WA3["bin"]
    return (isinstance(v, list) and len(v) == WA3["rows"]
            and all(isinstance(r, list) and len(r) == WA3["bins"]
                    and all(_int_ok(x, lo, hi) for x in r) for r in v))


def check_amended_field(key, v) -> bool:
    """Whether `v` is inside the bounds of the amendment that adds the key
    `key` (the first or the third)."""
    if key == DROP_KEY:
        return _count_row_ok(v, len(DROP_FIELDS))
    if key == TOTAL_KEY:
        return _count_row_ok(v, len(TOTAL_FIELDS))
    if key == COST_A1_KEY:
        return (isinstance(v, list) and len(v) == WA["cost_rows"]
                and all(_row_ok(x, SPEC["cost"][2]) for x in v))
    if key == LEVEL_HIST_KEY:
        return _level_hists_ok(v)
    if key == LEVEL_SUM_KEY:
        return (isinstance(v, list) and len(v) == WA3["rows"]
                and all(_row_ok(x, WA3["summary"]) for x in v))
    if key == BLOCK_SOURCE_KEY:
        return _row_ok(v, WA3["sources"])
    if key == A3_TOTAL_KEY:
        return _row_ok(v, WA3["totals"])
    return False


def check_record(rec) -> None:
    """Raise Refusal(<key>) for the first key outside the layout, or a key set
    or key order other than the layout's. A record whose caps carry the
    amendment bit must carry the amendment's keys after `omit`, in their
    order; any other record must carry none of them (its caps bound stays
    the layout's, so the reaction bit alone is refused as `caps`).

    An amended record is the second revision of the amendment: the
    amendment's cost key holds its eight rows, the four widened lists hold
    their amended rows (a death row's empty force slot exactly the empty
    mark), and a section the push collector produces (chain, death) is
    claimed only with the push section: otherwise it is refused as
    `caps.<section>_without_push`.

    A record whose caps also carry the health bit (the second amendment)
    has the same keys; its two death lists hold rows with the four health
    fields after the amended ones, each inside its bound.

    A record whose caps carry the third amendment's bit beside the first's
    must carry the third's keys after the first's; a key of the third without
    the bit, or the bit without one of its keys, is refused by that key's
    name."""
    if not isinstance(rec, dict):
        raise Refusal("record")
    amend = amended(rec)
    health = health_rows(rec)
    aim = aim_source(rec)
    want = wire_keys(rec)
    keys = list(rec.keys())
    if keys != list(want):
        missing = [k for k in want if k not in rec]
        extra = [k for k in keys if k not in want]
        raise Refusal((missing or extra or ["key_order"])[0])
    for key in KEYS:
        if not (aim_caps_ok(rec[key]) if aim and key == "caps"
                else check_field(key, rec[key], amend, health)):
            raise Refusal(key)
    for key in added_keys(rec):
        if not check_amended_field(key, rec[key]):
            raise Refusal(key)
    for section, needs in (A1_REQUIRES if amend else ()):
        if rec["caps"] & W["caps"][section] and not rec["caps"] & W["caps"][needs]:
            raise Refusal("caps.%s_without_%s" % (section, needs))


# -- serialization, the budgeter and its byte proof ---------------------------------

def dumps(obj) -> str:
    """The wire form: no whitespace, ASCII, keys in insertion order."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True)


def _popcount(v: int) -> int:
    return bin(v).count("1")


def _cx_excess(e) -> int:
    return max(0, e[CX["units"]] - e[CX["mag"]] - e[CX["regen"]] - e[CX["tail"]])


def protected(out) -> dict:
    """The protected tier of a record being budgeted: the cycle groups whose
    first stamp a kept cycle-summary entry of the same gun names, and the
    time base points those kept groups lie in. A point stays protected while
    any kept protected group lies in it."""
    prot = {"points": set()}
    for gk, ck in W["protect"]:
        keys = {e[CX["s0"]] for e in out[ck]}
        idx = [i for i, g in enumerate(out[gk]) if g[0][HDR["s0"]] in keys]
        prot[gk] = idx
        prot["points"].update(out[gk][i][0][HDR["pt"]] for i in idx)
    return prot


def _trim_one(out, omit) -> bool:
    """Remove one entry by the tier rule; False when nothing is removable."""
    tier_one, tier_two, tier_three = W["tier_order"]
    for tier in (tier_one, tier_two):
        best = None
        for k in tier:
            if out[k] and (best is None or len(out[k]) > len(out[best])):
                best = k
        if best is not None:
            out[best] = out[best][:-1]
            omit[best] += 1
            return True
    prot = protected(out)
    removable = {"tb": [i for i, e in enumerate(out["tb"]) if e[TB["pt"]] not in prot["points"]]}
    for gk, _ck in W["protect"]:
        keep = set(prot[gk])
        removable[gk] = [i for i in range(len(out[gk])) if i not in keep]
    best = None
    for k in tier_three:
        if removable[k] and (best is None or len(removable[k]) > len(removable[best])):
            best = k
    if best is not None:
        del out[best][removable[best][-1]]
        omit[best] += 1
        return True
    cands = []
    for pos, (gk, ck) in enumerate(W["protect"]):
        by_s0 = {}
        for e in out[ck]:
            by_s0.setdefault(e[CX["s0"]], e)
        for i in prot[gk]:
            e = by_s0[out[gk][i][0][HDR["s0"]]]
            cands.append(((_popcount(e[CX["why"]]), _cx_excess(e), -i, -pos), gk, i))
    if not cands:
        return False
    _key, gk, i = min(cands)
    del out[gk][i]
    omit[gk] += 1
    return True


def budget_record(rec: dict, limit: int | None = None) -> str:
    """The reference budgeter. `rec` holds every layout key in order with its
    full lists. Returns the record text, at most `limit` bytes:

      one   every list is truncated to its cap (the first entries kept), and
            every cycle group's shots and regenerations to theirs; list
            truncation is counted in `omit`, a group's own truncation is
            carried by its header counts;
      two   serialize (dumps);
      three while above the limit remove ONE entry and re-serialize: from the
            first of tiers one and two that has an entry, the list with the
            most entries (ties: the named order), its last entry; else tier
            three, the list (time base, own gun's groups, other gun's groups)
            with the most REMOVABLE entries, its last removable entry (a group
            is removable when no kept cycle summary names it, a time base
            point when no kept protected group lies in it); else one
            protected group, the one with the fewest reason bits, then the
            smallest excess, then the latest in its list, the other gun's
            before the own gun's on a full tie. Every removal adds one to that
            list's `omit` count.

    An amended record's amendment keys (the first amendment's, then the
    third's under its bit) are serialized after `omit`, in their order, and
    never trimmed: their bytes count against the bound and the removal rule
    runs unchanged on the rest.

    Deterministic: the same input gives the same bytes."""
    limit = RECORD_MAX_BYTES if limit is None else limit
    out = {}
    for k in wire_keys(rec):
        v = rec[k]
        out[k] = [list(x) if isinstance(x, list) else x for x in v] if isinstance(v, list) else v
    omit = {k: rec["omit"][k] for k in OMIT_KEYS}
    for k in LISTS:
        s = SPEC[k]
        lst = list(out[k])
        if len(lst) > s[1]:
            omit[k] += len(lst) - s[1]
            lst = lst[: s[1]]
        if s[0] == "groups":
            lst = [[list(g[0]), [list(x) for x in g[1][: s[4]]], [list(x) for x in g[2][: s[6]]]]
                   for g in lst]
        out[k] = lst
    out["omit"] = omit
    body = dumps(out)
    while len(body) > limit:
        if not _trim_one(out, omit):
            raise ValueError("the never-trimmed part alone exceeds the record bound")
        body = dumps(out)
    return body


def _widest(lo, hi):
    return lo if len(str(lo)) >= len(str(hi)) else hi


def _max_row(fields):
    return [_widest(f[1], f[2]) for f in fields]


def max_width_record(amend, health) -> dict:
    """A valid record whose never-trimmed part is as wide as the layout
    allows: every field at its widest bound, every never-trimmed list at its
    cap, every trimmable list empty, every omit count at its widest. With
    `amend`, an amended record: the caps at the amendment's widest and the
    amendment's never-trimmed keys at their widest after `omit`. With
    `health` as well, the caps at the second amendment's widest (its death
    lists are trimmable, so they stay empty here)."""
    out = {}
    for k, s in W["spec"]:
        kind = s[0]
        if kind == "int":
            out[k] = _widest(s[1], _caps_hi(k, amend, health))
        elif kind == "enum":
            out[k] = max(s[1], key=len)
        elif kind == "row":
            out[k] = _max_row(s[1])
        elif kind == "rows":
            out[k] = [_max_row(s[2]) for _i in range(s[1])]
        elif kind == "hist":
            out[k] = [_widest(s[2], s[3]) for _i in range(s[1])]
        elif kind == "list":
            out[k] = [_max_row(s[3]) for _i in range(s[1])] if s[2] == 0 else []
        elif kind == "groups":
            out[k] = []
        else:
            out[k] = {o: _widest(s[1], s[2]) for o in OMIT_KEYS}
    if amend:
        wide = _widest(*WA["count"])
        out[DROP_KEY] = [wide for _f in DROP_FIELDS]
        out[TOTAL_KEY] = [wide for _f in TOTAL_FIELDS]
        out[COST_A1_KEY] = [_max_row(SPEC["cost"][2]) for _i in range(WA["cost_rows"])]
    return out


def max_width_aim_source() -> dict:
    """max_width_record for a record of the third amendment: every capability
    bit set, and the third amendment's keys at their widest after the first's."""
    out = max_width_record(True, True)
    out["caps"] = WA3["caps_hi"]
    wide = _widest(*WA3["bin"])
    out[LEVEL_HIST_KEY] = [[wide for _b in range(WA3["bins"])] for _r in range(WA3["rows"])]
    out[LEVEL_SUM_KEY] = [_max_row(WA3["summary"]) for _r in range(WA3["rows"])]
    out[BLOCK_SOURCE_KEY] = _max_row(WA3["sources"])
    out[A3_TOTAL_KEY] = _max_row(WA3["totals"])
    return out


def max_width_group(key: str) -> list:
    s = SPEC[key]
    return [_max_row(s[3]), [_max_row(s[5]) for _i in range(s[4])],
            [_max_row(s[7]) for _i in range(s[6])]]


def byte_proof(amend, health) -> dict:
    """The exact bounds the budgeter guarantees, computed from the layout
    (with `amend`, for an amended record, whose never-trimmed part includes
    the amendment's keys; with `health` as well, for a record of the second
    amendment, whose caps may be one digit wider):

      never_trimmed_max  the largest the never-trimmed part can serialize to;
      group_max          the largest one cycle group can serialize to;
      point_max          the largest one time base entry can serialize to;
      protected_floor    the number of protected cycle groups always kept:
                         removal happens only while the record is over the
                         bound, and with the never-trimmed part at its
                         largest and fewer than this many protected groups
                         (each with its own point and separators) the record
                         is under it."""
    return _proof_of(max_width_record(amend, health))


def aim_source_proof() -> dict:
    """byte_proof for a record of the third amendment."""
    return _proof_of(max_width_aim_source())


def _proof_of(widest) -> dict:
    nt = len(dumps(widest))
    group = max(len(dumps(max_width_group(k))) for k, _c in W["protect"])
    point = len(dumps(_max_row(SPEC["tb"][3])))
    per = group + point + GROUP_SEPARATORS
    return {"limit": RECORD_MAX_BYTES, "never_trimmed_max": nt, "group_max": group,
            "point_max": point, "protected_floor": (RECORD_MAX_BYTES - nt) // per}


# -- the cycle rebuild ----------------------------------------------------------------

def wrap(v: int) -> int:
    """v on the wrapping signed thirty-two-bit stamp clock."""
    return ((v + 2 ** 31) % 2 ** 32) - 2 ** 31


def stat_at(gun_list, pt, left_out):
    """The stat block a point began with: the last entry at or before its number;
    None where the list does not say it. The client writes an entry where a point
    begins with other stats than the last one it wrote. With entries left out
    (`left_out`) the list holds the first of them: behind its last one the stats may
    have changed unlisted. POINT_LAST names no single point, so it has no block.
    One thing no list shows: where the client found no gun or no ammunition to read
    as a point began, it wrote no entry and counted none (StatBlock), and the block
    before it is the one answered."""
    if pt == POINT_LAST:
        return None
    if left_out and gun_list and pt > gun_list[-1][GUN["pt"]]:
        return None
    best = None
    for e in gun_list:
        if e[GUN["pt"]] <= pt:
            best = e
    return best


def _marker(side, shot) -> bool:
    """True on the first projectile of an emission: an own repeat ordinal
    (own gun) or a received attack message (the other seat's gun)."""
    S = SHOT[side]
    return (shot[S["rep"]] if side == "s" else shot[S["am"]]) != -1


def rebuild_cycle(group, side, gun_list, left_out) -> dict:
    """One cycle from its group with the public accounting both seats run:
    the rule count starts at the magazine, each listed regeneration adds its
    units before the shot it precedes, each ammo projectile takes one;
    exhaustion is the projectile that brings the count to zero or below.
    Fields that need a projectile the group no longer lists are None and
    `not_run` names why; so are those that need the magazine or the reload where
    the gun's list, with `left_out` entries left out, holds no block for the point."""
    S = SHOT[side]
    hdr, entries, regens = group
    pid, st = hdr[HDR["pid0"]], hdr[HDR["s0"]]
    shots = []
    for e in entries:
        pid = pid + e[S["dpid"]]
        st = wrap(st + e[S["dt"]])
        shot = {"pid": pid, "stamp": st, "ammo_before": e[S["ammo_before"]],
                "reloading": e[S["reloading"]], "counter": e[S["counter"]],
                "first_of_emission": _marker(side, e)}
        if side == "s":
            shot.update(rep=e[S["rep"]], since=e[S["since"]], fl=e[S["fl"]])
        else:
            shot["am"] = e[S["am"]]
        shots.append(shot)
    n = hdr[HDR["n"]]
    # The regeneration total is DERIVED from the event stream, never taken from
    # the header: the header's own total is kept beside it (`regen_stated`) and
    # a disagreement is a record fault (rebuild_faults). An event stream the
    # group no longer lists whole gives no total at all.
    events_complete = len(regens) == hdr[HDR["nrg"]]
    complete = len(entries) == n and events_complete
    block = stat_at(gun_list, hdr[HDR["pt"]], left_out)
    c = {"s0": hdr[HDR["s0"]], "pid0": hdr[HDR["pid0"]], "pt": hdr[HDR["pt"]], "units": n,
         "listed": len(entries), "complete": complete, "end": hdr[HDR["end"]],
         "src": hdr[HDR["src"]], "amt": hdr[HDR["amt"]], "st_end": hdr[HDR["st_end"]],
         "rl_g": hdr[HDR["rl_g"]], "rl_s": hdr[HDR["rl_s"]], "rl_r": hdr[HDR["rl_r"]],
         "regen": sum(r[REGEN["amt"]] for r in regens) if events_complete else None,
         "regen_stated": hdr[HDR["rg"]], "events_complete": events_complete,
         "regen_events": hdr[HDR["nrg"]],
         "regens": [{"before_shot": r[REGEN["k"]], "kind": W["regen_kind"], "amt": r[REGEN["amt"]],
                     "st": r[REGEN["st"]], "gap_g": r[REGEN["gap_g"]], "gap_s": r[REGEN["gap_s"]],
                     "gap_r": r[REGEN["gap_r"]]} for r in regens],
         "shots": shots, "mag": None, "rexp": None, "vol": None, "exh": None, "exh_index": None,
         "tail": None, "in_rl": None, "gaps": None, "why": None, "excess": None, "not_run": None}
    if block is None:
        c["not_run"] = "no_stat_block"
        return c
    c["mag"], c["rexp"] = block[GUN["mag"]], block[GUN["rexp"]]
    if not complete:
        c["not_run"] = "trimmed"
        return c
    count, ri, exh = c["mag"], 0, None
    for j in range(len(shots)):
        while ri < len(regens) and regens[ri][REGEN["k"]] <= j:
            count += regens[ri][REGEN["amt"]]
            ri += 1
        count -= 1
        if exh is None and count <= 0:
            exh = j
    vol, last = 0, None
    for s in shots:
        if last is None or s["stamp"] != last:
            vol += 1
        last = s["stamp"]
    c["vol"] = vol
    gaps = [-1] * W["gap_count"]
    tail = 0
    in_rl = 0 if exh is None else sum(1 for s in shots[exh + 1:] if s["reloading"])
    if exh is not None:
        post = shots[exh + 1:]
        while tail < len(post) and not post[tail]["first_of_emission"]:
            tail += 1
        sx = shots[exh]["stamp"]
        vols = []
        for s in post[tail:]:
            if not vols or s["stamp"] != vols[-1]:
                vols.append(s["stamp"])
        for i, v in enumerate(vols[: W["gap_count"]]):
            gaps[i] = wrap(v - sx)
        c["exh"] = wrap(sx - c["s0"])
        c["exh_index"] = exh
    c["tail"], c["in_rl"], c["gaps"] = tail, in_rl, gaps
    c["excess"] = max(0, n - c["mag"] - c["regen"] - tail)
    why = 0
    if n - tail > c["mag"] + c["regen"]:
        why |= WHY["over_mag"]
    if in_rl > tail:
        why |= WHY["in_reload"]
    if c["end"] == END["timer"] and gaps[0] >= 0 and gaps[0] < c["rexp"]:
        why |= WHY["short_gap"]
    upto = shots if exh is None else shots[: exh + 1]
    if any(s["reloading"] for s in upto):
        why |= WHY["found_reloading"]
    if side == "s" and any(s["rep"] == 0 and s["fl"] & FL["reloading"] and not s["fl"] & FL["forced"]
                           for s in shots):
        why |= WHY["gate_reloading"]
    c["why"] = why
    return c


def rebuild_side(rec: dict, side: str) -> list:
    """Every listed cycle of one gun on one record: side "s" the recording
    seat's own gun, "o" its copy of the other seat's gun."""
    gk = "gun_" + side
    return [rebuild_cycle(g, side, rec[gk], rec["omit"][gk]) for g in rec["sh_" + side]]


def rebuild_faults(rec: dict, side: str) -> list:
    """The rebuild checked against the record's own whole-game totals and
    cycle summaries. A disagreement is a fault of the record (stored, never a
    finding). Totals are compared only where no input was trimmed."""
    tot = rec["tot_" + side]
    gk, ck = "sh_" + side, "cx_" + side
    cycles = rebuild_side(rec, side)
    faults = []
    if len(rec[gk]) + rec["omit"][gk] != tot[TOT["cycles"]]:
        faults.append("cycles")
    if any(c["events_complete"] and c["regen"] != c["regen_stated"] for c in cycles):
        faults.append("regen_total")
    if len(rec[ck]) + rec["omit"][ck] != tot[TOT["cx_n"]]:
        faults.append("cx_count")
    whole = rec["omit"][gk] == 0 and all(c["not_run"] is None for c in cycles)
    if whole:
        if sum(c["units"] for c in cycles) != tot[TOT["units"]]:
            faults.append("units")
        if sum(c["vol"] for c in cycles) != tot[TOT["volleys"]]:
            faults.append("volleys")
        if sum(c["excess"] for c in cycles) != tot[TOT["sum_excess"]]:
            faults.append("sum_excess")
        for name, bit in WHY.items():
            if sum(1 for c in cycles if c["why"] & bit) != tot[TOT["why_" + name]]:
                faults.append("why_" + name)
        if rec["omit"][ck] == 0 and sum(1 for c in cycles if c["why"]) != tot[TOT["cx_n"]]:
            faults.append("cx_n")
        firsts = [s for c in cycles for s in c["shots"] if s["first_of_emission"]]
        if side == "s":
            if len(firsts) != tot[TOT["emit"]]:
                faults.append("emit")
            gate_firsts = sum(1 for s in firsts if s["rep"] == 0)
            if gate_firsts + tot[TOT["atk_noinit"]] != tot[TOT["gate"]]:
                faults.append("gate")
        elif len(firsts) + tot[TOT["atk_noinit"]] != tot[TOT["atk_msg"]]:
            faults.append("atk_msg")
    by_s0 = {c["s0"]: c for c in cycles}
    for e in rec[ck]:
        c = by_s0.get(e[CX["s0"]])
        if c is None or c["not_run"] is not None:
            continue
        mine = (c["units"], c["vol"], c["mag"], c["regen"], c["in_rl"], c["tail"], c["rexp"],
                c["end"], c["why"])
        theirs = (e[CX["units"]], e[CX["vol"]], e[CX["mag"]], e[CX["regen"]], e[CX["in_rl"]],
                  e[CX["tail"]], e[CX["rexp"]], e[CX["end"]], e[CX["why"]])
        if mine != theirs:
            faults.append("cx_entry")
            break
    return faults


# -- the pairing of a game's records ---------------------------------------------

LABEL_SELF = "SELF-STATED"
LABEL_MEAS = "OTHER-SEAT-MEASURED"
CASE_TEXT = {
    "only_measuring": "the other seat's measurement only; the owner's own gun state is unavailable",
    "only_owner": "the owner's self-statement only; it can open a review at most",
    "both_agree": "both accounts agree: consistency, never proof",
    "both_differ": "the two accounts differ; neither is taken as the truth",
    "not_run": "inputs missing, trimmed or of another measurement version: not compared (NOT-RUN)",
}


def consts_ok(*recs) -> bool:
    """Every record is of a measurement version this server reads, and all are
    of the same one."""
    vs = {r["consts"] for r in recs}
    return len(vs) == 1 and vs <= set(W["consts_known"])


def _gun_fields():
    return [f[0] for f in SPEC["gun_s"][3] if f[0] != "pt"]


def _stat_diff(a, b):
    if a is None or b is None:
        return None
    return {"d_" + f: a[GUN[f]] - b[GUN[f]] for f in _gun_fields()}


def _named(row, fields):
    return {f[0]: v for f, v in zip(fields, row)}


def _point_row(e):
    """One listed point of a seat's time base, by name."""
    real = e[TB["real"]]
    return {"pt": e[TB["pt"]], "ps": e[TB["ps"]], "real": real, "game": e[TB["game"]],
            "srv": e[TB["srv"]], "slow": e[TB["slow"]], "ramp": e[TB["ramp"]],
            "clamp": e[TB["clamp"]], "base": e[TB["base"]], "frames": e[TB["frames"]],
            "dt_med_us": e[TB["dt_med_us"]], "dt_max_us": e[TB["dt_max_us"]],
            "game_real_pm": e[TB["game"]] * PER_MILLE // real if real else None,
            "srv_real_pm": e[TB["srv"]] * PER_MILLE // real if real else None}


def _point_numbered(rec, pt):
    """The listed point of that number; None where none is listed, and for
    POINT_LAST, which names no single point."""
    if pt == POINT_LAST:
        return None
    return next((_point_row(e) for e in rec["tb"] if e[TB["pt"]] == pt), None)


def _shot_key(s):
    return (s["pid"], s["stamp"])


def _incompatible(rows, out):
    """Two records of different (or unread) measurement versions: every
    comparison across them is NOT-RUN; each account's own fields stay."""
    for r in rows:
        r["not_run"], r["refill"], r["differs"], r["differs_by"] = "incompatible", None, False, []
        r["stat"]["diff"] = None
        r["clock"] = None
        for s in r["shots"]:
            s.update(absent_in=None, not_run="incompatible")
            s.update({d: None for d in SHOT_COMPARED.values()})
    for st in out["stat"]:
        st["diff"], st["not_run"] = None, "incompatible"
    out["attacks"]["d_emit_msgs"], out["attacks"]["not_run"] = None, "incompatible"
    out["totals"]["diff"], out["totals"]["not_run"] = None, "incompatible"


# Whole-game totals both accounts of one gun derive the same way (the rebuild's
# own accounting); the owner-only and copy-only counters (gate calls,
# emissions, attack messages, cycle-summary selections) are not among them.
TOTALS_COMPARED = ("cycles", "volleys", "units", "inits_rl", "why_over_mag", "why_in_reload",
                   "why_short_gap", "why_found_reloading", "sum_excess", "gap_minus_rexp_min")
# Reason bits only the owner's own account can carry.
WHY_OWNER_ONLY = WHY["gate_reloading"]
# Every wire field of a shot group's header and the cycle field it becomes.
# Both accounts state every one of them: `s0` pairs the two accounts' cycles
# (one to one, or the pairing is ambiguous and every cycle NOT-RUN; a cycle
# with no partner of the same `s0` is never absent on the other side), the
# clocks compare through the clock deltas, and the rest field by field.
CYCLE_HEADER = {"s0": "s0", "pid0": "pid0", "n": "units", "pt": "pt", "end": "end",
                "src": "src", "amt": "amt", "st_end": "st_end", "rl_g": "rl_g", "rl_s": "rl_s",
                "rl_r": "rl_r", "rg": "regen_stated", "nrg": "regen_events"}
# Cycle fields both accounts state (the header) and derive (the rebuild).
CYCLE_STATED = ("pid0", "pt", "units", "end", "src", "amt", "regen_stated", "regen_events")
CYCLE_DERIVED = ("mag", "rexp", "regen", "vol", "exh", "tail", "in_rl", "gaps", "excess")
CLOCKS = ("rl_g", "rl_s", "rl_r")
# Every wire field of a listed shot and the shot field it becomes: `dpid` and
# `dt` give the shot's identity (pid, stamp), the owner's repeat ordinal and
# the copy's attack message both give `first_of_emission`. `since` and `fl`
# are the owner's own gate state, which the other seat cannot observe.
SHOT_ENTRY = {"dpid": "pid", "dt": "stamp", "ammo_before": "ammo_before",
              "reloading": "reloading", "counter": "counter", "rep": "first_of_emission",
              "am": "first_of_emission"}
SHOT_OWNER_ONLY = ("since", "fl")
# Shot fields both accounts carry, each with the difference it is shown as.
SHOT_COMPARED = {"ammo_before": "d_ammo", "reloading": "d_reloading", "counter": "d_counter",
                 "first_of_emission": "d_first"}


def _mark(row, what):
    if what not in row["differs_by"]:
        row["differs_by"].append(what)
    row["differs"] = True


def direction(owner_rec, meas_rec, compatible) -> dict:
    """One gun, seen from both seats: the owner's own account (SELF-STATED,
    from its record's own gun) and the other seat's account of the same gun
    (OTHER-SEAT-MEASURED, from that seat's copy). Either may be absent.

    The display case is derived from EVERY comparable field: per shot (each
    field of SHOT_COMPARED, including which shot opens an emission, and
    presence), per cycle (its partner of the same `s0`, every header field
    of CYCLE_HEADER, the derived fields, reason bits without the owner-only
    bit, the refill events and the cycle clocks), the attack count against
    the emissions, the stat blocks at every point and the whole-game totals.

    The two accounts' cycles pair by `s0`, one to one, or not at all
    (a bijection or NOT-RUN): an `s0` or a shot identity listed
    twice on one side, a cycle left unmatched on either side (an `s0` the
    other account does not list), or a shot both sides list in cycles of
    different `s0`, leaves the match ambiguous (`_pairing_fault`), and then
    every cycle of both accounts is shown on its own row, NOT-RUN
    `ambiguous`, none compared, none absent. No cycle is ever left out
    because another row holds one of its shots, and no cycle is ever absent
    from the other account: a cycle without a partner is NOT-RUN, never a
    difference and never an agreement. With one record only, each of its
    cycles is shown on its own row, NOT-RUN `missing_record`. Inside a
    matched pair a shot one account lists and the other does not is absent
    there only when the absence gate (`absence`) says that account's list
    proves it. Whether the case is definitive (`both_agree`,
    `both_differ`) or `not_run` is decided by ONE function, `_verdict`:
    definitive only from a complete bijection (no pairing fault, both cycle
    lists whole against their whole-game cycle counts, every row holding
    both accounts' cycle); then any difference is `both_differ` and
    `differs_by` names its classes, and `both_agree` needs at least one
    cycle compared when cycles are listed (else a whole-game comparison)
    and nothing differing. Otherwise `not_run` (every dependency missing,
    trimmed, ambiguous or of another measurement version)."""
    self_c = rebuild_side(owner_rec, "s") if owner_rec is not None else None
    meas_c = rebuild_side(meas_rec, "o") if meas_rec is not None else None
    case = (None if owner_rec is not None and meas_rec is not None
            else ("only_measuring" if meas_rec is not None else "only_owner"))
    pairing = (_pairing_fault(self_c, meas_c)
               if self_c is not None and meas_c is not None else None)
    rows = []
    if self_c is None or meas_c is None or pairing is not None:
        why = pairing if pairing is not None else "missing_record"
        for acct, cycles in (("meas", meas_c), ("self", self_c)):
            for c in cycles or ():
                rows.append(_lone_row(c, acct, owner_rec, meas_rec, why))
    else:
        # No pairing fault: the two `s0` sets are equal and each `s0` is
        # listed once per side, so every cycle has exactly one partner.
        other_by = {c["s0"]: c for c in self_c}
        for c in meas_c:
            rows.append(_cycle_row(c, owner_rec, meas_rec, other_by[c["s0"]], True))
    # A cycle a kept summary names but whose shot group neither record still
    # lists: shown from its summary, every per-shot comparison NOT-RUN.
    seen = {r["s0"] for r in rows}
    for acct, rec, ck in (("meas", meas_rec, "cx_o"), ("self", owner_rec, "cx_s")):
        if rec is None:
            continue
        for e in rec[ck]:
            if e[CX["s0"]] in seen:
                continue
            seen.add(e[CX["s0"]])
            rows.append({"s0": e[CX["s0"]], "pt": None, "self": None, "meas": None,
                         "summary": {acct: _named(e, SPEC[ck][3])}, "shots": [], "refill": None,
                         "differs": False, "differs_by": [], "clock": None, "not_run": "trimmed",
                         "absent_in": None,
                         "stat": {"self": None, "meas": None, "diff": None},
                         "time": {"self": None, "meas": None}})
    out = {"case": case, "case_text": None, "cycles": rows, "pairing": pairing,
           "self_label": LABEL_SELF, "meas_label": LABEL_MEAS,
           "self_present": owner_rec is not None, "meas_present": meas_rec is not None}
    out["attacks"] = {
        "owner_gate": owner_rec["tot_s"][TOT["gate"]] if owner_rec else None,
        "owner_emit": owner_rec["tot_s"][TOT["emit"]] if owner_rec else None,
        "meas_msgs": meas_rec["tot_o"][TOT["atk_msg"]] if meas_rec else None,
        "d_emit_msgs": (owner_rec["tot_s"][TOT["emit"]] - meas_rec["tot_o"][TOT["atk_msg"]]
                        if owner_rec and meas_rec else None),
        "not_run": None if owner_rec and meas_rec else "missing_record"}
    out["totals"] = {"self": _named(owner_rec["tot_s"], SPEC["tot_s"][1]) if owner_rec else None,
                     "meas": _named(meas_rec["tot_o"], SPEC["tot_o"][1]) if meas_rec else None,
                     "diff": None, "not_run": None if owner_rec and meas_rec else "missing_record"}
    if owner_rec is not None and meas_rec is not None:
        totals = {"d_" + f: owner_rec["tot_s"][TOT[f]] - meas_rec["tot_o"][TOT[f]] for f in TOTALS_COMPARED}
        ends = (owner_rec["tot_s"][TOT["gap_minus_rexp_min"]], meas_rec["tot_o"][TOT["gap_minus_rexp_min"]])
        # a magazine never emptied has no gap to compare; whether the totals differ is read before that
        out["totals"]["diff"] = dict(totals, d_gap_minus_rexp_min=None) if W["gap_none"] in ends else totals
    out["cx"] = {"self": [_named(e, SPEC["cx_s"][3]) for e in owner_rec["cx_s"]] if owner_rec else None,
                 "meas": [_named(e, SPEC["cx_o"][3]) for e in meas_rec["cx_o"]] if meas_rec else None,
                 "self_omitted": owner_rec["omit"]["cx_s"] if owner_rec else None,
                 "meas_omitted": meas_rec["omit"]["cx_o"] if meas_rec else None}
    pts = sorted({e[GUN["pt"]] for e in (owner_rec["gun_s"] if owner_rec else [])}
                 | {e[GUN["pt"]] for e in (meas_rec["gun_o"] if meas_rec else [])})
    out["stat"] = []
    for pt in pts:
        a = stat_at(owner_rec["gun_s"], pt, owner_rec["omit"]["gun_s"]) if owner_rec else None
        b = stat_at(meas_rec["gun_o"], pt, meas_rec["omit"]["gun_o"]) if meas_rec else None
        out["stat"].append({"pt": pt, "self": _named(a, SPEC["gun_s"][3]) if a else None,
                            "meas": _named(b, SPEC["gun_o"][3]) if b else None,
                            "diff": _stat_diff(a, b),
                            "not_run": (None if a is not None and b is not None else
                                        "no_stat_block" if owner_rec and meas_rec else "missing_record")})
    out["differs_by"] = []
    if case is None:
        if not compatible:
            _incompatible(rows, out)
        found = set()
        for r in rows:
            found.update(r["differs_by"])
        if out["attacks"]["d_emit_msgs"]:
            found.add("attacks")
        if out["totals"]["diff"] and any(totals.values()):
            found.add("totals")
        if any(st["diff"] and any(st["diff"].values()) for st in out["stat"]):
            found.add("stat")
        whole_compared = (out["attacks"]["d_emit_msgs"] is not None
                          or out["totals"]["diff"] is not None
                          or any(st["diff"] is not None for st in out["stat"]))
        out["case"] = _verdict(owner_rec, meas_rec, pairing, rows, found, whole_compared)
        # A difference is named only where the case is definitive.
        out["differs_by"] = sorted(found) if out["case"] == "both_differ" else []
    out["case_text"] = CASE_TEXT[out["case"]]
    return out


def _verdict(owner_rec, meas_rec, pairing, rows, found, whole_compared) -> str:
    """The ONE decision between a definitive display case (`both_agree`,
    `both_differ`) and NOT-RUN for a gun both records hold. Definitive only from a complete bijection: no pairing fault (so
    every cycle of either account sits in exactly one row beside its
    partner of the same `s0`), both cycle lists whole against their
    whole-game cycle counts (the absence gate), and every row holding both
    accounts' cycle. Without it the case is `not_run`, whatever differs: no
    difference found elsewhere (a whole-game total, a stat block) makes a
    gun definitive over cycles that did not pair. With it, any difference
    (`found`) is `both_differ`; nothing differing is `both_agree` when at
    least one cycle was compared (with no cycle listed, when a whole-game
    comparison ran), else `not_run`. A unit test reads this module's
    source and fails on a definitive case produced anywhere else."""
    bijection = (pairing is None and absence(owner_rec, "sh_s") == ABSENT
                 and absence(meas_rec, "sh_o") == ABSENT
                 and all(r["self"] is not None and r["meas"] is not None for r in rows))
    if not bijection:
        return "not_run"
    if found:
        return "both_differ"
    compared = any(r["not_run"] is None for r in rows) if rows else whole_compared
    if not compared:
        return "not_run"
    return "both_agree"


def _pairing_fault(self_c, meas_c):
    """Why the two accounts' cycles of one gun do not pair one to one by
    `s0`, or None when they do. Ambiguous: an `s0` listed twice on one side,
    a shot identity (pid, stamp) listed twice on one side (in one cycle or
    two), a cycle left unmatched on either side (an `s0` one account lists
    and the other does not), or a shot both sides list in cycles of
    different `s0` (the two pairings disagree). With no fault, the two `s0`
    sets are equal, each listed once per side, and every shot both sides
    list lies in a pair of cycles of the same `s0`."""
    for side in (self_c, meas_c):
        s0s = [c["s0"] for c in side]
        keys = [_shot_key(s) for c in side for s in c["shots"]]
        if len(set(s0s)) != len(s0s) or len(set(keys)) != len(keys):
            return "ambiguous"
    if {c["s0"] for c in self_c} != {c["s0"] for c in meas_c}:
        return "ambiguous"
    home = {_shot_key(s): c["s0"] for c in self_c for s in c["shots"]}
    for c in meas_c:
        for s in c["shots"]:
            if home.get(_shot_key(s), c["s0"]) != c["s0"]:
                return "ambiguous"
    return None


def _stat_time(row, c, owner_rec, meas_rec, compared):
    """The stat blocks in force at the cycle's point on both seats (their
    difference a `stat` difference only on a compared row) and both seats'
    time base at that point."""
    sb = owner_rec and stat_at(owner_rec["gun_s"], c["pt"], owner_rec["omit"]["gun_s"])
    mb = meas_rec and stat_at(meas_rec["gun_o"], c["pt"], meas_rec["omit"]["gun_o"])
    row["stat"] = {"self": _named(sb, SPEC["gun_s"][3]) if sb else None,
                   "meas": _named(mb, SPEC["gun_o"][3]) if mb else None,
                   "diff": _stat_diff(sb or None, mb or None) if compared else None}
    if row["stat"]["diff"] and any(row["stat"]["diff"].values()):
        _mark(row, "stat")
    row["time"] = {"self": _point_numbered(owner_rec, c["pt"]) if owner_rec else None,
                   "meas": _point_numbered(meas_rec, c["pt"]) if meas_rec else None}


def _lone_row(c, acct, owner_rec, meas_rec, why):
    """One cycle of one account shown on its own, every comparison NOT-RUN
    `why` (the pairing is ambiguous): nothing compared, nothing absent."""
    row = {"s0": c["s0"], "pt": c["pt"], "self": None, "meas": None, "shots": [],
           "refill": None, "differs": False, "differs_by": [], "clock": None, "not_run": why,
           "absent_in": None}
    row[acct] = _cycle_fields(c)
    for s in c["shots"]:
        srow = {"pid": s["pid"], "stamp": s["stamp"], "self": None, "meas": None,
                "not_run": why, "absent_in": None}
        srow[acct] = _shot_fields(s)
        srow.update({d: None for d in SHOT_COMPARED.values()})
        row["shots"].append(srow)
    _stat_time(row, c, owner_rec, meas_rec, compared=False)
    return row


def _cycle_row(c, owner_rec, meas_rec, partner, primary_is_meas):
    """One cycle of the primary account beside `partner`, the other
    account's cycle of the same `s0`, under a one-to-one pairing: every
    cycle passed here has its partner (a cycle without one never reaches
    this row; `direction` shows it on its own, NOT-RUN). Every shot absence
    below is the gate's (`absence`); no cycle is ever absent."""
    mine = "meas" if primary_is_meas else "self"
    theirs = "self" if primary_is_meas else "meas"
    other_rec = owner_rec if primary_is_meas else meas_rec
    other_gk = "sh_s" if primary_is_meas else "sh_o"
    own_rec = meas_rec if primary_is_meas else owner_rec
    own_gk = "sh_o" if primary_is_meas else "sh_s"
    row = {"s0": c["s0"], "pt": c["pt"], mine: _cycle_fields(c), theirs: None, "shots": [],
           "refill": None, "differs": False, "differs_by": [], "clock": None, "not_run": None,
           "absent_in": None}
    row[theirs] = _cycle_fields(partner)
    # A cycle either account could not rebuild whole (a shot or refill
    # event trimmed, no stat block) is not a compared cycle: the fields
    # both state are still set side by side and a difference among them
    # still counts, but the row never counts toward an agreement.
    row["not_run"] = c["not_run"] or partner["not_run"]
    other_map = {_shot_key(s): s for s in partner["shots"]}
    for s in c["shots"]:
        o = other_map.get(_shot_key(s))
        srow = {"pid": s["pid"], "stamp": s["stamp"], mine: _shot_fields(s), theirs: None,
                "not_run": None, "absent_in": None}
        srow.update({d: None for d in SHOT_COMPARED.values()})
        if o is not None:
            srow[theirs] = _shot_fields(o)
            sv, mv = (o, s) if primary_is_meas else (s, o)
            for f, d in SHOT_COMPARED.items():
                srow[d] = int(sv[f]) - int(mv[f])
            if any(srow[d] for d in SHOT_COMPARED.values()):
                _mark(row, "shot")
        else:
            why_theirs = absence(other_rec, other_gk, partner)
            if why_theirs == ABSENT:
                srow["absent_in"] = theirs
                _mark(row, "shot")
            else:
                srow["not_run"] = why_theirs
        row["shots"].append(srow)
    # Shots only the other account lists: absent here only when this
    # account's list and this cycle prove it.
    listed = {_shot_key(s) for s in c["shots"]}
    for s in partner["shots"]:
        if _shot_key(s) in listed:
            continue
        srow = {"pid": s["pid"], "stamp": s["stamp"], mine: None, theirs: _shot_fields(s),
                "not_run": None, "absent_in": None}
        srow.update({d: None for d in SHOT_COMPARED.values()})
        why_mine = absence(own_rec, own_gk, c)
        if why_mine == ABSENT:
            srow["absent_in"] = mine
            _mark(row, "shot")
        else:
            srow["not_run"] = why_mine
        row["shots"].append(srow)
    a, b = (partner, c) if primary_is_meas else (c, partner)
    _compare_cycles(row, a, b)
    _stat_time(row, c, owner_rec, meas_rec, compared=True)
    return row


def _clock_delta(a, b):
    """The difference of two clock readings, None when either seat has none."""
    return None if a < 0 or b < 0 else a - b


def _compare_cycles(row, self_cycle, meas_cycle):
    """The two accounts of one cycle, field by field: the header fields both
    state, the fields both derive (when both rebuilds ran), the reason bits
    without the owner-only bit, the refill events, and the explicit clock
    deltas (each seat's reload length on its game, shared and real clock,
    the end stamp, the exhaustion and the gaps after it)."""
    for f in CYCLE_STATED:
        if self_cycle[f] != meas_cycle[f]:
            _mark(row, "cycle")
    both = self_cycle["not_run"] is None and meas_cycle["not_run"] is None
    if both:
        for f in CYCLE_DERIVED:
            if self_cycle[f] != meas_cycle[f]:
                _mark(row, "cycle")
        if (self_cycle["why"] & ~WHY_OWNER_ONLY) != (meas_cycle["why"] & ~WHY_OWNER_ONLY):
            _mark(row, "cycle")
    clock = {"d_" + k: _clock_delta(self_cycle[k], meas_cycle[k]) for k in CLOCKS}
    clock["d_st_end"] = wrap(self_cycle["st_end"] - meas_cycle["st_end"])
    clock["d_exh"] = (wrap(self_cycle["exh"] - meas_cycle["exh"])
                      if both and self_cycle["exh"] is not None and meas_cycle["exh"] is not None
                      else None)
    clock["d_gaps"] = ([_clock_delta(x, y) for x, y in zip(self_cycle["gaps"], meas_cycle["gaps"])]
                       if both else None)
    for k in CLOCKS:
        if (self_cycle[k] < 0) != (meas_cycle[k] < 0):
            _mark(row, "clock")
    if any(v for k, v in clock.items() if k != "d_gaps") or any(clock["d_gaps"] or ()):
        _mark(row, "clock")
    row["clock"] = clock
    row["refill"] = _refill_diff(self_cycle, meas_cycle)
    if row["refill"]["differs"]:
        _mark(row, "refill")


def _cycle_fields(c):
    keep = ("s0", "pid0", "pt", "units", "listed", "complete", "mag", "regen", "regen_stated",
            "rexp", "vol", "exh",
            "tail", "in_rl", "gaps", "why", "excess", "end", "src", "amt", "st_end", "rl_g", "rl_s",
            "rl_r", "regen_events", "events_complete", "regens", "not_run")
    return {k: c[k] for k in keep}


def _shot_fields(s):
    return {k: v for k, v in s.items() if k not in ("pid", "stamp")}


def _event_key(r):
    """A refill event's whole identity: the shot it precedes, its kind and
    amount, its stamp and its length on all three clocks."""
    return (r["before_shot"], r["kind"], r["amt"], r["st"], r["gap_g"], r["gap_s"], r["gap_r"])


def _only_in(rows, others):
    """The events of `rows` the multiset `others` does not hold (a repeated
    event counts once per listing)."""
    left = Counter(_event_key(r) for r in others)
    out = []
    for r in rows:
        k = _event_key(r)
        if left[k]:
            left[k] -= 1
        else:
            out.append(r)
    return out


def _refill_diff(self_cycle, meas_cycle) -> dict:
    """The refills of one cycle on both seats: how each account says it
    ended, and every regeneration only one account saw, compared as
    multisets on kind, amount, stamp and all three clocks. When either
    account's event list is incomplete the event comparison is NOT-RUN
    (`trimmed`), never an agreement."""
    ends = {k: (self_cycle[k], meas_cycle[k]) for k in ("end", "src", "amt", "rl_g", "rl_s", "rl_r")}
    ends_differ = any(a != b for a, b in ends.values())
    out = {"end": ends, "owner_only": None, "meas_only": None, "not_run": None,
           "differs": ends_differ}
    if not (self_cycle["events_complete"] and meas_cycle["events_complete"]):
        out["not_run"] = "trimmed"
        return out
    out["owner_only"] = _only_in(self_cycle["regens"], meas_cycle["regens"])
    out["meas_only"] = _only_in(meas_cycle["regens"], self_cycle["regens"])
    out["differs"] = ends_differ or bool(out["owner_only"]) or bool(out["meas_only"])
    return out


def _point_at(rec, stamp):
    """The one listed point of a seat's record a server stamp lies in, and how
    many ms into it; (None, None) when not exactly one holds it."""
    at = [(e, wrap(stamp - e[TB["ps"]])) for e in rec["tb"]]
    at = [(e, into) for e, into in at if 0 <= into < e[TB["srv"]]]
    return at[0] if len(at) == 1 else (None, None)


def _longest_frame(rec, stamp):
    """The longest frame, in microseconds, of the point a server stamp lies in,
    by the seat's own list of points, and never less than the seat's median of
    the game. A point counts a frame's length one frame later, so its counted
    time (`real`) has to reach a whole frame beyond the stamp: then the frame
    the stamp lies in is, but for a few ms, among those counted. None otherwise,
    and when not exactly one listed point holds the stamp or that point counted
    no frame."""
    e, into = _point_at(rec, stamp)
    if e is None or e[TB["dt_max_us"]] == 0:
        return None
    us = max(e[TB["dt_max_us"]], rec["frame_p50_us"])
    return us if into * 1000 + us < e[TB["real"]] * 1000 else None


def _frame_bound(*moments):
    """How late the frames of the seats alone can make a time between moments
    read in frames, each given as (record, server stamp): for every moment the
    longest frame its seat counted in the point that moment lies in, added, in
    whole milliseconds rounded up. The median would not do: one long frame at
    that very moment is enough to be late by it. None when the longest frame of
    one of them is not known."""
    us = [_longest_frame(rec, stamp) for rec, stamp in moments]
    return None if any(u is None for u in us) else -(-sum(us) // 1000)


# What one block's two rows are compared by: each reads the victim's press
# against the stamp of its sending, or the two seats' windows (_sending_is_own).
BLOCK_DIFFS = ("d_open", "d_len", "d_len_g", "d_pred", "d_pred_lo", "d_pred_hi", "frame_bound")


def _sending_is_own(victim_rec, shooter_rec, e, o_pred, frames) -> bool:
    """Whether the sending a press stands beside is the press's own. The client
    writes the player's first block message after a press beside it, and a card
    or a revive may send a block of its own. Press and sending have to lie in one
    listed point: where none holds them the question cannot be asked. Nor where
    the message is stamped before the press: the client stamps the press first, so
    the clock was set back between the two.
    A block without a delay (`o_pred` 0) is sent within the call of its press, so
    a message stamped in the press's own millisecond is taken for its own unasked.
    A later one is not, however near: `o_pred` is what the other seat read of the
    player's blocks when the message came, not of the press, which may have waited
    or whose own message failed; and one long frame anywhere in the point says
    nothing about this time. So every later message is asked over the time from
    the press to it. A delayed block is sent after its wait (-`o_pred`), which a
    death may end; it is asked over that time too, and never over less than the
    wait and its two frames (`frames`, in ms), through which the point has to last.
    Nor may a block of the player have started again while the press's window was
    open (`reopen`). That field holds no time: a second start behind the message,
    in the same window, counts as well, and the press's own message is then not
    known as its own. One behind the window is not in the field and shows by its
    message alone. In the time asked the other seat lists no other block message
    of the player and the player's own seat no death of theirs (`bd_s`, stamped
    where it is applied, a death with a revive left as well). A list of messages
    with entries left out, which are its last, has to reach beyond that time. The
    list of deaths has to be whole and collected: a pair's record of a larger
    game leaves deaths out of its middle (team_pairs)."""
    S = IX["b5_s"]
    sent = e[S["tb"]]
    pressed = wrap(sent + e[S["open"]])
    at, into = _point_at(victim_rec, pressed)
    to = _point_at(victim_rec, sent)[0]
    if at is None or at is not to:
        return False
    span = wrap(sent - pressed)
    if span < 0:
        return False
    if o_pred >= 0 and span == 0:
        return True
    if e[S["reopen"]] or (o_pred < 0 and frames is None):
        return False
    until = span if o_pred >= 0 else max(span, frames - o_pred)
    if into + until >= at[TB["srv"]]:
        return False
    listed = [wrap(o[IX["b5_o"]["tb"]] - pressed) for o in shooter_rec["b5_o"]]
    if shooter_rec["omit"]["b5_o"] > 0 and not any(t > until for t in listed):
        return False
    if not has_cap(victim_rec, "death") or victim_rec["omit"]["bd_s"] > 0:
        return False
    if any(0 <= wrap(d[IX["bd_s"]["stamp"]] - pressed) <= until for d in victim_rec["bd_s"]):
        return False
    return not any(0 <= t <= until and t != span for t in listed)


def blocks(victim_rec, shooter_rec) -> list:
    """The victim's own block windows against the shooter's copy of them, by
    the block key (stamp, kind, ordinal). Three moments of a block are read in
    frames. On the victim's seat: its press, which is also its opening (`open`,
    against the stamp), and its sending (the stamp `tb` itself), which a delayed
    block does a fixed wait after the press and any other block within the call
    of the press, so in one moment with it. On the shooter's seat: the start of
    the copy, when the message is read (`open_c`, against the same stamp). The
    predicted-window difference lies between the first two, so it is given less
    and plus the victim's longest frame at each of them. `d_open` lies between
    the press and the copy's start with the sending between them: `frame_bound`
    is the longest frame at all of them. No end and no bound is given where one
    of their frames is not known (the window's frame COUNTS, `fr` on both rows,
    are no length). The two rows are compared where the sending is the press's
    own (_sending_is_own); `own_sending` is true of these rows alone. It is never
    said without the one copy, also where press and message share a millisecond:
    whether a block waited stands in the copy, and the press of one that waits can
    have another block's message as near to it. Nor is it said of a press that
    opened no block: nothing then shows that the message beside it is its own."""
    if victim_rec is None or shooter_rec is None:
        return []
    S, O = IX["b5_s"], IX["b5_o"]
    theirs = {}
    for e in shooter_rec["b5_o"]:
        theirs.setdefault((e[O["tb"]], e[O["kind"]], e[O["ord"]]), []).append(e)
    rows = []
    for e in victim_rec["b5_s"]:
        key = (e[S["tb"]], e[S["kind"]], e[S["ord"]])
        cand = theirs.get(key, [])
        row = {"tb": key[0], "kind": key[1], "ord": key[2], "d_open": None, "d_len": None,
               "d_len_g": None, "d_pred": None, "d_pred_lo": None, "d_pred_hi": None, "own_sending": False,
               "self": _named(e, SPEC["b5_s"][3]), "meas": None, "not_run": None}
        if len(cand) != 1:
            row["not_run"] = ("ambiguous" if cand else
                              absence(shooter_rec, "b5_o"))
        else:
            o = cand[0]
            row["meas"] = _named(o, SPEC["b5_o"][3])
            own_moments = [(victim_rec, key[0])]
            if o[O["o_pred"]] < 0:
                own_moments.append((victim_rec, wrap(key[0] + e[S["open"]])))
            fb = _frame_bound(*own_moments, (shooter_rec, wrap(key[0] + o[O["open_c"]])))
            own = _frame_bound(*own_moments)
            row["d_open"] = o[O["open_c"]] - e[S["open"]]
            row["d_len"] = (o[O["len_c"]] - e[S["len"]]) if min(o[O["len_c"]], e[S["len"]]) >= 0 else None
            row["d_len_g"] = ((o[O["len_cg"]] - e[S["len_g"]])
                              if min(o[O["len_cg"]], e[S["len_g"]]) >= 0 else None)
            row["d_pred"] = e[S["open"]] - o[O["o_pred"]]
            row["d_pred_lo"], row["d_pred_hi"] = ((None, None) if own is None else
                                                  (row["d_pred"] - own, row["d_pred"] + own))
            row["frame_bound"] = fb
            if o[O["open_c"]] == OPEN_NEVER:
                row.update(d_open=None, frame_bound=None)     # the copy never started this block
            # the own block never opened, or was never sent: no opening to time, no sending known as its own
            if e[S["open"]] != OPEN_NEVER and _sending_is_own(victim_rec, shooter_rec, e, o[O["o_pred"]], own):
                row["own_sending"] = True
            else:
                row.update(dict.fromkeys(BLOCK_DIFFS), not_run="sending_unknown")
        rows.append(row)
    return rows


def contacts(victim_rec, shooter_rec) -> list:
    """Each contact of the shooter's projectile with the victim, keyed on
    both seats by the projectile's init identity (id and init stamp) and the
    contact ordinal. A key that appears more than once in either list, or an
    ordinal whose predecessor is missing on that seat, is ambiguous: its rows
    are NOT-RUN and nothing is paired across it."""
    if victim_rec is None:
        return []
    C, H = IX["b5_c"], IX["b5_h"]
    vic = [(e[C["pid"]], e[C["s_init"]], e[C["cord"]]) for e in victim_rec["b5_c"]]
    sho = ([(e[H["pid"]], e[H["s_init"]], e[H["cord"]]) for e in shooter_rec["b5_h"]]
           if shooter_rec is not None else [])
    bad = _ambiguous(vic) | _ambiguous(sho)
    by_key = {}
    if shooter_rec is not None:
        for k, e in zip(sho, shooter_rec["b5_h"]):
            by_key[k] = e
    rows = []
    for k, e in zip(vic, victim_rec["b5_c"]):
        row = {"pid": k[0], "s_init": k[1], "cord": k[2], "since_c": e[C["since_c"]],
               "own_since": e[C["own_since"]], "tc": e[C["tc"]], "since_ms": None,
               "pred_since": None, "contact_to_decision": None, "not_run": None}
        if (k[0], k[1]) in bad:
            row["not_run"] = "ambiguous"
            row["since_c"] = row["own_since"] = None
        elif shooter_rec is None:
            row["not_run"] = "missing_record"
        elif k not in by_key:
            row["not_run"] = absence(shooter_rec, "b5_h")
        else:
            h = by_key[k]
            row["since_ms"] = h[H["since_ms"]]
            row["pred_since"] = h[H["pred_since"]]
            row["contact_to_decision"] = wrap(h[H["stamp"]] - e[C["tc"]])
        rows.append(row)
    return rows


def _ambiguous(keys) -> set:
    """Projectiles (id, init stamp) whose contact keys repeat, or whose
    ordinals on this seat are not exactly zero up to their count."""
    seen, out = {}, set()
    for pid, s_init, cord in keys:
        seen.setdefault((pid, s_init), []).append(cord)
    for proj, cords in seen.items():
        if sorted(cords) != list(range(len(cords))):
            out.add(proj)
    return out


# -- the addendum sections: push, owner velocity changes, the hit chain, boundary deaths ---

def has_cap(rec, name) -> bool:
    """Whether the recording seat filled a section (the client fills one only
    when the whole room carries the capability)."""
    return rec is not None and bool(rec["caps"] & W["caps"][name])


def _noted(d, **extra) -> dict:
    """`d` with each of `extra` added only when it says something (not None,
    not empty): a key the amendment adds to a view row or entry is absent
    wherever it would be empty, so a record without the amendment gains no
    such key."""
    d.update({k: v for k, v in extra.items() if v})
    return d


def a1_marks(rec) -> dict:
    """Per input, the counters that leave it incomplete in an amended record
    (an empty dict for any other record): each non-zero loss counter of the
    `drop` row names the inputs it marks (the pinned `marks`, with the row for
    `pack` replaced), and a counted list whose listed plus omitted entries
    differ from its never-trimmed whole-game total is marked by that total's
    name (for `b5_h` this is the amendment's comparison of the list with its
    total; a reaction list is counted only while the reaction bit is set)."""
    if rec is None or not amended(rec):
        return {}
    out = {}
    for field, n in zip(DROP_FIELDS, rec[DROP_KEY]):
        if n > 0:
            for part in A1_MARKS[field]:
                out.setdefault(part, []).append(field)
    totals = dict(zip(TOTAL_FIELDS, rec[TOTAL_KEY]))
    for key, field in WA["counted"]:
        if key in RX_LISTS and not has_rx(rec):
            continue
        if len(rec[key]) + rec["omit"][key] != totals[field]:
            out.setdefault(key, []).append(field)
    return {k: sorted(v) for k, v in sorted(out.items())}


def _marks_for(rec, parts) -> dict:
    """The marks of `rec` on the named inputs only."""
    m = a1_marks(rec)
    return {k: m[k] for k in parts if k in m}


def section_faults(rec) -> list:
    """Each addendum section against its whole-game count: a section the
    record says it did not fill must be empty, with a zero count and a zero
    omitted count; a filled one lists its entries plus its omitted count up to
    that count. Under the third amendment the ordinary velocity runs stand in
    their own total: one in the list, a turn without a run, or either total of a
    section not filled is a fault of that total."""
    faults = []
    rt = IX["r_tot"]
    for name, parts in W["sections"]:
        for key, count in parts:
            total = rec["r_tot"][rt[count]]
            if not has_cap(rec, name):
                if rec[key] or total or rec["omit"][key]:
                    faults.append("caps_" + key)
            elif len(rec[key]) + rec["omit"][key] != total:
                faults.append(key)
    if aim_source(rec):
        tot, cause = _named(rec[A3_TOTAL_KEY], WA3["totals"]), IX[RUN_LIST]["cause"]
        if (tot[PLAIN_TURN] and not tot[PLAIN_RUNS]
                or tot[PLAIN_RUNS] and not has_cap(rec, RUN_LIST)
                or any(e[cause] == W["cause"]["gravity"] for e in rec[RUN_LIST])):
            faults.append(PLAIN_RUNS)
    return faults


def _short(tot) -> dict:
    """Per set of the other seat's volleys, the total that keeps the set from being
    read; a set whose span the own positions covered is absent. `tot` is a record's
    row of third amendment totals by name: a sample counted short decides. With
    None (an older record) no sample was counted short or not, and nothing else in
    it says so of any one of them: its frame time and its latency estimate are
    medians of the game. Both sets are then left out, by the total not held."""
    return {s: [f] for s, f in WA3["short"] if tot is None or tot[f]}


def positions_short(rec) -> dict:
    """_short of a stored record."""
    return _short(_named(rec[A3_TOTAL_KEY], WA3["totals"]) if aim_source(rec) else None)


# Every retained list an absence is decided from, with the never-trimmed
# whole-game counter that counts each entry the seat saw (row, field) and the
# capability that fills the list (None: always filled). An addendum section's
# lists count in `r_tot`; the measured target bounces count in `p3n.target`;
# each gun's cycle groups count in its whole-game `cycles` total.
WHOLE_COUNTERS = {key: ("r_tot", count, name) for name, parts in W["sections"]
                  for key, count in parts}
WHOLE_COUNTERS["p3tb"] = ("p3n", "target", None)
WHOLE_COUNTERS["sh_s"] = ("tot_s", "cycles", None)
WHOLE_COUNTERS["sh_o"] = ("tot_o", "cycles", None)
# The one absence verdict; `absence` is the only function that returns it.
ABSENT = "absent"


def list_gap(rec, key):
    """Why the list `key` of `rec` cannot prove that an entry is absent, or
    None when it can. It can only when the record exists, the capability
    that fills the list is set, nothing was omitted from it, and it lists
    exactly as many entries as its whole-game counter counts. Otherwise:
    `missing_record`, `not_collected`, `trimmed`, `inconsistent` (the
    counter and the list disagree, so the list proves nothing) or
    `uncounted` (a list the layout gives no whole-game counter, `b5_o` and
    `b5_h`, never proves an absence).

    The amendment: a reaction list is `not_collected` unless the reaction
    bit is set (any record); in an amended record a list a loss counter
    marks is `incomplete`, and the lists the amendment counts (`b5_h` and
    the reaction lists) are decided by their never-trimmed totals:
    `trimmed` with an omitted entry, `incomplete` when listed plus omitted
    differs from the total."""
    if rec is None:
        return "missing_record"
    if key in RX_LISTS and not has_rx(rec):
        return "not_collected"
    marks = a1_marks(rec)
    if key in A1_COUNTED and amended(rec):
        if rec["omit"][key] > 0:
            return "trimmed"
        return "incomplete" if key in marks else None
    if key not in WHOLE_COUNTERS:
        return "trimmed" if rec["omit"][key] > 0 else "uncounted"
    row, field, cap = WHOLE_COUNTERS[key]
    if cap is not None and not has_cap(rec, cap):
        return "not_collected"
    if rec["omit"][key] > 0:
        return "trimmed"
    if key in marks:
        return "incomplete"
    if len(rec[key]) != rec[row][IX[row][field]]:
        return "inconsistent"
    return None


def absence(rec, key, group=None) -> str:
    """The one gate an absence verdict passes through:
    ABSENT when the list `key` of `rec` proves that an entry it does not
    hold is absent from that seat's account, otherwise the NOT-RUN reason
    it cannot (`list_gap`: the record missing, the list not collected,
    trimmed, uncounted, or contradicting its whole-game counter). For a
    shot, `group` is the cycle that would list it, which must also list
    every shot its header counts, else `trimmed`. A unit test (the one
    gate's) reads this module's source for every absence it produces (the ABSENT verdict, an
    `absent_in` account, a `push_listed` False) and fails on any not
    decided here."""
    listed = list_gap(rec, key)
    gap = ("trimmed" if listed is None and group is not None and not group["complete"]
           else listed)
    return gap or ABSENT


def _own_section(rec, name):
    """Why a seat's own section has no rows to show, or None when it has."""
    if rec is None:
        return "missing_record"
    return None if has_cap(rec, name) else "not_collected"


def _keyed(rows, ix, fields=("pid", "s_init", "cord")):
    return [tuple(e[ix[f]] for f in fields) for e in rows]


def _section_not_run(a_rec, b_rec, name):
    if a_rec is None or b_rec is None:
        return "missing_record"
    if not has_cap(a_rec, name) or not has_cap(b_rec, name):
        return "not_collected"
    return None


def pushes(victim_rec, shooter_rec) -> list:
    """Push as data. Each push applied to the victim's own body (its own record) beside
    the shooter's record of the same push on its copy, keyed by the hit
    identity (projectile id, init stamp, contact ordinal)."""
    if victim_rec is None or not has_cap(victim_rec, "push"):
        return []
    P = IX["push_s"]
    fields = [f[0] for f in SPEC["push_s"][3]]
    vic = _keyed(victim_rec["push_s"], P)
    sho = _keyed(shooter_rec["push_o"], P) if shooter_rec is not None else []
    bad = _ambiguous(vic) | _ambiguous(sho)
    by_key = dict(zip(sho, shooter_rec["push_o"])) if shooter_rec is not None else {}
    base = _section_not_run(victim_rec, shooter_rec, "push")
    # A lost deferred after-position read (either seat's) withholds the
    # after-position differences: `after_not_run` names the counters.
    after = sorted(set(_marks_for(victim_rec, ("push_s.after",)).get("push_s.after", []))
                   | set(_marks_for(shooter_rec, ("push_o.after",)).get("push_o.after", [])))
    rows = []
    for k, e in zip(vic, victim_rec["push_s"]):
        row = {"pid": k[0], "s_init": k[1], "cord": k[2], "self": dict(zip(fields, e)),
               "meas": None, "d_fx": None, "d_fy": None, "d_vax": None, "d_vay": None,
               "d_pax": None, "d_pay": None, "not_run": base}
        _noted(row, after_not_run=after)
        if base is None:
            if (k[0], k[1]) in bad:
                row["not_run"] = "ambiguous"
            elif k not in by_key:
                row["not_run"] = absence(shooter_rec, "push_o")
            else:
                o = by_key[k]
                row["meas"] = dict(zip(fields, o))
                for f in ("fx", "fy", "vax", "vay") + (() if after else ("pax", "pay")):
                    row["d_" + f] = e[P[f]] - o[P[f]]
        rows.append(row)
    return rows


def chains(victim_rec, shooter_rec) -> list:
    """The hit chain. The chain of one hit from the shooter's decision to the victim's
    screen, by hit identity: the shooter's decision, hit message and damage
    and force creation; the victim's receipt of both, its health change and
    the first rendered frame after it. Every interval is on the shared stamp
    clock; one needing the other seat's entry is NOT-RUN without it. The
    shooter writes minus one for a decision it did not see (no aim sample led
    the hit message) and for a damage message it did not send: an interval
    with such an operand is NOT-RUN (`interval_not_run` names it
    `no_decision` or `no_damage`), never a number.

    An amended victim record (the second revision) adds the force stage: `frc_transit`
    is the victim's receipt of the force message keyed to this hit minus the
    shooter's creation of it, when both stamps are at least zero; otherwise
    NOT-RUN `no_force` (or `not_collected` when the shooter's record is not
    amended and so carries no force stamp). The key is the hit key, the one
    the push rows carry."""
    if victim_rec is None or not has_cap(victim_rec, "chain"):
        return []
    none = WA["chain_none"]
    S, O = IX["ch_s"], IX["ch_o"]
    force = amended(victim_rec)
    frc_rcv = IX_A1["ch_s"]["t_frc_rcv"]
    frc = IX_A1["ch_o"]["t_frc"]
    vic = _keyed(victim_rec["ch_s"], S)
    sho = _keyed(shooter_rec["ch_o"], O) if shooter_rec is not None else []
    bad = _ambiguous(vic) | _ambiguous(sho)
    by_key = dict(zip(sho, shooter_rec["ch_o"])) if shooter_rec is not None else {}
    base = _section_not_run(victim_rec, shooter_rec, "chain")
    rows = []
    for k, e in zip(vic, victim_rec["ch_s"]):
        row = {"pid": k[0], "s_init": k[1], "cord": k[2], "hp_d": e[S["hp_d"]],
               "rcv_to_hp": _span(e[S["t_rcv"]], e[S["t_hp"]]),
               "hp_to_frame": _span(e[S["t_hp"]], e[S["t_frame"]]),
               "dec_to_msg": None, "msg_transit": None, "dmg_transit": None,
               "decision_to_screen": None, "not_run": base}
        if force:
            row["frc_transit"] = None
        gaps = {}
        if base is None:
            if (k[0], k[1]) in bad:
                row["not_run"] = "ambiguous"
            elif k not in by_key:
                row["not_run"] = absence(shooter_rec, "ch_o")
            else:
                o = by_key[k]
                row["msg_transit"] = wrap(e[S["t_rcv"]] - o[O["t_msg"]])
                if o[O["t_dec"]] == none:
                    gaps.update(dec_to_msg="no_decision", decision_to_screen="no_decision")
                else:
                    row["dec_to_msg"] = wrap(o[O["t_msg"]] - o[O["t_dec"]])
                    row["decision_to_screen"] = _span(o[O["t_dec"]], e[S["t_frame"]])
                    if row["decision_to_screen"] is None:
                        gaps["decision_to_screen"] = "no_frame"
                if o[O["t_dmg"]] == none:
                    gaps["dmg_transit"] = "no_damage"
                else:
                    row["dmg_transit"] = _span(o[O["t_dmg"]], e[S["t_dmg_rcv"]])
                    if row["dmg_transit"] is None:
                        gaps["dmg_transit"] = "no_receipt"
                if force and not amended(shooter_rec):
                    gaps["frc_transit"] = "not_collected"
                elif force and (e[frc_rcv] < 0 or o[frc] < 0):
                    gaps["frc_transit"] = "no_force"
                elif force:
                    row["frc_transit"] = wrap(e[frc_rcv] - o[frc])
        rows.append(_noted(row, interval_not_run=gaps))
    return rows


def _turn_mrad(ovx, ovy, nvx, nvy):
    cross = ovx * nvy - ovy * nvx
    dot = ovx * nvx + ovy * nvy
    return round(abs(math.atan2(cross, dot)) * PER_MILLE)


def velocity_changes(owner_rec, meas_rec) -> dict:
    """Owner velocity changes. The owner's own account (SELF-STATED) of every authoritative
    change of its projectiles' velocity, with the cause bits named, and of
    every target-bounce selection with the candidates as the owner computed
    them, beside the other seat's measured target-bounce entry for the same
    projectile when it has one."""
    out = {"changes": [], "bounces": [], "meas_unpaired": [], "label": LABEL_SELF,
           "not_run": None if has_cap(owner_rec, "vchg") else
           ("missing_record" if owner_rec is None else "not_collected")}
    if out["not_run"] is not None:
        return out
    V, Bx = IX["vchg"], IX["bsel"]
    names = sorted(W["cause"], key=lambda n: W["cause"][n])
    for e in owner_rec["vchg"]:
        cause = e[V["cause"]]
        out["changes"].append({
            "pid": e[V["pid"]], "s_init": e[V["s_init"]], "stamp": e[V["stamp"]], "cause": cause,
            "causes": [n for n in names if cause & W["cause"][n]],
            "old": [e[V["ovx"]], e[V["ovy"]]], "new": [e[V["nvx"]], e[V["nvy"]]],
            "turn_mrad": _turn_mrad(e[V["ovx"]], e[V["ovy"]], e[V["nvx"]], e[V["nvy"]])})
    # Each owner selection pairs with the other seat's measured target bounce
    # of the SAME event: projectile id, init stamp and the bounce's sender
    # stamp (the owner's selection stamp is the stamp it sends the new
    # velocity under). A key listed more than once on either side is
    # ambiguous and pairs with nothing.
    T = IX["p3tb"]
    tb_fields = [f[0] for f in SPEC["p3tb"][3]]
    meas_keys = ([(e[T["pid"]], e[T["s_init"]], e[T["s_rel"]]) for e in meas_rec["p3tb"]]
                 if meas_rec is not None else [])
    meas_count = Counter(meas_keys)
    meas_by = dict(zip(meas_keys, meas_rec["p3tb"])) if meas_rec is not None else {}
    own_count = Counter((e[Bx["pid"]], e[Bx["s_init"]], e[Bx["stamp"]]) for e in owner_rec["bsel"])
    # A ray that met its collider cap may have read sight wrongly: with such
    # a loss counted, every line-of-sight candidate is withheld.
    los_gap = _marks_for(owner_rec, ("bsel.los",)).get("bsel.los")
    for e in owner_rec["bsel"]:
        d_self, d_other = e[Bx["d_self"]], e[Bx["d_other"]]
        nearer = None
        if d_self >= 0 and d_other >= 0:
            nearer = "self" if d_self < d_other else ("other" if d_other < d_self else "equal")
        target = e[Bx["target"]]
        key = (e[Bx["pid"]], e[Bx["s_init"]], e[Bx["stamp"]])
        meas, why = None, None
        if meas_rec is None:
            why = "missing_record"
        elif own_count[key] != 1 or meas_count[key] not in (0, 1):   # more than one measurement
            why = "ambiguous"
        elif meas_count[key] == 1:
            meas = dict(zip(tb_fields, meas_by[key]))
        else:
            why = absence(meas_rec, "p3tb")
        out["bounces"].append({
            "pid": e[Bx["pid"]], "s_init": e[Bx["s_init"]], "stamp": e[Bx["stamp"]],
            "target": next(n for n, v in W["bounce_target"].items() if v == target),
            "d_self": d_self, "los_self": None if los_gap else e[Bx["los_self"]],
            "d_other": d_other, "los_other": None if los_gap else e[Bx["los_other"]],
            "nearer": nearer, "meas": meas, "meas_not_run": why})
        _noted(out["bounces"][-1], los_not_run=los_gap)
    # Measured target bounces no owner selection names: shown, never paired.
    gap = absence(owner_rec, "bsel")
    out["meas_unpaired"] = [dict(zip(tb_fields, e), not_run="ambiguous" if meas_count[k] not in (0, 1) else gap)
                            for k, e in zip(meas_keys, meas_rec["p3tb"] if meas_rec else [])
                            if not own_count[k]]
    return out


def deaths(own_rec, other_rec) -> list:
    """Boundary deaths. Each boundary death of one seat as that seat recorded it, beside
    the other seat's record of the same death (by death ordinal): cause,
    boundary edge, position and velocity before the death, the recent hit
    and force identities (each resolved against the seat's own push list).

    A recent hit's `push_listed` is True when the seat's own push list holds
    it; False only when the absence gate says that list proves absence
    (`absence`: collected, nothing omitted, as many entries as
    `r_tot.push_own` counts); otherwise None with `push_not_run` naming why
    (`not_collected`, `trimmed`, `inconsistent`). An amended row (the second revision)
    also shows its three force identities beside the hits (`forces`)."""
    if own_rec is None or not has_cap(own_rec, "death"):
        return []
    D = IX["bd_s"]
    fields = [f[0] for f in SPEC["bd_s"][3]]
    pushes_own = set(_keyed(own_rec["push_s"], IX["push_s"])) if has_cap(own_rec, "push") else None
    push_why = absence(own_rec, "push_s")
    theirs = {}
    if other_rec is not None:
        for e in other_rec["bd_o"]:
            theirs.setdefault(e[D["ord"]], []).append(e)
    base = _section_not_run(own_rec, other_rec, "death")
    rows = []
    force = amended(own_rec)
    for e in own_rec["bd_s"]:
        # The recent hits, then (second revision) the non-empty force slots, newest
        # first: each resolved against the seat's own push list by ONE rule.
        entries = []
        for i in range(W["recent_hits"]):
            p = "h%d_" % (i + 1)
            if e[D[p + "pid"]] >= 0:
                entries.append(("hits", (e[D[p + "pid"]], e[D[p + "s_init"]], e[D[p + "cord"]]),
                                {"age": e[D[p + "age"]]}))
        for pid, s_init, cord, snd, age in (force_slots(e, "bd_s") if force else ()):
            if pid != FORCE_EMPTY[0]:
                entries.append(("forces", (pid, s_init, cord),
                                {"unkeyed": pid == FORCE_UNKEYED, "sender": FORCE_SENDER.get(snd),
                                 "age": age}))
        listing = {"hits": [], "forces": []}
        for kind, key, extra in entries:
            listed = pushes_own is not None and key in pushes_own
            item = dict({"pid": key[0], "s_init": key[1], "cord": key[2]}, **extra,
                        push_listed=(True if listed else
                                     (False if push_why == ABSENT else None)),
                        push_not_run=None if listed or push_why == ABSENT else push_why)
            if extra.get("unkeyed"):
                # A force no open hit keyed names no hit: the push list cannot hold it.
                item.update(push_listed=None, push_not_run="unkeyed")
            listing[kind].append(item)
        row = {"self": dict(zip(fields, e)), "meas": None, "hits": listing["hits"], "d_px": None,
               "d_py": None, "d_vx": None, "d_vy": None, "not_run": base}
        if force:
            row["forces"] = listing["forces"]
        if base is None:
            cand = theirs.get(e[D["ord"]], [])
            if len(cand) != 1:
                row["not_run"] = ("ambiguous" if cand else
                                  absence(other_rec, "bd_o"))
            else:
                o = cand[0]
                row["meas"] = dict(zip(fields, o))
                for f in ("px", "py", "vx", "vy"):
                    row["d_" + f] = e[D[f]] - o[D[f]]
        rows.append(row)
    return rows


# The whole-record rows a record states once (never trimmed), by wire key.
RECORD_ROWS = ("tb_tot", "tot_s", "tot_o", "p3n", "p3self", "b5_tot", "r_tot")
# The four reaction-and-aim sets, in layout order; `a1sum` holds one row per set.
A1_SETS = tuple(k for k in KEYS if SPEC[k][0] == "hist" and k.startswith("a"))
# The bullet-path inputs a loss counter can mark (the `b3` view shows their marks,
# and beside them those of the homing inputs).
P3_MARKED = ("p3top", "p3dp0", "p3an0", "p3dp1", "p3an1")


def _cost_sum(rows):
    cost = [_named(e, SPEC["cost"][2]) for e in rows]
    return {f[0]: sum(c[f[0]] for c in cost) for f in SPEC["cost"][2]}


def _level_summary(e) -> dict:
    """One set's summary row of the third amendment by field name: its two
    counts, and its angles, each None for a set without a sample."""
    v = _named(e, WA3["summary"])
    return v if v["n"] else {k: (v[k] if k in WA3["counts"] else None) for k in v}


def _record_row(rec, seat, other, faults):
    """One record's own whole-game statements: frame time, the latency
    estimate, the collectors' cost, the whole-game rows, the summaries of the
    four aim sets, and per list its listed and omitted counts (a list with a
    non-zero omitted count is trimmed: its listed count is no whole count).
    An amended record adds its loss counters, its never-trimmed totals, the
    added collectors' cost beside `cost`, and `incomplete` (its marks, when
    it has any); any other record's row has none of these keys. A record of the
    third amendment adds its summaries by set, its counts by source and its
    totals; a row without them holds none of the three keys. `r_tot` is the row as
    the record states it: under that amendment its velocity count leaves the
    ordinary runs to the totals."""
    amend = amended(rec)
    row = {"seat": seat, "other": other, "consts": rec["consts"], "caps": rec["caps"],
           "t0": rec["t0"], "t0_src": rec["t0_src"],
           "frame_p50_us": rec["frame_p50_us"], "l_hat": rec["l_hat"],
           "cost": _cost_sum(rec["cost"]),
           "a1sum": {s: _named(e, SPEC["a1sum"][2]) for s, e in zip(A1_SETS, rec["a1sum"])},
           "listed": {k: len(rec[k]) for k in LISTS}, "omitted": dict(rec["omit"]),
           "faults": faults}
    if amend:
        row.update({DROP_KEY: dict(zip(DROP_FIELDS, rec[DROP_KEY])),
                    TOTAL_KEY: dict(zip(TOTAL_FIELDS, rec[TOTAL_KEY])),
                    COST_A1_KEY: _cost_sum(rec[COST_A1_KEY])})
    if aim_source(rec):
        row.update({LEVEL_SUM_KEY: {new: _level_summary(e) for (new, _old), e
                                    in zip(A3_SETS, rec[LEVEL_SUM_KEY])},
                    BLOCK_SOURCE_KEY: _named(rec[BLOCK_SOURCE_KEY], WA3["sources"]),
                    A3_TOTAL_KEY: _named(rec[A3_TOTAL_KEY], WA3["totals"])})
    _noted(row, incomplete=a1_marks(rec))
    for k in RECORD_ROWS:
        row[k] = _named(rec[k], SPEC[k][1])
    return row


def pair_view(records: list) -> dict:
    """The public description of one game's combat records. `records` are
    the stored records of ONE stable game key and ONE canonical seat pair:
    dicts with `seat`, `other` and `rec`. Two records pair only when each
    names the other."""
    by_seat = {r["seat"]: r for r in records}
    two = len(records) == SEATS and all(r["other"] in by_seat for r in records)
    seats = sorted({r["seat"] for r in records} | {r["other"] for r in records}, key=str)
    view = {"records": len(records), "paired": two, "seats": [str(s) for s in seats],
            "consts": {str(r["seat"]): r["rec"]["consts"] for r in records},
            "directions": [], "blocks": [], "contacts": [], "points": [], "b3": [], "b1": [],
            "pushes": [], "chains": [], "velocity": [], "deaths": [], "react": [], "interval": [],
            "refused": [], "record": [], "faults": {}}
    for r in records:
        view["faults"][str(r["seat"])] = {"own_gun": rebuild_faults(r["rec"], "s"),
                                         "other_gun": rebuild_faults(r["rec"], "o"),
                                         "sections": section_faults(r["rec"])}
    for owner in seats:
        owner_r = by_seat.get(owner)
        meas_r = next((r for r in records if r["other"] == owner and r["seat"] != owner), None)
        if owner_r is not None and meas_r is not None and owner_r["other"] != meas_r["seat"]:
            meas_r = None
        if owner_r is None and meas_r is None:
            continue
        compat = owner_r is None or meas_r is None or consts_ok(owner_r["rec"], meas_r["rec"])
        d = direction(owner_r["rec"] if owner_r else None, meas_r["rec"] if meas_r else None,
                      compatible=compat)
        d["owner"] = str(owner)
        view["directions"].append(d)
        victim = owner_r
        shooter = meas_r
        b_rows = blocks(victim["rec"] if victim else None, shooter["rec"] if shooter else None)
        c_rows = contacts(victim["rec"] if victim else None, shooter["rec"] if shooter else None)
        if not compat:
            for r in b_rows:
                r.update(dict.fromkeys(BLOCK_DIFFS), meas=None, own_sending=False, not_run="incompatible")
            for r in c_rows:
                r.update(since_ms=None, pred_since=None, contact_to_decision=None,
                         not_run="incompatible")
        view["blocks"].append({"victim": str(owner), "rows": b_rows,
                               "not_run": (None if victim and shooter and compat else
                                           "incompatible" if victim and shooter else
                                           "missing_record")})
        own_rec, other_rec = (owner_r["rec"] if owner_r else None), (meas_r["rec"] if meas_r else None)
        view["contacts"].append(_noted({"victim": str(owner), "rows": c_rows},
                                       incomplete=dict(_marks_for(own_rec, ("b5_c.own_since",)),
                                                    **_marks_for(other_rec, ("b5_h",)))))
        p_rows, ch_rows = pushes(own_rec, other_rec), chains(own_rec, other_rec)
        vel, d_rows = velocity_changes(own_rec, other_rec), deaths(own_rec, other_rec)
        if not compat:
            for r in p_rows:
                r.update(meas=None, d_fx=None, d_fy=None, d_vax=None, d_vay=None, d_pax=None,
                         d_pay=None, not_run="incompatible")
            for r in ch_rows:
                r.update(dec_to_msg=None, msg_transit=None, dmg_transit=None,
                         decision_to_screen=None, not_run="incompatible")
                if "frc_transit" in r:
                    r["frc_transit"] = None
            for r in d_rows:
                r.update(meas=None, d_px=None, d_py=None, d_vx=None, d_vy=None,
                         not_run="incompatible")
            for b in vel["bounces"]:
                b.update(meas=None, meas_not_run="incompatible")
            for b in vel["meas_unpaired"]:
                b["not_run"] = "incompatible"
        view["pushes"].append(_noted({"victim": str(owner), "rows": p_rows,
                                      "not_run": _own_section(own_rec, "push")},
                                     incomplete=dict(_marks_for(own_rec, ("push_s", "push_s.after")),
                                                  **_marks_for(other_rec, ("push_o", "push_o.after")))))
        view["chains"].append(_noted({"victim": str(owner), "rows": ch_rows,
                                      "not_run": _own_section(own_rec, "chain")},
                                     incomplete=dict(_marks_for(own_rec, ("ch_s",)),
                                                  **_marks_for(other_rec, ("ch_o",)))))
        view["velocity"].append(_noted(dict(vel, owner=str(owner)),
                                       incomplete=_marks_for(own_rec, ("vchg", "bsel.los"))))
        view["deaths"].append({"seat": str(owner), "rows": d_rows,
                               "not_run": _own_section(own_rec, "death")})
    for r in records:
        rec = r["rec"]
        seat, other = str(r["seat"]), str(r["other"])
        lost = _marks_for(rec, HOMING_INPUTS)
        view["points"].append({"seat": seat,
                               "rows": [_point_row(e) for e in rec["tb"]],
                               "omitted": rec["omit"]["tb"], "label": LABEL_SELF})
        view["b3"].append({"measuring_seat": seat, "subject": other, "label": LABEL_MEAS,
                           "counts": _named(rec["p3n"], SPEC["p3n"][1]),
                           "top": [_named(e, SPEC["p3top"][3]) for e in rec["p3top"]],
                           "target_bounces": [_named(e, SPEC["p3tb"][3]) for e in rec["p3tb"]],
                           "homing_top": [_named(e, SPEC["p3ht"][3]) for e in rec["p3ht"]],
                           "homing_hist": list(rec["p3hm"]),
                           "tb_not_run": "trimmed" if rec["omit"]["p3tb"] else None,
                           "hm_not_run": ("incomplete" if lost else
                                          "trimmed" if rec["omit"]["p3ht"] else None),
                           "omitted": {k: rec["omit"][k] for k in ("p3top", "p3tb", "p3ht")}})
        _noted(view["b3"][-1], incomplete=dict({k: v for k, v in a1_marks(rec).items()
                                                if k.split(".")[0] in P3_MARKED}, **lost))
        # The reaction lists are NOT-COLLECTED (no rows) unless the reaction
        # bit is set, whatever the lists hold.
        rx = has_rx(rec)
        view["react"].append({"seat": seat, "other": other,
                              "own": [_named(e, SPEC["rx_s"][3]) for e in rec["rx_s"]] if rx else [],
                              "copy": [_named(e, SPEC["rx_o"][3]) for e in rec["rx_o"]] if rx else [],
                              "omitted": {k: rec["omit"][k] for k in ("rx_s", "rx_o")},
                              "not_run": None if rx else "not_collected"})
        # `even_pace`: the third amendment's bit, and frames short enough to keep its pace.
        # The copy's rows are of the other player and timed by this seat's frames, and the
        # median says nothing about one long frame: each of them asks for itself whether the
        # longest frame of the point it began in kept the pace too (`copy_paced`, by row).
        paced = aim_source(rec) and 0 < rec["frame_p50_us"] <= WA3["paced_frame_us"]
        longest = [_longest_frame(rec, e[IX["rx_o"]["onset"]]) for e in rec["rx_o"]] if paced and rx else []
        _noted(view["react"][-1], incomplete={k: v for k, v in a1_marks(rec).items()
                                              if k.split(".")[0] in RX_LISTS},
               even_pace=paced,
               copy_paced=[us is not None and us <= WA3["paced_frame_us"] for us in longest])
        view["interval"].append({"seat": seat, "other": other,
                                 "own": [_named(e, SPEC["ivl_s"][3]) for e in rec["ivl_s"]],
                                 "copy": [_named(e, SPEC["ivl_o"][3]) for e in rec["ivl_o"]]})
        view["refused"].append({"seat": seat, "label": LABEL_SELF,
                                "rows": [_named(e, SPEC["b5_r"][3]) for e in rec["b5_r"]],
                                "omitted": rec["omit"]["b5_r"]})
        view["record"].append(_record_row(rec, seat, other, view["faults"][seat]))
    for owner in seats:
        own = by_seat.get(owner)
        meas = next((r for r in records if r["other"] == owner and r["seat"] != owner), None)
        row = _noted({"subject": str(owner), "self": None, "meas": None, "not_run": None},
                     incomplete=dict(_marks_for(own["rec"] if own else None, A1_SETS[:2]),
                                     **_marks_for(meas["rec"] if meas else None, A1_SETS[2:])))
        if own is not None:
            row["self"] = {"a1s": own["rec"]["a1s"], "a1p": own["rec"]["a1p"],
                           "label": LABEL_SELF} if consts_ok(own["rec"]) else None
        if meas is not None:
            row["meas"] = {"a1m": meas["rec"]["a1m"], "a1n": meas["rec"]["a1n"],
                           "label": LABEL_MEAS} if consts_ok(meas["rec"]) else None
        if own is None or meas is None:
            row["not_run"] = "missing_record"
        elif not consts_ok(own["rec"], meas["rec"]):
            row["not_run"] = "incompatible"
        view["b1"].append(row)
    return view


# -- stand-ins: numbers the wire writes where there was nothing to read ---------------
#
# None of them is a reading, so none reaches a check as one: each answers None.
#   a field's highest wire value: a block that never opened, a hit with no
#       predicted block to time it against, an aim error of a player with no
#       aim (a value cut at that bound is no reading either);
#   `gap_none`: a gun whose magazine was never emptied;
#   `chain_none`: a stage of a hit that never came;
#   0: the length of a frame where no frame was counted, and every count of a
#       list the record's own capability bits say was not collected.

def _top(key, field):
    """The highest value the layout lets `field` of the list `key` hold."""
    return SPEC[key][3][IX[key][field]][2]


def _span(start, end):
    """`end` minus `start` on the stamp clock; None when either never came."""
    none = WA["chain_none"]
    return None if start == none or end == none else wrap(end - start)


STAND_INS = {
    ("tot_s", "gap_minus_rexp_min"): W["gap_none"],
    ("tot_o", "gap_minus_rexp_min"): W["gap_none"],
    # Counts the client keeps for the other side of the same row, or cannot reach:
    # attack messages exist only for the other player's gun, gate calls and their
    # reload state only for the own one, and a press the game accepted is never
    # below its cooldown. Each reads 0 in every record.
    ("tot_s", "atk_msg"): 0, ("tot_o", "emit"): 0, ("tot_o", "gate"): 0,
    ("tot_o", "why_gate_reloading"): 0, ("b5_tot", "own_gaps_below_cd"): 0,
    ("b5_h", "pred_since"): _top("b5_h", "pred_since"),
    ("rx_s", "err"): _top("rx_s", "err"),
    # The health at a death: no measure reads it yet. One that does takes its
    # stand-in from here (a count that was not finite or did not fit).
    ("bd_s", "hp"): HEALTH_NONE, ("bd_s", "hp_max"): HEALTH_NONE,
    ("bd_o", "hp"): HEALTH_NONE, ("bd_o", "hp_max"): HEALTH_NONE,
}
# The list each count belongs to, for the lists only some records collect.
COLLECTED = {("r_tot", count): key for _name, parts in W["sections"] for key, count in parts}
COLLECTED.update({(TOTAL_KEY, count): key for key, count in WA["counted"] if key in RX_LISTS})
COLLECTED[(TOTAL_KEY, TOTAL_FIELDS[-1])] = RX_LISTS[0]        # the sampler's own sample count
# The whole-game sums the client adds up from the point rows it kept: with more
# points than that list holds they are sums of a part.
KEPT_POINTS = {("tb_tot", f): SPEC["tb"][1]
               for f in ("real", "game", "srv", "frames", "slow", "ramp", "clamp")}


def _uncollected(row) -> set:
    """The lists a record's capability bits say were not collected."""
    out = {key for name, parts in W["sections"] if not row["caps"] & W["caps"][name]
           for key, _count in parts}
    return out if row["caps"] & CAPS_RX else out | set(RX_LISTS)


def _aim_summary(v) -> dict:
    """One aim set's summary; with no sample there is no mean and no spread."""
    return v if v["n"] else dict(v, mean=None, sd=None)


# -- evaluation subjects and the public measures ------------------------------------

class CombatCtx:
    """One row of one subject of one game's pair view."""

    __slots__ = ("i", "row", "view", "module")

    def __init__(self, i, row, view):
        self.i = i
        self.row = row
        self.view = view
        self.module = None


# Which field of a subject's row names a player, and as what:
#   own       the row is about this player's own gun, aim, block, clock or death;
#   hit       this player was hit. The shot was the other player's, and which of
#             the two a check is about is the check's own matter;
#   recorder  this player's record states the row. It holds fields about both.
# `measuring_seat` names who wrote a row down, never whom it is about.
ROW_PLAYER = {
    "combat.direction": ("owner", "own"), "combat.cycle": ("owner", "own"),
    "combat.shot": ("owner", "own"), "combat.refill": ("owner", "own"),
    "combat.regen": ("owner", "own"), "combat.stat": ("owner", "own"),
    "combat.vchange": ("owner", "own"), "combat.bounce": ("owner", "own"),
    "combat.point": ("seat", "own"), "combat.death": ("seat", "own"),
    "combat.refused": ("seat", "own"), "combat.block": ("victim", "own"),
    "combat.aim": ("subject", "own"), "combat.b3": ("subject", "own"),
    "combat.top": ("subject", "own"), "combat.tbounce": ("subject", "own"),
    "combat.homing": ("subject", "own"), "combat.react": ("subject", "own"),
    "combat.interval": ("subject", "own"),
    "combat.contact": ("victim", "hit"), "combat.push": ("victim", "hit"),
    "combat.chain": ("victim", "hit"),
    "combat.record": ("seat", "recorder"),
}


def row_player(ctx):
    """The player a subject's row names, or None when the row does not say."""
    field, _role = ROW_PLAYER[ctx.i[0]]
    player = ctx.row.get(field)
    return None if player is None else str(player)


def row_player_role(subject) -> str:
    """As what the rows of `subject` name their player (own, hit, recorder)."""
    return ROW_PLAYER[subject][1]


def row_player_is_lo(ctx):
    """Whether the player a row names is the lower id of the game's pair (the
    first of the view's sorted seats); None for a row that names nobody."""
    player = row_player(ctx)
    return None if player is None else player == ctx.view["seats"][0]


# Whom one measure speaks about:
#   row     the player its row names;
#   other   the other player of the game;
#   open    not decided: it compares the two games, or a cause in either of them,
#           or in the connection between them, moves it;
#   none    nobody: it says how the record was made.
# Without an entry here a measure speaks about the row's player where the row is
# that player's own, and is open where the row holds facts about both.
MEASURE_ABOUT = {
    "rec.r_tot.vchg": "row", "rec.r_tot.bsel": "row", "rec.r_tot.death_own": "row",
    "rec.r_tot.death_other": "other",
    "rec.b5_tot.own_blocks": "row", "rec.b5_tot.own_refused": "row",
    "rec.b5_tot.own_gaps_below_cd": "row",
    "rec.b5_tot.other_blocks": "other", "rec.b5_tot.other_gaps_below_cd": "other",
    "rec.p3n.seen": "other", "rec.p3n.steer": "other", "rec.p3n.edge": "other",
    "rec.p3n.target": "other",
    "rec.caps": "none", "rec.t0": "none", "rec.t0_src": "none", "rec.l_hat": "none",
    "rec.frame_p50_us": "none", "rec.listed": "none", "rec.faults": "none",
    # a block as the two games saw it, and the shooter's copy of it: either game
    # can move the difference
    "b5.pair.d_open": "open", "b5.pair.d_len": "open", "b5.pair.d_len_g": "open",
    "b5.pair.d_pred_lo": "open", "b5.pair.d_pred_hi": "open", "b5.pair.frame_bound": "open",
    "b5.ctl.cd_c": "open", "b5.ctl.gap_prev_s": "open", "b5.ctl.len_cg": "open",
    "b5.ctl.started": "open", "b5.ctl.reopen_c": "open", "b5.ctl.ta": "open",
    "b5.ctl.o_pred": "open",
    # hits before a death and its place in the two records: the shooter's or the
    # dead player's game
    "death.boundary.recent_hits": "open", "death.boundary.push_unlisted": "open",
    "death.boundary.d_px": "open",
}
for _k, _who in (("tot_s", "row"), ("p3self", "row"), ("tb_tot", "row"), ("tot_o", "other")):
    MEASURE_ABOUT.update({"rec.%s.%s" % (_k, _fd[0]): _who for _fd in SPEC[_k][1]})
for _k in ("cost", COST_A1_KEY):
    MEASURE_ABOUT.update({"rec.%s.%s" % (_k, _fd[0]): "none" for _fd in SPEC["cost"][2]})
MEASURE_ABOUT.update({"rec.omitted." + _k: "none" for _k in LISTS})
MEASURE_ABOUT.update({"rec.%s.%s" % (DROP_KEY, _f): "none" for _f in DROP_FIELDS})
# The aim sets one by one: the recording seat's own shots and presses, then the
# other seat's volleys as this seat measured them.
for _k, _who in zip(A1_SETS, ("row", "row", "other", "other")):
    MEASURE_ABOUT.update({"rec.a1sum.%s.%s" % (_k, _f): _who for _f in ("n", "no_sight", "mean", "sd", "size")})
# The third amendment's aim sets, each about the player its older set is about, and the blocks and stopped
# bullets by source, which are the recording player's own.
for _k, _old in A3_SETS:
    MEASURE_ABOUT.update({"rec.%s.%s.%s" % (LEVEL_SUM_KEY, _k, _fd[0]): MEASURE_ABOUT["rec.a1sum.%s.n" % _old]
                          for _fd in WA3["summary"]})
MEASURE_ABOUT.update({"rec.%s.%s" % (BLOCK_SOURCE_KEY, _fd[0]): "row" for _fd in WA3["sources"]})
# Its totals: how far back the kept positions reached says how the record was made; the velocity runs are
# those of the recording player's own bullets.
MEASURE_ABOUT.update({"rec.%s.%s" % (A3_TOTAL_KEY, _f): "none" for _s, _f in WA3["short"]})
MEASURE_ABOUT.update({"rec.%s.%s" % (A3_TOTAL_KEY, _f): "row" for _f in (PLAIN_RUNS, PLAIN_TURN)})
MEASURE_ABOUT["rec.vchg.caused"] = "row"
# Values computed from BOTH records of one gun: a message that was lost, or a
# moment that came late, moves them as much as what either player did. The names
# are made from the layout's own fields and the comparison's own tables, as the
# measures are, so a field added there is open here too.
MEASURE_ABOUT.update(dict.fromkeys(
    ["b2.stat.d_" + _fd[0] for _fd in SPEC["gun_s"][3] if _fd[0] != "pt"]
    + ["b2.shot." + _d for _d in SHOT_COMPARED.values()] + ["b2.refill.d_" + _k for _k in CLOCKS]
    + ["b2.stat.fields_differing", "b2.cycle.partner_absent", "b2.shot.absent", "b2.refill.d_st_end",
       "b2.refill.owner_only_units", "b2.refill.meas_only_units", "b2.atk.d_count", "b2.direction.case", "b2.direction.differs_by",
       "b2.totals.d_units", "b1.hist.compatible"], "open"))
# Times that are not on the row's player's own clock: on the shared server clock,
# between two stamps of which each seat estimates its own, or on the game clock or
# the stopwatch of the seat that recorded the other player. A regeneration's two
# times are open on every row: their names do not say whose record it is.
MEASURE_ABOUT.update(dict.fromkeys((
    "tb.point.srv", "tb.point.srv_real", "rec.tb_tot.srv", "b5.ctl.press_after_shot", "b2.refill.meas_rl_g",
    "b2.refill.meas_rl_r", "b2.regen.gap_g", "b2.regen.gap_r"), "open"))
# What the recorder's own connection moves in its account of the other player's
# bullets (the client's CombatEvidence.cs):
#   b3.top  the recorder's copy of a bullet flew on by itself until the owner's
#           message came. `dt` is how much later that message came than the one
#           before it; the residual is taken over that time as a free flight, so
#           a wall met in it is a residual too; and the rows listed are those with
#           the largest residual, so what is said of them follows it (HitBody,
#           DrainResiduals, TopInsert);
#   b3.hm   the turn between two packages RECEIVED over the time the later one
#           states for itself. Packages are not sent again: with one lost, the
#           turn of two steps stands over the time of one (SyncRead,
#           DrainPackages, HomingRatio). How many came is the same matter, and
#           `b3.counts` holds that count (`sync`).
MEASURE_ABOUT.update(dict.fromkeys((
    "b3.top.d_perp", "b3.top.d_along", "b3.top.ang", "b3.top.dt", "b3.top.speed", "b3.top.mask", "b3.hm.ratio_pm",
    "b3.hm.packages", "b3.hm.max_ratio_pm", "b3.hm.hist", "b3.counts", "rec.p3n.sync"), "open"))
# Whose record the row stands in: nobody's doing.
MEASURE_ABOUT.update(dict.fromkeys(("b2.cycle.account", "b1.react.account", "b2.ivl.account"), "none"))
ROLE_ABOUT = {"own": "row", "hit": "open", "recorder": "open"}


def measure_about(subject, name) -> str:
    """Whom measure `name` speaks about on a row of `subject`: row, other, open
    or none, as listed above."""
    return MEASURE_ABOUT.get(name, ROLE_ABOUT[row_player_role(subject)])


# Where a value about the row's player stands in the OTHER player's record: on
# every row of the first list's subjects, and for the names of the second. A row
# of the third list's subjects says it itself (`account`: self or meas).
SEEN_SUBJECTS = ("combat.b3", "combat.top", "combat.tbounce", "combat.homing")
SEEN_MEASURES = frozenset(["b2.stat.meas." + _fd[0] for _fd in SPEC["gun_s"][3] if _fd[0] != "pt"]
                          + ["b2.refill.meas_rl_s", "b1.hist.meas_volleys", "b3.bounce.meas_gap"])
ACCOUNT_SUBJECTS = ("combat.cycle", "combat.regen", "combat.react", "combat.interval")


def measure_relayed(subject, name, account=None) -> bool:
    """Whether what measure `name` says about a player on a row of `subject`
    stands in the other player's record. `account`: the row's own word, for the
    subjects whose rows are of either record; without it the answer there is
    false, which is no proof of the player's own record."""
    about = measure_about(subject, name)
    seen = subject in SEEN_SUBJECTS or name in SEEN_MEASURES or (subject in ACCOUNT_SUBJECTS and account == "meas")
    return {"other": True, "row": seen}.get(about, False)


def about_is_lo(ctx, about):
    """Whether the player a check speaks about on this row is the lower id of the
    pair; None where the check, or the row, leaves that open."""
    is_lo = row_player_is_lo(ctx)
    return None if is_lo is None else {"row": is_lo, "other": not is_lo}.get(about)


def combat_subjects(view: dict) -> dict:
    """The rows each combat subject evaluates over, from a pair view."""
    out = {name: [] for name in rm.COMBAT_SUBJECTS}

    def add(subject, row):
        out[subject].append(CombatCtx((subject, len(out[subject])), row, view))

    for d in view["directions"]:
        add("combat.direction", d)
        for cyc in d["cycles"]:
            for account in ("self", "meas"):
                if cyc[account] is not None:
                    add("combat.cycle", dict(cyc[account], account=account, owner=d["owner"],
                                             s0=cyc["s0"], pt=cyc["pt"],
                                             partner_absent_in=cyc["absent_in"]))
                    for ev in cyc[account]["regens"]:
                        add("combat.regen", dict(ev, account=account, owner=d["owner"],
                                                 s0=cyc["s0"],
                                                 events_complete=cyc[account]["events_complete"]))
            for s in cyc["shots"]:
                add("combat.shot", dict(s, owner=d["owner"], case=d["case"]))
            if cyc["refill"] is not None:
                add("combat.refill", dict(cyc["refill"], owner=d["owner"], s0=cyc["s0"],
                                          meas=cyc["meas"], self=cyc["self"],
                                          clock=cyc["clock"]))
        for st in d["stat"]:
            add("combat.stat", dict(st, owner=d["owner"]))
    for p in view["points"]:
        for r in p["rows"]:
            add("combat.point", dict(r, seat=p["seat"]))
    for b in view["blocks"]:
        for r in b["rows"]:
            add("combat.block", dict(r, victim=b["victim"]))
    for c in view["contacts"]:
        for r in c["rows"]:
            add("combat.contact", dict(r, victim=c["victim"]))
    for b in view["b3"]:
        # The client samples only projectiles the OTHER player owns, on that
        # player's own message, so every entry is one of `subject`'s.
        for r in b["top"]:
            add("combat.top", dict(r, measuring_seat=b["measuring_seat"], subject=b["subject"]))
    # A reaction row's values are withheld (None) when a loss counter marks
    # them: a ray at its collider cap marks every value read from sight, a
    # lost volley stamp marks the first-volley time. All three are withheld too
    # where the sampler's pace followed the frame rate: each is read from the
    # sample that first saw the other body, and that sample came later the
    # slower the pace. In a copy's row they are withheld as well where the point
    # it began in had a longer frame than the pace allows, or its longest frame
    # is not known: that frame was the recording seat's, not the player's.
    sight = WA["sight_counter"]
    for r in view["b1"]:
        add("combat.aim", r)
    for p in view["pushes"]:
        for r in p["rows"]:
            add("combat.push", dict(r, victim=p["victim"]))
    for v in view["velocity"]:
        for r in v["changes"]:
            add("combat.vchange", dict(r, owner=v["owner"]))
        for r in v["bounces"]:
            add("combat.bounce", dict(r, owner=v["owner"]))
    for c in view["chains"]:
        for r in c["rows"]:
            add("combat.chain", dict(r, victim=c["victim"]))
    for d in view["deaths"]:
        for r in d["rows"]:
            add("combat.death", dict(r, seat=d["seat"]))
    for b in view["b3"]:
        add("combat.b3", b)
        for r in b["target_bounces"]:
            add("combat.tbounce", dict(r, measuring_seat=b["measuring_seat"], subject=b["subject"]))
        # With a package lost the row stays and its two figures are withheld (None): a
        # check over it is not answered, which is not the same as a game without homing.
        blank = dict(ratio_pm=None, n=None) if b["hm_not_run"] == "incomplete" else {}
        for r in b["homing_top"]:
            add("combat.homing", dict(r, measuring_seat=b["measuring_seat"], subject=b["subject"],
                                      **blank))
    for x in view["react"]:
        inc = x.get("incomplete", {})
        for account, rows, subject, key in (("self", x["own"], x["seat"], RX_LISTS[0]),
                                            ("meas", x["copy"], x["other"], RX_LISTS[1])):
            for i, r in enumerate(rows):
                withheld = {}
                if (sight in inc.get(key, ()) or not x.get("even_pace")
                        or (account == "meas" and not x["copy_paced"][i])):
                    withheld.update(aim_on=None, first=None, err=None)
                if key + ".first" in inc:
                    withheld["first"] = None
                add("combat.react", dict(r, seat=x["seat"], account=account, subject=subject,
                                         **withheld))
    for x in view["interval"]:
        for account, rows, subject in (("self", x["own"], x["seat"]), ("meas", x["copy"], x["other"])):
            for r in rows:
                add("combat.interval", dict(r, seat=x["seat"], account=account, subject=subject))
    for x in view["refused"]:
        for r in x["rows"]:
            add("combat.refused", dict(r, seat=x["seat"]))
    for r in view["record"]:
        add("combat.record", r)
    return out


def cmeasure(name, subject, consts=False, field=None):
    """Register a combat measure. `consts` declares that the measure reads an
    input whose meaning depends on the record's measurement version: it then
    answers None unless every record it reads is of a version this server
    reads and, for a two-record input, the same one. `field` names the input
    of a generated measure (one function read at several fields): it is part
    of the entry's data, so each generated entry has its own fingerprint."""
    data = {"consts": bool(consts)}
    if field is not None:
        data["field"] = field

    def deco(fn):
        rm._register(rm.Entry("measure", name, (fn,), subject=subject, data=data))
        return fn
    return deco


def _get(ctx, key):
    v = ctx.row.get(key)
    return v


def _sub(ctx, account, key):
    a = ctx.row.get(account)
    return None if a is None else a.get(key)


def _sum_why(ctx):
    w = ctx.row.get("why")
    return None if w is None else w


@cmeasure("b2.cycle.account", "combat.cycle")
def m_cycle_account(ctx, p):
    return ctx.row["account"]


@cmeasure("b2.cycle.units", "combat.cycle")
def m_cycle_units(ctx, p):
    return _get(ctx, "units")


@cmeasure("b2.cycle.mag_plus_regen", "combat.cycle")
def m_cycle_mag_regen(ctx, p):
    mag, rg = ctx.row.get("mag"), ctx.row.get("regen")
    return None if mag is None or rg is None else mag + rg


@cmeasure("b2.cycle.in_rl", "combat.cycle")
def m_cycle_in_rl(ctx, p):
    return _get(ctx, "in_rl")


@cmeasure("b2.cycle.tail", "combat.cycle")
def m_cycle_tail(ctx, p):
    return _get(ctx, "tail")


@cmeasure("b2.cycle.gap_first", "combat.cycle")
def m_cycle_gap_first(ctx, p):
    g = ctx.row.get("gaps")
    return None if g is None or g[0] < 0 else g[0]


@cmeasure("b2.cycle.gap_second", "combat.cycle")
def m_cycle_gap_second(ctx, p):
    g = ctx.row.get("gaps")
    return None if g is None or g[1] < 0 else g[1]


@cmeasure("b2.cycle.gap_third", "combat.cycle")
def m_cycle_gap_third(ctx, p):
    g = ctx.row.get("gaps")
    return None if g is None or g[2] < 0 else g[2]


@cmeasure("b2.cycle.rexp", "combat.cycle")
def m_cycle_rexp(ctx, p):
    return _get(ctx, "rexp")


@cmeasure("b2.cycle.why", "combat.cycle")
def m_cycle_why(ctx, p):
    return _sum_why(ctx)


@cmeasure("b2.cycle.end", "combat.cycle")
def m_cycle_end(ctx, p):
    return _get(ctx, "end")


@cmeasure("b2.cycle.excess", "combat.cycle")
def m_cycle_excess(ctx, p):
    return _get(ctx, "excess")


@cmeasure("b2.cycle.regen", "combat.cycle")
def m_cycle_regen(ctx, p):
    """Units regenerated in the cycle, derived from its event stream; None
    when that stream is not whole."""
    return _get(ctx, "regen")


@cmeasure("b2.cycle.regen_stated", "combat.cycle")
def m_cycle_regen_stated(ctx, p):
    return _get(ctx, "regen_stated")


@cmeasure("b2.shot.d_ammo", "combat.shot")
def m_shot_d_ammo(ctx, p):
    return _get(ctx, "d_ammo")


@cmeasure("b2.shot.d_reloading", "combat.shot")
def m_shot_d_reloading(ctx, p):
    return _get(ctx, "d_reloading")


@cmeasure("b2.shot.d_counter", "combat.shot")
def m_shot_d_counter(ctx, p):
    return _get(ctx, "d_counter")


@cmeasure("b2.shot.d_first", "combat.shot")
def m_shot_d_first(ctx, p):
    """The owner's first-of-emission marker minus the copy's (None unless
    both accounts list the projectile)."""
    return _get(ctx, "d_first")


@cmeasure("b2.cycle.pid0", "combat.cycle")
def m_cycle_pid0(ctx, p):
    return _get(ctx, "pid0")


@cmeasure("b2.cycle.partner_absent", "combat.cycle")
def m_cycle_partner_absent(ctx, p):
    """Which account lacks this cycle (its `s0`), or None. Now always
    None: a cycle one account does not list leaves the pairing
    ambiguous and every cycle NOT-RUN, never absent. Kept so that a rules
    revision naming it reads NOT-RUN rather than an unknown measure."""
    return _get(ctx, "partner_absent_in")


@cmeasure("b2.shot.absent", "combat.shot")
def m_shot_absent(ctx, p):
    """Which account lacks this projectile (a count difference), or None."""
    return _get(ctx, "absent_in")


@cmeasure("b2.shot.owner_gate_flags", "combat.shot", consts=True)
def m_shot_owner_flags(ctx, p):
    s = ctx.row.get("self")
    if s is None or s.get("rep") != 0 or not _row_consts_ok(ctx, "owner"):
        return None
    return s["fl"]


@cmeasure("b2.shot.owner_since", "combat.shot", consts=True)
def m_shot_owner_since(ctx, p):
    s = ctx.row.get("self")
    if s is None or s.get("rep") != 0 or not _row_consts_ok(ctx, "owner"):
        return None
    return s["since"]


def _row_consts_ok(ctx, who) -> bool:
    v = ctx.view["consts"].get(ctx.row[who])
    return v is not None and v in W["consts_known"]


@cmeasure("b2.stat.d_mag", "combat.stat")
def m_stat_d_mag(ctx, p):
    d = ctx.row.get("diff")
    return None if d is None else d["d_mag"]


@cmeasure("b2.stat.d_rexp", "combat.stat")
def m_stat_d_rexp(ctx, p):
    d = ctx.row.get("diff")
    return None if d is None else d["d_rexp"]


@cmeasure("b2.stat.d_rtm", "combat.stat")
def m_stat_d_rtm(ctx, p):
    d = ctx.row.get("diff")
    return None if d is None else d["d_rtm"]


@cmeasure("b2.stat.d_cexp", "combat.stat")
def m_stat_d_cexp(ctx, p):
    d = ctx.row.get("diff")
    return None if d is None else d["d_cexp"]


@cmeasure("b2.stat.d_regen", "combat.stat")
def m_stat_d_regen(ctx, p):
    d = ctx.row.get("diff")
    return None if d is None else d["d_regen"]


@cmeasure("b2.stat.d_auto", "combat.stat")
def m_stat_d_auto(ctx, p):
    d = ctx.row.get("diff")
    return None if d is None else d["d_auto"]


@cmeasure("b2.stat.fields_differing", "combat.stat")
def m_stat_fields_differing(ctx, p):
    d = ctx.row.get("diff")
    return None if d is None else sorted(k for k, v in d.items() if v)


def _clock(v):
    """A clock reading, None when the seat has none (the wire's minus one)."""
    return None if v is None or v < 0 else v


@cmeasure("b2.refill.self_rl_g", "combat.refill")
def m_refill_rl_g(ctx, p):
    return _clock(ctx.row["end"]["rl_g"][0])


@cmeasure("b2.refill.self_rl_s", "combat.refill")
def m_refill_rl_s(ctx, p):
    return _clock(ctx.row["end"]["rl_s"][0])


@cmeasure("b2.refill.self_rl_r", "combat.refill")
def m_refill_rl_r(ctx, p):
    return _clock(ctx.row["end"]["rl_r"][0])


@cmeasure("b2.refill.meas_rl_g", "combat.refill")
def m_refill_meas_rl_g(ctx, p):
    return _clock(ctx.row["end"]["rl_g"][1])


@cmeasure("b2.refill.meas_rl_s", "combat.refill")
def m_refill_meas_rl_s(ctx, p):
    return _clock(ctx.row["end"]["rl_s"][1])


@cmeasure("b2.refill.meas_rl_r", "combat.refill")
def m_refill_meas_rl_r(ctx, p):
    return _clock(ctx.row["end"]["rl_r"][1])


def _clock_d(ctx, k):
    c = ctx.row.get("clock")
    return None if c is None else c[k]


@cmeasure("b2.refill.d_rl_g", "combat.refill")
def m_refill_d_rl_g(ctx, p):
    return _clock_d(ctx, "d_rl_g")


@cmeasure("b2.refill.d_rl_s", "combat.refill")
def m_refill_d_rl_s(ctx, p):
    return _clock_d(ctx, "d_rl_s")


@cmeasure("b2.refill.d_rl_r", "combat.refill")
def m_refill_d_rl_r(ctx, p):
    return _clock_d(ctx, "d_rl_r")


@cmeasure("b2.refill.d_st_end", "combat.refill")
def m_refill_d_st_end(ctx, p):
    return _clock_d(ctx, "d_st_end")


@cmeasure("b2.refill.owner_only_units", "combat.refill")
def m_refill_owner_only(ctx, p):
    """Units of the regenerations only the owner's account lists; None
    (NOT-RUN) when either account's event list is incomplete."""
    o = ctx.row["owner_only"]
    return None if o is None else sum(r["amt"] for r in o)


@cmeasure("b2.refill.meas_only_units", "combat.refill")
def m_refill_meas_only(ctx, p):
    o = ctx.row["meas_only"]
    return None if o is None else sum(r["amt"] for r in o)


@cmeasure("b2.regen.amt", "combat.regen")
def m_regen_amt(ctx, p):
    return ctx.row["amt"]


@cmeasure("b2.regen.gap_g", "combat.regen")
def m_regen_gap_g(ctx, p):
    return _clock(ctx.row["gap_g"])


@cmeasure("b2.regen.gap_s", "combat.regen")
def m_regen_gap_s(ctx, p):
    return _clock(ctx.row["gap_s"])


@cmeasure("b2.regen.gap_r", "combat.regen")
def m_regen_gap_r(ctx, p):
    return _clock(ctx.row["gap_r"])


@cmeasure("b2.regen.stream_whole", "combat.regen")
def m_regen_whole(ctx, p):
    """Whether the cycle's refill-event list is whole (every event the
    header counts is listed)."""
    return ctx.row["events_complete"]


@cmeasure("b2.atk.d_count", "combat.direction")
def m_atk_d_count(ctx, p):
    return ctx.row["attacks"]["d_emit_msgs"]


@cmeasure("b2.direction.case", "combat.direction")
def m_direction_case(ctx, p):
    return ctx.row["case"]


@cmeasure("b2.direction.differs_by", "combat.direction")
def m_direction_differs_by(ctx, p):
    """The classes of field the two accounts differ in (shot, cycle, clock,
    refill, stat, attacks, totals); None unless both accounts were compared."""
    return ctx.row["differs_by"] if ctx.row["case"] in ("both_agree", "both_differ") else None


@cmeasure("b2.totals.d_units", "combat.direction")
def m_totals_d_units(ctx, p):
    d = ctx.row["totals"]["diff"]
    return None if d is None else d["d_units"]


@cmeasure("tb.point.game_real", "combat.point")
def m_point_game_real(ctx, p):
    return _get(ctx, "game_real_pm")


@cmeasure("tb.point.srv_real", "combat.point")
def m_point_srv_real(ctx, p):
    return _get(ctx, "srv_real_pm")


@cmeasure("tb.point.base", "combat.point")
def m_point_base(ctx, p):
    return _get(ctx, "base")


@cmeasure("b5.pair.d_open", "combat.block")
def m_block_d_open(ctx, p):
    return _get(ctx, "d_open")


@cmeasure("b5.pair.d_len", "combat.block")
def m_block_d_len(ctx, p):
    return _get(ctx, "d_len")


@cmeasure("b5.pair.d_pred_lo", "combat.block")
def m_block_d_pred_lo(ctx, p):
    return _get(ctx, "d_pred_lo")


@cmeasure("b5.pair.d_pred_hi", "combat.block")
def m_block_d_pred_hi(ctx, p):
    return _get(ctx, "d_pred_hi")


@cmeasure("b5.contact.since_c", "combat.contact")
def m_contact_since_c(ctx, p):
    v = _get(ctx, "since_c")
    return None if v is None or v < 0 else v


@cmeasure("b5.contact.since_ms", "combat.contact")
def m_contact_since_ms(ctx, p):
    v = _get(ctx, "since_ms")
    return None if v is None or v < 0 else v


@cmeasure("b5.contact.own_since", "combat.contact")
def m_contact_own_since(ctx, p):
    v = _get(ctx, "own_since")
    return None if v is None or v < 0 else v


@cmeasure("b3.top.d_perp", "combat.top", consts=True)
def m_top_d_perp(ctx, p):
    if not _row_consts_ok(ctx, "measuring_seat"):
        return None
    return ctx.row["d_perp"]


@cmeasure("b3.top.mask", "combat.top")
def m_top_mask(ctx, p):
    """The steering mask of the entry; None (NOT-RUN) when it was never
    scanned (the amendment's unknown mask): such an entry joins no steering
    class."""
    m = ctx.row["mask"]
    return None if m == MASK_UNKNOWN else m


@cmeasure("b3.top.speed", "combat.top")
def m_top_speed(ctx, p):
    return ctx.row["speed"]


@cmeasure("b1.hist.compatible", "combat.aim", consts=True)
def m_aim_compatible(ctx, p):
    """Whether both histograms of this subject can be set side by side: None
    (NOT-RUN) with a record missing, else whether their versions agree."""
    if ctx.row["not_run"] == "missing_record":
        return None
    return ctx.row["not_run"] is None


@cmeasure("b1.hist.meas_volleys", "combat.aim", consts=True)
def m_aim_meas_volleys(ctx, p):
    """The measuring seat's volley count of this subject; None (NOT-RUN) with
    the record missing, of another version, or its set marked incomplete."""
    m = ctx.row.get("meas")
    return None if m is None or A1_SETS[2] in ctx.row.get("incomplete", ()) else sum(m["a1m"])


@cmeasure("b1.hist.self_volleys", "combat.aim", consts=True)
def m_aim_self_volleys(ctx, p):
    """The subject's own volley count; None (NOT-RUN) with the record
    missing, of another version, or its set marked incomplete."""
    s = ctx.row.get("self")
    return None if s is None or A1_SETS[0] in ctx.row.get("incomplete", ()) else sum(s["a1s"])


@cmeasure("b5.push.d_fx", "combat.push")
def m_push_d_fx(ctx, p):
    return _get(ctx, "d_fx")


@cmeasure("b5.push.d_fy", "combat.push")
def m_push_d_fy(ctx, p):
    return _get(ctx, "d_fy")


@cmeasure("b5.push.d_vax", "combat.push")
def m_push_d_vax(ctx, p):
    return _get(ctx, "d_vax")


@cmeasure("b5.push.d_vay", "combat.push")
def m_push_d_vay(ctx, p):
    return _get(ctx, "d_vay")


@cmeasure("b5.push.mass", "combat.push")
def m_push_mass(ctx, p):
    return ctx.row["self"]["mass"]


@cmeasure("b3.vchange.cause", "combat.vchange")
def m_vchange_cause(ctx, p):
    return ctx.row["cause"]


@cmeasure("b3.vchange.turn_mrad", "combat.vchange")
def m_vchange_turn(ctx, p):
    return ctx.row["turn_mrad"]


@cmeasure("b3.bounce.target", "combat.bounce")
def m_bounce_target(ctx, p):
    return ctx.row["target"]


@cmeasure("b3.bounce.nearer", "combat.bounce")
def m_bounce_nearer(ctx, p):
    return ctx.row["nearer"]


@cmeasure("b5.chain.msg_transit", "combat.chain")
def m_chain_msg(ctx, p):
    return _get(ctx, "msg_transit")


@cmeasure("b5.chain.dmg_transit", "combat.chain")
def m_chain_dmg(ctx, p):
    return _get(ctx, "dmg_transit")


@cmeasure("b5.chain.decision_to_screen", "combat.chain")
def m_chain_screen(ctx, p):
    return _get(ctx, "decision_to_screen")


@cmeasure("b5.chain.hp_to_frame", "combat.chain")
def m_chain_frame(ctx, p):
    return _get(ctx, "hp_to_frame")


@cmeasure("death.boundary.cause", "combat.death")
def m_death_cause(ctx, p):
    return ctx.row["self"]["cause"]


@cmeasure("death.boundary.edge", "combat.death")
def m_death_edge(ctx, p):
    return ctx.row["self"]["edge"]


@cmeasure("death.boundary.recent_hits", "combat.death")
def m_death_hits(ctx, p):
    return len(ctx.row["hits"])


@cmeasure("death.boundary.d_px", "combat.death")
def m_death_d_px(ctx, p):
    return _get(ctx, "d_px")


# -- the remaining descriptive inputs: one entry per field, generated -----------------
#
# Each generated entry reads ONE named field of its subject's row; the field
# is in the entry's data (its own fingerprint). A clock or interval field
# whose wire value is minus one (the seat has none) answers None. Rows exist
# only for listed entries: a trimmed list's absence is read through the
# record subject's `rec.listed.<key>` (None while the list is trimmed) and
# `rec.omitted.<key>`.

def _gen(name, subject, key, *, consts, clock, sub=None, stand_in=None, collected=None, kept=None, plus=None):
    """Register `name` as the value of row field `key` (inside the row's
    `sub` dict when given). `clock` names a clock field (a negative value is
    unmeasured), `consts` a field read only once the row's constants are
    known; every registration states both (no default decides). `stand_in` is
    the number the wire writes for no reading, `collected` the list a count
    belongs to (no count where that list was not collected) and `kept` the most
    points a sum over the kept points covers: each answers None instead. `plus`
    names the third amendment's total a record of it keeps apart from this count: it
    is added, up to where an older client's count ends, so every record counts alike."""
    def fn(ctx, p):
        row = ctx.row if sub is None else ctx.row.get(sub)
        v = None if row is None else row.get(key)
        if v is None or v == stand_in:
            return None
        if clock and v < 0:
            return None
        if collected is not None and collected in _uncollected(ctx.row):
            return None
        if kept is not None and row["points"] > kept:
            return None
        if consts and not _row_consts_ok(ctx, "measuring_seat" if "measuring_seat" in ctx.row
                                         else "seat"):
            return None
        return v if plus is None or A3_TOTAL_KEY not in ctx.row else min(v + ctx.row[A3_TOTAL_KEY][plus], RUNS_MOST)
    cmeasure(name, subject, consts=consts, field=[sub, key, clock])(fn)
    return fn


for _f in ("slow", "ramp", "clamp", "frames", "real", "game", "srv", "ps"):
    _gen("tb.point." + _f, "combat.point", _f, consts=False, clock=False)
for _f in ("dt_med_us", "dt_max_us"):              # a point with no counted frame states 0 for both
    _gen("tb.point." + _f, "combat.point", _f, consts=False, clock=False, stand_in=0)
for _f in ("cd", "gap_prev", "len_g", "reopen", "scale_pm"):
    _gen("b5.ctl." + _f, "combat.block", _f, clock=_f in ("gap_prev", "len_g"), sub="self", consts=False)
_gen("b5.ctl.fr", "combat.block", "fr", sub="self", consts=False, clock=False, stand_in=0)   # never closed: 0
for _f in ("cd_c", "gap_prev_s", "len_cg", "started", "reopen_c", "ta", "o_pred"):
    _gen("b5.ctl." + _f, "combat.block", _f, clock=_f in ("gap_prev_s", "len_cg"), sub="meas", consts=False)
_gen("b5.pair.d_len_g", "combat.block", "d_len_g", consts=False, clock=False)
_gen("b5.pair.frame_bound", "combat.block", "frame_bound", consts=False, clock=False)
_gen("b5.contact.pred_since", "combat.contact", "pred_since", consts=False, clock=False,
     stand_in=STAND_INS["b5_h", "pred_since"])
_gen("b5.contact.contact_to_decision", "combat.contact", "contact_to_decision", consts=False, clock=False)
_gen("b5.refused.since_prev", "combat.refused", "since_prev", clock=True, consts=False)
_gen("b5.refused.cd", "combat.refused", "cd", consts=False, clock=False)
for _f in ("aim_on", "first"):
    _gen("b1.react." + _f, "combat.react", _f, clock=True, consts=False)
_gen("b1.react.err", "combat.react", "err", consts=True, clock=False, stand_in=STAND_INS["rx_s", "err"])
_gen("b1.react.account", "combat.react", "account", consts=False, clock=False)
for _f in ("gmin", "cexp_min"):
    _gen("b2.ivl." + _f, "combat.interval", _f, clock=True, consts=False)
for _f in ("vmax", "vexp", "refreshes", "account"):
    _gen("b2.ivl." + _f, "combat.interval", _f, consts=False, clock=False)
_gen("b3.tb.gap", "combat.tbounce", "gap", consts=True, clock=True)
_gen("b3.tb.has_retarget", "combat.tbounce", "has_retarget", consts=False, clock=False)
_gen("b3.tb.ang_to_me", "combat.tbounce", "ang_to_me", consts=True, clock=False)
_gen("b3.hm.ratio_pm", "combat.homing", "ratio_pm", consts=True, clock=False)
_gen("b3.hm.packages", "combat.homing", "n", consts=False, clock=False)
_gen("b3.top.d_along", "combat.top", "d_along", consts=True, clock=False)
_gen("b3.top.ang", "combat.top", "ang", consts=True, clock=False)
_gen("b3.top.dt", "combat.top", "dt", consts=False, clock=False)
_added = {RUN_COUNT: PLAIN_RUNS}
for _k in RECORD_ROWS:
    for _fd in SPEC[_k][1]:
        _gen("rec.%s.%s" % (_k, _fd[0]), "combat.record", _fd[0], sub=_k, consts=False, clock=False,
             stand_in=STAND_INS.get((_k, _fd[0])), collected=COLLECTED.get((_k, _fd[0])),
             kept=KEPT_POINTS.get((_k, _fd[0])), plus=_added.get((_k, _fd[0])))
for _fd in SPEC["cost"][2]:
    _gen("rec.cost." + _fd[0], "combat.record", _fd[0], sub="cost", consts=False, clock=False)
for _k in LISTS:
    _gen("rec.omitted." + _k, "combat.record", _k, sub="omitted", consts=False, clock=False,
         collected=_k)
for _f in ("caps", "t0", "t0_src"):
    _gen("rec." + _f, "combat.record", _f, consts=False, clock=False)
_gen("rec.frame_p50_us", "combat.record", "frame_p50_us", consts=False, clock=False, stand_in=0)
for _fd in SPEC["gun_s"][3]:
    if _fd[0] == "pt":
        continue
    _gen("b2.stat.self." + _fd[0], "combat.stat", _fd[0], sub="self", consts=False, clock=False)
    _gen("b2.stat.meas." + _fd[0], "combat.stat", _fd[0], sub="meas", consts=False, clock=False)
    if "b2.stat.d_" + _fd[0] not in rm.REGISTRY:
        _gen("b2.stat.d_" + _fd[0], "combat.stat", "d_" + _fd[0], sub="diff", consts=False, clock=False)
_gen("rec.l_hat", "combat.record", "l_hat", clock=True, consts=False)
# The amendment's record inputs (None on a record without it).
for _f in DROP_FIELDS:
    _gen("rec.%s.%s" % (DROP_KEY, _f), "combat.record", _f, sub=DROP_KEY, consts=False, clock=False)
for _f in TOTAL_FIELDS:
    _gen("rec.%s.%s" % (TOTAL_KEY, _f), "combat.record", _f, sub=TOTAL_KEY, consts=False, clock=False,
         collected=COLLECTED.get((TOTAL_KEY, _f)))
for _fd in SPEC["cost"][2]:
    _gen("rec.%s.%s" % (COST_A1_KEY, _fd[0]), "combat.record", _fd[0], sub=COST_A1_KEY, consts=False, clock=False)


@cmeasure("b5.ctl.press", "combat.block")
def m_block_press(ctx, p):
    """The own press relative to the stamp of its sending. None where the message
    beside the press is not known to be its own (`own_sending` of blocks): the
    other seat holds no single copy of it, the versions of the two records do not
    compare, another block may have sent it, or the press never opened a block or
    was never sent (its stamp and press are then both written as 0). None too where
    the own side of the row is taken out (team_pairs)."""
    own = ctx.row["self"]
    return own["press"] if own is not None and ctx.row["own_sending"] else None


@cmeasure("rec.listed", "combat.record")
def m_rec_listed(ctx, p):
    """Per list: its listed count when the list is whole, None (NOT-RUN)
    while the budgeter trimmed it or the record did not collect it."""
    bare = _uncollected(ctx.row)
    return {k: (None if ctx.row["omitted"][k] or k in ctx.row.get("incomplete", ()) or k in bare else n)
            for k, n in ctx.row["listed"].items()}


@cmeasure("rec.a1sum", "combat.record", consts=True)
def m_rec_a1sum(ctx, p):
    """The four sets' summaries; None (NOT-RUN) with another version or the
    summaries marked incomplete, and a set marked incomplete, or whose span the
    positions kept are not known to have covered, answers None in its place."""
    inc = ctx.row.get("incomplete", {})
    if not _row_consts_ok(ctx, "seat") or "a1sum" in inc:
        return None
    short = _row_short(ctx)
    return {s: (None if s in inc or s in short else _aim_summary(v)) for s, v in ctx.row["a1sum"].items()}


def _row_short(ctx) -> dict:
    """_short of a record subject's row."""
    return _short(ctx.row.get(A3_TOTAL_KEY))


def _contact_volleys(ctx, *, in_window):
    """How many separate volleys the contacts of this record's own player belong
    to. Projectiles of one shot carry one init stamp, by which the client itself
    tells one volley from the next, so a shotgun's pellets count once and the
    shots of a burst count each. `in_window`: only the contacts the record
    counted as soon after the player's own block, which are the ones with the
    smallest time since it. None while the list is cut, and where a contact
    counted here has no known projectile."""
    tot = ctx.row["b5_tot"]
    rows = next((c["rows"] for c in ctx.view["contacts"] if c["victim"] == str(ctx.row["seat"])), None)
    if rows is None or ctx.row["omitted"]["b5_c"] or len(rows) != tot["contacts"]:
        return None
    if in_window:
        if any(r["since_c"] is None for r in rows):
            return None
        timed = sorted((r for r in rows if r["since_c"] >= 0), key=lambda r: r["since_c"])
        rows = timed[:tot["contacts_in_own_window"]]
    stamps = [r["s_init"] for r in rows]
    return len(set(stamps)) if all(stamps) else None


@cmeasure("rec.b5_vol.contacts", "combat.record")
def m_contact_volleys(ctx, p):
    return _contact_volleys(ctx, in_window=False)


@cmeasure("rec.b5_vol.contacts_in_own_window", "combat.record")
def m_window_volleys(ctx, p):
    return _contact_volleys(ctx, in_window=True)


@cmeasure("rec.faults", "combat.record")
def m_rec_faults(ctx, p):
    """Every rebuild and section fault of the record, flattened and sorted."""
    f = ctx.row["faults"]
    return sorted(f["own_gun"] + f["other_gun"] + f["sections"])


def _level_part(kind, beside, part):
    """Register one figure of one set's summary under the third amendment.
    None on a record without the amendment, with another version, with the
    layout's summaries or the set `beside` marked incomplete or its span not
    covered (the same samples feed both), and for an angle of a set without a
    sample."""
    @cmeasure("rec.%s.%s.%s" % (LEVEL_SUM_KEY, kind, part), "combat.record", consts=True,
              field=[LEVEL_SUM_KEY, kind, part])
    def fn(ctx, p):
        sums = ctx.row.get(LEVEL_SUM_KEY)
        inc = ctx.row.get("incomplete", {})
        if sums is None or not _row_consts_ok(ctx, "seat") or "a1sum" in inc or beside in inc:
            return None
        return None if beside in _row_short(ctx) else sums[kind][part]
    return fn


def _run_part(name, sub, key, *, needs=None):
    """Register one figure of the velocity runs under the third amendment: the
    field `key` of the row's `sub`. None on a record without the amendment, with
    the velocity list not collected or marked incomplete, and where the total
    `needs` is nought (no run to take a largest turn of)."""
    @cmeasure(name, "combat.record", field=[sub, key])
    def fn(ctx, p):
        tot = ctx.row.get(A3_TOTAL_KEY)
        if tot is None or RUN_LIST in _uncollected(ctx.row) or RUN_LIST in ctx.row.get("incomplete", {}):
            return None
        return None if needs is not None and not tot[needs] else ctx.row[sub][key]
    return fn


for _new, _old in A3_SETS:
    for _fd in WA3["summary"]:
        _level_part(_new, _old, _fd[0])
for _fd in WA3["sources"]:
    _gen("rec.%s.%s" % (BLOCK_SOURCE_KEY, _fd[0]), "combat.record", _fd[0], sub=BLOCK_SOURCE_KEY,
         consts=False, clock=False)
for _s, _f in WA3["short"]:
    _gen("rec.%s.%s" % (A3_TOTAL_KEY, _f), "combat.record", _f, sub=A3_TOTAL_KEY, consts=False, clock=False)
# The ordinary runs, the largest turn of one, and every other run. The count of
# all of them keeps the older name (`rec.r_tot.vchg`) and its meaning.
_run_part("rec.%s.%s" % (A3_TOTAL_KEY, PLAIN_RUNS), A3_TOTAL_KEY, PLAIN_RUNS)
_run_part("rec.%s.%s" % (A3_TOTAL_KEY, PLAIN_TURN), A3_TOTAL_KEY, PLAIN_TURN, needs=PLAIN_RUNS)
_run_part("rec.vchg.caused", *RUN_COUNT)


@cmeasure("b3.tb.min_gap", "combat.b3", consts=True)
def m_b3_tb_min_gap(ctx, p):
    """The smallest target-bounce gap the measuring seat listed; None when
    its list was trimmed or holds no gap."""
    if ctx.row["tb_not_run"] or not _row_consts_ok(ctx, "measuring_seat"):
        return None
    gaps = [r["gap"] for r in ctx.row["target_bounces"] if r["gap"] >= 0]
    return min(gaps) if gaps else None


@cmeasure("b3.hm.max_ratio_pm", "combat.b3", consts=True)
def m_b3_hm_max_ratio(ctx, p):
    """The largest homing turn ratio (per mille of the code's bound) the
    measuring seat listed; None when its list was trimmed or is empty, or a
    package was lost."""
    if ctx.row["hm_not_run"] or not _row_consts_ok(ctx, "measuring_seat"):
        return None
    vals = [r["ratio_pm"] for r in ctx.row["homing_top"]]
    return max(vals) if vals else None


@cmeasure("b3.hm.hist", "combat.b3", consts=True)
def m_b3_hm_hist(ctx, p):
    """The turns counted by size. None when a package was lost; a trimmed list
    takes nothing from it (it is never trimmed itself)."""
    if ctx.row["hm_not_run"] == "incomplete" or not _row_consts_ok(ctx, "measuring_seat"):
        return None
    return ctx.row["homing_hist"]


@cmeasure("b3.counts", "combat.b3")
def m_b3_counts(ctx, p):
    return ctx.row["counts"]


@cmeasure("b3.bounce.meas_gap", "combat.bounce", consts=True)
def m_bounce_meas_gap(ctx, p):
    """The other seat's measured gap of this exact bounce; None when that
    entry is missing, trimmed, ambiguous or of another version."""
    m = ctx.row.get("meas")
    if m is None or m["gap"] < 0 or not _row_consts_ok(ctx, "owner"):
        return None
    return m["gap"]


@cmeasure("death.boundary.push_unlisted", "combat.death")
def m_death_push_unlisted(ctx, p):
    """How many recent hits the seat's own push list proves it lacks; None
    when the list cannot prove absence (not collected, trimmed, or listing
    other than its whole-game count)."""
    hits = ctx.row["hits"]
    if any(h["push_listed"] is None for h in hits):
        return None
    return sum(1 for h in hits if h["push_listed"] is False)


# -- the aim summaries one by one, and a press after a shot ----------------------------

def _aim_part(kind, part, *, sampled):
    """`rec.a1sum.<kind>.<part>`: one figure of one aim set's summary. `kind`: the
    recording seat's own shots (`a1s`) and presses (`a1p`), or the other seat's
    volleys as measured here (`a1m`, `a1n`). None with another version, with the
    set or the summaries marked incomplete, with a span the positions kept are not
    known to have covered, and for a mean, a spread or a size of no sample. The mean is signed:
    errors to both sides cancel in it. `size` is the root mean square, which they do
    not cancel in."""
    @cmeasure("rec.a1sum.%s.%s" % (kind, part), "combat.record", consts=True, field=["a1sum", kind, part])
    def fn(ctx, p):
        inc = ctx.row.get("incomplete", {})
        if not _row_consts_ok(ctx, "seat") or "a1sum" in inc or kind in inc or kind in _row_short(ctx):
            return None
        v = ctx.row["a1sum"][kind]
        if sampled and not v["n"]:
            return None
        return dict(v, size=round(math.sqrt(v["mean"] * v["mean"] + v["sd"] * v["sd"])))[part]
    return fn


for _s in A1_SETS:
    for _f in ("n", "no_sight"):
        _aim_part(_s, _f, sampled=False)
    for _f in ("mean", "sd", "size"):
        _aim_part(_s, _f, sampled=True)


def _shots_received(ctx):
    """The stamps of the OTHER seat's shots as the blocking seat's own record
    holds them, or None while that list is not known to be whole: a cycle or a
    shot missing, or shots that no cycle lists (no ammunition, a separate gun)."""
    for d in ctx.view["directions"]:
        tot = d["totals"]["meas"]
        if d["owner"] == ctx.row["victim"] or tot is None:
            continue
        cycles = [c["meas"] for c in d["cycles"] if c["meas"] is not None]
        if (tot["noammo"] or tot["separate"] or len(cycles) != tot["cycles"]
                or not all(c["complete"] for c in cycles)):
            return None
        return [s["stamp"] for c in d["cycles"] for s in c["shots"] if s["meas"] is not None]
    return None


@cmeasure("b5.ctl.press_after_shot", "combat.block")
def m_block_press_after_shot(ctx, p):
    """How long after the other player's latest shot this block was pressed. Both
    stamps are the shared server clock, each as its own seat estimates it; the
    shot's way over the network lies inside the time. None for a block that was
    never sent, with no earlier shot, and while the shots are not all listed.
    It describes: a shot seen coming and a guess at the right moment read the same."""
    own = ctx.row["self"]
    shots = _shots_received(ctx)
    if shots is None or own is None or not (ctx.row["tb"] or own["press"]):
        return None
    pressed = wrap(ctx.row["tb"] + own["press"])
    ages = [a for a in (wrap(pressed - s) for s in shots) if a >= 0]
    return min(ages) if ages else None


# -- contributions (histograms per game, per subject and source) -----------------------

def level_hists(rec) -> dict:
    """The third amendment's histograms of a record, by the layout's set each
    stands beside: (its own name, its bins). Empty for any other record."""
    if not aim_source(rec):
        return {}
    return {old: (new, bins) for (new, old), bins in zip(A3_SETS, rec[LEVEL_HIST_KEY])}


def contributions(records: list) -> list:
    """Per subject seat: its own statements (SELF) from its own record, and
    the other seat's measurements of it (MEAS) from that seat's record, each
    with the contributing record's measurement version. Sums of different
    versions are never added together. A set an amended record marks
    incomplete joins no sum: it is left out of `sums` and named, with its
    counters, in `withheld`. So is a set whose span the positions kept are not known
    to have covered, with the total that counts it (_short). A record of the third
    amendment adds its own histograms under their own names, never into the older
    ones, each summed or withheld as the set it stands beside."""
    out = []
    for r in records:
        rec = r["rec"]
        marks, level = a1_marks(rec), level_hists(rec)
        for k, why in positions_short(rec).items():
            marks[k] = marks.get(k, []) + why
        for subject, source, sets in ((r["seat"], "self", ("a1s", "a1p")),
                                      (r["other"], "meas", ("a1m", "a1n", "p3dp0", "p3an0",
                                                            "p3dp1", "p3an1"))):
            sums = {k: list(rec[k]) for k in sets if k not in marks}
            sums.update({level[k][0]: list(level[k][1]) for k in sets if k in level and k not in marks})
            withheld = {k: marks[k] for k in sets if k in marks}
            withheld.update({level[k][0]: marks[k] for k in sets if k in level and k in marks})
            out.append({"subject": subject, "source": source, "consts": rec["consts"],
                        "sums": sums, "withheld": withheld})
    return out


def add_sums(a: dict, b: dict) -> dict:
    """Bin-wise sum of two contribution sums of the same version."""
    out = {k: list(v) for k, v in a.items()}
    for k, v in b.items():
        if k in out and len(out[k]) == len(v):
            out[k] = [x + y for x, y in zip(out[k], v)]
        else:
            out[k] = list(v)
    return out


# -- the bullet path reference integrator (the game's unsteered flight) -----------------

def f32(x: float) -> float:
    """x rounded to single precision, as the game's float arithmetic rounds."""
    return struct.unpack("<f", struct.pack("<f", x))[0]


def integrate(state: dict, frames: list, prm: dict) -> dict:
    """The unsteered flight of one projectile over the given game-time frame
    deltas, step for step as the game's MoveTransform.Update computes it in
    single precision: gravity (when simulated), drag against the clamped
    delta, then the position step. `state`: x, y, vx, vy. `prm`: gravity,
    drag, drag_min, mult, sim, allow_stop, sim_gravity."""
    x, y, vx, vy = f32(state["x"]), f32(state["y"]), f32(state["vx"]), f32(state["vy"])
    g, drag, dmin = f32(prm["gravity"]), f32(prm["drag"]), f32(prm["drag_min"])
    mult, sim = f32(prm["mult"]), f32(prm["sim"])
    clamp, floor = f32(W["move"]["dt_clamp"]), f32(W["move"]["speed_floor"])
    for raw in frames:
        dt = f32(raw)
        num = f32(min(max(dt, f32(0.0)), clamp))
        num = f32(num * sim)
        d = f32(dt * sim)
        if prm["sim_gravity"] == 0:
            vy = f32(vy + f32(f32(f32(g * f32(-1.0)) * d) * mult))
        mag = f32(math.sqrt(f32(f32(vx * vx) + f32(vy * vy))))
        if (mag > floor or prm["allow_stop"]) and mag > dmin:
            k = f32(min(max(f32(f32(drag * num) * min(max(mult, f32(0.0)), f32(1.0))), f32(0.0)),
                        f32(1.0)))
            vx = f32(vx - f32(vx * k))
            vy = f32(vy - f32(vy * k))
        x = f32(x + f32(f32(vx * d) * mult))
        y = f32(y + f32(f32(vy * d) * mult))
    return {"x": x, "y": y, "vx": vx, "vy": vy}


def residual(pred: dict, actual: dict) -> dict:
    """The encoded residual of an observed owner state against the predicted
    unsteered one: perpendicular and along-track distance in hundredths of a
    unit, and the angle between the two velocities in milliradians; each
    rounded half to even from double precision."""
    dx, dy = actual["x"] - pred["x"], actual["y"] - pred["y"]
    speed = math.hypot(pred["vx"], pred["vy"])
    if speed == 0:
        along, perp = math.hypot(dx, dy), 0.0
    else:
        ux, uy = pred["vx"] / speed, pred["vy"] / speed
        along = dx * ux + dy * uy
        perp = abs(dx * uy - dy * ux)
    cross = pred["vx"] * actual["vy"] - pred["vy"] * actual["vx"]
    dot = pred["vx"] * actual["vx"] + pred["vy"] * actual["vy"]
    ang = abs(math.atan2(cross, dot))
    return {"d_perp": round(perp * W["centi"]), "d_along": round(along * W["centi"]),
            "ang": round(ang * PER_MILLE)}


def turn(state: dict, angle: float) -> dict:
    """The state with its velocity turned by `angle` radians (single
    precision): the steering a synthetic trace applies per frame."""
    c, s = f32(math.cos(angle)), f32(math.sin(angle))
    vx, vy = state["vx"], state["vy"]
    return dict(state, vx=f32(f32(vx * c) - f32(vy * s)), vy=f32(f32(vx * s) + f32(vy * c)))


def trace(state: dict, frames: list, prm: dict, turn_per_frame: float | None = None) -> dict:
    """A synthetic owner trace: the unsteered flight, with an optional turn
    applied to the velocity before each frame."""
    for raw in frames:
        if turn_per_frame:
            state = turn(state, turn_per_frame)
        state = integrate(state, [raw], prm)
    return state


# -- the steering references: homing and target bounce, frame by frame -------------
#
# Both follow the game's code step for step in single precision (each
# operation rounded as the game's float arithmetic rounds it); angles are
# taken in double precision and then rounded to single. The canonical
# fixture set pins their exact encoded outputs, so a client measuring the
# same steering produces the same entries.

def _angle_deg(ax, ay, bx, by) -> float:
    """The engine's vector angle: the unsigned angle between two vectors, in degrees;
    zero when either vector is zero."""
    if (ax == 0 and ay == 0) or (bx == 0 and by == 0):
        return 0.0
    return math.degrees(abs(math.atan2(ax * by - ay * bx, ax * bx + ay * by)))


def homing_step(state: dict, target, dt: float, prm: dict):
    """One frame of a homing projectile, as Homing.Update then
    MoveTransform.Update compute it (that order is the reference's): when the
    target lies inside the cone around the flight direction, scaling drag by
    the angle, the homing drag, the clamped pull toward the target scaled by
    the projectile's force, its amount and the code's force scale, and the
    gravity term the homing code adds itself (while homing, the move step
    skips its own gravity). `prm`: the integrator's keys plus amount,
    scaling_drag, h_drag and force. Returns (state, homing_on)."""
    x, y, vx, vy = f32(state["x"]), f32(state["y"]), f32(state["vx"]), f32(state["vy"])
    d = f32(dt)
    tx, ty = f32(f32(target[0]) - x), f32(f32(target[1]) - y)
    ang = f32(_angle_deg(vx, vy, tx, ty))
    on = ang < W["homing"]["cone_deg"]
    if on:
        sd, hd = f32(prm["scaling_drag"]), f32(prm["h_drag"])
        vx = f32(vx - f32(f32(f32(vx * ang) * d) * sd))
        vy = f32(vy - f32(f32(f32(vy * ang) * d) * sd))
        vx = f32(vx - f32(f32(vx * d) * hd))
        vy = f32(vy - f32(f32(vy * d) * hd))
        n = f32(math.sqrt(f32(f32(tx * tx) + f32(ty * ty))))
        cx, cy = (f32(tx / n), f32(ty / n)) if n > HOMING_CLAMP else (tx, ty)
        force, scale, amount = f32(prm["force"]), f32(W["homing"]["force_scale"]), f32(prm["amount"])
        vx = f32(vx + f32(f32(f32(f32(cx * d) * force) * scale) * amount))
        vy = f32(vy + f32(f32(f32(f32(cy * d) * force) * scale) * amount))
        vy = f32(vy + f32(f32(d * f32(prm["gravity"])) * f32(prm["mult"])))
    moved = integrate({"x": x, "y": y, "vx": vx, "vy": vy}, [dt],
                      dict(prm, sim_gravity=prm["sim_gravity"] + (1 if on else 0)))
    return moved, on


def homing_trace(state: dict, target, frames: list, prm: dict, sync_every: int,
                 turn_per_frame: float | None = None) -> list:
    """The owner's sync packages of a homing projectile: (time, state) at
    the start and after every `sync_every` frames. `turn_per_frame` adds a
    turn the homing code does not make before each frame (a synthetic
    steering for the mutant comparison)."""
    t, out = f32(0.0), [(f32(0.0), state)]
    for i, raw in enumerate(frames):
        if turn_per_frame:
            state = turn(state, turn_per_frame)
        state, _on = homing_step(state, target, raw, prm)
        t = f32(t + f32(raw))
        if (i + 1) % sync_every == 0:
            out.append((t, state))
    return out


def homing_entry(pid: int, s_rel: int, packages: list, prm: dict) -> list:
    """The encoded `p3ht` entry of one projectile from consecutive sync
    packages: the largest turn rate between two packages as per mille of the
    code's bound (the pull the homing term can add per second over the
    speed at the earlier package), rounded half to even, and the number of
    packages."""
    bound = prm["force"] * W["homing"]["force_scale"] * prm["amount"]
    ratios = []
    for (t0, a), (t1, b) in zip(packages, packages[1:]):
        dt = t1 - t0
        speed = math.hypot(a["vx"], a["vy"])
        if dt <= 0 or speed == 0 or bound == 0:
            continue
        rate = math.radians(_angle_deg(a["vx"], a["vy"], b["vx"], b["vy"])) / dt
        ratios.append(round(rate / (bound / speed) * PER_MILLE))
    return [pid, s_rel, max(ratios) if ratios else 0, len(packages)]


def _f32_running_sum(values):
    """The single-precision running sum of `values` (each rounded first), one
    total per value, as the game accumulates its frame times."""
    total = f32(0.0)
    for v in values:
        total = f32(total + f32(v))
        yield total


def target_bounce(state: dict, normal, target, me, frames: list, prm: dict,
                  wait_s: float | None = None):
    """One target bounce as the game's code runs it: the reflection off the
    surface (the engine's reflection, then the speed multiplier), the position nudged
    along the new direction, the projectile held still until the wait has
    elapsed in game time, then the owner's new velocity toward the target
    (raised by the upward compensation) at the reflected speed, or the
    reflected velocity unchanged with no target. `state` is at the contact
    point; `me` is the measuring seat's position. Returns the encoded
    entry fields (gap in milliseconds, has_retarget, ang_to_me in
    milliradians, each rounded half to even) and the new velocity, or None
    when the frames end before the wait does. `prm`: gravity, speed_m.
    `wait_s` replaces the code's wait (a synthetic early send for the mutant
    comparison)."""
    x, y, vx, vy = f32(state["x"]), f32(state["y"]), f32(state["vx"]), f32(state["vy"])
    nx, ny = f32(normal[0]), f32(normal[1])
    dot = f32(f32(nx * vx) + f32(ny * vy))
    k = f32(-f32(dot + dot))                    # twice the dot product, exact as a sum
    vx, vy = f32(f32(k * nx) + vx), f32(f32(k * ny) + vy)
    sm = f32(prm["speed_m"])
    vx, vy = f32(vx * sm), f32(vy * sm)
    speed = f32(math.sqrt(f32(f32(vx * vx) + f32(vy * vy))))
    nudge = f32(W["bounce"]["nudge"])
    x = f32(x + f32(f32(vx / speed) * nudge))
    y = f32(y + f32(f32(vy / speed) * nudge))
    wait = BOUNCE_WAIT_S if wait_s is None else f32(wait_s)
    for waited in _f32_running_sum(frames):
        if waited >= wait:
            break
    else:
        return None
    if target is None:
        nvx, nvy, has = vx, vy, 0
    else:
        dist = abs(f32(f32(target[0]) - x))
        comp = f32(f32(f32(f32(dist ** f32(W["bounce"]["comp_pow"])) * f32(prm["gravity"])) / speed)
                   * f32(W["bounce"]["comp_scale"]))
        ex, ey = f32(f32(target[0]) - x), f32(f32(f32(target[1]) + comp) - y)
        n = f32(math.sqrt(f32(f32(ex * ex) + f32(ey * ey))))
        nvx, nvy, has = f32(f32(ex / n) * speed), f32(f32(ey / n) * speed), 1
    mx, my = f32(me[0]) - x, f32(me[1]) - y
    ang = abs(math.atan2(nvx * my - nvy * mx, nvx * mx + nvy * my))
    return {"gap": round(waited * PER_MILLE), "has_retarget": has,
            "ang_to_me": round(ang * PER_MILLE), "vx": nvx, "vy": nvy}
