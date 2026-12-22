"""The day statement of sitting.binomial_vs_own as it stood before each sum was made once per player: the part that
reads the record of the player's other sittings, word for word, and the statement with that part put back.
test_cheat_modes_rules.py holds the whole of it to its first digest; test_day_sums_pg.py compares the answers."""

OLD_BASE = """\
base AS (SELECT x.*,
   (SELECT sum(y.bs)::float / NULLIF(sum(y.ba), 0) FROM s y
     WHERE x.bk >= 0 AND y.v = x.v AND y.bk = x.bk AND NOT (y.o = x.o AND y.d = x.d)) pb,
   (SELECT sum(y.ba) FROM s y
     WHERE x.bk >= 0 AND y.v = x.v AND y.bk = x.bk AND NOT (y.o = x.o AND y.d = x.d)) nb,
   (SELECT sum(y.bs)::float / NULLIF(sum(y.ba), 0) FROM s y
     WHERE y.v = x.v AND NOT (y.o = x.o AND y.d = x.d)) pa,
   (SELECT sum(y.ba) FROM s y WHERE y.v = x.v AND NOT (y.o = x.o AND y.d = x.d)) na
   FROM sit x WHERE x.n >= CAST(:min_games AS int) AND x.aa >= CAST(:min_trials AS int)),
"""
BEGIN, END = "sb AS (SELECT v, o, d, bk,", "z AS (SELECT v, o, d, n,"


def old_form(sql):
    assert sql.count("\n" + BEGIN) == 1 and sql.count("\n" + END) == 1
    return sql[:sql.index("\n" + BEGIN) + 1] + OLD_BASE + sql[sql.index("\n" + END) + 1:]


def base_of(sql):
    """The statement cut before the level: every sitting with the record of the player's other sittings beside it."""
    return sql[:sql.index(",\n" + END)] + "\nSELECT * FROM base"
