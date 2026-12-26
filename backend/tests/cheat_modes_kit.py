"""Shared made-up rules of the 2v2 and FFA lane for its tests (one source).

Every id and every value here is synthetic: chosen by these tests, taken from
no rule. A real revision never enters the repository.
"""

import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import review_testkit as tk  # noqa: E402

ID_HIT = {"2v2": "r0000c001", "ffa": "r0000c002"}
ID_BLOCK = {"2v2": "r0000c003", "ffa": "r0000c004"}
ID_MODE_NOTE = "r0000c005"
MODES = ("2v2", "ffa")


def hit_rule(mode, **over):
    """A day's hit rate against the player's own other days, made-up levels."""
    r = {"id": ID_HIT[mode], "scope": "mode_sitting", "effect": "flag", "post": False, "post_since": None,
         "sitting": {"op": "mode.rate_vs_own_days", "args": {
             "mode": "mode." + mode, "num": "counter.shots_hit", "den": "counter.shots_fired",
             "window_days": 40, "min_games": 2, "min_trials": 50, "base_min": 60, "margin": 0.2, "z": 3}},
         "show": [["d", "d"], ["games", "games"], ["shots", "trials"], ["hits", "successes"], ["rate", "rate"],
                  ["own", "own_rate"], ["seat", "seat"]],
         "line": "synthetic day {d}: {hits} of {shots} over {games} games, rate {rate:2}, own {own:2}, seat {seat}"}
    r.update(over)
    return r


def block_rule(mode, **over):
    """The opponents' blocks against each one's own record, made-up levels."""
    r = {"id": ID_BLOCK[mode], "scope": "mode_sitting", "effect": "flag", "post": False, "post_since": None,
         "sitting": {"op": "mode.opponents_shortfall", "args": {
             "mode": "mode." + mode, "trials": "counter.blocks_activated",
             "successes": "counter.blocks_successful", "window_days": 40, "min_games": 2, "min_trials": 40,
             "min_opponents": 2, "base_min": 40, "short_z": -1, "z": -3}},
         "show": [["d", "d"], ["games", "games"], ["opponents", "opponents"], ["short", "short"],
                  ["blocks", "successes"], ["expected", "expected"], ["seat", "seat"]],
         "line": "synthetic day {d}: {short} of {opponents} opponents blocked {blocks}, own records say "
                 "{expected:1}, seat {seat}"}
    r.update(over)
    return r


def with_args(rule, **args):
    r = copy.deepcopy(rule)
    r["sitting"]["args"].update(args)
    return r


def mode_doc(*rules, base=None):
    """The synthetic revision with `rules` added; without any, one rule of each
    kind for each mode."""
    doc = copy.deepcopy(base) if base is not None else tk.synthetic_doc()
    doc["rules"] += list(rules) or [f(m) for m in MODES for f in (hit_rule, block_rule)]
    return doc
