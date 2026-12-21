"""Round rx: the rule_cheat rows (migration 447: one declared cheat per (rules_rev, rule_id)) of the live
cheat page cases. Migration 447 is in the case schema's build, so the table is always there: declare()
only replaces its rows (no DDL here). Rows are MADE UP."""

from sqlalchemy import text


async def declare(sm, rows):
    """Hold exactly `rows` ((rules_rev, rule_id, cheat), ...) in rule_cheat."""
    async with sm() as db:
        await db.execute(text("DELETE FROM rule_cheat"))
        for rev, rule, cheat in rows:
            await db.execute(text("INSERT INTO rule_cheat (rules_rev, rule_id, cheat) VALUES (:v, :r, :c)"),
                             {"v": rev, "r": rule, "c": cheat})
        await db.commit()


async def undeclare(sm):
    """Empty rule_cheat."""
    async with sm() as db:
        await db.execute(text("DELETE FROM rule_cheat"))
        await db.commit()
