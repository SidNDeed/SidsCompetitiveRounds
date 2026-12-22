"""Combat evidence, the second wire amendment A2 (lane HD, HEALTH-AT-DEATH-1;
ORDER-HD-E1 and the rulings on its H0): the server half.

A record whose caps carry the health bit (64) beside the first amendment's bit
(32) has death rows (bd_s, bd_o) with four more fields after the first
amendment's fifteen: hp and hp_max (this seat's count of the dying player's
health and maximum health, centi, all of int32, the lowest value the no-value
mark), sent_here (0 or 1) and kind (0 the game's death, 1 a death with a revive
left). The server checks them and stores them as sent; nothing it derives moves
on them.

Most records here are SYNTHETIC (the server's own table, bounds and refusals).
The client-made records (the client lane's 1f0f79bb, seven scenario records
under A2) are carried in fixtures/combat_evidence_a2, each pinned by sha256,
and checked in the last section.
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)

import combat_evidence as ce  # noqa: E402
import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_guard as guard  # noqa: E402
import review_measures as rm  # noqa: E402

INT32 = (-2147483648, 2147483647)
HEALTH_NAMES = ("hp", "hp_max", "sent_here", "kind")
# Report 472's case in centi: the victim's own count 9197.65 of 9750, and the
# other seat's count below zero, that seat's own damage call having sent it.
VICTIM_OWN = (919765, 975000, 0, 0)
SENDER_SEEN = (-5000, 975000, 1, 0)


def _a2(rec, *extras):
    """`rec`, an amended record, as a second-amendment record (in place,
    returned): the health bit, and each death row given its four fields, the
    i-th row of each death list extras[i] (the last one for every later row)."""
    rec["caps"] |= cm.CAPS_HEALTH
    for key in cm.DEATH_LISTS:
        rec[key] = [list(r) + list(extras[min(i, len(extras) - 1)]) for i, r in enumerate(rec[key])]
    return rec


def _pair(health=True):
    """The addendum pair (seat A dies at the boundary, seat B sees it), both
    amended, and with `health` both of the second amendment."""
    v, s = fx.r_sections_pair()
    fx.amend(v)
    fx.amend(s)
    if health:
        _a2(v, VICTIM_OWN)
        _a2(s, SENDER_SEEN)
    return v, s


def _refused(rec):
    with pytest.raises(cm.Refusal) as e:
        cm.check_record(rec)
    return e.value.field


# -- the table -------------------------------------------------------------------------

def test_a2_the_table_is_pinned_and_the_earlier_pins_are_unchanged():
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE")] == (
        "cf51bb58df95b57e062ad4dcbfc90c6d34b57469d58012e85108c308561b295f")
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE_A1")] == (
        "d303b52f7c482bce35db16627a29380a364bb8acfe0230c358b594ffc007c412")
    assert ("combat_measures", "COMBAT_WIRE_A2") in guard.PINNED_SHA


def test_a2_its_fields_follow_the_first_amendment_and_move_no_index():
    assert cm.CAPS_HEALTH == 64 and cm.WA2["caps_hi"] == 127
    claimed = [v for v in cm.W["caps"].values()] + [v for v in cm.WA["caps"].values()]
    assert not any(cm.CAPS_HEALTH & c for c in claimed)
    assert cm.WA2["caps_hi"] == cm.WA["caps_hi"] | cm.CAPS_HEALTH
    assert set(cm.A2_FIELDS) == set(cm.DEATH_LISTS)
    for key in cm.DEATH_LISTS:
        f = cm.A2_FIELDS[key]
        assert len(f) == len(cm.AMENDED_FIELDS[key]) + 4 == 39, key
        assert f[:35] == cm.AMENDED_FIELDS[key], key
        assert tuple(x[0] for x in f[35:]) == HEALTH_NAMES, key
        assert all(cm.IX_A2[key][n] == i for n, i in cm.IX_A1[key].items()), key
        bounds = {x[0]: x[1:] for x in f[35:]}
        assert bounds["hp"] == bounds["hp_max"] == INT32, key
        assert bounds["sent_here"] == bounds["kind"] == (0, 1), key
    assert cm.HEALTH_NONE == INT32[0]
    assert cm.HEALTH_KIND == {"die": 0, "phoenix": 1}


# -- acceptance, bounds and refusals -------------------------------------------------------

def test_a2_rows_at_each_bound_are_accepted_and_one_past_each_bound_is_refused():
    v, _s = _pair()
    cm.check_record(v)                                              # control
    ix = cm.IX_A2["bd_s"]
    at = {"hp": INT32, "hp_max": INT32, "sent_here": (0, 1), "kind": (0, 1)}
    n = 0
    for name, (lo, hi) in at.items():
        for value, ok in ((lo, True), (hi, True), (lo - 1, False), (hi + 1, False)):
            m = fx.clone(v)
            m["bd_s"][0][ix[name]] = value
            if ok:
                cm.check_record(m)
            else:
                assert _refused(m) == "bd_s", (name, value)
            n += 1
    m = fx.clone(v)
    m["bd_s"][0][ix["hp"]] = cm.HEALTH_NONE                         # the no-value mark itself
    m["bd_s"][0][ix["hp_max"]] = cm.HEALTH_NONE
    cm.check_record(m)
    assert n == 16
    print("\nPROOF SIZE a2 bounds: %d values at and past the four bounds" % n)


def test_a2_mutant_a_row_of_the_wrong_width_is_refused():
    v, _s = _pair()
    for key in cm.DEATH_LISTS:
        rec = v if key == "bd_s" else _pair()[1]
        short = fx.clone(rec)
        short[key] = [r[:-1] for r in short[key]]                   # one field missing
        assert _refused(short) == key
        long_ = fx.clone(rec)
        long_[key] = [r + [0] for r in long_[key]]                  # one field more
        assert _refused(long_) == key
        a1_rows = fx.clone(rec)
        a1_rows[key] = [r[:35] for r in a1_rows[key]]               # the bit, but A1's rows
        assert _refused(a1_rows) == key


def test_a2_the_rows_need_the_bit_and_the_bit_needs_the_first_amendment():
    v, _s = _pair()
    no_bit = fx.clone(v)
    no_bit["caps"] &= ~cm.CAPS_HEALTH                               # A2's rows, A1's caps
    assert _refused(no_bit) == "bd_s"
    alone = fx.empty_record()
    alone["caps"] |= cm.CAPS_HEALTH                                 # the health bit alone
    assert _refused(alone) == "caps"
    cm.check_record(fx.empty_record())                              # control
    over = fx.clone(v)
    over["caps"] = cm.WA2["caps_hi"]
    cm.check_record(over)                                           # every bit: accepted
    over["caps"] = (cm.WA2["caps_hi"] + 1) | cm.CAPS_AMEND | cm.CAPS_HEALTH  # past the bound, both bits kept
    assert _refused(over) == "caps"


def test_a2_a_server_without_the_amendment_refuses_the_record_at_caps(monkeypatch):
    """What a server older than A2 answers (H1's rollback line): its caps bound
    under the first amendment is 63, so a record with the health bit is
    refused as `caps`, a 422 at the route."""
    v, _s = _pair()
    cm.check_record(v)                                              # control
    monkeypatch.setattr(cm, "CAPS_HEALTH", 0)                       # the health bit unknown
    assert _refused(fx.clone(v)) == "caps"
    env = ce.parse_envelope(fx.envelope(v))
    with pytest.raises(ce.EvidenceRefused) as e:
        ce.parse_record(env)
    assert (e.value.status, e.value.field) == (422, "caps")


def test_a2_the_earlier_forms_are_accepted_as_before():
    v1, s1 = _pair(health=False)                                    # A1 records, no health bit
    cm.check_record(v1)
    cm.check_record(s1)
    assert not cm.health_rows(v1) and all(len(r) == 35 for r in v1["bd_s"])
    legacy = fx.empty_record()
    cm.check_record(legacy)
    assert not cm.amended(legacy) and not cm.health_rows(legacy)
    for name in fx.A1_FIXTURES:
        with open(os.path.join(fx.A1_FIXTURE_DIR, name), "rb") as f:
            raw = f.read()
        rec = json.loads(raw.decode("ascii"))
        cm.check_record(rec)
        assert not cm.health_rows(rec), name
        assert cm.budget_record(json.loads(raw)).encode("ascii") == raw, name


def test_a2_a_float_or_a_non_finite_value_never_reaches_the_check():
    v, _s = _pair()
    text = cm.budget_record(v)
    ix = cm.IX_A2["bd_s"]
    good = json.loads(text)
    assert good["bd_s"][0][ix["hp"]] == VICTIM_OWN[0]
    for bad in ("919765.0", "NaN", "Infinity"):
        row = list(good["bd_s"][0])
        row[ix["hp"]] = "@@"
        t = cm.dumps(dict(good, bd_s=[row] + good["bd_s"][1:])).replace('"@@"', bad)
        env = ce.parse_envelope(fx.envelope(v, text=t))
        with pytest.raises(ce.EvidenceRefused) as e:
            ce.parse_record(env)
        assert e.value.status == 422, bad


# -- T2: the wire round-trips; T3: stored as sent -------------------------------------------

class _Rows:
    """The answer of one statement on _MemStore."""

    def __init__(self, rows=(), scalar=None):
        self._rows, self._scalar = list(rows), scalar

    def mappings(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._scalar


def _split_top(s):
    """s split at its top-level commas (outside parentheses and quoted literals)."""
    out, depth, quoted, cur = [], 0, False, ""
    for ch in s:
        if ch == "'":
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
        if ch == "," and depth == 0 and not quoted:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    out.append(cur.strip())
    return out


def _sql_value(expr, params):
    """The value one VALUES expression writes, as PostgreSQL stores it: a bind
    parameter, a quoted literal, an integer, or a CAST of one (jsonb is parsed,
    as a jsonb column holds the JSON value). Any other expression is refused, so
    a statement this store cannot read can never pass for a faithful one."""
    m = re.fullmatch(r"CAST\((.*) AS (\w+)\)", expr, re.S)
    if m:
        v, typ = _sql_value(m.group(1).strip(), params), m.group(2).lower()
        if typ == "jsonb":
            return json.loads(v)
        if typ in ("smallint", "int", "integer", "bigint"):
            return int(v)
        if typ == "text":
            return str(v)
        raise AssertionError("cast to %s not modelled" % typ)
    m = re.fullmatch(r":(\w+)", expr)
    if m:
        return params[m.group(1)]
    m = re.fullmatch(r"'((?:[^']|'')*)'", expr, re.S)
    if m:
        return m.group(1).replace("''", "'")
    if re.fullmatch(r"-?\d+", expr):
        return int(expr)
    raise AssertionError("expression not modelled: %r" % expr)


class _MemStore:
    """An in-memory combat_evidence table that persists what each INSERT writes
    (lane HD3): the statement text is read, column by column, so the stored row
    is what the SQL puts there, not what was bound. The store's other statements
    (its lock, the prior-row lookup, the hourly count) read the stored rows."""

    def __init__(self):
        self.rows = []
        self.commits = 0

    async def execute(self, stmt, params=None):
        s, p = " ".join(str(stmt).split()), dict(params or {})
        if s.startswith("SELECT pg_advisory_xact_lock("):
            return _Rows()
        if s.startswith("SELECT id, attach_key, other_player_id, payload_sha256 FROM combat_evidence WHERE "
                        "stable_game_key = :k AND seat_player_id = :s"):
            return _Rows([r for r in self.rows if r["stable_game_key"] == p["k"] and r["seat_player_id"] == p["s"]])
        if s.startswith("SELECT count(*) FROM combat_evidence WHERE seat_player_id = :s"):
            return _Rows(scalar=sum(1 for r in self.rows if r["seat_player_id"] == p["s"]))
        m = re.fullmatch(r"INSERT INTO combat_evidence \(([^)]*)\) VALUES \((.*)\)", s, re.S)
        if m:
            cols = [c.strip() for c in m.group(1).split(",")]
            vals = _split_top(m.group(2))
            assert len(cols) == len(vals), (cols, vals)
            row = {c: _sql_value(v, p) for c, v in zip(cols, vals)}
            row["id"] = len(self.rows) + 1
            self.rows.append(row)
            return _Rows()
        raise AssertionError("statement not modelled: %s" % s[:120])

    async def commit(self):
        self.commits += 1


def _canon(v):
    """One canonical JSON text of a value: keys sorted, no spaces. Distinct JSON types
    give distinct texts (true and 1, 1 and 1.0, "1" and 1), unlike Python's ==."""
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _stored(env, rec, store=None):
    """The row the route's store persists for (env, rec), read back from the table."""
    db = _MemStore()
    answer = asyncio.run((store or ce.store_record)(db, env, rec, 11, 22, "1.41.0"))
    assert answer == {"status": "recorded"} and len(db.rows) == 1 and db.commits == 1, (answer, len(db.rows), db.commits)
    return db.rows[0]


def _stored_as_sent(rec, parse, text=None, store=None):
    """Whether the record the route stores is the record as sent, read from the
    STORED row (lane HD3: the row _MemStore persists from the INSERT's own text,
    not the bound parameters): the stored payload is the sent record's JSON value
    and the parse's; the stored digest and length are the sent bytes'; the consts
    column is the record's."""
    sent = cm.budget_record(rec) if text is None else text          # the text fx.envelope sends by default
    env = ce.parse_envelope(fx.envelope(rec, text=sent))
    got = parse(env)
    row = _stored(env, got, store)
    raw = sent.encode("ascii")
    # lane HD4: compared type-strict, through one canonical JSON text: JSON true is not 1, as jsonb holds them
    return (_canon(got) == _canon(json.loads(sent)) and env["record_bytes"] == raw
            and _canon(row["payload"]) == _canon(json.loads(sent)) and _canon(row["payload"]) == _canon(got)
            and row["payload_sha256"] == hashlib.sha256(raw).hexdigest() and row["payload_bytes"] == len(raw)
            and row["consts_version"] == rec["consts"])


def test_a2_t2_t3_old_and_new_records_round_trip_and_are_stored_as_sent():
    for health in (False, True):
        v, s = _pair(health=health)
        for rec in (v, s):
            text = cm.budget_record(rec)
            back = json.loads(text)
            cm.check_record(back)
            assert back == json.loads(cm.dumps(rec)) and cm.budget_record(back) == text, health
            assert _stored_as_sent(rec, ce.parse_record), health
    v, s = _pair()
    ix = cm.IX_A2
    assert tuple(v["bd_s"][0][ix["bd_s"]["hp"]:]) == VICTIM_OWN
    assert tuple(s["bd_o"][0][ix["bd_o"]["hp"]:]) == SENDER_SEEN


def test_a2_mutant_t3_values_dropped_at_the_parse_are_seen():
    v, _s = _pair()

    def dropping(env):
        rec = ce.parse_record(env)
        for key in cm.DEATH_LISTS:
            rec[key] = [r[:35] for r in rec[key]]
        return rec

    assert _stored_as_sent(v, ce.parse_record)                      # control
    assert not _stored_as_sent(v, dropping)


async def _store_empty(db, env, rec, *rest):
    """A store that writes `{}` where the sent record belongs (lane HD2's mutant)."""
    return await ce.store_record(db, dict(env, record_text="{}"), rec, *rest)


async def _store_sql_empty(db, env, rec, *rest):
    """Lane HD3's mutant: the route's own store, its INSERT writing `{}` as the
    payload while it still binds the sent text as :p (the SQL, not the parameters)."""
    real = ce.text

    def text_empty(sql):
        return real(sql.replace("CAST(:p AS jsonb)", "CAST('{}' AS jsonb)"))

    ce.text = text_empty
    try:
        return await ce.store_record(db, env, rec, *rest)
    finally:
        ce.text = real


async def _store_empty_a2_only(db, env, rec, *rest):
    """`{}` written only for a record with A2 rows (the payload still bound)."""
    if not cm.health_rows(rec):
        return await ce.store_record(db, env, rec, *rest)
    return await _store_sql_empty(db, env, rec, *rest)


async def _store_sent_here_as_bool(db, env, rec, *rest):
    """Lane HD4's mutant: every death row's sent_here stored as a JSON boolean (true for
    1, false for 0), the digest and length still the sent bytes'."""
    stored = json.loads(env["record_text"])
    for key in cm.DEATH_LISTS:
        for r in stored.get(key, []):
            if len(r) == 39:
                r[37] = bool(r[37])
    return await ce.store_record(db, dict(env, record_text=json.dumps(stored)), rec, *rest)


@pytest.mark.parametrize("store", [_store_empty, _store_sql_empty, _store_empty_a2_only, _store_sent_here_as_bool],
                         ids=["empty", "sql_empty", "sql_empty_a2_only", "sent_here_as_bool"])
def test_a2_mutant_t3_a_store_that_writes_other_text_is_seen(store):
    """Lanes HD2, HD3: a store writing `{}` (through its parameters, or through its
    SQL with the parameters untouched) turns the stored-as-sent check red, for the
    synthetic pair and every client record. (A reserialization of the same value
    is not a mutant: the jsonb column holds the JSON value, not its bytes; the
    bytes are held by the stored digest and length.)"""
    v, _s = _pair()
    assert _stored_as_sent(v, ce.parse_record)                      # control
    assert not _stored_as_sent(v, ce.parse_record, store=store)
    for name in sorted(A2_PINS):
        raw, rec = _a2_fixture(name)
        assert _stored_as_sent(rec, ce.parse_record, text=raw.decode("ascii")), name
        assert not _stored_as_sent(rec, ce.parse_record, text=raw.decode("ascii"), store=store), name


def test_a2_mutant_t3_value_equality_misses_a_boolean_sent_here():
    """Lane HD4's red case: under the boolean sent_here mutant the stored row equals the
    sent record by Python's == (true == 1), and only the type-strict text tells them apart."""
    v, _s = _pair()
    sent = cm.budget_record(v)
    env = ce.parse_envelope(fx.envelope(v, text=sent))
    got = ce.parse_record(env)
    row = _stored(env, got, _store_sent_here_as_bool)
    assert row["payload"] == json.loads(sent)                       # value equality: green
    assert _canon(row["payload"]) != _canon(json.loads(sent))       # type-strict: red


def test_a2_mutant_t3_the_parameter_reading_check_misses_the_sql_mutant():
    """Lane HD3's red case: the HD2 check (the INSERT's bound parameters) stays
    green under the SQL `{}` mutant; the stored-row check above is what sees it."""
    v, _s = _pair()
    sent = cm.budget_record(v)
    env = ce.parse_envelope(fx.envelope(v, text=sent))
    got = ce.parse_record(env)
    seen = []

    class Recording(_MemStore):
        async def execute(self, stmt, params=None):
            seen.append((" ".join(str(stmt).split()), dict(params or {})))
            return await super().execute(stmt, params)

    db = Recording()
    asyncio.run(_store_sql_empty(db, env, got, 11, 22, "1.41.0"))
    bound = [p for s, p in seen if s.startswith("INSERT INTO combat_evidence ")][0]
    assert bound["p"] == sent                                       # the parameters look faithful
    assert db.rows[0]["payload"] == {}                              # the stored row is not


# -- T4: nothing moves ----------------------------------------------------------------

def _answers(records):
    """Every answer a reader of the death rows gives for one game: the pair
    view (with each record row's caps value set aside, the one field that
    names the amendment, and its measure rec.caps beside it), every other
    registered combat measure over every subject, and the contributions."""
    view = cm.pair_view(records)
    caps = [r.pop("caps") for r in view["record"]]
    subs = cm.combat_subjects(cm.pair_view(records))
    measures = {}
    for name, e in sorted(rm.REGISTRY.items()):
        if getattr(e, "kind", None) != "measure" or e.subject not in subs:
            continue
        measures[name] = [repr(e.impl[0](ctx, None)) for ctx in subs[e.subject]]
    caps += [int(m) for m in measures.pop("rec.caps")]             # the same field, as a measure
    return {"view": json.dumps(view, sort_keys=True, default=repr),
            "measures": measures,
            "contrib": json.dumps(cm.contributions(records), sort_keys=True, default=repr)}, caps


# The caps the pair's records carry, written out: without the values 63 (push 1,
# vchg 2, chain 4, death 8, rx 16, the first amendment 32), with them 127 (and
# the health bit 64). Every record row of the view and every rec.caps answer
# must be exactly this; the set-aside field is compared, not dropped (lane HD2).
CAPS_WITHOUT, CAPS_WITH = 63, 127


def _t4_faults():
    """Every way the with-values game's answers differ from the without-values
    game's, beyond the caps field (which must read CAPS_WITH against CAPS_WITHOUT
    in every place it is answered): an empty list is the test's pass."""
    with_v, with_s = _pair(health=True)
    without_v, without_s = _pair(health=False)
    got, caps_with = _answers(fx.records(with_v, with_s))
    want, caps_without = _answers(fx.records(without_v, without_s))
    faults = [k for k in ("view", "measures", "contrib") if got[k] != want[k]]
    n = len(caps_without)
    if n < 4 or len(caps_with) != n:                               # two view rows and two rec.caps answers at least
        faults.append("caps answered %d and %d times" % (len(caps_with), n))
    if caps_with != [CAPS_WITH] * n:
        faults.append("caps with the values %s (want %d each)" % (caps_with, CAPS_WITH))
    if caps_without != [CAPS_WITHOUT] * n:
        faults.append("caps without the values %s (want %d each)" % (caps_without, CAPS_WITHOUT))
    return faults, got


def test_a2_t4_the_same_game_with_and_without_the_values_gives_equal_answers():
    faults, got = _t4_faults()
    assert not faults, faults
    deaths = [m for m in got["measures"] if m.startswith("death.")]
    assert deaths and all(got["measures"][m] for m in deaths)       # the death measures ran
    print("\nPROOF SIZE a2 t4: %d measures equal, %d of them on deaths; caps %d against %d in every answer"
          % (len(got["measures"]), len(deaths), CAPS_WITH, CAPS_WITHOUT))


@pytest.mark.parametrize("answer", ["a2_reads_63", "a2_reads_255", "a1_reads_127"])
def test_a2_mutant_t4_a_changed_caps_answer_is_seen(monkeypatch, answer):
    """Lane HD2: the rec.caps measure answering a different caps (the health bit
    dropped, a bit past caps_hi added, the health bit claimed without the values)
    turns T4 red; the record rows' caps field alone is not what carries it."""
    e = rm.REGISTRY["rec.caps"]
    real = e.impl[0]

    def changed(ctx, arg):
        v = int(real(ctx, arg))
        if answer == "a2_reads_63" and v == CAPS_WITH:
            return CAPS_WITHOUT
        if answer == "a2_reads_255" and v == CAPS_WITH:
            return 255
        if answer == "a1_reads_127" and v == CAPS_WITHOUT:
            return CAPS_WITH
        return v

    assert not _t4_faults()[0]                                       # control: the real measure
    monkeypatch.setattr(e, "impl", (changed,) + tuple(e.impl[1:]))
    faults, _got = _t4_faults()
    assert any(f.startswith("caps with") or f.startswith("caps without") for f in faults), faults


def test_a2_mutant_t4_a_reader_that_reads_the_values_is_seen(monkeypatch):
    with_v, with_s = _pair(health=True)
    without_v, without_s = _pair(health=False)
    want, _c = _answers(fx.records(without_v, without_s))
    spec = dict(cm.SPEC)
    s = spec["bd_s"]
    monkeypatch.setitem(cm.SPEC, "bd_s", (s[0], s[1], s[2], cm.A2_FIELDS["bd_s"]))
    got, _c = _answers(fx.records(with_v, with_s))                  # deaths() names every field
    assert got["view"] != want["view"]


# -- size ------------------------------------------------------------------------------

def test_a2_the_byte_proof_moves_by_the_caps_digit_only():
    a1 = cm.byte_proof(True, False)
    a2 = cm.byte_proof(True, True)
    assert a2["never_trimmed_max"] == a1["never_trimmed_max"] + 1
    assert {k: v for k, v in a2.items() if k not in ("never_trimmed_max", "protected_floor")} == \
        {k: v for k, v in a1.items() if k not in ("never_trimmed_max", "protected_floor")}
    assert a2["protected_floor"] >= 1
    widest = cm.max_width_record(True, True)
    cm.check_record(widest)
    assert cm.health_rows(widest) and cm.budget_record(widest) == cm.dumps(widest)
    row = [str(x) for x in (INT32[0], INT32[0], 1, 1)]
    added = len("," + ",".join(row))
    assert added == 28
    print("\nPROOF SIZE a2 size: never-trimmed %d -> %d bytes; at most %d bytes added per death row, "
          "%d per record (two lists of %d rows)" % (a1["never_trimmed_max"], a2["never_trimmed_max"],
                                                     added, added * 2 * cm.SPEC["bd_s"][1],
                                                     cm.SPEC["bd_s"][1]))


# -- the client-made A2 records (1f0f79bb), pinned by sha256 -------------------------------

# Written here as well as in the fixtures module, so that a change to either is seen.
A2_PINS = {
    "seat1.rec.txt": "df98b608cfa2c67aebd4cede9fe6d8eed352024e23c6a5482da1f82e4494e636",
    "seat2.rec.txt": "36bc44fad37a251995a9a01562db0d445aaa5a5f0bfd7682cf37c28e988cfab2",
    "norx.seat1.rec.txt": "89779d15e2445eb31ef7eb53ca1edc245174dac270e0c0b46cecc3a7e99095e7",
    "m6over.seat1.rec.txt": "c692aab0cdd3587c8b011f6ba7c574378a032fc04ad7886774f8d2d1dd63d627",
    "m9ring.seat1.rec.txt": "a7d8e5d1693a37b118747178c89811bebfad26f867593f693cf9882742c5eb08",
    "m9gone.seat1.rec.txt": "5e81b356aa0204790dc830ca6ce275ca28dda2061b819b144b6e020739a5339d",
    "hd.seat1.rec.txt": "a7a0595ba1c5dee01248c2414c1022a81154beef281b20ee2f62c387129d4d01",
}
HD_REC = "hd.seat1.rec.txt"
# The hd record's health fields (hp, hp_max, sent_here, kind: positions 35 to
# 38 of a 39-field death row), row by row, as the client's scenario wrote
# them: hp and hp_max at +-2147483600 and at the no-value mark -2147483648,
# sent_here and kind at 0 and at 1.
HD_HEALTH = {
    "bd_s": [(-2147483600, 2147483600, 1, 0), (-2147483648, -2147483648, 0, 1),
             (10000, 10000, 0, 0), (-38, 0, 0, 1)],
    "bd_o": [(2147483600, -2147483600, 0, 1), (-2147483648, -2147483648, 0, 0),
             (-2147483648, 12, 1, 1)],
}
# One past each bound: (field, position in the row, value).
HD_PAST = (("hp", 35, 2147483648), ("hp", 35, -2147483649),
           ("hp_max", 36, 2147483648), ("hp_max", 36, -2147483649),
           ("sent_here", 37, 2), ("sent_here", 37, -1),
           ("kind", 38, 2), ("kind", 38, -1))


def _a2_pin_faults(folder, pins):
    """The faults of a folder of carried records against `pins`: each record
    whose bytes' sha256 is not its pin, each *.rec.txt the folder holds beyond
    the pins, and each pinned name the folder lacks."""
    names = sorted(n for n in os.listdir(folder) if n.endswith(".rec.txt"))
    faults = []
    for name in names:
        if name not in pins:
            faults.append(("extra", name))
            continue
        with open(os.path.join(folder, name), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != pins[name]:
                faults.append(("sha", name))
    faults += [("missing", name) for name in sorted(pins) if name not in names]
    return faults


def _a2_fixture(name):
    """A carried client A2 record: its bytes (sha256 = the pin written above)
    and its value."""
    with open(os.path.join(fx.A2_FIXTURE_DIR, name), "rb") as f:
        raw = f.read()
    assert hashlib.sha256(raw).hexdigest() == A2_PINS[name], name
    return raw, json.loads(raw.decode("ascii"))


def test_a2_client_records_are_pinned_and_the_folder_holds_exactly_the_pins():
    assert fx.A2_CLIENT_SHA256 == A2_PINS and len(A2_PINS) == 7
    assert fx.A2_HD_FIXTURE == HD_REC
    assert _a2_pin_faults(fx.A2_FIXTURE_DIR, fx.A2_CLIENT_SHA256) == []
    names = sorted(n for n in os.listdir(fx.A2_FIXTURE_DIR) if n.endswith(".rec.txt"))
    assert names == sorted(A2_PINS)


def test_a2_client_pin_control_one_changed_byte_an_extra_or_a_missing_record_is_seen(tmp_path):
    for name in A2_PINS:
        shutil.copyfile(os.path.join(fx.A2_FIXTURE_DIR, name), str(tmp_path / name))
    assert _a2_pin_faults(str(tmp_path), A2_PINS) == []            # baseline: the copies pass
    n = 0
    for name in sorted(A2_PINS):
        p = tmp_path / name
        raw = p.read_bytes()
        p.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))              # one byte changed
        assert _a2_pin_faults(str(tmp_path), A2_PINS) == [("sha", name)], name
        p.write_bytes(raw)
        assert _a2_pin_faults(str(tmp_path), A2_PINS) == [], name
        n += 1
    assert n == 7
    (tmp_path / "extra.rec.txt").write_bytes(b"{}")
    assert _a2_pin_faults(str(tmp_path), A2_PINS) == [("extra", "extra.rec.txt")]
    (tmp_path / "extra.rec.txt").unlink()
    (tmp_path / HD_REC).unlink()
    assert _a2_pin_faults(str(tmp_path), A2_PINS) == [("missing", HD_REC)]


def test_a2_the_client_records_pass_the_check_under_the_second_amendment():
    n = 0
    for name in sorted(A2_PINS):
        raw, rec = _a2_fixture(name)
        assert rec["caps"] & 96 == 96, name                         # both amendment bits
        assert cm.health_rows(rec), name
        cm.check_record(rec)
        for key in ("bd_s", "bd_o"):
            assert all(len(r) == 39 for r in rec[key]), (name, key)
        assert raw == cm.dumps(rec).encode("ascii"), name           # under the bound, untrimmed
        assert cm.budget_record(json.loads(raw)).encode("ascii") == raw, name
        assert cm.section_faults(rec) == [], name
        env = ce.parse_envelope(fx.envelope(rec, text=raw.decode("ascii")))
        assert ce.parse_record(env) == rec, name                    # the route's parse accepts it
        assert _stored_as_sent(rec, ce.parse_record, text=raw.decode("ascii")), name   # and its stored row is the sent record
        n += 1
    assert n == 7
    print("\nPROOF SIZE a2 client records: %d records (1f0f79bb, sha256-pinned) accepted under A2" % n)


def test_a2_the_hd_record_reaches_each_bound_a_float_count_gives():
    _raw, rec = _a2_fixture(HD_REC)
    cm.check_record(rec)
    for key, want in HD_HEALTH.items():
        assert cm.IX_A2[key]["hp"] == 35, key
        assert [tuple(r[35:]) for r in rec[key]] == want, key
    rows = rec["bd_s"] + rec["bd_o"]
    hp = {v for r in rows for v in r[35:37]}
    assert {2147483600, -2147483600, -2147483648} <= hp
    assert {r[37] for r in rows} == {0, 1}
    assert {r[38] for r in rows} == {0, 1}
    assert len(rows) == 7


def test_a2_one_past_each_bound_in_a_client_row_is_refused_before_the_next_step(monkeypatch):
    _raw, rec = _a2_fixture(HD_REC)
    fields_seen, amended_steps = [], []
    real_field, real_amended = cm.check_field, cm.check_amended_field

    def spy_field(key, v, *a, **k):
        fields_seen.append(key)
        return real_field(key, v, *a, **k)

    def spy_amended(key, v):
        amended_steps.append(key)
        return real_amended(key, v)

    monkeypatch.setattr(cm, "check_field", spy_field)
    monkeypatch.setattr(cm, "check_amended_field", spy_amended)
    cm.check_record(rec)                                            # control: every step reached
    assert fields_seen[-2:] == ["bd_o", "omit"]
    assert amended_steps == ["drop", "a1_tot", "cost_a1"]
    n = 0
    for key in ("bd_s", "bd_o"):
        for name, i, value in HD_PAST:
            at = fx.clone(rec)
            at[key][0][i] = value - 1 if value > 0 else value + 1    # at the bound: accepted
            cm.check_record(at)
            past = fx.clone(rec)
            past[key][0][i] = value
            env = ce.parse_envelope(fx.envelope(past, text=cm.dumps(past)))
            del fields_seen[:], amended_steps[:]
            with pytest.raises(ce.EvidenceRefused) as e:
                ce.parse_record(env)
            assert (e.value.status, e.value.field) == (422, key), (key, name, value)
            assert fields_seen[-1] == key, (key, name, value)       # refused at its own list
            assert amended_steps == [], (key, name, value)          # the next steps never ran
            n += 1
    assert n == 16
    print("\nPROOF SIZE a2 client bounds: %d values one past the four bounds refused in client rows" % n)
