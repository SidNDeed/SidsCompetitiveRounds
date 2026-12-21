"""The cheat page's rule set in a case that tests what the page does WITH a rule set: use() stands a made-up set in
as the one the process has loaded. sit_spec() is a made-up sitting check's bound specification, complete enough for
the page to read the games its own conditions admit."""

import admin_cheat_page as cp
import review_measures as rm


def use(mp, rules):
    """`rules()` -> (word, ruleset or None, reason), as loaded_rules gives it; `mp` a monkeypatch."""
    mp.setattr(cp, "loaded_rules", rules)


def sit_spec(filters=(), days=30):
    """(entry, args, refs) of a rate_vs_own sitting rule: every argument, and the registry entries it names."""
    args = {"num": "side.shots_hit", "den": "side.shots_fired", "filters": list(filters), "window_days": days,
            "elig_min_den": 1, "quantile": 0.5, "min_games": 1, "min_q_games": 1, "other_min": 1, "margin": 0.1}
    names = [args["num"], args["den"]] + args["filters"]
    return rm.REGISTRY["sitting.rate_vs_own"], args, {n: rm.REGISTRY[n] for n in names}
