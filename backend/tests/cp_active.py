"""The cheat page's rule set in a case that tests what the page does WITH a rule set (ruling R4, MR4).

The page shows the revision the authority row names (admin_cheat_page.active_rules reads runtime_settings
'review_active_rev' in the read's snapshot) and takes the checks' words from the loaded set only when it is
that revision. A case built on a made-up rule set and no judging worker has no such row, so use() stands
the made-up set in as the active one: loaded_rules gives it, and active_rules gives it without reading the
authority row. The authority read itself, and what the page shows when the row names another revision or
none, are proven against PostgreSQL in test_rx_mr4_db.py, never through this helper."""

import admin_cheat_page as cp

real_active_rules = cp.active_rules          # the page's own read, for a case that runs it beside use()


def use(mp, rules):
    """`rules()` -> (word, ruleset or None, reason), as loaded_rules gives it; `mp` a monkeypatch."""
    async def active(_db):
        return rules()
    mp.setattr(cp, "loaded_rules", rules)
    mp.setattr(cp, "active_rules", active)
