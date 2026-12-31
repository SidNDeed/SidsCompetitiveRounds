"""Player Cards (phase 1) — the server core around the pure rules.

Executed against scripted sessions:
  * `_pc_roll_prints` — five prints from the snapshot, the live-pool re-check
    that re-rolls a vanished subject (bounded, then pool_changed), never a
    band above the roll, pool_empty when nothing can be dealt;
  * `_pc_take_snapshot` — the band from the rank, the title resolved by the
    leaderboard's own resolver, the retention delete;
  * `_pc_snapshot_janitor_step` — first snapshot when none exists, one per
    UTC day at 00:05, nothing before that, nothing when the try-lock is held.

Structure pins (comments blanked, see test_group_region_issuance.py): every
mutation and private read goes through `_pc_verified_actor` (HMAC + strict
session), the claim is the first write and the roll precedes the debit which
precedes the mint, both debits are conditional deltas with RETURNING, no
UPDATE of pc_prints touches a frozen column, the daily claim's date comes from
the DB clock, the settings writes are compare-and-set, the janitor runs the
step, delete-my-data purges every pc_* table between the identity lock and
the anonymisation, the rate-limit prefix, the ORM columns.
"""

import asyncio
import inspect
import io
import re
import time
import tokenize
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import pytest

import database
import main
import models
import player_cards as pc
import schemas

MAIN_PY = Path(__file__).resolve().parents[1] / "api" / "main.py"
ROOT = MAIN_PY.parents[2]

S1 = UUID("11111111-1111-1111-1111-111111111111")
S2 = UUID("22222222-2222-2222-2222-222222222222")
OWNER = UUID("99999999-9999-9999-9999-999999999999")


def _run(coro):
    return asyncio.run(coro)


class _Res:
    """A scripted statement result: a list of dict rows, or a scalar."""

    def __init__(self, value):
        self.value = value

    def _rows(self):
        return list(self.value) if isinstance(self.value, list) else []

    def mappings(self):
        return self

    def all(self):
        return self._rows()

    def fetchall(self):
        return self._rows()

    def first(self):
        rows = self._rows()
        return rows[0] if rows else None

    def one(self):
        rows = self._rows()
        assert len(rows) == 1, rows
        return rows[0]

    def scalar_one(self):
        if isinstance(self.value, list):
            row = self.one()
            return next(iter(row.values()))
        return self.value

    def scalar_one_or_none(self):
        if isinstance(self.value, list):
            row = self.first()
            return None if row is None else next(iter(row.values()))
        return self.value

    def __iter__(self):
        return iter(self._rows())


class Scripted:
    """execute() answers by the first script key contained in the normalised
    SQL; each key holds a queue of results (the last one repeats)."""

    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.log = []
        self.committed = 0
        self.rolled_back = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())
        self.log.append((sql, params))
        for key, queue in self.script.items():
            if key in sql:
                if not queue:
                    return _Res([])
                value = queue.pop(0) if len(queue) > 1 else queue[0]
                return _Res(value)
        return _Res([])

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        self.rolled_back += 1

    def begin_nested(self):
        # a savepoint (the ban_ended read of _pc_snapshot_due): the fake has
        # no transactions, so it is the session itself as a context manager
        return self

    def count(self, key):
        return sum(1 for sql, _ in self.log if key in sql)


class _Rng:
    def __init__(self, randoms, indexes):
        self.randoms, self.indexes = list(randoms), list(indexes)

    def random(self):
        return self.randoms.pop(0) if len(self.randoms) > 1 else self.randoms[0]

    def randrange(self, n):
        v = self.indexes.pop(0) if len(self.indexes) > 1 else self.indexes[0]
        return v % n


def _member(pid, rank, rarity):
    return {"player_id": pid, "pool_rank": rank, "rarity": rarity, "rating": 1700.0, "peak_rating": 1750.0,
            "board_rank": rank, "series_wins": 3, "series_losses": 1, "top_card": "Leach", "title": "Advanced I"}


SIZES = [{"rarity": "common", "n": 100}, {"rarity": "rare", "n": 10}, {"rarity": "legendary", "n": 1}]
SIZES_KEY = "FROM pc_pool_members WHERE snapshot_id = CAST(:sid AS integer) GROUP BY rarity"
MEMBER_KEY = "SELECT m.player_id, m.pool_rank"
LIVE_KEY = "SELECT 1 FROM players p WHERE p.id = CAST(:pid AS uuid)"
HOLD_KEY = "pg_try_advisory_xact_lock_shared(hashtext(p.steam_id))"   # the subject hold, before the live check


# ── the roll ─────────────────────────────────────────────────────────────────

def test_roll_deals_five_prints_from_the_snapshot_at_the_bands_rolled():
    db = Scripted({SIZES_KEY: [SIZES], MEMBER_KEY: [[_member(S1, 15, "rare")]], HOLD_KEY: [[{"held": True}]],
                   LIVE_KEY: [[{"?column?": 1}]]})
    rng = _Rng([0.1, 0.9, 0.9] * 5, [4])      # per print: band roll in Rare, foil miss, signed miss
    prints, why = _run(main._pc_roll_prints(db, 7, OWNER, rng=rng))
    assert why is None and len(prints) == 5
    assert [p["slot"] for p in prints] == [1, 2, 3, 4, 5]
    assert all(p["rarity"] == "rare" and p["rolled"] == "rare" for p in prints)
    assert all(p["foil"] is False and p["signed"] is False for p in prints)
    assert all(p["player_id"] == str(S1) and p["pool_rank"] == 15 for p in prints)
    # one member read, one subject hold and one live check per print, no writes
    assert db.count(MEMBER_KEY) == 5 and db.count(HOLD_KEY) == 5 and db.count(LIVE_KEY) == 5
    assert not any(sql.startswith(("INSERT", "UPDATE", "DELETE")) for sql, _ in db.log)
    member_params = [p for sql, p in db.log if MEMBER_KEY in sql]
    assert all(p == {"sid": 7, "rarity": "rare", "k": 4} for p in member_params)


def test_roll_falls_one_band_down_never_up():
    # Legendary band empty, Epic empty: a Legendary roll (0.0) is dealt from Rare.
    sizes = [{"rarity": "common", "n": 100}, {"rarity": "rare", "n": 10}]
    db = Scripted({SIZES_KEY: [sizes], MEMBER_KEY: [[_member(S1, 12, "rare")]], HOLD_KEY: [[{"held": True}]],
                   LIVE_KEY: [[{"x": 1}]]})
    prints, why = _run(main._pc_roll_prints(db, 7, OWNER, rng=_Rng([0.0, 0.9, 0.9] * 5, [0])))
    assert why is None and all(p["rolled"] == "legendary" and p["rarity"] == "rare" for p in prints)
    # Negative control: a Common roll with an empty Common band and members only above -> pool_empty.
    db2 = Scripted({SIZES_KEY: [[{"rarity": "common", "n": 0}, {"rarity": "rare", "n": 3}]]})
    assert _run(main._pc_roll_prints(db2, 7, OWNER, rng=_Rng([0.5], [0]))) == (None, "pool_empty")
    assert db2.count(MEMBER_KEY) == 0


def test_roll_is_pool_empty_when_the_snapshot_has_no_members():
    db = Scripted({SIZES_KEY: [[]]})
    assert _run(main._pc_roll_prints(db, 7, OWNER)) == (None, "pool_empty")
    assert db.count(MEMBER_KEY) == 0 and db.count(LIVE_KEY) == 0


def test_a_subject_that_left_the_pool_is_rerolled_then_the_open_is_pool_changed():
    # The live check never passes: 1 + reroll_attempts tries, then pool_changed.
    db = Scripted({SIZES_KEY: [SIZES], MEMBER_KEY: [[_member(S2, 1, "legendary")]], HOLD_KEY: [[{"held": True}]],
                   LIVE_KEY: [[]]})
    prints, why = _run(main._pc_roll_prints(db, 7, OWNER, rng=_Rng([0.001, 0.9, 0.9], [0])))
    assert (prints, why) == (None, "pool_changed")
    assert db.count(LIVE_KEY) == 1 + pc.PC_ECONOMY["reroll_attempts"]
    # Negative control: the vanished subject is never dealt when it passes on the retry.
    db2 = Scripted({SIZES_KEY: [SIZES], MEMBER_KEY: [[_member(S2, 1, "legendary")], [_member(S1, 15, "rare")]],
                    HOLD_KEY: [[{"held": True}]], LIVE_KEY: [[], [{"x": 1}]]})
    prints, why = _run(main._pc_roll_prints(db2, 7, OWNER, rng=_Rng([0.001, 0.9, 0.9], [0])))
    assert why is None and all(p["player_id"] == str(S1) for p in prints)


def test_a_subject_held_by_a_deletion_is_rerolled_and_the_hold_precedes_the_live_check():
    """The roll takes the subject's identity lock SHARED (try form) before the
    live re-check and keeps it to the open's commit: a data deletion holds
    it EXCLUSIVE while it removes every print of the subject's card, so the
    try fails and the subject is re-rolled exactly like one that left the
    pool (2026-09-13). The hold comes FIRST — a live check before the hold
    would be the check-then-act window the hold exists to close."""
    db = Scripted({SIZES_KEY: [SIZES], MEMBER_KEY: [[_member(S2, 1, "legendary")], [_member(S1, 15, "rare")]],
                   HOLD_KEY: [[{"held": False}], [{"held": True}]], LIVE_KEY: [[{"x": 1}]]})
    prints, why = _run(main._pc_roll_prints(db, 7, OWNER, rng=_Rng([0.001, 0.9, 0.9], [0])))
    assert why is None and len(prints) == 5 and all(p["player_id"] == str(S1) for p in prints)
    holds = [i for i, (sql, _) in enumerate(db.log) if HOLD_KEY in sql]
    lives = [i for i, (sql, _) in enumerate(db.log) if LIVE_KEY in sql]
    # the held-off subject was never live-checked; every dealt subject was held, then checked
    assert len(holds) == len(lives) + 1 and all(h < l for h, l in zip(holds[1:], lives))
    assert db.log[holds[0]][1] == {"pid": str(S2)} and db.log[holds[1]][1] == {"pid": str(S1)}
    assert not any(sql.startswith(("INSERT", "UPDATE", "DELETE")) for sql, _ in db.log)
    # a hold that never succeeds exhausts the attempts like a vanished subject: pool_changed, no live check at all
    db2 = Scripted({SIZES_KEY: [SIZES], MEMBER_KEY: [[_member(S2, 1, "legendary")]], HOLD_KEY: [[{"held": False}]]})
    assert _run(main._pc_roll_prints(db2, 7, OWNER, rng=_Rng([0.001, 0.9, 0.9], [0]))) == (None, "pool_changed")
    assert db2.count(HOLD_KEY) == 1 + pc.PC_ECONOMY["reroll_attempts"] and db2.count(LIVE_KEY) == 0
    # the try form on the subject's steam id — the key the deletion holds exclusive, blocking
    hold = " ".join(main._PC_SUBJECT_HOLD_SQL.split())
    assert hold.startswith("SELECT pg_try_advisory_xact_lock_shared(hashtext(p.steam_id)) AS held FROM players p")
    assert "pg_advisory_xact_lock(hashtext(:sid))" in inspect.getsource(main.delete_player_data)


def test_flags_are_rolled_per_print_after_the_subject():
    db = Scripted({SIZES_KEY: [SIZES], MEMBER_KEY: [[_member(S1, 50, "common")]], HOLD_KEY: [[{"held": True}]],
                   LIVE_KEY: [[{"x": 1}]]})
    # band, foil, signed per print: print 1 foil, print 2 signed, others plain
    randoms = [0.5, 0.001, 0.9,   0.5, 0.9, 0.0001,   0.5, 0.9, 0.9,   0.5, 0.9, 0.9,   0.5, 0.9, 0.9, 0.9]
    prints, why = _run(main._pc_roll_prints(db, 7, OWNER, rng=_Rng(randoms, [3])))
    assert why is None
    assert [(p["foil"], p["signed"]) for p in prints] == [(True, False), (False, True), (False, False), (False, False), (False, False)]


# ── the snapshot ─────────────────────────────────────────────────────────────

def _snapshot_row(pid, rank, sku=None, name=None, rating=1600.0):
    return {"player_id": pid, "pool_rank": rank, "rating": rating,
            "peak_rating": None if rating is None else rating + 10,
            "board_rank": rank if rank <= 2 else None, "series_wins": 2, "series_losses": 1,
            "top_card": "Barrage", "title_sku": sku, "title_name": name, "title_color": "#fff"}


def test_snapshot_freezes_band_from_rank_and_the_resolved_title(monkeypatch):
    rows = [_snapshot_row(S1, 1, "title_x", "Speedrunner"), _snapshot_row(S2, 2, "dyn_rank", "Current Rank"),
            _snapshot_row(OWNER, 41, None, None, rating=None)]
    db = Scripted({"WITH pool AS": [rows], "INSERT INTO pc_pool_snapshots": [42]})
    calls = []

    async def _colors(_db):
        return {"Advanced I": "#abc"}

    async def _podiums(_db, skus):
        return ({}, {str(S2): 1}, {})

    def _resolve(colors, sku, name, color, rating, podium_pos=None, podium_pos_2v2=None, podium_pos_ffa=None):
        calls.append((sku, name, rating, podium_pos, podium_pos_2v2, podium_pos_ffa))
        return (f"resolved:{sku}" if sku else None), color

    monkeypatch.setattr(main, "_rank_colors", _colors)
    monkeypatch.setattr(main, "_podium_maps_for", _podiums)
    monkeypatch.setattr(main, "_display_title_sync", _resolve)
    out = _run(main._pc_take_snapshot(db, reason="test"))
    assert out == {"snapshot_id": 42, "members": 3}
    insert = [p for sql, p in db.log if "INSERT INTO pc_pool_members" in sql]
    assert len(insert) == 1 and isinstance(insert[0], list) and len(insert[0]) == 3
    by_rank = {p["rank"]: p for p in insert[0]}
    # the top TWO are Legendary since the Sept 14 batch (S2)
    assert by_rank[1]["rarity"] == "legendary" and by_rank[2]["rarity"] == "legendary" and by_rank[41]["rarity"] == "common"
    assert by_rank[1]["title"] == "resolved:title_x" and by_rank[41]["title"] is None
    assert by_rank[41]["rating"] is None and by_rank[41]["board"] is None and by_rank[1]["board"] == 1
    assert all(p["sid"] == 42 for p in insert[0])
    # the leaderboard's resolver saw the podium position of the 2v2 podium holder
    assert (("dyn_rank", "Current Rank", 1600.0, None, 1, None)) in calls
    keep = [p for sql, p in db.log if "DELETE FROM pc_pool_snapshots" in sql]
    assert keep == [{"keep": pc.PC_ECONOMY["snapshot_keep"]}]
    select_params = [p for sql, p in db.log if "WITH pool AS" in sql][0]
    assert select_params["min_matches"] == 5 and select_params["active_days"] == main.LEADERBOARD_ACTIVE_DAYS
    # the snapshot records the pool rule it was taken under (Sept 14 batch, S1)
    snapshot_params = [p for sql, p in db.log if "INSERT INTO pc_pool_snapshots" in sql]
    assert snapshot_params == [{"n": 3, "rule": main._PC_POOL_RULE}] and main._PC_POOL_RULE == 4


def test_the_pool_admits_players_who_have_run_the_mod_through_one_fragment():
    """Sept 14 batch S1, as the 2026-09-15 merge left it: the pool is the
    registered, non-banned, non-deleted players who have RUN the mod AND whose
    id is a public individual SteamID64 -- the INTERSECTION of two decisions
    taken a day apart, both of them restrictions on who may be a subject. Every
    reader that decides membership reads the one fragment, so they cannot
    drift."""
    fragment = main._PC_POOL_MEMBER_SQL
    assert "p.mod_seen_at IS NOT NULL" in fragment and "p.deleted_at IS NULL" in fragment
    assert ("NOT EXISTS (SELECT 1 FROM player_bans b WHERE b.steam_id = p.steam_id AND "
            + main.player_ban_active_sql("b") + ")") in fragment
    # the Steam id clause is the other half of the intersection (v4.13), and the
    # word carries it once -- a union of the two decisions would admit a
    # mod-runner with no SteamID64 and break the later one
    assert fragment.count(main._PC_POOL_STEAM_ID_SQL) == 1
    assert fragment in main._PC_SNAPSHOT_SELECT_SQL and fragment in main._PC_LIVE_POOL_CHECK_SQL
    src = _main_code()
    # FIVE readers decide membership since the merge, and each interpolates the
    # one word: the snapshot's pool CTE, the open's live re-check, the public
    # pool summary, the bot's /card and that card's preview read (one helper
    # since dance cards B13, round 2, which both preview routes call). Counted on the
    # interpolation spelling -- under either quoting, since the preview builds
    # its statement from single-quoted pieces -- so the number IS the reader
    # count and does not move with prose. The preview joined this count on
    # 2026-09-15: it interpolated _PC_POOL_STEAM_ID_SQL, which is one half of
    # the merged word, while answering not_in_pool.
    assert len(re.findall(r'(?:WHERE|AND) (?:"""|") \+ _PC_POOL_MEMBER_SQL', src)) == 5
    for fn in (main.pc_pool_summary, main.internal_pc_card, main._pc_preview_read):
        assert len(re.findall(r'AND (?:"""|") \+ _PC_POOL_MEMBER_SQL', inspect.getsource(fn))) == 1, fn.__name__
    # The preview routes decide membership through that one read and carry no
    # membership clause of their own, so none can drift from the others: the
    # two face previews (the bot's /card preview and the Settings full card,
    # board row 24) through the drawing helper they share, which calls the
    # read, and the motion preview GIF through the read itself.
    for fn in (main.internal_pc_face_preview, main.pc_face_preview):
        assert inspect.getsource(fn).count("await _pc_preview_face(db, ") == 1, fn.__name__
    for fn in (main._pc_preview_face, main.internal_pc_motion_preview):
        assert inspect.getsource(fn).count("await _pc_preview_read(db, player_ref, loc, snapshot_id") == 1, fn.__name__
    for fn in (main.internal_pc_face_preview, main.pc_face_preview, main._pc_preview_face,
               main.internal_pc_motion_preview):
        route = inspect.getsource(fn)
        assert "_PC_POOL_MEMBER_SQL" not in route and "_PC_POOL_STEAM_ID_SQL" not in route, fn.__name__
    # Card trading (migration 353) reads the word a sixth time: the trader word
    # opens with it, so a trade party is a pool member by the same fragment,
    # composed once into _PC_TRADER_OK_SQL and nowhere else.
    assert main._PC_TRADER_OK_SQL.startswith("(" + fragment)
    assert len(re.findall(r'\(" \+ _PC_POOL_MEMBER_SQL', src)) == 1
    # ...and the identifier appears nowhere else but its definition and the one
    # docstring that names it, so a seventh reader cannot reach the word by any
    # other spelling without failing here (comments are stripped by _main_code).
    assert src.count("_PC_POOL_MEMBER_SQL") == 8
    assert src.count("_PC_POOL_MEMBER_SQL = ") == 1
    assert "_PC_POOL_MEMBER_SQL admits" in inspect.getdoc(main._pc_take_snapshot)
    # the snapshot's WHERE is the fragment alone: no second membership predicate beside it
    pool = main._PC_SNAPSHOT_SELECT_SQL[:main._PC_SNAPSHOT_SELECT_SQL.index(fragment)]
    assert pool.rstrip().endswith("WHERE")
    # the health answer names the rule on both branches, so a deploy that
    # changes it is visible on a batch with no new route
    health = inspect.getsource(main.health_check)
    assert health.count("pc_pool_rule=int(_PC_POOL_RULE)") == 2
    schema_src = inspect.getsource(schemas.HealthResponse)
    assert "pc_pool_rule: int | None = None" in schema_src
    # ...and the field's own note says which rule THIS build carries. It said
    # "2 = players who have run the mod" after the merge had made it 3 (found
    # 2026-09-15): the number is now recomputed from the constant, so the note
    # cannot describe a rule the build does not carry.
    assert f"main._PC_POOL_RULE; {main._PC_POOL_RULE} = " in schema_src
    # ...and the pure-rules module says who a subject is by pointing AT the one
    # word and at the rule number this build carries, recomputed from the
    # constant the same way. It stated main's half of the merge as the whole
    # rule until 2026-09-15 -- "every registered, unbanned player whose id is a
    # SteamID64", a pool of 4165 described where the code admits 473 -- which is
    # the third copy of one defect the same repair had already fixed twice.
    pc_src = inspect.getsource(pc)
    assert "main._PC_POOL_MEMBER_SQL" in pc_src and f"_PC_POOL_RULE = {main._PC_POOL_RULE}" in pc_src
    assert "Every registered, unbanned player" not in pc_src


def test_migration_316_adds_the_rule_column_the_janitor_reads():
    sql = (ROOT / "backend" / "sql" / "316_pc_pool_snapshot_rule.sql").read_text(encoding="utf-8")
    assert sql.count("BEGIN;") == 1 and sql.count("COMMIT;") == 1
    assert "ALTER TABLE pc_pool_snapshots ADD COLUMN IF NOT EXISTS rule INTEGER NOT NULL DEFAULT 1;" in sql
    assert "RAISE EXCEPTION 'migration 316" in sql
    # the api's own reads of the column: the due check and the insert
    assert "(SELECT rule FROM pc_pool_snapshots ORDER BY taken_at DESC, id DESC LIMIT 1) AS last_rule" in inspect.getsource(main._pc_snapshot_due)
    assert "INSERT INTO pc_pool_snapshots (member_count, rule)" in inspect.getsource(main._pc_take_snapshot)


def test_janitor_retakes_the_pool_once_when_the_rule_changed(monkeypatch):
    today = datetime(2026, 9, 11, 0, 5, tzinfo=timezone.utc)
    hour_ago = today - timedelta(hours=1)
    # the latest snapshot predates the rule change: due now, as 'rule', even before 00:05
    db, taken = _janitor(monkeypatch, _due_row(hour_ago, today - timedelta(minutes=2), today, last_rule=main._PC_POOL_RULE - 1))
    _run(main._pc_snapshot_janitor_step())
    assert taken == ["rule"]
    # taken under the current rule: the daily clock alone decides
    db, taken = _janitor(monkeypatch, _due_row(hour_ago, today - timedelta(minutes=2), today, last_rule=main._PC_POOL_RULE))
    _run(main._pc_snapshot_janitor_step())
    assert taken == []
    # under a NEWER rule (a rolled-back api): no re-take, no thrash
    db, taken = _janitor(monkeypatch, _due_row(hour_ago, today - timedelta(minutes=2), today, last_rule=main._PC_POOL_RULE + 1))
    _run(main._pc_snapshot_janitor_step())
    assert taken == []
    # no snapshot at all: 'first' wins over 'rule'
    db, taken = _janitor(monkeypatch, _due_row(None, today, today, last_rule=0))
    _run(main._pc_snapshot_janitor_step())
    assert taken == ["first"]


def test_the_boot_path_retakes_the_snapshot_instead_of_waiting_for_the_first_janitor_pass(monkeypatch):
    """queue_cleanup_loop sleeps 60 s at the TOP of its body, so its first pass
    is a minute after boot. In that minute `_pc_roll_prints` draws its band
    SIZES from the snapshot the previous rule took while the per-member live
    re-check applies the new word -- at the 2026-09-15 merge's rule, 4116 of the
    4165 members are in the Common band and ~473 of the pool survive, so a
    Common slot is refused most of the time it is rolled, a slot exhausts its
    re-rolls often, and a pack fails if ANY of its five slots exhausts. Nothing
    is debited (the roll is step 4, the debit step 5, and a rejected open puts
    the held pack back to 'unopened'), but the opens fail and get reported. The
    boot path takes the snapshot rather than scheduling the deploy around it."""
    today = datetime(2026, 9, 15, 0, 5, tzinfo=timezone.utc)
    hour_ago = today - timedelta(hours=1)
    db, taken = _janitor(monkeypatch, _due_row(hour_ago, today - timedelta(minutes=2), today,
                                               last_rule=main._PC_POOL_RULE - 1))
    _run(main._pc_snapshot_boot_retake())
    # the janitor's OWN step, so the boot retake and the pass cannot drift apart,
    # and the step's advisory try-lock is what makes two booting api processes safe
    assert taken == ["rule"] and db.count("pg_try_advisory_xact_lock") == 1
    # nothing due: the boot path takes nothing, exactly as the pass would not
    db, taken = _janitor(monkeypatch, _due_row(hour_ago, today - timedelta(minutes=2), today))
    _run(main._pc_snapshot_boot_retake())
    assert taken == []


def test_the_boot_retake_cannot_stop_the_api_from_booting(monkeypatch):
    """Which direction the unhandled case fails (#276): this call is an
    availability improvement, so a failure has to land on the OLD timing -- the
    janitor retakes at its first pass -- and never on an api that will not
    start. Both shapes are covered: a raise, and a step that never returns."""
    async def _boom():
        raise RuntimeError("database is not accepting connections")

    monkeypatch.setattr(main, "_pc_snapshot_janitor_step", _boom)
    assert _run(main._pc_snapshot_boot_retake()) is None       # swallowed; boot continues

    started = []

    async def _hang():
        started.append(True)
        await asyncio.sleep(3600)

    monkeypatch.setattr(main, "_pc_snapshot_janitor_step", _hang)
    monkeypatch.setattr(main, "PC_BOOT_SNAPSHOT_TIMEOUT_S", 0.05)
    began = time.monotonic()
    assert _run(main._pc_snapshot_boot_retake()) is None       # bounded; boot continues
    assert started and time.monotonic() - began < 30           # the bound, not the 3600 s sleep


def test_the_lifespan_takes_the_boot_retake_on_the_primary_before_it_serves():
    life = inspect.getsource(main.lifespan)
    call = "await _pc_snapshot_boot_retake()"
    assert life.count(call) == 1
    # PRIMARY only -- it WRITES, and the standby's postgres is in recovery. It sits
    # after the banner that says which role booted and before the yield, so the
    # first request cannot arrive ahead of the snapshot it reads.
    assert life.index('print("[REPLICA] booting as PRIMARY') < life.index(call) < life.index("yield")
    # awaited, not a detached task: a task scheduled behind the server's first
    # requests does not give the first open the new snapshot, which is the point
    assert "create_task(_pc_snapshot_boot_retake" not in life


def test_migration_321_converts_the_prints_minted_while_legendary_was_rank_1():
    """Legendary became ranks 1-2 in the Sept 14 batch and the code mints from
    the snapshot, so only the prints minted BEFORE that deploy carry the old
    band. 321 converts those rows once, and it is the one documented writer of
    a pc_prints column the immutability trigger freezes."""
    sql = (ROOT / "backend" / "sql" / "321_pc_rank2_legendary.sql").read_text(encoding="utf-8")
    assert sql.count("BEGIN;") == 1 and sql.count("COMMIT;") == 1   # psql -f wraps nothing (#340)
    body = sql[sql.index("BEGIN;"):]
    # The gap between the work list and the rewrite is closed by an EXPLICIT lock,
    # taken before the trigger is touched (#557). Until 2026-09-16 both this file
    # and its test said the ALTER's own lock was ACCESS EXCLUSIVE; on PostgreSQL
    # 16.15 `ALTER TABLE ... ENABLE/DISABLE TRIGGER` takes SHARE ROW EXCLUSIVE, so
    # the guarantee is "no writer can touch pc_prints" and NOT "readers are fenced
    # too", which the old wording implied.
    assert "LOCK TABLE pc_prints IN SHARE ROW EXCLUSIVE MODE;" in body
    assert "ACCESS EXCLUSIVE" not in sql
    assert body.index("SET LOCAL lock_timeout") < body.index("LOCK TABLE pc_prints")
    assert body.index("LOCK TABLE pc_prints") < body.index("ALTER TABLE pc_prints DISABLE TRIGGER pc_prints_immutable;")
    assert body.index("ALTER TABLE pc_prints DISABLE TRIGGER pc_prints_immutable;") < body.index("UPDATE pc_prints")
    assert body.index("UPDATE pc_prints") < body.index("ALTER TABLE pc_prints ENABLE TRIGGER pc_prints_immutable;")
    # ...and the re-arming is PROVEN before the commit rather than assumed (#438)
    assert body.index("ENABLE TRIGGER") < body.index("FROM pg_trigger") < body.index("COMMIT;")
    assert "IF st IS DISTINCT FROM 'O' THEN" in sql and "refusing to commit" in sql
    # the work list: live rank-2 prints of the old band. A discarded one froze what
    # its discard PAID at the epic rate, so promoting it would contradict its own
    # payment record -- it is excluded on purpose.
    assert "SET rarity = 'legendary'" in sql
    assert "WHERE pool_rank = 2" in sql and "AND rarity = 'epic'" in sql and "AND discarded_at IS NULL" in sql
    # A work list that GREW is refused; one that SHRANK is applied and reported.
    # `IF n NOT IN (0, 3)` stood here until 2026-09-16 and aborted the whole
    # conversion when a player discarded one of the three between the deploy and
    # the migration: the UPDATE matched 2, the guard fired, and nothing converted --
    # leaving two prints epic while every newly minted rank-2 print was legendary.
    assert "IF n > pinned THEN" in sql and "the set GREW since this file was authored; refusing" in sql
    assert "IF n NOT IN" not in sql
    assert "pinned CONSTANT integer := 3;" in sql            # the count read from the primary, named once
    assert "ELSIF n < pinned THEN" in sql and "A discard explains the shortfall" in sql
    # ORDER, ENFORCED (Sid ratified 2026-09-15: after the pool is RETAKEN, not
    # merely after the code deploy). It was a comment until 2026-09-16, and a
    # comment cannot refuse -- the boot retake is awaited under a 30 s timeout and
    # swallowed on failure, so "the deploy finished" is not evidence the pool moved.
    # the STATEMENTS of the precondition, with the file's own prose dropped: what
    # the guard names is a property of the SQL, not of the paragraph explaining it
    pre = "\n".join(ln for ln in body[:body.index("LOCK TABLE pc_prints")].splitlines()
                    if not ln.lstrip().startswith("--"))
    assert pre.count("DO $$") == 1, "the precondition runs before anything touches pc_prints"
    assert "FROM pc_pool_snapshots ORDER BY taken_at DESC, id DESC LIMIT 1" in pre
    assert 'int(due["last_rule"] or 0) < int(_PC_POOL_RULE)' in inspect.getsource(main._pc_snapshot_due)
    # a POSITIVE signal the new band table emitted (#438), not a version number:
    # the newest snapshot must ITSELF call rank 2 what this build's band table calls
    # it. The live database is the negative control -- snapshot 6 recorded rank 2 as
    # 'epic' on 2026-09-16, so the guard refuses today and can only pass after a real
    # retake.
    assert pc.rarity_for_rank(2) == "legendary" and pc.rarity_for_rank(3) == "epic"
    assert "IF v_band <> 'legendary' THEN" in pre
    assert "AND m.pool_rank = 2" in pre
    # ...and the recorded rule, because "the pool was retaken" IS "a snapshot was
    # taken under the deployed pool word"; the band table and the pool rule are two
    # independent constants that merely ship together. 321's guard is rule 3,
    # the rule that shipped with the band edge; a later rule (4, migration 417)
    # is >= 3 and passes it, which is right: every later rule keeps rule 3's
    # restrictions and the band edge.
    assert "IF v_rule < 3 THEN" in pre and main._PC_POOL_RULE >= 3
    # it names no player: a subject id would rot the moment the pool reorders
    for rots in ("steam_id", "player_id", "subject", "display_name"):
        assert rots not in pre, rots
    # what it disables is the trigger 308 installs, and rarity is one of the columns that trigger freezes
    trig = (ROOT / "backend" / "sql" / "308_player_cards.sql").read_text(encoding="utf-8")
    assert "CREATE TRIGGER pc_prints_immutable BEFORE UPDATE ON pc_prints" in trig
    assert "OR NEW.rarity IS DISTINCT FROM OLD.rarity" in trig
    # ORDER: it converts what the OLD code minted, so it runs AFTER the deploy that
    # carries the new band edge and the new pool rule (#236) -- and both are here
    assert "run AFTER the api deploy" in sql and "_PC_POOL_RULE = 3" in sql
    assert pc.PC_ECONOMY["band_max_rank"]["legendary"] == 2 and main._PC_POOL_RULE >= 3
    # its claims about 316 are 316's own text and the code's own term
    sql316 = (ROOT / "backend" / "sql" / "316_pc_pool_snapshot_rule.sql").read_text(encoding="utf-8")
    assert "NOT NULL DEFAULT 1" in sql and "ADD COLUMN IF NOT EXISTS rule INTEGER NOT NULL DEFAULT 1" in sql316
    assert 'int(due["last_rule"] or 0) < int(_PC_POOL_RULE)' in inspect.getsource(main._pc_snapshot_due)
    # the api side states the rule 321 makes true instead of the flat guarantee it
    # contradicts, and points AT the file rather than at a bare number (#302/#351)
    doc = pc.__doc__
    assert "never change afterwards" not in doc
    assert "pc_prints_immutable" in doc and "backend/sql/321_pc_rank2_legendary.sql" in doc
    assert inspect.getsource(pc).count("backend/sql/321_pc_rank2_legendary.sql") == 2


# The rollover's own statement, as the fake session normalises it. Matching
# on the INSERT and not on a comment or a table name keeps this a probe with
# one purpose (#306): nothing else in the janitor inserts into pc_editions.
ROLL_KEY = "INSERT INTO pc_editions (id, name, started_at, ends_at_planned)"


def _due_row(last_at, db_now, today_at, last_rule=None):
    # The latest snapshot's rule defaults to the CURRENT one, so every test
    # written before the rule column asks about the daily rule alone.
    rule = main._PC_POOL_RULE if last_rule is None else last_rule
    return [{"last_at": last_at, "last_rule": rule, "db_now": db_now, "today_at": today_at}]


def _janitor(monkeypatch, due, lock=True):
    db = Scripted({"SELECT (SELECT MAX(taken_at)": [due], "pg_try_advisory_xact_lock": [lock]})
    monkeypatch.setattr(database, "async_session", lambda: db)
    taken = []

    async def _take(_db, *, reason):
        taken.append(reason)
        return {"snapshot_id": 1, "members": 0}

    monkeypatch.setattr(main, "_pc_take_snapshot", _take)
    return db, taken


def test_janitor_takes_the_first_snapshot_when_none_exists(monkeypatch):
    today = datetime(2026, 9, 11, 0, 5, tzinfo=timezone.utc)
    db, taken = _janitor(monkeypatch, _due_row(None, today - timedelta(hours=3), today))
    _run(main._pc_snapshot_janitor_step())
    # retention, the blob janitor, the motion janitor's two candidate reads
    # (dance cards S3.6), the edition rollover, then the snapshot
    assert taken == ["first"] and db.committed == 6
    # the rollover ran, and ran BEFORE the due read -- it is deliberately not
    # behind the snapshot's due gate, so its position in the log is the
    # property under test and not an implementation detail
    assert db.count(ROLL_KEY) == 1
    roll = [i for i, (sql, _) in enumerate(db.log) if ROLL_KEY in sql][0]
    assert db.count("DELETE FROM pc_events WHERE created_at < NOW() - INTERVAL '7 days'") == 1
    # the due state is read before the lock and AGAIN under it (c3 F)
    order = [sql[:40] for sql, _ in db.log]
    due_reads = [i for i, s in enumerate(order) if s == "SELECT (SELECT MAX(taken_at) FROM pc_poo"]
    assert len(due_reads) == 2 and roll < due_reads[0]
    assert due_reads[0] < order.index("SELECT pg_try_advisory_xact_lock(hashtex") < due_reads[1]


def test_janitor_takes_one_per_day_at_or_after_0005_utc(monkeypatch):
    today = datetime(2026, 9, 11, 0, 5, tzinfo=timezone.utc)
    yesterday = today - timedelta(days=1)
    # due: last snapshot yesterday, now past 00:05
    db, taken = _janitor(monkeypatch, _due_row(yesterday, today + timedelta(minutes=1), today))
    _run(main._pc_snapshot_janitor_step())
    assert taken == ["daily"]
    # not yet: last snapshot yesterday, now 00:03
    db, taken = _janitor(monkeypatch, _due_row(yesterday, today - timedelta(minutes=2), today))
    _run(main._pc_snapshot_janitor_step())
    assert taken == [] and db.count("pg_try_advisory_xact_lock") == 0
    # ...and the rollover still ran: it does not share the snapshot's gate
    assert db.count(ROLL_KEY) == 1
    # already done today: last snapshot after 00:05 today — retention still runs (c3 F)
    db, taken = _janitor(monkeypatch, _due_row(today + timedelta(seconds=30), today + timedelta(hours=5), today))
    _run(main._pc_snapshot_janitor_step())
    # retention, the motion janitor's two reads + the rollover; no snapshot
    assert taken == [] and db.count("DELETE FROM pc_events") == 1 and db.committed == 5
    assert db.count(ROLL_KEY) == 1
    # lock held elsewhere: no snapshot (retention, the motion janitor's two
    # reads and the rollover committed)
    db, taken = _janitor(monkeypatch, _due_row(yesterday, today + timedelta(minutes=1), today), lock=False)
    _run(main._pc_snapshot_janitor_step())
    assert taken == [] and db.committed == 5


def test_the_rollover_runs_on_a_pass_that_takes_no_snapshot(monkeypatch):
    """The placement, stated as a test. A day whose snapshot has already
    been taken returns None from _pc_snapshot_due for the rest of that day;
    a rollover behind that gate would wait until tomorrow. It is in front of
    it, so the boundary is honoured within one janitor tick."""
    today = datetime(2026, 9, 11, 0, 5, tzinfo=timezone.utc)
    db, taken = _janitor(monkeypatch, _due_row(today + timedelta(seconds=30),
                                               today + timedelta(hours=5), today))
    _run(main._pc_snapshot_janitor_step())
    assert taken == [], "precondition: this pass takes no snapshot"
    assert db.count(ROLL_KEY) == 1


def test_a_failing_rollover_does_not_cost_the_pool_its_snapshot(monkeypatch):
    """Which direction the unhandled case fails (#276). The rollover is a
    four-monthly event; the snapshot is the thing every pack open reads. A
    rollover that raises -- migration 332 not applied yet, say -- must print
    and let the snapshot proceed, not starve it on every tick."""
    today = datetime(2026, 9, 11, 0, 5, tzinfo=timezone.utc)
    db, taken = _janitor(monkeypatch, _due_row(None, today - timedelta(hours=3), today))

    async def _boom(_db):
        raise RuntimeError("column pc_editions.ends_at_planned does not exist")

    monkeypatch.setattr(main, "_pc_edition_rollover", _boom)
    _run(main._pc_snapshot_janitor_step())
    assert taken == ["first"], "the snapshot must still be taken"
    assert db.rolled_back == 1, "the failed transaction is rolled back first"


def test_janitor_rereads_the_due_state_under_the_lock(monkeypatch):
    """A snapshot another taker committed between the pre-lock read and the
    lock is not doubled (c3 F)."""
    today = datetime(2026, 9, 11, 0, 5, tzinfo=timezone.utc)
    yesterday = today - timedelta(days=1)
    db = Scripted({"SELECT (SELECT MAX(taken_at)": [
        _due_row(yesterday, today + timedelta(minutes=1), today),            # due before the lock
        _due_row(today + timedelta(seconds=30), today + timedelta(minutes=1), today),   # taken meanwhile
    ], "pg_try_advisory_xact_lock": [True]})
    monkeypatch.setattr(database, "async_session", lambda: db)
    taken = []

    async def _take(_db, *, reason):
        taken.append(reason)
        return {}

    monkeypatch.setattr(main, "_pc_take_snapshot", _take)
    _run(main._pc_snapshot_janitor_step())
    assert taken == [] and db.count("pg_try_advisory_xact_lock") == 1 and db.committed == 5


# ── the wire shape ───────────────────────────────────────────────────────────

def test_print_dict_carries_the_frozen_face_and_the_current_name():
    row = {"print_id": S1, "card_id": S2, "subject_player_id": OWNER, "edition_id": 1, "owner_player_id": S1,
           "minted_at": datetime(2026, 9, 11, tzinfo=timezone.utc), "snapshot_id": 3, "rarity": "epic",
           "foil": True, "signed": False, "pool_rank": 4, "rating": 2100.0, "peak_rating": 2200.0,
           "board_rank": 4, "series_wins": 20, "series_losses": 5, "top_card": "Leach", "title": "Master II",
           "source": "bought", "pack_id": S2, "slot": 2, "discarded_at": None, "discard_shards": None,
           "subject_name": "Ace", "subject_deleted": False}
    d = main._pc_print_dict(row)
    assert d["subject_name"] == "Ace" and d["rarity"] == "epic" and d["foil"] is True and d["slot"] == 2
    assert d["rank_name"] == main._rank_name_for(2100.0) and d["discarded"] is False
    assert d["print_id"] == str(S1) and d["minted_at"].startswith("2026-09-11")


# ── structure pins ───────────────────────────────────────────────────────────

def _main_code():
    src = MAIN_PY.read_text(encoding="utf-8")
    lines = src.splitlines(keepends=True)
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type != tokenize.COMMENT:
            continue
        (srow, scol), (erow, ecol) = tok.start, tok.end
        assert srow == erow
        ln = lines[srow - 1]
        lines[srow - 1] = ln[:scol] + " " * (ecol - scol) + ln[ecol:]
    return "".join(lines)


MUTATIONS = ("pc_open_pack", "pc_daily_claim", "pc_discard_print", "pc_discard_batch", "pc_set_setting")
PRIVATE_READS = ("pc_pack_result", "pc_me", "pc_face_preview")


def test_every_mutation_and_private_read_goes_through_the_verified_actor():
    for name in MUTATIONS + PRIVATE_READS:
        src = inspect.getsource(getattr(main, name))
        assert len(re.findall(r"await _pc_verified_actor\(request, steam_id, sig,\s", src)) == 1, name
    # the two dual-mode reads: the verified actor on the own-binder / owner branch, HMAC on the public one
    for name in ("pc_collection", "pc_card_face"):
        src = inspect.getsource(getattr(main, name))
        assert src.count("_pc_verified_actor(request, steam_id, sig, ") == 1, name
        assert src.count("_pc_hmac_ok(sig, canon)") == 1, name
        assert 'detail={"error": "private"}' in src, name
    actor = inspect.getsource(main._pc_verified_actor)
    assert "await _strict_steam_session_ok(request, steam_id, db)" in actor
    assert 'detail="session_required"' in actor
    assert "hmac.compare_digest(" in actor and "_assert_no_service_subject(" in actor
    assert actor.index("hmac.compare_digest(") < actor.index("_strict_steam_session_ok(") < actor.index("select(Player)")


def test_the_pack_open_claims_first_rolls_before_the_debit_and_mints_last():
    src = inspect.getsource(main._pc_open_for)
    claim_purchase = src.index("ON CONFLICT (player_id, nonce) WHERE nonce IS NOT NULL DO NOTHING")
    claim_pack = src.index("AND status = 'unopened'")
    lock = src.index("FOR NO KEY UPDATE")
    edition = src.index("WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1 FOR SHARE")
    roll = src.index("await _pc_roll_prints(db, int(snap_id), player.id)")
    debit_gold = src.index("gold_spent = COALESCE(gold_spent, 0) + CAST(:amt AS integer)")
    debit_shards = src.index("pc_shards = pc_shards - CAST(:amt AS integer)")
    mint = src.index("await _pc_mint(")
    done = src.index("SET status = 'done'")
    assert max(claim_purchase, claim_pack) < lock < edition < roll < debit_gold < debit_shards < mint < done
    # both debits are conditional deltas with RETURNING
    assert "COALESCE(gold_earned, 0) - COALESCE(gold_spent, 0) >= CAST(:amt AS integer)" in src
    assert "AND pc_shards >= CAST(:amt AS integer)" in src
    assert src.count("RETURNING id") >= 4
    assert 'reason="pc_pack"' in src and "amount=-price" in src
    # every rejection commits without a debit and the pack answers from the committed row
    assert src.count("await _reject(") == 7, src.count("await _reject(")
    assert "await _reject(why)" in src and "pool_changed" in inspect.getsource(main._pc_roll_prints)
    for reason in ("no_edition", "price_changed", "pool_empty", "daily_cap", "insufficient_gold", "insufficient_shards"):
        assert f'"{reason}"' in src, reason
    assert "SET status = 'rejected', reject_reason = CAST(:reason AS text)" in src
    assert "SET status = 'unopened' WHERE id = CAST(:pack AS uuid)" in src


def test_no_update_of_pc_prints_touches_a_frozen_column():
    code = _main_code()
    updates = re.findall(r"UPDATE pc_prints SET (.*?) WHERE", " ".join(code.split()))
    assert updates, "the discard UPDATE must exist"
    allowed = {"discarded_at", "discard_shards", "owner_player_id"}
    for clause in updates:
        cols = {part.split("=")[0].strip() for part in clause.split(",")}
        # acquired_by_trade (migration 353) is set by a trade's move, to true
        # beside an owner change, and since REVERSALS 10 cleared by the
        # reversal of that trade for the prints the trade marked first -- the
        # rule 494's pc_prints_immutable enforces. Two literals: the accept's
        # and the reversal's.
        if "acquired_by_trade" in cols:
            assert clause in (
                "owner_player_id = CAST(:to AS uuid), acquired_by_trade = true",
                "owner_player_id = CAST(:to AS uuid), acquired_by_trade = acquired_by_trade"
                " AND NOT id = ANY(CAST(:marked AS uuid[]))"), clause
            cols = cols - {"acquired_by_trade"}
        assert cols <= allowed, clause
    assert sum("acquired_by_trade" in clause for clause in updates) == 2
    assert "acquired_by_trade = true" in " ".join(main._PC_TRADE_MOVE_SQL.split())
    assert "acquired_by_trade AND NOT id = ANY" in " ".join(main._PC_TRADE_MOVE_BACK_SQL.split())
    assert "DELETE FROM pc_prints WHERE owner_player_id = :pid" in code   # delete-my-data, the only other writer


def test_the_daily_claim_date_comes_from_the_db_clock_only():
    src = inspect.getsource(main._pc_claim_daily)
    assert "(now() AT TIME ZONE 'UTC')::date" in src
    assert "claimed_on" not in inspect.signature(main.pc_daily_claim).parameters
    assert "claimed_on" not in inspect.signature(main.internal_pc_daily).parameters
    assert "ON CONFLICT (player_id, claimed_on) DO NOTHING" in src and "RETURNING claimed_on" in src
    assert src.index("FOR NO KEY UPDATE") < src.index("INSERT INTO pc_daily_claims")
    assert '"already_claimed"' in src and "INSERT INTO pc_packs (player_id, source, reference_id, status)" in src
    # both entry points share the one claim
    assert inspect.getsource(main.pc_daily_claim).count("await _pc_claim_daily(db, player, via=") == 1
    assert inspect.getsource(main.internal_pc_daily).count("await _pc_claim_daily(db, player, via=") == 1


INTERNAL = ("internal_pc_events_pending", "internal_pc_events_ack", "internal_pc_daily",
            "internal_pc_collection", "internal_pc_card")


def test_every_internal_route_checks_the_internal_key_first_and_the_drain_rechecks_consent():
    for name in INTERNAL:
        src = inspect.getsource(getattr(main, name))
        assert src.count("_require_internal_key(x_internal_key)") == 1, name
        body = src[src.index('"""', src.index('"""') + 3) + 3:]   # after the docstring
        assert body.lstrip().startswith("_require_internal_key(x_internal_key)"), name
    pending = inspect.getsource(main.internal_pc_events_pending)
    assert pending.index("_PC_EVENTS_SKIP_SQL") < pending.index("_PC_EVENTS_PENDING_SQL")
    for sql in (main._PC_EVENTS_SKIP_SQL, main._PC_EVENTS_PENDING_SQL):
        flat = " ".join(sql.split())
        for needle in ("pl.deleted_at IS NULL", "su.deleted_at IS NULL", "pl.pc_announce", "su.pc_announce"):
            assert needle in flat, needle
        assert "pc_opted_out_at" not in flat   # no opt-out since 2026-09-13: announce settings are the whole consent
    assert "posted_at IS NULL" in " ".join(main._PC_EVENTS_PENDING_SQL.split())
    ack = inspect.getsource(main.internal_pc_events_ack)
    assert "AND posted_at IS NULL" in ack and "CAST(:ids AS bigint[])" in ack
    card = inspect.getsource(main.internal_pc_card)
    assert '"not_in_pool"' in card and "pc_opted_out_at" not in card
    coll = inspect.getsource(main.internal_pc_collection)
    assert 'detail={"error": "private"}' in coll and "pc_collection_public" in coll


def test_settings_writes_are_compare_and_set_on_the_revision():
    assert tuple(main._PC_SETTINGS_SQL) == pc.SETTINGS_KEYS
    for key, sql in main._PC_SETTINGS_SQL.items():
        flat = " ".join(sql.split())
        assert "pc_settings_revision = pc_settings_revision + 1" in flat, key
        assert "AND pc_settings_revision = CAST(:rev AS integer)" in flat, key
        assert "RETURNING pc_settings_revision" in flat, key
    src = inspect.getsource(main.pc_set_setting)
    assert '"stale_revision"' in src and "if key not in _pc.SETTINGS_KEYS" in src
    assert "_PC_SETTINGS_SQL[key]" in src   # a whitelist lookup, never a formatted column name


def test_discard_is_one_conditional_update_under_the_player_lock():
    src = inspect.getsource(main.pc_discard_print)
    assert src.index("FOR NO KEY UPDATE") < src.index("UPDATE pc_prints SET discarded_at = now()")
    assert "AND owner_player_id = CAST(:pid AS uuid) AND discarded_at IS NULL" in src
    assert "pc_shards = pc_shards + CAST(:value AS integer)" in src
    assert "_pc.shards_for(rarity)" in src


def test_janitor_runs_the_snapshot_step_and_the_prefix_is_rate_limited():
    loop = inspect.getsource(main.queue_cleanup_loop)
    assert loop.count("await _pc_snapshot_janitor_step()") == 1
    step = inspect.getsource(main._pc_snapshot_janitor_step)
    assert "pg_try_advisory_xact_lock(hashtext('pc_snapshot'))" in step
    assert step.count("await _pc_snapshot_due(db)") == 2   # before the lock and under it (c3 F)
    assert step.index("DELETE FROM pc_events") < step.index("_pc_snapshot_due(db)")   # retention first, always
    due = inspect.getsource(main._pc_snapshot_due)
    assert "INTERVAL '5 minutes'" in due and "MAX(taken_at)" in due
    # v4.13 §9: the family has buckets of its own (test_pc_rate_bucket.py); a
    # second listing in the sensitive tuple would be dead configuration.
    assert main._RL_PC_PREFIX == "/api/v1/pc/" and main._RL_PC_UPLOAD_PATH == "/api/v1/pc/portrait"
    assert not any(p.startswith("/api/v1/pc") for p in main._RL_SENSITIVE_PREFIXES)


def test_delete_my_data_purges_every_player_cards_table_between_the_lock_and_the_anonymisation():
    src = inspect.getsource(main.delete_player_data)
    lock = src.index("pg_advisory_xact_lock(hashtext(:sid))")
    gone = src.index("player.deleted_at = datetime.now(timezone.utc)")
    order = [
        "DELETE FROM pc_events WHERE player_id = :pid OR subject_player_id = :pid",
        "DELETE FROM pc_prints WHERE owner_player_id = :pid",
        "DELETE FROM pc_daily_claims WHERE player_id = :pid",
        "DELETE FROM pc_packs WHERE player_id = :pid",
        "DELETE FROM pc_pool_members WHERE player_id = :pid",
        "DELETE FROM pc_prints WHERE card_id IN (SELECT id FROM pc_cards WHERE subject_player_id = :pid)",
        "DELETE FROM pc_cards WHERE subject_player_id = :pid",
        "UPDATE players SET pc_shards = 0 WHERE id = :pid",
    ]
    positions = [src.index(s) for s in order]
    assert positions == sorted(positions)
    assert lock < positions[0] and positions[-1] < gone
    # the snapshot takers' lock, blocking form, before the pool_members sweep (c3 I)
    snap_lock = src.index("pg_advisory_xact_lock(hashtext('pc_snapshot'))")
    assert lock < snap_lock < positions[4]
    # prints and claims (which reference packs) go before packs
    assert positions[1] < positions[3] and positions[2] < positions[3]
    # 2026-09-13: every print of the player's card, whoever holds it, then the card rows (the FK
    # points print -> card), both under the identity lock the roll's subject hold defers to
    assert snap_lock < positions[5] < positions[6]
    assert "pc_opted_out_at" not in src   # the deletion no longer marks an opt-out: deleted_at is the gate


def test_the_orm_declares_the_player_columns():
    for col in ("pc_collection_public", "pc_announce", "pc_settings_revision", "pc_shards"):
        assert col in models.Player.__table__.columns, col


def test_route_inventory_of_phase_one():
    paths = {(r.path, tuple(sorted(r.methods))) for r in main.app.routes if getattr(r, "path", "").startswith("/api/v1/pc/")}
    assert paths == {
        ("/api/v1/pc/packs/open", ("POST",)), ("/api/v1/pc/packs/result", ("GET",)),
        ("/api/v1/pc/packs", ("GET",)),   # the pack history pager (Sept 12)
        ("/api/v1/pc/daily", ("POST",)), ("/api/v1/pc/prints/discard", ("POST",)),
        ("/api/v1/pc/prints/discard-batch", ("POST",)),   # the batch shard (board row 25)
        ("/api/v1/pc/settings", ("POST",)), ("/api/v1/pc/me", ("GET",)),
        ("/api/v1/pc/collection", ("GET",)), ("/api/v1/pc/card", ("GET",)), ("/api/v1/pc/pool", ("GET",)),
        ("/api/v1/pc/portrait", ("POST",)),
        ("/api/v1/pc/face/preview", ("GET",)),   # the Settings full-card preview (board row 24)
        ("/api/v1/pc/portrait/motion", ("POST",)),   # dance cards: the motion upload (S2.6)
        ("/api/v1/pc/dance", ("POST",)),              # dance cards: the selection (S2.10)
        # card trading (migration 353): the five player routes
        ("/api/v1/pc/trades/propose", ("POST",)),
        ("/api/v1/pc/trades/accept", ("POST",)),
        ("/api/v1/pc/trades/decline", ("POST",)),
        ("/api/v1/pc/trades/cancel", ("POST",)),
        ("/api/v1/pc/trades", ("GET",)),
    }
    admin = [r for r in main.app.routes if getattr(r, "path", "") == "/api/v1/admin/pc/snapshot"]
    assert len(admin) == 1 and "_require_admin(db, admin_steam_id, \"pc_snapshot\", \"pool\", sig)" in inspect.getsource(main.admin_pc_snapshot)
    internal = {(r.path, tuple(sorted(r.methods))) for r in main.app.routes
                if getattr(r, "path", "").startswith("/api/v1/internal/pc/")}
    assert internal == {
        ("/api/v1/internal/pc/events/pending", ("GET",)), ("/api/v1/internal/pc/events/ack", ("POST",)),
        ("/api/v1/internal/pc/daily", ("POST",)), ("/api/v1/internal/pc/collection", ("GET",)),
        ("/api/v1/internal/pc/card", ("GET",)),
        ("/api/v1/internal/pc/lease", ("POST",)), ("/api/v1/internal/pc/lease/{lease_id}", ("GET",)),
        ("/api/v1/internal/pc/lease/{lease_id}", ("DELETE",)),
        ("/api/v1/internal/pc/face/print/{print_id}/{locale}", ("GET",)),
        ("/api/v1/internal/pc/face/preview/{player_ref}/{locale}", ("GET",)),
        ("/api/v1/internal/pc/motion/preview/{player_ref}/{locale}.gif", ("GET",)),   # dance cards: the /card GIF (S6.2)
        ("/api/v1/internal/pc/face/back", ("GET",)),
        # the Discord collection reveal's reads (build notes, FINDING 9)
        ("/api/v1/internal/pc/packs", ("GET",)),
        ("/api/v1/internal/pc/packs/{pack_id}/strip/{locale}.png", ("GET",)),
        ("/api/v1/internal/pc/binder", ("GET",)),
        ("/api/v1/internal/pc/binder/{owner_ref}/page/{page}/{locale}.png", ("GET",)),
        # the bot's pack opener (Discord fix round 1, D1): /daily opens its pack here
        ("/api/v1/internal/pc/packs/open", ("POST",)),
    }


# ── c3 repairs ───────────────────────────────────────────────────────────────

def test_every_player_route_takes_the_shared_identity_lock_before_the_player_read():
    actor = inspect.getsource(main._pc_verified_actor)
    assert actor.index("pg_advisory_xact_lock_shared(hashtext(CAST(:sid AS text)))") \
        < actor.index("select(Player).where(Player.steam_id == steam_id)")
    # ... and before the session proof (c5 A): the ban's session purge runs
    # under the exclusive form, so a session read under the shared lock is
    # one the purge has not yet removed or one it never will
    assert actor.index("pg_advisory_xact_lock_shared(hashtext(CAST(:sid AS text)))") \
        < actor.index("_strict_steam_session_ok(request, steam_id, db)")
    daily = inspect.getsource(main._pc_claim_daily)
    assert daily.index("pg_advisory_xact_lock_shared(hashtext(CAST(:sid AS text)))") \
        < daily.index("SELECT deleted_at FROM players WHERE id = CAST(:pid AS uuid)") \
        < daily.index("FOR NO KEY UPDATE")
    # asyncpg encodes a date-typed parameter client-side, so the claim UPDATE
    # binds the date object RETURNING gave back, never its string form (the
    # string 500'd the first live claim on 2026-09-12: "invalid input for
    # query argument $3 ... 'str' object has no attribute 'toordinal'").
    assert "claimed_on = CAST(:day AS date)" in daily
    assert '{"pack": str(pack), "pid": pid, "day": claimed}' in daily
    assert '{"pack": str(pack), "pid": pid, "day": str(claimed)}' not in daily


def test_a_held_packs_failed_open_answers_its_own_unopened_state():
    src = inspect.getsource(main._pc_open_for)
    rej = src[src.index("async def _reject("):src.index("# ── 2. locks")]
    assert 'if source == "bought":\n            raise _pc_reject_http(reason, {"pack_id": this_pack' in rej
    assert '"status": "unopened", "pack_id": this_pack, "source": source' in rej and '"last_attempt"' in rej
    assert rej.index("await db.commit()") < rej.index('"status": "unopened"')


def test_a_ban_withdraws_the_binder_and_the_announcements():
    src = _main_code()
    head = '"UPDATE players SET pc_collection_public = false, pc_announce = false, "'
    tail = '"pc_settings_revision = pc_settings_revision + 1 WHERE steam_id = :sid"'
    assert src.count(head) == 1 and src.count(tail) == 1
    start = src.index("async def _apply_ban_core(")
    ban = src[start:src.index("\nasync def ", start + 10)]
    # under the exclusive identity lock, right after the session purge and
    # BEFORE the already_banned early return (c5 F: a repeat ban withdraws
    # what a ban predating the feature never touched); the revision advances
    # so a settings compare-and-set read before the ban is refused as stale
    assert ban.index("pg_advisory_xact_lock(hashtext(") < ban.index("DELETE FROM steam_sessions") \
        < ban.index(head) < ban.index(tail) < ban.index('"already_banned"')
    assert ban.index('"already_banned"') < ban.index('"INSERT INTO player_bans (')
    # the Discord daily path has no session to purge: it refuses an active ban itself (c5)
    daily = inspect.getsource(main._pc_claim_daily)
    assert daily.index("SELECT deleted_at FROM players WHERE id = CAST(:pid AS uuid)") \
        < daily.index("_is_banned(db, steam_id)") < daily.index("FOR NO KEY UPDATE")
    assert 'status_code=403, detail={"error": "banned"}' in daily
    # bans that predate the columns get the same state from the migration
    mig = (Path(__file__).resolve().parents[1] / "sql" / "308_player_cards.sql").read_text(encoding="utf-8")
    assert ("UPDATE players p SET pc_collection_public = false, pc_announce = false\n"
            "  FROM player_bans b WHERE b.steam_id = p.steam_id AND b.unbanned_at IS NULL;") in mig


def test_an_earned_packs_series_must_still_stand_at_open():
    # c5 B: a plain read (no lock, no new lock-order edge) before the claim;
    # an invalidated or missing series voids the pack and answers 410 voided
    src = inspect.getsource(main._pc_open_for)
    claim = src.index("UPDATE pc_packs SET status = 'opening'")
    guard = src.index("_PC_SERIES_STANDING_SQL.items()")
    assert guard < claim
    body = src[guard:claim]
    assert "SET status = 'voided', voided_at = now()" in body and '"error": "voided"' in body
    assert "status_code=410" in body and "await db.commit()" in body
    assert 'held["source"] == "earned"' in src[:guard]
    assert set(main._PC_SERIES_STANDING_SQL) == {"1v1", "team", "ovt", "ffa"}
    for mode, sql in main._PC_SERIES_STANDING_SQL.items():
        assert sql.startswith("SELECT invalidated_at FROM ") and "FOR " not in sql, mode
        assert sql.split(" FROM ")[1].split(" ")[0] == main._PC_RECONCILE_LOCK_SQL[mode].split(" FROM ")[1].split(" ")[0]


def test_the_pending_drain_page_is_one_contract():
    # c5/c6 F: the api names its page size, and a page is the first N unposted
    # events plus every other unposted event of the same prints (the bot side
    # and the SQL shape are pinned in test_player_cards_bot)
    assert main._PC_EVENTS_PAGE == 20
    assert f"LIMIT {main._PC_EVENTS_PAGE}" in " ".join(main._PC_EVENTS_PENDING_SQL.split())
    assert '"page_size": _PC_EVENTS_PAGE' in inspect.getsource(main.internal_pc_events_pending)


def test_the_shard_balance_is_answered_to_its_owner_only():
    src = inspect.getsource(main.internal_pc_collection)
    assert 'is_owner = viewer_discord_id is not None and str(viewer_discord_id) == str(owner.discord_id)' in src
    body = src[src.index("answer = {"):]
    assert body.index("if is_owner:") < body.index('answer["shards"]')
    assert "shards" not in src[src.index("answer = {"):src.index("if is_owner:")]


def test_the_void_predicates_have_their_index():
    mig = (Path(__file__).resolve().parents[1] / "sql" / "308_player_cards.sql").read_text(encoding="utf-8")
    assert ("CREATE INDEX IF NOT EXISTS pc_packs_earned_unopened_ref ON pc_packs (reference_id) "
            "WHERE source = 'earned' AND status = 'unopened';") in mig


def test_snapshot_board_rank_mirrors_the_live_leaderboard():
    sql = main._PC_SNAPSHOT_SELECT_SQL
    board_series = sql[sql.index("board_series AS ("):sql.index("board AS (")]
    # REVERSALS 5: a void series puts nobody on the board, so none on a card's either
    assert board_series.count("rs.status = 'completed' AND rs.invalidated_at IS NULL") == 2
    board = sql[sql.index("board AS ("):sql.index("SELECT pool.player_id")]
    assert "ROW_NUMBER() OVER (ORDER BY gr.rating DESC, p.id) AS board_rank" in board
    assert "LEFT JOIN board_series se ON se.player_id = p.id" in board
    # the card's own record leaves a voided series out as well
    series = sql[sql.index("series AS ("):sql.index("legacy AS (")]
    assert series.count("rs.invalidated_at IS NULL") == 2
    live = inspect.getsource(main.get_leaderboard)
    assert "ROW_NUMBER() OVER (ORDER BY gr.rating DESC, p.id) AS rank" in live
    assert live.count("ORDER BY gr.rating DESC, p.id") == 2


def test_titles_and_rank_names_resolve_against_the_rounded_rating():
    assert main._pc_board_rating(1979.6) == 1980.0 and main._pc_board_rating(1978.5) == 1979.0
    assert main._pc_board_rating(1500.4) == 1500.0 and main._pc_board_rating(None) is None
    snap = inspect.getsource(main._pc_take_snapshot)
    assert "_pc_board_rating(rating)," in snap
    # pinned per FUNCTION, never file-wide (#279): the tier helper, the bot's /card answer, and the preview
    # read (both preview routes draw through it since dance cards B13) drawing through the helper rather
    # than its own expression
    assert inspect.getsource(main._pc_rank_name).count("_rank_name_for(_pc_board_rating(rating))") == 1
    assert inspect.getsource(main.internal_pc_card).count("_rank_name_for(_pc_board_rating(rating))") == 1
    for fn in (main.internal_pc_face_preview, main.pc_face_preview, main._pc_preview_face,
               main.internal_pc_motion_preview):
        route = inspect.getsource(fn)
        assert "_pc_rank_name(" not in route and "_rank_name_for(" not in route, fn.__name__
    preview = inspect.getsource(main._pc_preview_read)   # the read every preview draws from
    assert "rank_name = _pc_rank_name(rating)" in preview and "_rank_name_for(" not in preview
    assert 'subtitle = _pc_shop_title(member["title"], rank_name)' in preview and '"subtitle": subtitle' in preview
