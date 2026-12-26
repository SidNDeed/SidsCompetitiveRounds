"""One rule's answer, set by a test, for the live files of the seat, identity, combat and card lanes: the rule
raises, or it does not hold. The real evaluator runs and counts the error itself; only the asking of that one
rule's condition is replaced (review_rules.eval_pred)."""

import types

from sqlalchemy import text

import review_rules as rr

REAL = rr.eval_pred


def answer(monkeypatch, rs, rule_id, how):
    """`how`: "raises", "quiet" (the condition does not hold) or "real"."""
    when = rs.rule(rule_id).when

    def asked(node, *args):
        if node is not when:
            return REAL(node, *args)
        if how == "raises":
            raise RuntimeError("planted")
        return False
    monkeypatch.setattr(rr, "eval_pred", REAL if how == "real" else asked)


async def walk(sm, monkeypatch, visit, first, later, rule_id, key, *, reopen, like):
    """One game, visited alone (`visit(db, rules)`, one lane's evaluation in a transaction of its own): under
    `first`, where the rule holds; opened again, under `later`, where it raises; once more with nothing new; and
    opened again, under `later`, where it does not hold. The rule's stored findings after each."""
    async def once(rules):
        async with sm() as db:
            got = await visit(db, rules)
            await db.commit()
            return got

    async def opened():
        async with sm() as db:
            await db.execute(text(reopen + "WHERE stable_game_key = :k"), {"k": key})
            await db.commit()

    async def stored():
        async with sm() as db:
            rows = (await db.execute(text(
                "SELECT id, rules_rev, CAST(details AS text) details, first_found_at, computed_at, changed_at, flag_id "
                "FROM seat_evidence_findings WHERE rule_id = :r AND dedup_key LIKE ANY(CAST(:l AS text[])) "
                "ORDER BY id"), {"r": rule_id, "l": list(like)})).all()
        return [tuple(r) for r in rows]
    out = types.SimpleNamespace()
    try:
        out.held, out.found = await once(first), await stored()
        await opened()
        answer(monkeypatch, later, rule_id, "raises")
        out.raised, out.kept = await once(later), await stored()
        out.again, out.still = await once(later), await stored()
        await opened()
        answer(monkeypatch, later, rule_id, "quiet")
        out.quiet, out.left = await once(later), await stored()
    finally:
        answer(monkeypatch, later, rule_id, "real")
    return out


def check(got, first, later):
    """The lanes' answers are (state, fired, rule errors, evaluated)."""
    assert got.held[2:] == (0, True) and got.found, got
    assert all(r[1] == first.rev and r[-1] is None for r in got.found), got.found
    # the rule raised: the game is evaluated and not taken again, and the finding is the row it was, stamped by
    # the rules that wrote it and not posted
    assert got.raised[2] >= 1 and got.raised[3] is True, got.raised
    assert got.kept == got.found, (got.found, got.kept)
    assert got.again[2:] == (0, False) and got.still == got.found, got
    # control: no rule raised and this one does not hold, so its finding goes, whichever rules wrote it
    assert got.quiet[2:] == (0, True) and got.left == [], got
