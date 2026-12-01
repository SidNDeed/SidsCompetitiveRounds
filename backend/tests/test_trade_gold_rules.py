"""TRADE-GOLD-1: the pure rules of gold in a card trade (no database).

The pctl2 item text and its digest vectors (shared with the client's own
vector inputs), the amount grammar, the propose route's checks that run
before any database statement, and the pattern check's evaluator over
INVENTED parameters (no real value appears in this repository)."""
import asyncio
import hashlib
import math
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

import player_cards as _pc  # noqa: E402

S1, S2 = "11111111111111111", "22222222222222222"
VA = "0f0e0d0c-0b0a-4908-8706-050403020100"
VB = "A0000000-0000-4000-8000-000000000001"
VC = "{00000000-0000-4000-8000-00000000000b}"
VD = "90000000000040008000000000000009"

V1 = "31952f64ee9bcf068a76378db1f4bfd807cfe3d47263ef9c456f192532ea4374"
V2 = "2dcf1350a92c36e7fa8f57f345d80989e23175af3b384d5d137290ef50887dea"
V3 = "97f7b0f983beff2d2f9b01beb3ed48993cd7b37a964f9bf113f66db6989e183c"


def _d(*a, **k):
    return _pc.trade_digest(_pc.trade_items(*a, **k))


# ------------------------------------------------------------ G1: pctl2

def test_pctl2_vectors_from_either_side():
    assert _d(S1, [], S2, [VC], gold=(S1, 1500)) == V1
    assert _d(S2, [VC], S1, [], gold=(S1, 1500)) == V1
    assert _d(S2, [], S1, [VB, VA], gold=(S2, 2000)) == V2
    assert _d(S2, [VD], S1, [VB], gold=(S2, 1)) == V3


def test_pctl2_text_form():
    t = _pc.trade_items(S1, [], S2, [VC], gold=(S1, 1500))
    assert t == "pctl2|%s:|%s:00000000-0000-4000-8000-00000000000b|gold:%s:1500" % (S1, S2, S1)
    assert hashlib.sha256(t.encode("ascii")).hexdigest() == V1


def test_no_gold_is_pctl1_byte_for_byte():
    base = _pc.trade_items(S1, [VA], S2, [VB])
    assert base.startswith("pctl1|")
    assert _pc.trade_items(S1, [VA], S2, [VB], gold=None) == base
    assert _pc.trade_items(S1, [VA], S2, [VB], gold=(S1, 0)) == base


@pytest.mark.parametrize("gold", [("33333333333333333", 5), (S1, 2001), (S1, -1)])
def test_pctl2_refuses_a_payer_outside_the_trade_or_an_amount_outside_the_cap(gold):
    with pytest.raises(ValueError):
        _pc.trade_items(S1, [], S2, [VC], gold=gold)


# ------------------------------------------------------- G6: the grammar

@pytest.mark.parametrize("text,ok", [
    ("0", True), ("1", True), ("2000", True), ("2001", True), ("9999", True),
    ("10000", False), ("-1", False), ("01", False), ("+5", False), ("1.0", False),
    ("", False), (" 5", False), ("abc", False), ("1e3", False), ("١", False),
])
def test_amount_grammar(text, ok):
    import re
    assert bool(re.match(_pc.TRADE_GOLD_RE, text) and text.isascii()) is ok


def test_settings_carry_the_cap_and_no_first_client_yet():
    assert _pc.PC_TRADE["gold_max"] == 2000
    assert _pc.PC_TRADE["gold_received_day_max"] >= _pc.PC_TRADE["gold_max"]
    assert _pc.PC_TRADE["gold_received_week_max"] >= _pc.PC_TRADE["gold_received_day_max"]
    assert _pc.PC_TRADE_GEN2_MIN_CLIENT is None


def test_second_generation_words_name_a_generation_not_gold():
    """The capability and the accept word name the second trade generation
    (gold, and any later term a first-generation client cannot show)."""
    words = (_pc.TRADE_GEN2_CAPS, _pc.TRADE_GEN2_ACCEPT)
    assert all("gold" not in w for w in words)
    assert _pc.TRADE_GEN2_ACCEPT not in ("accept", "decline", "cancel", "propose")
    assert all(":" not in w and w.isascii() and w == w.strip() for w in words)


# --------------------------------- the propose route's pre-database checks

def _main():
    import main
    return main


def _amount(value):
    m = _main()
    try:
        return m._pc_trade_gold_amount(value)
    except HTTPException as e:
        return (e.status_code, e.detail["error"])


@pytest.mark.parametrize("value,want", [
    (None, 0), ("0", 0), ("1", 1), ("2000", 2000), ("2001", 2001),
    ("-5", (422, "bad_request")), ("abc", (422, "bad_request")), ("10000", (422, "bad_request")),
    (5, (422, "bad_request")), ("١٢", (422, "bad_request")),
])
def test_gold_amount_field(value, want):
    assert _amount(value) == want


def test_route_default_object_reads_as_absent():
    m = _main()
    assert m._pc_trade_opt(None) is None
    assert m._pc_trade_opt("12") == "12"
    assert m._pc_trade_opt(object()) is None


class _NoDb:
    """Any statement is a failure of the test: these refusals come first."""
    async def execute(self, *a, **k):
        raise AssertionError("a database statement ran before the gold checks")


def _propose(monkeypatch, give, get, give_gold=None, get_gold=None):
    m = _main()

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(m, "_pc_trade_timeouts", _noop)
    monkeypatch.setattr(m, "_pc_trade_word_gate", _noop)

    async def _actor(*a, **k):
        raise AssertionError("the signature check was reached")
    monkeypatch.setattr(m, "_pc_verified_actor", _actor)
    try:
        asyncio.run(m._pc_trade_propose_tx(None, _NoDb(), S1, "x" * 64, "n" * 32, S2, give, get,
                                           "0" * 64, give_gold, get_gold))
    except HTTPException as e:
        return e.status_code, e.detail["error"]
    except AssertionError:
        return "db"
    return "passed"


@pytest.mark.parametrize("give,get,gg,gt,want", [
    ("", VC, "2001", None, (422, "gold_over_cap")),
    ("", VC, "9999", None, (422, "gold_over_cap")),
    ("", VC, "-1", None, (422, "bad_request")),
    ("", VC, "x", None, (422, "bad_request")),
    (VA, VC, "5", "5", (422, "gold_shape")),
    (VA, "", "5", None, (422, "gold_shape")),
    ("", VC, None, "5", (422, "gold_shape")),
    ("", "", "5", None, (422, "gold_shape")),
])
def test_propose_gold_shape_refusals_before_any_statement(monkeypatch, give, get, gg, gt, want):
    assert _propose(monkeypatch, give, get, gg, gt) == want


@pytest.mark.parametrize("give,get,gg,gt", [("", VC, "1", None), ("", VC, "2000", None),
                                            (VA, "", None, "2000"), (VD, VC, "7", None)])
def test_propose_valid_gold_shapes_reach_the_signature(monkeypatch, give, get, gg, gt):
    """A valid shape passes the grammar and reaches the verified-actor read,
    the first statement (here: the stub's refusal)."""
    assert _propose(monkeypatch, give, get, gg, gt) == "db"


def test_propose_without_gold_keeps_the_base_refusals(monkeypatch):
    assert _propose(monkeypatch, "", VC) == (422, "bad_request")
    assert _propose(monkeypatch, VA, VC, "0", "0") == "db"


# ------------------------------------------------ G9: the pattern check

def _doc(**over):
    doc = {"version": 1, "window_hours": 48,
           "account_terms": [{"measure": "net_in", "op": ">=", "value": 70},
                             {"measure": "ratio_in_out", "op": ">", "value": 3}],
           "receiver_terms": [{"measure": "accounts", "op": ">=", "value": 2}]}
    doc.update(over)
    return doc


def test_params_document_validates():
    assert _pc.review_params_problem(_doc()) is None


@pytest.mark.parametrize("over,word", [
    ({"extra": 1}, "keys"),
    ({"version": 2}, "version"),
    ({"version": True}, "version"),
    ({"window_hours": 0}, "window_hours"),
    ({"window_hours": 2161}, "window_hours"),
    ({"window_hours": 1.5}, "window_hours"),
    ({"window_hours": True}, "window_hours"),
    ({"account_terms": []}, "account_terms"),
    ({"account_terms": [{"measure": "net_in", "op": ">=", "value": 1}] * 9}, "account_terms"),
    ({"account_terms": [{"measure": "accounts", "op": ">=", "value": 1}]}, "account_terms"),
    ({"account_terms": [{"measure": "net_in", "op": "==", "value": 1}]}, "account_terms"),
    ({"account_terms": [{"measure": "net_in", "op": ">=", "value": math.nan}]}, "account_terms"),
    ({"account_terms": [{"measure": "net_in", "op": ">=", "value": True}]}, "account_terms"),
    ({"account_terms": [{"measure": "net_in", "op": ">=", "value": 10 ** 8}]}, "account_terms"),
    ({"account_terms": [{"measure": "net_in", "op": ">=", "value": 1, "x": 0}]}, "account_terms"),
    ({"receiver_terms": [{"measure": "net_in", "op": ">=", "value": 1}]}, "receiver_terms"),
])
def test_params_document_refusals(over, word):
    assert _pc.review_params_problem(_doc(**over)) == word


def test_params_document_not_a_dict():
    assert _pc.review_params_problem([]) == "keys"
    assert _pc.review_params_problem(None) == "keys"


def test_params_digest_is_canonical():
    a = _doc()
    b = {k: a[k] for k in reversed(list(a))}
    assert _pc.review_params_digest(a) == _pc.review_params_digest(b)
    assert len(_pc.review_params_digest(a)) == 64
    assert _pc.review_params_digest(a) != _pc.review_params_digest(_doc(window_hours=49))


def test_trade_value_reads_the_public_shard_table():
    shards = _pc.PC_ECONOMY["shards"]
    r = sorted(shards)[0]
    assert _pc.trade_value([r, r], 5) == 2 * int(shards[r]) + 5
    assert _pc.trade_value(["no-such-rarity"]) == 0


def test_measures_and_evaluation_fire():
    legs = [("o1", 100, 10, 0, 0), ("o1", 50, 0, 50, 0), ("o2", 90, 20, 0, 0), ("o3", 10, 40, 0, 0)]
    per = _pc.review_measures(legs)
    assert per["o1"] == {"value_in": 150, "value_out": 10, "gold_in": 50, "gold_out": 0, "trades": 2,
                         "net_in": 140, "ratio_in_out": 15.0}
    assert per["o3"]["net_in"] == -30
    fires, summary = _pc.review_evaluate(_doc(), per)
    assert fires is True
    assert sorted(summary["accounts"]) == ["o1", "o2"]
    assert summary["receiver"] == {"accounts": 2, "value_in_sum": 240, "net_in_sum": 210,
                                   "gold_in_sum": 50, "trades_sum": 3}


def test_evaluation_does_not_fire():
    per = _pc.review_measures([("o1", 100, 10, 0, 0), ("o3", 10, 40, 0, 0)])
    fires, summary = _pc.review_evaluate(_doc(), per)
    assert fires is False
    assert summary["receiver"]["accounts"] == 1


def test_evaluation_of_nothing():
    fires, summary = _pc.review_evaluate(_doc(), {})
    assert fires is False and summary["receiver"]["accounts"] == 0


def test_ratio_with_nothing_given():
    per = _pc.review_measures([("o1", 30, 0, 0, 0)])
    assert per["o1"]["ratio_in_out"] == 30.0


@pytest.mark.parametrize("op,value,want", [(">=", 2, True), (">", 2, False), ("<=", 2, True), ("<", 2, False),
                                           (">=", 3, False), ("<", 3, True)])
def test_each_operator(op, value, want):
    per = _pc.review_measures([("o1", 9, 1, 0, 0), ("o2", 9, 1, 0, 0)])
    doc = _doc(account_terms=[{"measure": "trades", "op": ">=", "value": 1}],
               receiver_terms=[{"measure": "accounts", "op": op, "value": value}])
    assert _pc.review_evaluate(doc, per)[0] is want


# ------------------------------------------------- the cap window's wait

@pytest.mark.parametrize("receipts,amount,want", [
    ([], 100, (0, None)),
    ([(3000, 100.0)], 1000, (3000, None)),
    ([(3000, 100.0)], 1001, (3000, 86300)),
    ([(2000, 500.0), (2000, 100.0)], 1, (4000, 85900)),
    ([(2000, 90000.0)], 4000, (0, None)),
    ([(4000, 10.0)], 4001, (4000, 86400)),
])
def test_receive_window(receipts, amount, want):
    m = _main()
    assert m._pc_trade_gold_window(receipts, 86400.0, 4000, amount) == want


@pytest.mark.parametrize("window,age", [(86400.0, -0.5), (86400.0, -60.0), (604800.0, -0.5), (604800.0, -60.0)])
def test_a_receipt_with_an_age_below_zero_waits_the_window(window, age):
    """TRADE-WAIT-BOUND-1. An age is now(), the reading transaction's start,
    less the receipt's stored time, the start of the accept that wrote it. A
    reader that began before that accept and read the receipt after it
    committed (it waited for the players' locks in between) reads an age
    below zero. For these ages the receipt counts and the wait equals the window."""
    assert _main()._pc_trade_gold_window([(4000, age)], window, 4000, 1) == (4000, int(window))


@pytest.mark.parametrize("window", [86400.0, 604800.0])   # boundary cases: pass before the bound and after it
def test_a_receipt_of_age_zero_waits_the_window(window):
    assert _main()._pc_trade_gold_window([(4000, 0.0)], window, 4000, 1) == (4000, int(window))


def test_control_a_receipt_ten_seconds_old_waits_the_window_less_ten():
    """The planted control: true before the bound and after it."""
    assert _main()._pc_trade_gold_window([(4000, 10.0)], 86400.0, 4000, 1) == (4000, 86390)


@pytest.mark.parametrize("window,age", [
    (9007199254740995, -1.0), (9007199254740995, -1), (9007199254740995, 0.0), (9007199254740995, 0.5),
    (9007199254740995, 0), (9007199254740993, -1),
])
def test_a_whole_number_window_above_two_to_the_53_still_bounds_the_wait(window, age):
    """The review rounds' inputs: whole-number windows that a float cannot
    hold exactly, with float and int ages at, below and above zero; for each
    the wait equals the window, max(ceil(window_s), 1)."""
    assert _main()._pc_trade_gold_window([(4000, age)], window, 4000, 1) == (4000, window)


class _ScalarDb:
    """Answers one statement with `value` as its scalar: the wait its SQL
    computed as the stored time plus the window less now()."""
    def __init__(self, value):
        self.value = value

    async def execute(self, *a, **k):
        value = self.value

        class _R:
            def scalar_one_or_none(self):
                return value
        return _R()


# The stub cannot see the statement's own windows; test_pc_trades.py's test_tg_*_two_minutes_from_its_end_* and test_tg_*_five_seconds_past_its_end_* cases pin them.
@pytest.mark.parametrize("fn,args,key,unit", [
    ("_pc_trade_freeze_left", ([VA],), "reversal_window_minutes", 60),
    ("_pc_trade_decline_cooldown_left", (VA, VB), "decline_cooldown_hours", 3600),
    ("_pc_trade_reversal_cooldown_left", ([VA, VB],), "reversal_cooldown_hours", 3600),
])
def test_a_wait_read_from_a_stored_time_is_at_most_its_window(fn, args, key, unit):
    """A wait that the SQL reads as one minute over its window (the stored
    time later than the reader's now()) answers the window."""
    import decimal
    window = unit * int(_pc.PC_TRADE[key])
    got = asyncio.run(getattr(_main(), fn)(_ScalarDb(decimal.Decimal(window + 60)), *args))
    assert got == window


# ------------------------------------------- G3a: the read's capability

@pytest.mark.parametrize("caps,want", [
    (None, False), ("", False), ("gold", False), ("x,y", False),
    (_pc.TRADE_GEN2_CAPS, True), ("x, %s" % _pc.TRADE_GEN2_CAPS, True), ("%s,x" % _pc.TRADE_GEN2_CAPS, True),
    (_pc.TRADE_GEN2_CAPS.upper(), False), (5, False),
])
def test_read_capability_word(caps, want):
    assert _main()._pc_trade_caps(caps) is want


@pytest.mark.parametrize("a_gold,b_gold,na,nb", [
    (0, 0, 1, 1), (0, 0, 3, 3), (0, 0, 0, 3), (5, 0, 0, 1), (0, 2000, 1, 0),
    (0, 0, 4, 1), (0, 0, 1, 15), (7, 0, 0, 4),
])
def test_the_first_generation_filter_and_the_predicate_agree(a_gold, b_gold, na, nb):
    """C1/C3a: _pc_trade_gen1_only_sql keeps exactly the rows _pc_trade_gen2
    calls first-generation (no gold, each side within the first bound); the
    SQL is evaluated here by a second reading of its text."""
    import re as _re
    m = _main()
    sql = m._pc_trade_gen1_only_sql("t")
    gen1 = _pc.PC_TRADE["prints_per_side_max"]
    assert sql == (" AND t.a_gold = 0 AND t.b_gold = 0"
                   " AND cardinality(t.a_prints) <= %d AND cardinality(t.b_prints) <= %d" % (gen1, gen1))
    row = {"a_gold": a_gold, "b_gold": b_gold, "a_prints": ["x"] * na, "b_prints": ["y"] * nb}
    env = {"t.a_gold": a_gold, "t.b_gold": b_gold, "cardinality(t.a_prints)": na, "cardinality(t.b_prints)": nb}
    terms = [t.strip() for t in sql.split(" AND ") if t.strip()]
    kept = True
    for term in terms:
        lhs, op, rhs = _re.match(r"^(.+?) (=|<=) (\d+)$", term).groups()
        kept = kept and (env[lhs] == int(rhs) if op == "=" else env[lhs] <= int(rhs))
    assert kept is (not m._pc_trade_gen2(row))


def test_every_trade_statement_of_the_read_carries_the_filter():
    import inspect
    src = inspect.getsource(_main()._pc_trades_read_tx)
    assert src.count('""" + no_gold + """') == 3     # the open ids and the two daily counts
    assert src.count('""" + t_no_gold + """') == 2
    assert src.count("FROM pc_trades") == 3          # the open ids and the two daily counts ...
    assert src.count("_PC_TRADE_ROW_SQL") == 2       # ... and the offers and the recent rows


# ------------------------------------------------ G3b and G5: the accept

def _accept(monkeypatch, action):
    m = _main()
    seen = {}

    async def _noop(*a, **k):
        return None

    async def _actor(request, steam_id, sig, canon, db):
        seen["canon"] = canon
        raise AssertionError("stop at the signature")
    monkeypatch.setattr(m, "_pc_trade_timeouts", _noop)
    monkeypatch.setattr(m, "_pc_trade_word_gate", _noop)
    monkeypatch.setattr(m, "_pc_verified_actor", _actor)
    tid = "00000000-0000-4000-8000-00000000000b"
    try:
        asyncio.run(m._pc_trade_accept_tx(None, _NoDb(), S1, "x" * 64, "n" * 32, tid, "0" * 64, action))
    except HTTPException as e:
        return (e.status_code, e.detail["error"]), seen
    except AssertionError:
        return "signature", seen
    return "passed", seen


@pytest.mark.parametrize("action", ["acceptgold", "decline", "ACCEPT", "", "accept2x"])
def test_accept_refuses_an_unknown_action_before_any_statement(monkeypatch, action):
    assert _accept(monkeypatch, action)[0] == (422, "bad_request")


@pytest.mark.parametrize("action,signed", [(None, "accept"), ("accept", "accept"),
                                           (_pc.TRADE_GEN2_ACCEPT, _pc.TRADE_GEN2_ACCEPT)])
def test_accept_signs_with_its_action(monkeypatch, action, signed):
    got, seen = _accept(monkeypatch, action)
    assert got == "signature"
    tid = "00000000-0000-4000-8000-00000000000b"
    assert seen["canon"] == _pc.canon_trade(S1, "n" * 32, signed, tid, "0" * 64)


def _src(name):
    import inspect
    return inspect.getsource(getattr(_main(), name))


def test_the_accept_orders_the_gold_terms():
    """G3b before L1 (A5), after the sign-in's L0; the money after the
    recheck (A10) and before the move (A11)."""
    src = _src("_pc_trade_accept_tx")
    assert src.index('raise _pc_trade_refusal("outdated"') < src.index("# A5 (L1)")
    a10, money, a11 = src.index("# A10\n"), src.index("_pc_trade_gold_move(db, t, actor, reason)"), src.index("# A11")
    assert a10 < money < a11


def test_the_money_is_a_conditional_debit_a_credit_two_ledger_rows_and_the_mark():
    src = _src("_pc_trade_gold_move")
    debit = src.index("SET gold_spent = COALESCE(gold_spent, 0) + CAST(:amt AS integer)")
    assert ">= CAST(:amt AS integer)" in src[debit:debit + 300]
    credit = src.index("SET gold_earned = COALESCE(gold_earned, 0) + CAST(:amt AS integer)")
    ledger = src.index("'trade_gold_paid'")
    assert "'trade_gold_received'" in src[ledger:ledger + 200]
    mark = src.index("SET gold_moved_at = clock_timestamp()")
    assert "status = 'executing'" in src[mark:mark + 120]
    assert debit < credit < ledger < mark
    assert src.count("UPDATE players") == 2 and src.count("INSERT INTO gold_transactions") == 1


class _RowDb:
    """Answers the accept's plain row read (A2) with `row`; any later
    statement fails the test (it would be a lock)."""
    def __init__(self, row):
        self.row, self.n = row, 0

    async def execute(self, *a, **k):
        self.n += 1
        if self.n > 1:
            raise AssertionError("a statement ran after the row read")
        row = self.row

        class _R:
            def mappings(self):
                return self

            def first(self):
                return row
        return _R()


@pytest.mark.parametrize("a_gold,action,want", [
    (5, "accept", (409, "outdated")),
    (5, None, (409, "outdated")),
    (5, _pc.TRADE_GEN2_ACCEPT, "lock"),
    (0, "accept", "lock"),
])
def test_a_plain_accept_of_a_second_generation_trade_is_outdated_after_the_row_read_before_l1(
        monkeypatch, a_gold, action, want):
    """G3b's place: after the sign-in (_pc_verified_actor, which takes L0;
    replaced here) and A2's plain row read, before any further statement.
    The database test test_tg_m5_* runs the sign-in itself."""
    m = _main()

    async def _noop(*a, **k):
        return None

    async def _actor(*a, **k):
        from types import SimpleNamespace
        return SimpleNamespace(id="00000000-0000-4000-8000-0000000000b2")
    monkeypatch.setattr(m, "_pc_trade_timeouts", _noop)
    monkeypatch.setattr(m, "_pc_trade_word_gate", _noop)
    monkeypatch.setattr(m, "_pc_verified_actor", _actor)

    async def _closed(*a, **k):
        raise AssertionError("past the gate")
    monkeypatch.setattr(m, "_pc_trade_closed_answer", _closed)
    tid = "00000000-0000-4000-8000-00000000000b"
    row = {"pair_lo": "00000000-0000-4000-8000-0000000000a1", "pair_hi": "00000000-0000-4000-8000-0000000000b2",
           "proposer": "00000000-0000-4000-8000-0000000000a1", "digest": "0" * 64, "a_gold": a_gold, "b_gold": 0,
           "a_prints": [], "b_prints": [VC]}
    try:
        asyncio.run(m._pc_trade_accept_tx(None, _RowDb(row), S2, "x" * 64, "n" * 32, tid, "0" * 64, action))
    except HTTPException as e:
        got = (e.status_code, e.detail["error"])
    except AssertionError:
        got = "lock"
    assert got == want


# ---------------------------------------------- G7: the reversal's money

def test_the_reversal_returns_the_money_after_its_locks_and_before_its_claim():
    src = _src("_admin_pc_trade_reverse_tx")
    lock, money, claim = (src.index("_pc_trade_reverse_lock(db, t)"), src.index("_pc_trade_gold_return(db, t)"),
                          src.index("_pc_trade_reverse_claim(db, tid, admin_steam_id)"))
    assert lock < money < claim
    assert '"gold": gold' in src


def test_the_reversal_money_moves_both_balances_two_rows_and_the_mark():
    src = _src("_pc_trade_gold_return")
    spent = src.index("SET gold_spent = COALESCE(gold_spent, 0) - CAST(:amt AS integer)")
    earned = src.index("SET gold_earned = COALESCE(gold_earned, 0) - CAST(:amt AS integer)")
    ledger = src.index("'trade_gold_reversal'")
    mark = src.index("SET gold_returned_at = clock_timestamp()")
    assert "status = 'executed'" in src[mark:mark + 120]
    assert spent < earned < ledger < mark
    assert src.count("'trade_gold_reversal'") == 2


def test_the_admin_list_carries_the_gold_and_the_marks():
    src = _src("_admin_pc_trade_list_tx")
    for key in ('"a_gold"', '"b_gold"', '"review_mark"', '"gold_paused"', '"open_mark"'):
        assert key in src, key


# ------------------------------------- G9: the pattern check and the pause

def test_the_check_runs_after_the_status_write_and_before_the_commit():
    src = _src("_pc_trade_accept_tx")
    assert src.index("# A12\n") < src.index("_pc_trade_review_check(db, t)") < src.index("# A13")


def test_the_check_fails_toward_gold_off_only_for_a_trade_with_gold():
    """A2: a savepoint; an error of a no-gold trade is printed and the trade
    goes on; an error of a gold trade refuses with gold_off."""
    m = _main()

    class _Nested:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class _Db:
        def begin_nested(self):
            return _Nested()

    async def _boom(db, t):
        raise RuntimeError("a statement failed")
    import pytest as _pt
    mp = _pt.MonkeyPatch()
    mp.setattr(m, "_pc_trade_review_run", _boom)
    try:
        asyncio.run(m._pc_trade_review_check(_Db(), {"id": "t", "a_gold": 0, "b_gold": 0}))
        with _pt.raises(HTTPException) as e:
            asyncio.run(m._pc_trade_review_check(_Db(), {"id": "t", "a_gold": 7, "b_gold": 0}))
        assert e.value.detail["error"] == "gold_off"
    finally:
        mp.undo()


def test_the_pause_route_locks_the_players_row_first():
    src = _src("_admin_pc_trade_gold_pause_tx")
    lock = src.index("FOR NO KEY UPDATE")
    assert lock < src.index("pc_trade_review_marks") and lock < src.index("pc_trade_gold_pauses")
    assert src.index("_require_admin(") < lock


def test_the_parameters_route_requires_the_roster_and_the_owner():
    src = _src("_admin_pc_trade_review_params_tx")
    assert src.index("_require_admin(") < src.index("_is_shop_owner(admin_steam_id)") < src.index("INSERT INTO")
    assert "review_params_problem(doc)" in src and "review_params_digest(doc) != digest" in src


def test_the_moderator_log_words():
    import modlog
    for w in ("pc_trade_gold_pause", "pc_trade_review_mark", "pc_trade_review_params"):
        assert w in modlog.ACTIONS and len(w) <= modlog.MAX_WORD
    assert "pc_trade_review_params" in modlog.NAMES_NONE
    assert modlog.sentence("pc_trade_gold_pause", {"paused": True}).startswith("Paused")


def test_the_deletion_removes_the_pause_and_the_marks():
    import inspect
    full = inspect.getsource(_main())
    assert "DELETE FROM pc_trade_gold_pauses WHERE player_id = CAST(:pid AS uuid)" in full
    assert "DELETE FROM pc_trade_review_marks WHERE player_id = CAST(:pid AS uuid)" in full


# --------------------------------------- G10 health and G8 the gold readers

def test_the_health_marker_and_word_in_both_arms():
    m = _main()
    assert m._PC_TRADE_GOLD_BUILD == "tg1-434"
    src = _src("health_check")
    assert src.count("pc_trade_gold_build=_PC_TRADE_GOLD_BUILD") == 2
    assert src.count("pc_trade_gold=await _pc_trade_gold_word(db)") == 1
    assert src.count('pc_trade_gold="off"') == 1
    import schemas
    fields = schemas.HealthResponse.model_fields
    assert "pc_trade_gold_build" in fields and "pc_trade_gold" in fields


def test_the_gold_word_reads_off_when_the_schema_is_not_found(monkeypatch):
    m = _main()

    async def _partial(db):
        return "partial"
    monkeypatch.setattr(m, "_pc_trade_schema", _partial)
    assert asyncio.run(m._pc_trade_gold_word(_NoDb())) == "off"


def test_the_income_pie_leaves_out_the_trade_reasons_and_no_other_reader_names_them():
    """G8: trade_gold_received and trade_gold_reversal are another player's
    gold changing hands, not income. No other reason-filtered reader names a
    trade reason: only the writers (accept, reversal), the pie, and the
    trade's own receive caps and review legs (H1: they read the receiver's
    ledger) do."""
    import inspect
    pie = _src("get_gold_sources")
    assert "'trade_gold_received', 'trade_gold_reversal')" in pie
    full = inspect.getsource(_main())
    allowed = (pie + _src("_pc_trade_gold_move") + _src("_pc_trade_gold_return")
               + _src("_pc_trade_gold_received") + _src("_pc_trade_review_legs"))
    for reason in ("trade_gold_paid", "trade_gold_received", "trade_gold_reversal"):
        assert full.count("'%s'" % reason) == allowed.count("'%s'" % reason), reason


# ----------------------------------- ADD2: the second generation by its cards

def _items2_second(steam, give, to, get, payer, amount):
    """A second implementation of the pctl2 text (C5)."""
    import uuid as _u

    def block(party, ids):
        return party + ":" + ",".join(sorted(str(_u.UUID(v)) for v in ids))
    sides = sorted([(steam, give), (to, get)], key=lambda x: x[0])
    tail = "|gold:-:0" if not amount else "|gold:%s:%d" % (payer, amount)
    return "pctl2|" + block(*sides[0]) + "|" + block(*sides[1]) + tail


def _ids(n, base):
    return ["%08x-0000-4000-8000-%012x" % (base, i) for i in range(1, n + 1)]


# V4 and V5's literal outputs (fix 1, M11): the length and the SHA-256 of the
# text, written here as literals (computed once by a hand-written build of
# the text, not by either implementation above), and V5's whole text.
_V4_LEN, _V4_DIGEST = 1160, "716cabc978a8c8568b201c1422dc4f770e242f56573685648568be00e49c8c5b"
_V5_TEXT = ("pctl2|11111111111111111:000000d0-0000-4000-8000-000000000001|22222222222222222:"
            "000000c0-0000-4000-8000-000000000001,000000c0-0000-4000-8000-000000000002,"
            "000000c0-0000-4000-8000-000000000003,000000c0-0000-4000-8000-000000000004"
            "|gold:22222222222222222:250")
_V5_DIGEST = "ec66fc0efb7f2cf71a512e664f9eb94a80cc95b002edf9b5c9233ba1f9db1cca"


def test_c5_vector_15_for_15_without_gold():
    give, get = _ids(15, 0xA0), _ids(15, 0xB0)
    t = _pc.trade_items(S1, give, S2, get)
    assert t == _items2_second(S1, give, S2, get, None, 0)
    assert t.startswith("pctl2|") and t.endswith("|gold:-:0")
    assert len(t) == _V4_LEN and _pc.trade_digest(t) == _V4_DIGEST


def test_c5_vector_4_for_1_with_gold():
    give, get = _ids(4, 0xC0), _ids(1, 0xD0)
    t = _pc.trade_items(S2, give, S1, get, gold=(S2, 250))
    assert t == _items2_second(S2, give, S1, get, S2, 250)
    assert t == _V5_TEXT
    assert _pc.trade_digest(t) == _V5_DIGEST


def test_c5_three_a_side_without_gold_stays_pctl1():
    assert _pc.trade_items(S1, _ids(3, 1), S2, _ids(3, 2)).startswith("pctl1|")


def test_c1_settings():
    assert _pc.PC_TRADE["prints_per_side_max"] == 3
    assert _pc.PC_TRADE["prints_per_side_max_gen2"] == 15


@pytest.mark.parametrize("on,n,ok", [(False, 3, True), (False, 4, False), (True, 15, True), (True, 16, False)])
def test_c4_the_side_bound_of_a_proposal(monkeypatch, on, n, ok):
    m = _main()
    monkeypatch.setattr(_pc, "PC_TRADE_GEN2_MIN_CLIENT", "9.0.0" if on else None)
    side = ",".join(_ids(n, 0xE0))
    assert (m._pc_trade_side(side, m._pc_trade_side_max(m._pc_trade_gen2_on())) is not None) is ok


def test_c4_a_fourth_print_answers_as_before_while_the_generation_is_off(monkeypatch):
    monkeypatch.setattr(_pc, "PC_TRADE_GEN2_MIN_CLIENT", None)
    assert _propose(monkeypatch, ",".join(_ids(4, 0xF0)), VC) == (422, "bad_request")
    assert _propose(monkeypatch, ",".join(_ids(3, 0xF0)), VC) == "db"


def test_c4_above_15_answers_as_a_fourth_did(monkeypatch):
    monkeypatch.setattr(_pc, "PC_TRADE_GEN2_MIN_CLIENT", "9.0.0")
    assert _propose(monkeypatch, ",".join(_ids(16, 0xF1)), VC) == (422, "bad_request")
    assert _propose(monkeypatch, ",".join(_ids(15, 0xF1)), VC) == "db"


@pytest.mark.parametrize("caps,on,want", [(False, True, 3), (True, False, 3), (True, True, 15), (False, False, 3)])
def test_c2_the_bound_the_read_answers(monkeypatch, caps, on, want):
    m = _main()
    monkeypatch.setattr(_pc, "PC_TRADE_GEN2_MIN_CLIENT", "9.0.0" if on else None)
    assert m._pc_trade_bounds(caps)["prints_per_side_max"] == want
    assert m._pc_trade_bounds()["prints_per_side_max"] == 3


def test_c3c_a_cards_only_second_generation_proposal_wants_the_version():
    src = _src("_pc_trade_propose_tx")
    assert "elif max(len(give_ids), len(get_ids)) > int(_pc.PC_TRADE[\"prints_per_side_max\"]):" in src
    gate = _src("_pc_trade_propose_gen2_gate")
    assert "counterparty_outdated" in gate and "_mod_version_at_least" in gate


class _LockDb:
    def __init__(self):
        self.order = []

    async def execute(self, stmt, params=None):
        self.order.append(params["print"])

        class _R:
            def mappings(self):
                return self

            def first(self):
                return None
        return _R()


def test_c6_the_prints_are_locked_in_one_ascending_order_whatever_the_sides():
    """Two accepts that share prints take them in one global order (ascending
    id over both sides together), so no two wait on each other in a ring."""
    m = _main()
    a, b = _ids(15, 0x50), _ids(15, 0x40)
    db = _LockDb()
    asyncio.run(m._pc_trade_lock_prints(db, list(reversed(a)) + b))
    assert db.order == sorted(a + b) and len(db.order) == 30


# ------------------------- ADD3 R1: every enforced limit counts both generations

@pytest.mark.parametrize("fn", ["_pc_trade_open_counts", "_pc_trade_executed_counts", "_pc_trade_gold_received"])
def test_r1_the_enforced_counts_take_no_generation_filter(fn):
    """open sent, open received, proposals a day, executed a day (party and
    pair) and the gold received caps count every trade of both generations,
    whatever the caller states: no generation term and no caller's word."""
    src = _src(fn)
    for term in ("_pc_trade_gen1_only_sql", "cardinality(", "a_gold = 0", "b_gold = 0", "gen2_caps",
                 "TRADE_GEN2_CAPS", "no_gold"):
        assert term not in src, (fn, term)


def test_r1_the_read_filter_is_called_by_the_read_alone():
    import inspect
    full = inspect.getsource(_main())
    assert full.count("_pc_trade_gen1_only_sql(") == 3      # its definition and the read's two forms
    read = _src("_pc_trades_read_tx")
    assert read.count("_pc_trade_gen1_only_sql(") == 2
