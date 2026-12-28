"""Bans part 2a, FIX-2 classes V and VI: the identity key's lock protocol,
judged by TRANSACTION over the syntax tree of backend/api (ban_sweep_locks).

The protocol. P1: the first taking call of a transaction is ONE call, in
identity_lock_key order, and may block. P2: every later taking call either
(a) asks only for keys the transaction already holds, in the same or a weaker
mode, or (b) is bounded (a lock_timeout budget: 55P03, rollback, the route's
contended answer). Shared then exclusive on one key is an upgrade and counts
as a new key. Under P2 a member of a wait cycle that holds a key and waits out
of order waits a bounded time, so no wait is permanent.

Every segment of a transaction with more than one taking call is in PROOFS,
keyed by its sequence of taking frames, with the entries that reach it. A P2a
proof is a list of syntax facts (the same key expression, no rebinding
between, the mode of each take); a P2b proof names the bounded taker and the
fact that bounds it. A fact the syntax cannot state is a TYPED entry naming the
PostgreSQL test that is red when it is false. Each fact form has a mutant
here: another key expression, a stronger mode, an unbounded new key.
"""
import ast
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ban_sweep_locks as K  # noqa: E402

_CACHE = {}


def _funcs():
    if "f" not in _CACHE:
        _CACHE["f"] = K.functions(K.api_sources())
    return _CACHE["f"]


def _walk():
    if "w" not in _CACHE:
        _CACHE["w"] = K.walk_all(_funcs())
    return _CACHE["w"]


# ---------------------------------------------------------------- the facts

def _fn(name, mod="main", funcs=None):
    return (funcs or _funcs())[mod][name]


def _calls(fn, callee):
    return [c for c in ast.walk(fn) if isinstance(c, ast.Call) and K._name_of(c) == callee]


def _arg(call, sel):
    if isinstance(sel, int):
        return call.args[sel] if len(call.args) > sel else None
    return next((k.value for k in call.keywords if k.arg == sel), None)


def _raw_takes(fn, mod=None):
    """(sid expression, mode) of every taking statement in fn's own body."""
    out = []
    for c in K._own_nodes(fn):
        if isinstance(c, ast.Call) and K.is_taking_statement(c, mod):
            sql = K._sql_text(c, mod)
            params = next((a for a in c.args[1:] if isinstance(a, ast.Dict)), None)
            expr = None
            if params is not None:
                for k, v in zip(params.keys, params.values):
                    if isinstance(k, ast.Constant) and k.value == "sid":
                        expr = ast.unparse(v)
            out.append((expr, "shared" if "_shared" in sql.lower() else "exclusive"))
    return out


def _stores(fn, name):
    return [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == name
            and isinstance(n.ctx, ast.Store)]


def check_fact(fact, funcs=None):
    """None when the fact holds, else the reason it does not."""
    kind, fname = fact[0], fact[1]
    mod = "match_hold" if fname.startswith("mh:") else "main"
    fn = _fn(fname.split(":")[-1], mod, funcs)
    if kind == "arg":                      # every call of callee passes `expect` at sel
        _, _, callee, sel, expect = fact
        cs = _calls(fn, callee)
        got = sorted({ast.unparse(_arg(c, sel)) if _arg(c, sel) is not None else None for c in cs},
                     key=str)
        return None if cs and got == [expect] else f"{fname}: {callee}[{sel}] is {got}, not {expect!r}"
    if kind == "argcall":                  # ... passes a call of `inner` whose kw is `expect`
        _, _, callee, pos, inner, kw, expect = fact
        cs = _calls(fn, callee)
        bad = [c for c in cs if not (isinstance(_arg(c, pos), ast.Call)
                                     and K._name_of(_arg(c, pos)) == inner
                                     and _arg(_arg(c, pos), kw) is not None
                                     and ast.unparse(_arg(_arg(c, pos), kw)) == expect)]
        return None if cs and not bad else f"{fname}: {callee}({inner}({kw}=...)) is not {expect!r}"
    if kind == "nokw":                     # no call of callee passes kw (a gate asks shared only)
        _, _, callee, kw = fact
        cs = _calls(fn, callee)
        return None if cs and all(_arg(c, kw) is None for c in cs) else f"{fname}: {callee} passes {kw}="
    if kind == "raw":                      # every own take keys `expect` in `mode`
        _, _, expect, mode = fact
        takes = _raw_takes(fn, mod)
        return None if takes and set(takes) == {(expect, mode)} else f"{fname}: takes {takes}"
    if kind == "src":                      # the statement stands in the function
        _, _, snippet = fact
        return None if snippet in ast.unparse(fn) else f"{fname}: no {snippet!r}"
    if kind == "bound":                    # its waits run under a lock_timeout budget
        src = ast.unparse(fn)
        missing = [n for n in fact[2:] if n not in src]
        return None if not missing else f"{fname}: no {missing}"
    if kind == "unbound":                  # the name is never rebound in the function
        _, _, name = fact
        n = _stores(fn, name)
        return None if not n else f"{fname}: {name} rebound at {[x.lineno for x in n]}"
    if kind == "once":                     # bound exactly once
        _, _, name = fact
        n = _stores(fn, name)
        return None if len(n) == 1 else f"{fname}: {name} bound {len(n)} times"
    raise AssertionError(fact)


_PC_RAW = lambda route: [  # noqa: E731
    ("raw", route, "steam_id", "exclusive"),
    ("arg", route, "_pc_verified_actor", 1, "steam_id"),
    ("unbound", route, "steam_id"),
    ("raw", "_pc_verified_actor", "steam_id", "shared"),
    ("unbound", "_pc_verified_actor", "steam_id"),
]

_MAIL = [
    ("src", "_mail_lock_identities", "ids = sorted({str(s) for s in steam_ids if s})"),
    ("src", "_mail_lock_identities", "await _identity_lock_many(db, ids)"),
    ("once", "_mail_lock_identities", "ids"),
]

# Item 43's capture take (_quarantine_report -> _qscrub_capture_refused -> _qscrub_take_keys): it runs only
# when window_owned is False, and on that path _quarantine_report has rolled the transaction back first (the
# rollback stands before the capture call in one block, and _window_owned is never rebound): so it is the first
# taking call of a NEW transaction (P1), and never asks a key after the keys taken before it. When
# window_owned is True (the window owner, whose guard holds the report's keys) it does not run.
_CAPTURE = [
    ("src", "_quarantine_report",
     "if not _window_owned:\n            await db.rollback()\n"
     "        _room = (photon_room_id or '')[:64] or None\n"
     "        _body = payload if isinstance(payload, str) else _json.dumps(payload, default=str)\n"
     "        if group_id is not None:\n"
     "            await db.execute(text(\"SELECT pg_advisory_xact_lock(hashtext('mrq:' || CAST(:g AS text)))\"), "
     "{'g': str(group_id)})\n"
     "        _gone = await _qscrub_capture_refused(db, mode, _body, _window_owned)"),
    ("arg", "_quarantine_report", "_qscrub_capture_refused", 3, "_window_owned"),
    ("unbound", "_quarantine_report", "_window_owned"),
    ("src", "_qscrub_capture_refused",
     "if not window_owned and (not await _qscrub_take_keys(db, ids, try_form=True)):"),
    ("unbound", "_qscrub_capture_refused", "window_owned"),
]

# The janitor's rows, each in its own transaction of the pass's own session: a busy key rolls back before the next
# row, a judged row commits, and the per-row handler rolls back or, when its own rollback raises, the pass returns,
# so no later row's take runs while this row's keys may be held. The walk does not end a transaction at a commit or
# a rollback of the function's own session, so it reads the loop as one transaction; these facts are the proof.
_QDIG_ROW_ENDS = ("try_form=True):\n                    await db.rollback()\n                    continue",
                  "                await db.commit()\n            except Exception as ex:")
_QDIG_HANDLER_END = ("                    await db.rollback()\n"
                     "                except Exception as rb:\n"
                     "                    print(f\"[QDIG] pass ended at row {c['id']}: rollback failed: "
                     "{type(rb).__name__}: {rb}\")\n"
                     "                    return filed\n"
                     "        now = time.monotonic()")
_QDIG_END = [("src", "_qdig_janitor_pass", t) for t in _QDIG_ROW_ENDS + (_QDIG_HANDLER_END,)]

# Item 43's action gate (_qscrub_action_gate), the first taking call of Accept and Credit: the open ids of the
# held row, shared, in the one identity order. The ban gate after it (submit_ffa_match's for Accept,
# _qapply_credit's for Credit) asks shared, for the stored report's players and its reporter, read by the strict
# model from the same body; the action gate refuses a row the scrub rewrote, so those ids are among the open
# ids it holds (each players entry's string steam_id, the winner and the reporter). The SQL reading of the open
# ids equals the Python one: the typed test.
_QGATE_TYPED = (
    "the ban gate after item 43's action gate asks only ids the action gate holds shared: the strict report's "
    "players and reporter are among the open ids of an unrewritten held row, read by SQL as by Python",
    "test_delete_held_reports_pg.py::test_pg_m2_the_slot_statements_agree_with_the_python_numbering")
_QGATE = [
    ("arg", "_qscrub_action_gate", "_qscrub_take_keys", 1, "ids"),
    ("nokw", "_qscrub_action_gate", "_qscrub_take_keys", "try_form"),
    ("once", "_qscrub_action_gate", "ids"),
    ("raw", "_qscrub_take_keys", "sid", "shared"),
    ("src", "_qscrub_action_gate", "if rec['slots'] or rec['refs'] or hits:\n"
                                   "        raise _QapplyRefused(409, _QAPPLY_TEXTS['account'], {})"),
    ("src", "_qapply_held", "return (row, body['report'])"),
    ("src", "_qdig_strict_model", "return _held_report_strict(model, _json.dumps(pl))"),
    ("arg", "admin_accept_quarantine", "submit_ffa_match", 0, "report"),
    ("once", "admin_accept_quarantine", "report"),
    ("arg", "submit_ffa_match", "_ban_lock_and_gate", 1, "[p.steam_id for p in report.players]"),
    ("arg", "submit_ffa_match", "_ban_lock_and_gate", "actor", "report.reported_by_steam_id"),
    ("nokw", "submit_ffa_match", "_ban_lock_and_gate", "exclusive"),
    ("unbound", "submit_ffa_match", "report"),
    ("arg", "admin_credit_quarantine", "_qapply_credit", 2, "report"),
    ("once", "admin_credit_quarantine", "report"),
    ("arg", "_qapply_credit", "_ban_lock_and_gate", 1, "[p.steam_id for p in report.players]"),
    ("arg", "_qapply_credit", "_ban_lock_and_gate", "actor", "report.reported_by_steam_id"),
    ("nokw", "_qapply_credit", "_ban_lock_and_gate", "exclusive"),
    ("unbound", "_qapply_credit", "report"),
]

PROOFS = {
    ("pc_dance_select", "_pc_verified_actor"): dict(
        how="P2a", base=True, entries={"main.pc_dance_select"}, facts=_PC_RAW("pc_dance_select")),
    ("pc_motion_upload", "_pc_verified_actor"): dict(
        how="P2a", base=True, entries={"main.pc_motion_upload"}, facts=_PC_RAW("pc_motion_upload")),
    ("pc_portrait_upload", "_pc_verified_actor"): dict(
        how="P2a", base=True, entries={"main.pc_portrait_upload"}, facts=_PC_RAW("pc_portrait_upload")),
    ("_pc_verified_actor", "_pc_claim_daily"): dict(
        how="P2a", base=True, entries={"main.pc_daily_claim"}, facts=[
            ("raw", "_pc_verified_actor", "steam_id", "shared"),
            ("src", "_pc_verified_actor", "select(Player).where(Player.steam_id == steam_id)"),
            ("once", "_pc_verified_actor", "player"),
            ("arg", "pc_daily_claim", "_pc_claim_daily", 1, "player"),
            ("once", "pc_daily_claim", "player"),
            ("src", "_pc_claim_daily", "steam_id = player.steam_id"),
            ("once", "_pc_claim_daily", "steam_id"),
            ("raw", "_pc_claim_daily", "steam_id", "shared")]),
    ("_enrollment_identity_gate", "_enrollment_identity_gate"): dict(
        how="P2a", base=True, entries={"main.invite_accept"}, facts=[
            ("arg", "invite_accept", "_enrollment_identity_gate", 1, "me['steam_id']"),
            ("arg", "invite_accept", "_invite_join_core", 2, "me"),
            ("once", "invite_accept", "me"),
            ("argcall", "_invite_join_core", "_ffa_lobby_join_core", 0, "_FfaLobbyJoinReq",
             "steam_id", "me['steam_id']"),
            ("unbound", "_invite_join_core", "me"),
            ("arg", "_ffa_lobby_join_core", "_enrollment_identity_gate", 1, "req.steam_id"),
            ("unbound", "_ffa_lobby_join_core", "req"),
            ("raw", "_enrollment_identity_gate", "steam_id", "exclusive")]),
    ("_identity_lock_many", "_enrollment_identity_gate"): dict(
        how="P2a", base=True, entries={"main.invite_send"}, facts=_MAIL + [
            ("arg", "invite_send", "_mail_lock_identities", 1, "me['steam_id']"),
            ("arg", "invite_send", "_invite_challenge_core", 2, "me"),
            ("once", "invite_send", "me"),
            ("argcall", "_invite_challenge_core", "_ffa_lobby_create_core", 0, "_FfaLobbyCreateReq",
             "steam_id", "me['steam_id']"),
            ("unbound", "_invite_challenge_core", "me"),
            ("arg", "_ffa_lobby_create_core", "_enrollment_identity_gate", 1, "req.steam_id"),
            ("unbound", "_ffa_lobby_create_core", "req"),
            ("raw", "_enrollment_identity_gate", "steam_id", "exclusive")]),
    ("_identity_lock_many", "_apply_ban_core"): dict(
        how="P2a", base=False,
        entries={"main.admin_ban", "main.admin_moderation_case_act", "main.internal_moderation_case_act"},
        facts=_MAIL + [
            ("arg", "admin_ban", "_mail_lock_identities", 2, "req.target_steam_id"),
            ("arg", "admin_ban", "_apply_ban_core", "target_steam_id", "req.target_steam_id"),
            ("unbound", "admin_ban", "req"),
            ("arg", "_moderation_case_act", "_mail_lock_identities", 2, "subject_sid_pre"),
            ("arg", "_moderation_case_act", "_apply_ban_core", "target_steam_id", "subject_sid_pre"),
            ("once", "_moderation_case_act", "subject_sid_pre"),
            ("raw", "_apply_ban_core", "target_steam_id", "exclusive"),
            ("unbound", "_apply_ban_core", "target_steam_id")]),
    ("_identity_lock_many", "_ban_lock_and_gate"): dict(
        how="P2a", base=False, entries={"main.submit_match"}, facts=[
            ("arg", "submit_match", "_identity_lock_many", 1, "_sids"),
            ("arg", "submit_match", "_ban_lock_and_gate", 1, "_sids"),
            ("arg", "submit_match", "_ban_lock_and_gate", "actor", "report.reported_by_steam_id"),
            ("nokw", "submit_match", "_ban_lock_and_gate", "exclusive"),
            ("src", "submit_match", "if report.reported_by_steam_id not in _sids:\n"
                                    "        raise HTTPException(status_code=400"),
            ("once", "submit_match", "_sids")]),
    ("_ban_lock_and_gate", "place_lobby_bet"): dict(
        how="P2a", base=True, entries={"main.place_lobby_bet", "main.place_discord_lobby_bet"},
        facts=[("arg", "place_lobby_bet", "_ban_lock_and_gate", 1, "[steam_id]"),
               ("arg", "place_lobby_bet", "_ban_lock_and_gate", "exclusive", "[steam_id]"),
               ("raw", "place_lobby_bet", "steam_id", "exclusive"),
               ("unbound", "place_lobby_bet", "steam_id")]),
    ("_identity_lock_many", "_identity_lock_many"): dict(
        how="P2b", base=True,
        entries={"main.ffa_lobby_assembly", "main.ffa_lobby_connect", "main.ffa_lobby_readmit",
                 "main.ffa_lobby_release", "main.ffa_queue_leave", "main.ffa_queue_poll"},
        facts=[("bound", "_identity_lock_many", "SET LOCAL lock_timeout", "55P03",
                "status_code=503")]),
    ("_guard_identities", "_guard_identities"): dict(
        how="P2b", base=True,
        entries={"match_hold.match_hold_bind", "match_hold.match_hold_claim",
                 "match_hold.match_hold_entered", "match_hold.match_hold_mine"},
        facts=[("bound", "mh:_install_database_timeouts", "set_config('lock_timeout'"),
               ("bound", "mh:_bounded_match_db", "async with database_deadline(db)")]
        + [("src", "mh:" + r, "Depends(_bounded_match_db)") for r in
           ("match_hold_bind", "match_hold_claim", "match_hold_entered", "match_hold_mine")]),
    ("_guard_identities", "_ban_lock_and_gate"): dict(
        how="P2a-typed", base=False, entries={"main.submit_ovt_match", "main.submit_team_match"},
        typed=("the report window's guard (_guard_identities, exclusive) holds every id the settle's "
               "gate asks for: the report's players and its reporter",
               "test_ban_sweep_window_pg.py::test_v_the_settle_gate_asks_only_keys_the_window_guard_holds"),
        facts=[("arg", "_settle_ovt_report", "_settle_writer_ban_check", 1, "steams"),
               ("arg", "_settle_team_report", "_settle_writer_ban_check", 1, "steams"),
               ("nokw", "_settle_writer_ban_check", "_ban_lock_and_gate", "exclusive")]),
    # Item 43 (L1 of the stack of 2026-11-29). Each later _qscrub_take_keys below is the capture take (_CAPTURE).
    ("_ban_lock_and_gate", "_qscrub_take_keys"): dict(
        how="P1", base=False,
        entries={"main._ffa_readmit_janitor", "main.admin_accept_quarantine", "main.admin_credit_quarantine",
                 "main.queue_cleanup_loop", "main.submit_ffa_match", "main.submit_team_match"},
        facts=_CAPTURE),
    ("_guard_identities", "_qscrub_take_keys"): dict(
        # submit_ovt_match reaches the pair by a name alone: both modes call _report_window_receive, whose call behind the
        # guard stands under `mode == "team"`. The facts are the same.
        how="P1", base=False, entries={"main.submit_ovt_match", "main.submit_team_match"}, facts=_CAPTURE),
    ("_guard_identities", "_ban_lock_and_gate", "_qscrub_take_keys"): dict(
        how="P2a-typed", base=False, entries={"main.submit_team_match"},
        typed=("the report window's guard (_guard_identities, exclusive) holds every id the settle's "
               "gate asks for: the report's players and its reporter",
               "test_ban_sweep_window_pg.py::test_v_the_settle_gate_asks_only_keys_the_window_guard_holds"),
        facts=[("arg", "_settle_team_report", "_settle_writer_ban_check", 1, "steams"),
               ("nokw", "_settle_writer_ban_check", "_ban_lock_and_gate", "exclusive")] + _CAPTURE),
    ("_qscrub_take_keys", "_ban_lock_and_gate"): dict(
        how="P2a-typed", base=False, entries={"main.admin_accept_quarantine", "main.admin_credit_quarantine"},
        typed=_QGATE_TYPED, facts=_QGATE),
    ("_qscrub_take_keys", "_ban_lock_and_gate", "_qscrub_take_keys"): dict(
        how="P2a-typed", base=False, entries={"main.admin_accept_quarantine", "main.admin_credit_quarantine"},
        typed=_QGATE_TYPED, facts=_QGATE + _CAPTURE),
    # Item 43, the janitor's double take (ruled 2026-11-30): _qdig_janitor_pass takes each candidate row's keys in
    # that row's own transaction, which ends by its commit, by a rollback, or, when the handler's own rollback
    # raises, by the pass's return (_QDIG_END): the next row's take is the first taking call of a new transaction
    # (P1); queue_cleanup_loop reaches the pass through _qdig_janitor_step. Accept's and Credit's second take is
    # the capture take (_CAPTURE).
    ("_qscrub_take_keys", "_qscrub_take_keys"): dict(
        how="P1", base=False,
        entries={"main._qdig_janitor_pass", "main.admin_accept_quarantine", "main.admin_credit_quarantine",
                 "main.queue_cleanup_loop"},
        facts=_QDIG_END + _CAPTURE),
}


def _segments():
    out = {}
    for (entry, tk), _lines in _walk().segments.items():
        out.setdefault(tk, set()).add(entry)
    return out


def test_v_every_multi_call_segment_is_proved_and_every_proof_is_used():
    seg = _segments()
    unproved = {tk: sorted(e) for tk, e in seg.items() if tk not in PROOFS}
    moved = {tk: (sorted(e), sorted(PROOFS[tk]["entries"])) for tk, e in seg.items()
             if tk in PROOFS and e != PROOFS[tk]["entries"]}
    stale = sorted(set(PROOFS) - set(seg))
    assert (unproved, moved, stale) == ({}, {}, []), (unproved, moved, stale)


def test_v_every_proof_fact_holds():
    bad = {tk: r for tk, p in PROOFS.items() for r in [[check_fact(f) for f in p["facts"]]]
           if any(r)}
    assert bad == {}, bad
    # a lane-made sequence ends P1 or P2a only, never by a bound
    assert all(p["how"] != "P2b" for p in PROOFS.values() if not p["base"])


# ---------------------------------------------------------------- mutants

def _mutated(fname, old, new, mod="main"):
    """funcs with fname's source text changed (old must occur once)."""
    src = ast.unparse(_fn(fname, mod))
    assert src.count(old) >= 1, (fname, old)
    node = ast.parse(src.replace(old, new)).body[0]
    funcs = {m: dict(fs) for m, fs in _funcs().items()}
    funcs[mod][fname] = node
    return funcs


def test_v_mutant_another_key_expression_breaks_the_proof():
    m = _mutated("pc_dance_select", "_pc_verified_actor(request, steam_id,",
                 "_pc_verified_actor(request, other_id,")
    facts = PROOFS[("pc_dance_select", "_pc_verified_actor")]["facts"]
    assert [check_fact(f, m) for f in facts if check_fact(f, m)], "another expression went unseen"
    m2 = _mutated("submit_match", "_ban_lock_and_gate(db, _sids,", "_ban_lock_and_gate(db, [x],")
    assert check_fact(("arg", "submit_match", "_ban_lock_and_gate", 1, "_sids"), m2)
    # control: the unchanged tree proves both
    assert not any(check_fact(f) for f in facts)


def test_v_mutant_the_janitor_goes_on_after_a_failed_rollback():
    """Mutant: the handler swallows its rollback's failure and goes on to the next row (the code before the
    ruling): the P1 row's facts fail, so test_v_every_proof_fact_holds turns red. A second mutant drops the judged
    row's commit. Control: the unchanged tree, every fact of the row holds."""
    row = PROOFS[("_qscrub_take_keys", "_qscrub_take_keys")]
    m = _mutated("_qdig_janitor_pass", "                    return filed\n        now = time.monotonic()",
                 "                    pass\n        now = time.monotonic()")
    assert [check_fact(f, m) for f in row["facts"] if check_fact(f, m)], "the swallowed failure went unseen"
    m2 = _mutated("_qdig_janitor_pass", "                await db.commit()\n            except Exception as ex:",
                  "                pass\n            except Exception as ex:")
    assert [check_fact(f, m2) for f in row["facts"] if check_fact(f, m2)], "the dropped commit went unseen"
    assert not any(check_fact(f) for f in row["facts"])


def test_v_mutant_a_stronger_mode_breaks_the_proof():
    m = _mutated("_pc_verified_actor", "pg_advisory_xact_lock_shared(", "pg_advisory_xact_lock(")
    assert check_fact(("raw", "_pc_verified_actor", "steam_id", "shared"), m)
    m2 = _mutated("submit_match", "actor=report.reported_by_steam_id)",
                  "actor=report.reported_by_steam_id, exclusive=_sids)")
    assert check_fact(("nokw", "submit_match", "_ban_lock_and_gate", "exclusive"), m2)


def test_v_mutant_an_unbounded_new_key_turns_the_census_red():
    """A later raw take of another id after the gate: the walk finds a sequence
    no proof names, and the bound fact fails without its budget."""
    planted = ast.parse(
        "async def planted_route(db, a, b):\n"
        "    await _ban_lock_and_gate(db, [a], exclusive=[a])\n"
        "    await db.execute(text('SELECT pg_advisory_xact_lock(hashtext(:sid))'), {'sid': b})\n"
        "    await db.commit()\n").body[0]
    planted.decorator_list = ast.parse("@app.post('/x')\ndef f(): pass").body[0].decorator_list
    funcs = {m: dict(fs) for m, fs in _funcs().items()}
    funcs["main"]["planted_route"] = planted
    w = K.KeyWalk(funcs)
    w.mods = ["main"]
    w.walk_entry("main", "planted_route")
    assert {tk for (_e, tk) in w.segments} == {("_ban_lock_and_gate", "planted_route")}
    assert ("_ban_lock_and_gate", "planted_route") not in PROOFS
    m = _mutated("_identity_lock_many", "lock_timeout", "lock_wait")
    assert check_fact(PROOFS[("_identity_lock_many", "_identity_lock_many")]["facts"][0], m)
    assert check_fact(PROOFS[("_identity_lock_many", "_identity_lock_many")]["facts"][0]) is None
    # control: the commit between two takes ends the segment
    ok = ast.parse(
        "async def planted_ok(db, a, b):\n"
        "    await _ban_lock_and_gate(db, [a], exclusive=[a])\n"
        "    await db.commit()\n"
        "    await db.execute(text('SELECT pg_advisory_xact_lock(hashtext(:sid))'), {'sid': b})\n"
        "    await db.commit()\n").body[0]
    funcs["main"]["planted_ok"] = ok
    w2 = K.KeyWalk(funcs)
    w2.mods = ["main"]
    w2.walk_entry("main", "planted_ok")
    assert w2.segments == {}


# ---------------------------------------------------------------- savepoints, sorts

# The census cannot see a guard. ONE named exemption, checked on every run: _qscrub_capture_refused takes its
# keys only under `if not window_owned and ...`, and the one savepoint that reaches it (_quarantine_report's
# window path) calls _quarantine_report with the literal _window_owned=True, which _quarantine_report hands on,
# never rebound, as window_owned. The exemption admits exactly the failures that vanish when that guarded take
# is taken out, and only while every condition holds.
SAVEPOINT_EXEMPT = dict(
    function="_qscrub_capture_refused", taker="_qscrub_take_keys", guard="not window_owned",
    via="_quarantine_report", param="_window_owned",
    condition="every call of _quarantine_report inside a savepoint body passes _window_owned=True")


def _savepoint_exemption_problems(funcs):
    e = SAVEPOINT_EXEMPT
    out = []
    fn = funcs["main"][e["function"]]
    takes = _calls(fn, e["taker"])
    guarded = [c for n in ast.walk(fn) if isinstance(n, ast.If) and isinstance(n.test, ast.BoolOp)
               and isinstance(n.test.op, ast.And) and ast.unparse(n.test.values[0]) == e["guard"]
               for c in takes if any(c in list(ast.walk(v)) for v in n.test.values[1:])]
    if not takes or len(guarded) != len(takes):
        out.append("%s: a take of %s stands outside `if %s and ...`" % (e["function"], e["taker"], e["guard"]))
    if _stores(fn, "window_owned"):
        out.append("%s: window_owned is rebound" % e["function"])
    via = funcs["main"][e["via"]]
    if [ast.unparse(_arg(c, 3)) if _arg(c, 3) is not None else None
            for c in _calls(via, e["function"])] != [e["param"]] or _stores(via, e["param"]):
        out.append("%s: %s is not handed on unrebound as window_owned" % (e["via"], e["param"]))
    for m, fs in funcs.items():
        for name, f in fs.items():
            for st in K._own_nodes(f):
                if K._is_savepoint_with(st):
                    for c in (x for s in st.body for x in ast.walk(s)):
                        if isinstance(c, ast.Call) and K._name_of(c) == e["via"] and (
                                _arg(c, e["param"]) is None or ast.unparse(_arg(c, e["param"])) != "True"):
                            out.append("%s.%s:%d: %s in a savepoint body without %s=True" % (
                                m, name, c.lineno, e["via"], e["param"]))
    return out


def _savepoint_failures_left(funcs):
    """The census's failures that the exemption does not admit."""
    got = K.savepoint_taker_failures(funcs)
    if _savepoint_exemption_problems(funcs):
        return got
    src = ast.unparse(funcs["main"][SAVEPOINT_EXEMPT["function"]])
    old = "await %s(" % SAVEPOINT_EXEMPT["taker"]
    assert src.count(old) == 1, src
    without = {m: dict(fs) for m, fs in funcs.items()}
    without["main"][SAVEPOINT_EXEMPT["function"]] = ast.parse(src.replace(old, "await _savepoint_exempt_take(")).body[0]
    still = set(K.savepoint_taker_failures(without))
    return [f for f in got if f in still]


def test_v_no_identity_key_is_taken_in_a_savepoint_body():
    assert _savepoint_exemption_problems(_funcs()) == []
    assert _savepoint_failures_left(_funcs()) == []


def test_v_savepoint_exemption_mutant_and_control():
    """Mutant: the savepoint's call passes _window_owned=False: the exemption's
    condition fails and the census's failure stands. Control: the unchanged
    tree, no problem and no failure left."""
    m = _mutated("_quarantine_report", "player_ids=player_ids, _window_owned=True)",
                 "player_ids=player_ids, _window_owned=False)")
    assert _savepoint_exemption_problems(m), "the savepoint caller's False went unseen"
    assert [f for f in _savepoint_failures_left(m) if "main._quarantine_report:" in f], "the failure was admitted"
    m2 = _mutated("_qscrub_capture_refused", "if not window_owned and (not await",
                  "if window_owned or (not await")
    assert _savepoint_exemption_problems(m2), "an unguarded take went unseen"
    assert _savepoint_exemption_problems(_funcs()) == [] and _savepoint_failures_left(_funcs()) == []


def test_v_savepoint_planted_case_and_control():
    planted = ast.parse(
        "async def planted_sp(db, s):\n"
        "    async with db.begin_nested():\n"
        "        await _grant_translator_achievements(db, s)\n").body[0]
    control = ast.parse(
        "async def control_sp(db, s):\n"
        "    await _grant_translator_achievements(db, s)\n"
        "    async with db.begin_nested():\n"
        "        await db.execute(text('SELECT 1'))\n").body[0]
    funcs = {m: dict(fs) for m, fs in _funcs().items()}
    funcs["main"]["planted_sp"] = planted
    funcs["main"]["control_sp"] = control
    got = K.savepoint_taker_failures(funcs)
    assert [g for g in got if "planted_sp" in g] and not [g for g in got if "control_sp" in g], got


def test_v_no_unkeyed_sort_over_ids_that_are_then_locked():
    assert K.unkeyed_sorts(_funcs()) == []
    planted = ast.parse(
        "async def planted_sort(db, ids):\n"
        "    for s in sorted(ids):\n"
        "        await _grant_translator_achievements(db, s)\n").body[0]
    control = ast.parse(
        "async def control_sort(db, ids):\n"
        "    for s in sorted(ids, key=identity_lock_key):\n"
        "        await _grant_translator_achievements(db, s)\n").body[0]
    funcs = {m: dict(fs) for m, fs in _funcs().items()}
    funcs["main"]["planted_sort"] = planted
    funcs["main"]["control_sort"] = control
    got = K.unkeyed_sorts(funcs)
    assert [g for g in got if "planted_sort" in g] and not [g for g in got if "control_sort" in g], got


# ---------------------------------------------------------------- class VI: slow steps

# Each step, the key held across it and its mode, and the step's own time bound.
# The first two stand at the base unchanged. The third holds no key: the walk does
# not read the condition it stands under. The fourth holds one, and has no bound of
# its own: the same file work ran in the same places on the event loop itself.
SLOW_LISTED = {
    ("_pc_lease_drain", "sleep"): (
        "the ban core's (or deletion's) EXCLUSIVE identity key on the target",
        "LEASE_SECONDS + 5 s, plus one sleep of at most 0.25 s"),
    ("_pc_steam_prime", "wait"): (
        "the bot actor's SHARED identity key (_pc_bot_actor)",
        "_PC_STEAM_PRIME_DEADLINE_S = 4.0 s"),
    ("_start", "run_in_executor"): (
        "none: submit_bug_report queues the marker's clear in its `finally` under `if committed`, behind the commit "
        "that gave its SHARED identity key back (_clear_problems)",
        "the call is queued and not awaited; the wait for it is AUTO_LOG_VOLUME_WAIT_S"),
    ("in_lookup", "run_in_executor"): (
        "the actor's SHARED identity key (_pc_verified_actor, _pc_bot_actor), on the routes of SLOW_ENTRIES",
        "no bound of its own; two threads (pc_portrait.LOOKUP_POOL); one folder walk or one file read a call"),
}
# Who reaches the two last ones: another route is another question.
SLOW_ENTRIES = {
    "_start": {"main.submit_bug_report"},
    "in_lookup": {"main." + n for n in (
        "internal_pc_open_pack", "pc_card_face", "pc_collection", "pc_open_pack", "pc_pack_result", "pc_packs_history",
        "pc_trade_accept", "pc_trade_cancel", "pc_trade_decline", "pc_trade_propose", "pc_trades")},
}


def _slow_sites(w):
    return {(where.split(":")[0], step) for (where, step) in K.slow_report(w)}


def test_vi_no_slow_step_under_a_key_but_the_listed_base_sites():
    got = _slow_sites(_walk())
    assert got <= set(SLOW_LISTED), sorted(got - set(SLOW_LISTED))
    assert got == set(SLOW_LISTED), sorted(set(SLOW_LISTED) - got)     # the list is not stale
    reach = {}
    for (where, _step), found in K.slow_report(_walk()).items():
        reach.setdefault(where.split(":")[0], set()).update(entry for entry, _tk in found)
    assert {f: reach[f] for f in SLOW_ENTRIES} == SLOW_ENTRIES, reach


def _clear_problems(fn):
    """What is wrong with the claim that submit_bug_report's `finally` queues work on the volume behind the commit
    alone: each _start in a `finally` stands under `if committed:`, and `committed` becomes true in one place, right
    behind `await db.commit()`."""
    out, seen = [], []

    def walk(node, under):
        if isinstance(node, ast.Call) and K._name_of(node) == "_start":
            seen.append(node.lineno)
            if not under:
                out.append("line %d: queued whether the row is committed or not" % node.lineno)
        for ch in ast.iter_child_nodes(node):
            walk(ch, under or (isinstance(node, ast.If) and ast.unparse(node.test) == "committed" and ch in node.body))
    for t in ast.walk(fn):
        for st in t.finalbody if isinstance(t, ast.Try) else ():
            walk(st, False)
    if len(seen) != 1:
        out.append("%d calls in a `finally`, not 1" % len(seen))
    lists = [v for n in ast.walk(fn) for v in vars(n).values() if isinstance(v, list) and v and isinstance(v[0], ast.stmt)]
    where = [(b[i - 1] if i else None) for b in lists for i, st in enumerate(b) if ast.unparse(st) == "committed = True"]
    if [ast.unparse(p) if p is not None else None for p in where] != ["await db.commit()"]:
        out.append("`committed` becomes true somewhere else than right behind the commit")
    if len(_stores(fn, "committed")) != 2:
        out.append("`committed` is set %d times, not at the start and behind the commit" % len(_stores(fn, "committed")))
    return out


def test_vi_the_bug_reports_marker_is_cleared_behind_the_commit_alone():
    """SLOW_LISTED's `_start` holds no key because of a condition the walk does not read. Two planted changes are seen:
    the condition left out, and the word set in front of the commit."""
    fn = _fn("submit_bug_report")
    assert _clear_problems(fn) == []
    without = copy.deepcopy(fn)
    (cond,) = [n for n in ast.walk(without) if isinstance(n, ast.If) and ast.unparse(n.test) == "committed"
               and "_start(" in ast.unparse(n)]
    cond.test = ast.Constant(True)
    assert any("queued whether" in p for p in _clear_problems(without)), _clear_problems(without)
    early = copy.deepcopy(fn)
    (body, i) = next((v, i) for n in ast.walk(early) for v in vars(n).values() if isinstance(v, list)
                     for i, st in enumerate(v) if isinstance(st, ast.stmt) and ast.unparse(st) == "committed = True")
    body[i - 1], body[i] = body[i], body[i - 1]
    assert any("somewhere else" in p for p in _clear_problems(early)), _clear_problems(early)


def test_vi_planted_slow_step_is_found_and_control_is_not():
    planted = ast.parse(
        "async def planted_slow(db, sid):\n"
        "    await _ban_lock_and_gate(db, [sid], exclusive=[sid])\n"
        "    await asyncio.to_thread(_steam_http_get_json, 'u', 6.0)\n"
        "    await db.commit()\n").body[0]
    control = ast.parse(
        "async def control_slow(db, sid):\n"
        "    await _ban_gate_or_raise(db, sid)\n"
        "    await db.rollback()\n"
        "    await asyncio.to_thread(_steam_http_get_json, 'u', 6.0)\n"
        "    await _ban_lock_and_gate(db, [sid], exclusive=[sid])\n"
        "    await db.commit()\n").body[0]
    funcs = {m: dict(fs) for m, fs in _funcs().items()}
    for f in (planted, control):
        f.decorator_list = ast.parse("@app.post('/x')\ndef f(): pass").body[0].decorator_list
        funcs["main"][f.name] = f
    w = K.KeyWalk(funcs)
    for name in ("planted_slow", "control_slow"):
        w.mods = ["main"]
        w.walk_entry("main", name)
    got = _slow_sites(w)
    assert ("planted_slow", "to_thread") in got and ("control_slow", "to_thread") not in got, got


def test_vi_steam_auth_holds_no_key_across_the_steam_call():
    fn = _fn("steam_auth")
    src = ast.unparse(fn)
    assert "_ban_lock_and_gate(db, [req.steam_id], exclusive=[req.steam_id])" in src
    assert src.index("asyncio.to_thread(_steam_http_get_json") < src.index("_ban_lock_and_gate(")
    assert src.index("await db.rollback()") < src.index("asyncio.to_thread(")
    assert _raw_takes(fn) == []


def _typed_test_failures(proofs):
    """Every TYPED entry names a test function that exists in the named file
    (the test that is red when the typed fact is false)."""
    out = []
    for takers, p in proofs.items():
        if not p["how"].endswith("typed"):
            continue
        fname, _, test = p["typed"][1].partition("::")
        path = os.path.join(HERE, fname)
        names = set()
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                names = {n.name for n in ast.parse(fh.read()).body if isinstance(n, ast.FunctionDef)}
        if test not in names:
            out.append("%s: typed test %s not found" % (takers, p["typed"][1]))
    return out


def test_v_every_typed_entry_names_a_test_that_exists():
    assert _typed_test_failures(PROOFS) == []


def test_v_control_a_typed_entry_naming_a_missing_test_is_red():
    k = next(k for k, p in PROOFS.items() if p["how"].endswith("typed"))
    bad = dict(PROOFS)
    bad[k] = dict(PROOFS[k], typed=(PROOFS[k]["typed"][0], "test_ban_sweep_window_pg.py::test_v_absent"))
    assert _typed_test_failures(bad) == ["%s: typed test %s not found" % (
        k, "test_ban_sweep_window_pg.py::test_v_absent")]
