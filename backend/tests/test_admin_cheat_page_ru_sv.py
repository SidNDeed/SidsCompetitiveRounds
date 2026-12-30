"""Round ru, lane SV3 (codex-ru/RU-JUDGED.md): the cheat page's server reads,
no database. Each test named test_ru_<n>_... is the proof of finding U<n>
(line n + 1 of codex-ru/ru.out). The sitting base
against PostgreSQL is in test_sitting_base_db.py. Rules, names, keys and ids are MADE UP."""
import asyncio
import json
import os
import signal
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import review_calibrate as rc  # noqa: E402
import test_admin_cheat_page_r2_DX as dx  # noqa: E402
import test_admin_cheat_tab as tabt  # noqa: E402
import test_review_calibrate_seat as rcs  # noqa: E402
from test_admin_cheat_tab import door  # noqa: E402,F401  (the tab's door fixture)

STEM = "n" * 63


# -- U9: names that share a long prefix keep each value beside its own name, flat, in order ----------------------

def _row_details(query):
    got = cp.cp_target(dx.fb._req(dx.ROOT + "game", query=("match_id=" + dx.MATCH + query).encode()), "game")
    return cp.cp_audit_details({"asked": got[2]})


def test_ru_9_names_equal_once_cut_and_mended_keep_each_value_flat_in_order():
    d = _row_details("&%s%%00a=1&%s%%EF%%BF%%BDb=2&%s%%00c=3" % (STEM, STEM, STEM))
    want = STEM + "\ufffd"
    # rv V5: the first keeps its own key; the two that would share it are pairs of "others", in order
    assert d["asked"][want] == "1" and d["asked"].get("others") == [[want, "2"], [want, "3"]], d
    assert d["nul_replaced"] is True
    # every value is a string of its own: none is a list
    assert all(isinstance(v, str) for _n, v in d["asked"]["others"])


def test_ru_9_a_name_sent_twice_keeps_both_values_control():
    d = _row_details("&x=1&y=2&x=3")
    assert (d["asked"]["x"], d["asked"]["y"], d["asked"].get("others")) == ("1", "2", [["x", "3"]]), d
    assert "nul_replaced" not in d


# -- U3 U11: each record is read alone against its own lane's field checks -----------------------------------------

def _seat_rec(**over):
    import review_testkit as kit
    rec = json.loads(json.dumps(kit.game()[0]["rec"]))
    rec.update(over)
    return rec


def test_ru_3_a_seat_record_whose_drift_is_a_number_is_faulty_alone_and_its_partner_is_not():
    good = _seat_rec()
    assert cp.cp_record_fault("seat", good) is None
    assert cp.cp_record_fault("seat", _seat_rec(drift=7)) == "drift"
    # jsonb keeps its own key order: an object field read back reordered is still within its check
    reordered = dict(good, age={k: good["age"][k] for k in reversed(list(good["age"]))})
    assert list(reordered["age"]) != list(good["age"])
    assert cp.cp_record_fault("seat", reordered) is None
    # the retention purge removes the event lists: a key the record lacks is not checked
    purged = {k: v for k, v in good.items() if k not in rc.se.LIST_ORDER}
    assert cp.cp_record_fault("seat", purged) is None


# rw (lane SV5): the record type's ONE stored shape check reads the whole record, so these three read a
# full fixture record with the field under test replaced (a partial object is now a fault: it lacks a key).

def _full(lane):
    import card_revision_kit as ck
    import combat_evidence_fixtures as cbf
    import identity_clock_fixtures as icf
    import seat_evidence_fixtures as sfx
    return {"seat": sfx.base_record, "identity_clock": icf.base_record, "combat": cbf.empty_record,
            "card": lambda: ck.fixture_record("full_game")}[lane]()


def test_ru_11_a_numeric_point_list_is_unreadable_not_empty():
    full = _full("identity_clock")
    assert cp.cp_record_fault("identity_clock", dict(full, pt_s=0)) == "pt_s"
    assert cp.cp_record_fault("identity_clock", dict(full, pt_o=0)) == "pt_o"
    assert cp.cp_record_fault("identity_clock", full) is None                    # control: the lists as lists
    assert cp.cp_record_fault("identity_clock", {"pt_s": 0}) is not None         # a partial object is a fault


@pytest.mark.parametrize("lane", ["seat", "card", "combat", "identity_clock"])
def test_ru_3_a_record_that_is_no_object_is_faulty_in_every_lane(lane):
    for v in (7, "words", None, [1]):
        assert cp.cp_record_fault(lane, v) == "record", (lane, v)
    assert cp.cp_record_fault(lane, _full(lane)) is None                         # control: a whole record
    assert cp.cp_record_fault(lane, {}) is not None                              # rw V3: an empty object is not


def test_ru_3_card_and_combat_omit_objects_are_read_as_sets():
    import combat_measures as cbm
    card = _full("card")
    card_omit = {k: card["omit"][k] for k in reversed(list(card["omit"]))}
    assert cp.cp_record_fault("card", dict(card, omit=card_omit)) is None
    assert cp.cp_record_fault("card", dict(card, omit=5)) == "omit"
    combat = _full("combat")
    omit_key = next(k for k in cbm.KEYS if cbm.SPEC.get(k, ("",))[0] == "omit")
    flipped = {k: combat[omit_key][k] for k in reversed(list(combat[omit_key]))}
    assert cp.cp_record_fault("combat", dict(combat, **{omit_key: flipped})) is None
    assert cp.cp_record_fault("combat", dict(combat, **{omit_key: "x"})) == omit_key


# -- U33: the answer's encoding is inside the read's deadline ----------------------------------------------------

class _LateBody(dict):
    """A body whose encoding moves the read's clock past its deadline."""

    def __init__(self, clock, *a, **k):
        super().__init__(*a, **k)
        self._clock = clock

    def items(self):
        self._clock[0] += cp.CP_REQUEST_MS / 1000.0 + 0.1
        return super().items()


@pytest.mark.parametrize("read", ["overview", "cheats", "findings", "players", "player", "game"])
def test_ru_33_an_answer_encoded_past_the_deadline_is_503_no_store(door, monkeypatch, read):
    db, built = door
    clock = [1000.0]
    monkeypatch.setattr(cp, "_cp_clock", lambda: clock[0])

    async def late(*a, **k):
        cp.cp_deadline_start(a[0])                  # as the real builder's begin_snapshot starts it
        built.append(read)
        return _LateBody(clock, made_up=read)
    monkeypatch.setattr(cp, "build_" + read, late)
    st, body, r = tabt._call(read)
    assert (st, body) == (503, {"detail": cp.CP_SLOW}), (st, body)
    assert r.headers.get("Cache-Control") == "no-store" and built == [read]


def test_ru_33_an_answer_encoded_inside_the_deadline_is_200_control(door, monkeypatch):
    db, built = door
    clock = [1000.0]
    monkeypatch.setattr(cp, "_cp_clock", lambda: clock[0])

    async def quick(*a, **k):
        cp.cp_deadline_start(a[0])
        return {"made_up": "cheats"}
    monkeypatch.setattr(cp, "build_cheats", quick)
    st, body, r = tabt._call("cheats")
    assert (st, body) == (200, {"made_up": "cheats"}) and r.headers.get("Cache-Control") == "no-store"
    assert r.content == b'{"made_up":"cheats"}'


# -- U37: every 422 of the tab's routes is no-store, whatever the shared gate's mode -------------------------------

@pytest.mark.parametrize("mode", ["off", "log", "enforce"])
@pytest.mark.parametrize("read", ["overview", "game"])
def test_ru_37_a_nul_in_the_signer_is_a_422_with_no_store(door, monkeypatch, mode, read):
    import read_gate

    async def current():
        return mode
    monkeypatch.setattr(read_gate, "current_mode", current)
    db, built = door
    st, body, r = tabt._call(read, steam="10000000000094\x0001")
    assert st == 422 and body == {"detail": "admin_steam_id is not storable text"}, (st, body)
    assert r.headers.get("Cache-Control") == "no-store", dict(r.headers)
    assert built == [] and db.inserts() == []


def test_ru_37_only_the_tabs_routes_state_their_refusal_headers_control():
    import main
    routes = [r for r in main.app.router.routes if getattr(r, "path", None)]
    tab = [r for r in routes if r.path.startswith("/api/v1/admin/cheat-tab/")]
    # the drop tool's route is on the tab's router, so its refusals are no-store too
    drop = [r for r in routes if r.path == "/api/v1/internal/beta-build"]
    assert len(tab) == 8 and len(drop) == 1
    assert all(r.stx_refusal_headers == {"Cache-Control": "no-store"} for r in tab + drop)
    assert all(getattr(r, "stx_refusal_headers", None) is None for r in routes if r not in tab + drop)


# -- U34 U35: one unreadable game is marked alone and the count goes on --------------------------------------------

KEY_BIG = "calibkeyQX7251seatb"
KEY_STR = "calibkeyQX7251seatj"
STORED = {}


class _TextSeat(rcs.SeatSession):
    """The seat stand-in, the last record of a game in STORED answered as the
    server answers it: the JSON text when the statement asks for text, else
    the value the driver decodes from it (which raises where the driver does)."""

    def _answer(self, sql, b):
        rows = super()._answer(sql, b)
        if sql == rcs.flat("_SEAT_ROWS") and b["k"] in STORED:
            text = STORED[b["k"]]
            rows[-1] = dict(rows[-1], payload=text if "CAST(payload AS text)" in sql else json.loads(text))
        return rows


def _walk(rs, keys, monkeypatch):
    world = rcs.pages.World(seat=[rcs.pages.game(k) for k in keys])
    for name in ("evaluate_one", "upsert_finding", "post_finding", "games_pass", "sitting_pass"):
        monkeypatch.setattr(rc.se, name, lambda *a, **k: pytest.fail("a writing seat pass function was called"))
    return asyncio.run(rc.walk_db(rs, lambda: _TextSeat(world), 41))


def _rec_text():
    return json.dumps(rcs.records_of(rcs.KEY_QUIET)[-1]["rec"])


def test_ru_34_an_overlong_stored_integer_marks_its_game_alone(rs_seat, monkeypatch):
    STORED.clear()
    STORED[KEY_BIG] = _rec_text()[:-1] + ', "big": %s}' % ("9" * 5000)
    old = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    try:
        tally = _walk(rs_seat, [KEY_BIG, rcs.KEY_QUIET], monkeypatch)
    finally:
        sys.set_int_max_str_digits(old)
        STORED.clear()
    assert tally.domains.get("seat") == {"walked": 1, "skipped": {"unreadable": 1}}, tally.domains
    assert tally.cut is None


def test_ru_35_a_stored_json_string_is_never_decoded_a_second_time(rs_seat, monkeypatch):
    STORED.clear()
    STORED[KEY_STR] = json.dumps(_rec_text())                # a JSON string whose words spell the record
    try:
        tally = _walk(rs_seat, [KEY_STR, rcs.KEY_QUIET], monkeypatch)
    finally:
        STORED.clear()
    assert tally.domains.get("seat") == {"walked": 1, "skipped": {"unreadable": 1}}, tally.domains


def test_ru_34_35_the_stored_object_itself_is_counted_control(rs_seat, monkeypatch):
    STORED.clear()
    STORED[KEY_STR] = _rec_text()
    try:
        tally = _walk(rs_seat, [KEY_STR, rcs.KEY_QUIET], monkeypatch)
    finally:
        STORED.clear()
    assert tally.domains.get("seat") == {"walked": 2, "skipped": {}}, tally.domains


@pytest.fixture(scope="module")
def rs_seat(tmp_path_factory):
    tmp = str(tmp_path_factory.mktemp("ruseat"))
    draft = rcs.kit.write_draft(os.path.join(tmp, "draft"))
    root = os.path.join(tmp, "root")
    os.makedirs(root, exist_ok=True)
    rev = rc.rr.build_revision(draft, root, "synthetic")
    return rc.rr.load_dir(os.path.join(root, "rules-" + rev))


# -- U36: the stop handler stays until the report is written --------------------------------------------------------

class _TermStr(str):
    """A report line that raises a real SIGTERM while the report is put together."""
    fired = []

    def __add__(self, other):
        if not _TermStr.fired:
            _TermStr.fired.append(1)
            signal.raise_signal(signal.SIGTERM)
        return str.__add__(self, other)


def _cohort_cli(monkeypatch, term):
    """calibrate_cli over the planted cohort of test_admin_cheat_page_r2_D;
    with `term`, the report's last line raises SIGTERM as it is joined. A
    handler of the test's own stands outside: a SIGTERM the run does not
    hold lands there (on the base, the process would end)."""
    import test_admin_cheat_page_r2_D as rd
    members = rd._members41()

    async def fake(days, deadline_at=None, at=None, rev=None):
        return (rd.AT41, members, {d: 0 for d in rc.COHORT_DOMAINS})
    monkeypatch.setattr(rc, "_run_cohort", fake)
    monkeypatch.setattr(rc, "_calib_timer", lambda: 0.0)
    real = rc.render_cohort

    def render(*a, **k):
        lines = list(real(*a, **k))
        return lines[:-1] + [_TermStr(lines[-1])] if term else lines
    monkeypatch.setattr(rc, "render_cohort", render)
    _TermStr.fired.clear()
    outside = []
    old = signal.signal(signal.SIGTERM, lambda *_a: outside.append(1))
    try:
        code = rc.calibrate_cli(["--cohort", "--days", "5", "--deadline-s", "100"])
        given_back = signal.getsignal(signal.SIGTERM) is not rc._on_term
    finally:
        signal.signal(signal.SIGTERM, old)
        rc._STOP["word"] = None
    return code, outside, given_back


def test_ru_36_a_stop_while_the_report_is_joined_writes_the_cut_report(monkeypatch, capsys):
    code, outside, given_back = _cohort_cli(monkeypatch, True)
    out = capsys.readouterr().out.splitlines()
    assert _TermStr.fired == [1] and outside == [], (outside, out[:2])
    assert (code, out) == (rc.EXIT_REFUSED, [rc.cohort_cut_line("stopped")]), (code, out[:3])
    assert given_back


def test_ru_36_no_stop_writes_the_whole_report_control(monkeypatch, capsys):
    code, outside, given_back = _cohort_cli(monkeypatch, False)
    out = capsys.readouterr().out.splitlines()
    assert code == 0 and outside == [] and given_back
    assert len(out) > 1 and out != [rc.cohort_cut_line("stopped")]


# -- the binds of a sitting rule's page statement are the names the statement holds -------------------------------

def _sit_step():
    """A made-up step_ratio specification: 1 for each argument the case does not name."""
    entry = rc.rm.REGISTRY["sitting.step_ratio"]
    args = dict({n: 1 for n, _k in entry.args}, filters=[], window_days=9, num="reporter.observed_batches",
                den="row.duration_s", min_den=60)
    names = [args[n] for n, k in entry.args if k in ("side", "row", "reporter")]
    return entry, args, {n: rc.rm.REGISTRY[n] for n in names}


@pytest.mark.parametrize("kind", ["rate", "step"])
def test_a_sitting_statements_binds_are_the_names_it_holds(kind):
    from types import SimpleNamespace

    import cp_active
    spec = cp_active.sit_spec(days=9) if kind == "rate" else _sit_step()
    sql, binds = cp.sitting_games_sql(SimpleNamespace(sitting=spec))
    lag = rc.rm.CONTRACT_BOUNDS["ready_lag_s"]
    want = {"window_days": 9, "lag_s": lag} if kind == "rate" else {"window_days": 9, "lag_s": lag, "min_den": 60}
    assert binds == want, binds
    built = rc.rm.sitting_binds(spec[0], spec[1])
    assert set(built) > set(want)                    # the operator's other binds are left out: the statement has none
    named = set(rc.rr._BIND.findall(sql))
    assert named == set(want) | {"since", "now", "pid"}, named      # those three are the caller's


def test_a_binomial_statement_gets_no_bind_it_does_not_name():
    """The operator's `z` is a bind of the pass's own statement; the page's holds no :z, so it gets none."""
    from types import SimpleNamespace
    entry = rc.rm.REGISTRY["sitting.binomial_vs_own"]
    args = dict({n: 1 for n, _k in entry.args}, successes="side.shots_hit", trials="side.shots_fired",
                stratify="side.opponent_ping_avg", edges=[3], strata_label="made_up", filters=[], window_days=9, z=2)
    # the rule compiler takes these arguments (it refuses a label outside its own form), so a page can hold the rule
    spec = rc.rr._compile_sitting({"op": entry.name, "args": args}, lambda name, _kind=None: rc.rm.REGISTRY[name])
    assert spec[:2] == (entry, args)
    sql, binds = cp.sitting_games_sql(SimpleNamespace(sitting=spec))
    assert rc.rm.sitting_binds(entry, args)["z"] == 2 and ":z" not in sql
    assert binds == {"window_days": 9, "lag_s": rc.rm.CONTRACT_BOUNDS["ready_lag_s"]}, binds


def test_a_plain_word_of_the_statement_is_no_bind(monkeypatch):
    """A name is a bind only behind its colon: an operator's bind that the statement holds as a plain word (a table,
    a type) is left out."""
    import re
    from types import SimpleNamespace

    import cp_active
    real = rc.rm.sitting_binds
    monkeypatch.setattr(rc.rm, "sitting_binds", lambda entry, args: dict(real(entry, args), matches=1, uuid=2))
    sql, binds = cp.sitting_games_sql(SimpleNamespace(sitting=cp_active.sit_spec(days=9)))
    for word in ("matches", "uuid"):         # a word of its own, never behind a colon
        assert re.search(r"(?<![:\w])%s\b" % word, sql) and not re.search(r":%s\b" % word, sql), word
    assert binds == {"window_days": 9, "lag_s": rc.rm.CONTRACT_BOUNDS["ready_lag_s"]}, binds
