"""Round rx: the rule_cheat table (migration 447: one declared cheat per (rules_rev, rule_id)) for the live
cheat page cases, until that migration merges into the case schema's build.

declare() creates the table only when the case schema lacks it, and says whether it did; the case then
drops it again before its schema is dropped (undeclare), because the schema census refuses to drop
objects the build did not leave. Once the migration is in the build, nothing is created or dropped here:
the rows are only replaced. Rows are MADE UP."""

from sqlalchemy import text

DDL = ("CREATE TABLE rule_cheat (rules_rev TEXT NOT NULL, rule_id TEXT NOT NULL, cheat TEXT NOT NULL, "
       "PRIMARY KEY (rules_rev, rule_id))")


async def declare(sm, rows):
    """Hold exactly `rows` ((rules_rev, rule_id, cheat), ...) in rule_cheat; True when the table was made here."""
    async with sm() as db:
        made = bool((await db.execute(text("SELECT to_regclass('rule_cheat') IS NULL"))).scalar())
        if made:
            await db.execute(text(DDL))
        await db.execute(text("DELETE FROM rule_cheat"))
        for rev, rule, cheat in rows:
            await db.execute(text("INSERT INTO rule_cheat (rules_rev, rule_id, cheat) VALUES (:v, :r, :c)"),
                             {"v": rev, "r": rule, "c": cheat})
        await db.commit()
    return made


async def undeclare(sm, made):
    """Drop the table when declare() made it; otherwise empty it."""
    async with sm() as db:
        await db.execute(text("DROP TABLE rule_cheat" if made else "DELETE FROM rule_cheat"))
        await db.commit()
