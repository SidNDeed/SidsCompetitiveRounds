"""The readmission route's `entered` step sent as the client sends it: the body
of FfaReadmitEntryRules.RequestBody, which carries a region only at `bind`
(FfaReadmit.Send). Against a local PostgreSQL through cf_pg, with the
fixtures of test_ffa_readmit_pg.

test_ffa_readmit_pg._readmit builds the request model itself and fills the
region in at `bind`, so no step under test here goes through it: every such
step is a JSON text written by _body below and validated by the route's own
request model. The kept censuses here are stored before `entered` arrives; the
client's own order is test_ffa_readmit_entered_peer_pg's.

Every assertion names its control in the first element of its message, as in
test_ffa_readmit_pg.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import main  # noqa: E402
import test_ffa_assembly_pg as A  # noqa: E402
import test_ffa_readmit_pg as R  # noqa: E402

ACTOR = 9   # the returner's new actor number (the seats hold 1 + slot)


def _body(lob, slot, step, n=1, *, actor=None, region=None, game=None):
    """The request text in RequestBody's member order; a member left None is
    left out of the text, never sent as null."""
    out = '{"steam_id":"%s","step":"%s","n":%d' % (lob.sids[slot], step, n)
    if actor is not None:
        out += ',"actor":%d' % actor
    if region is not None:
        out += ',"region":"%s"' % region
    if game is not None:
        out += ',"game":%d' % game
    return out + ',"client_ms":100}'


async def _send(env, lob, raw):
    req = main._AsmReadmitReq.model_validate_json(raw)

    async def go():
        async with env.sm() as db:
            return await main.ffa_lobby_readmit(lob.lid, req, None, db=db)
    return R._fields(await env._call(go))


async def _bound(env):
    """Seat 1 gone in game 1, held, claimed and bound to ACTOR for game 1."""
    lob = await R._held(env)
    await env.at(lob, 90.0)
    _claim, bind = await R._claim_bind(env, lob, 1, 1, ACTOR)
    assert bind["status"] == "admitted_late" and bind["game"] == 1, ("ENT setup bind", bind.body)
    return lob


async def _rdm(env, lob):
    return (await R._rows(env, "ffa_seat_readmissions", lob, 1))[0]


async def _report(env, lob, g, t, *, returner_listed):
    """Game g reported at lobby age t by seat 0, whose census is received at
    that same age (a readmission lobby settles at receipt only the report of
    the seat it elects)."""
    await env.at(lob, t)
    if returner_listed:
        await R._corroborate(env, lob, 1, ACTOR)
    else:
        await env.census_row(lob, 0, [(s, 1 + s, 1, 1) for s in (0, 2, 3)])
    results = {lob.sids[0]: (5, 10), lob.sids[1]: (3, 7),
               lob.sids[2]: (2, 5), lob.sids[3]: (1, 2)}
    a = await env.report(lob, g, results, reporter=lob.sids[0])
    assert a.status == 200, ("ENT report", g, a.status, a.body)
    return await A._mp(env, lob, g)


def _count_paid_seats(env):
    """Record the number of live seats each paid seat of a report was priced
    for. The award loop calls the helper twice for a seat; only the second
    call names the seat's XP before the game, and only that one is counted."""
    seen = []
    real = main._ffa_game_awards

    def awards(**kw):
        if kw.get("old_xp") is not None:
            seen.append(kw["n_live"])
        return real(**kw)

    env.mp.setattr(main, "_ffa_game_awards", awards)
    return seen


def test_entered_without_a_region_is_accepted_and_stands(monkeypatch):
    """The client's own `entered` text: 200 entered, entered_at stamped, one
    ok attempt row."""
    async def body(env):
        lob = await _bound(env)
        await R._corroborate(env, lob, 1, ACTOR)
        raw = _body(lob, 1, "entered", actor=ACTOR, game=1)
        assert raw == ('{"steam_id":"' + lob.sids[1] + '","step":"entered","n":1,'
                       '"actor":9,"game":1,"client_ms":100}'), ("ENT.1 text", raw)
        a = await _send(env, lob, raw)
        assert a.status == 200 and a["status"] == "entered" and a["game"] == 1, \
            ("ENT.1 accepted", a.status, a.body)
        assert (await _rdm(env, lob))["entered_at"] is not None, ("ENT.1 stands",)
        att = await R._attempts(env, lob, 1)
        assert att[-1] == (1, "entered", "ok", None), ("ENT.1 attempt", att)
    R.run_env(monkeypatch, body)


def test_a_returner_is_rated_and_paid_in_the_next_game(monkeypatch):
    """Seat 1 drops in game 1, comes back by the client's own `entered` text
    and plays game 2: rated, with XP and gold, no exclusion reason, and
    counted among the paid seats of game 2. The answer to `entered` is not
    asserted before the reports, so a red here is the report's own rule."""
    async def body(env):
        lob = await _bound(env)
        await R._corroborate(env, lob, 1, ACTOR)
        e = await _send(env, lob, _body(lob, 1, "entered", actor=ACTOR, game=1))
        await _report(env, lob, 1, 96.0, returner_listed=True)
        seen = _count_paid_seats(env)
        rows = await _report(env, lob, 2, 130.0, returner_listed=True)
        row = rows[1]
        assert A._rated(row), ("ENT.2 rated", e.status, e.body, row)
        assert (row["xp_gained"] or 0) > 0 and (row["gold_gained"] or 0) > 0, ("ENT.2 paid", row)
        assert not row["exclusion_reasons"], ("ENT.2 reasons", row["exclusion_reasons"])
        assert seen == [4, 4, 4, 4], ("ENT.2 counted", seen)
        assert all(A._rated(rows[s]) for s in (0, 2, 3)), ("ENT.2 others", rows)
    R.run_env(monkeypatch, body)


@pytest.mark.parametrize("how", ["held", "bound"])
def test_a_return_that_never_completed_is_left_out_of_the_next_game(monkeypatch, how):
    """A seat that never came back (held), and one that bound and never sent
    `entered` (bound): neither rated nor paid in game 2, with the gone rule's
    reason, and game 2 priced for the three others."""
    async def body(env):
        lob = await (R._held(env) if how == "held" else _bound(env))
        listed = how == "bound"
        await _report(env, lob, 1, 96.0, returner_listed=listed)
        seen = _count_paid_seats(env)
        rows = await _report(env, lob, 2, 130.0, returner_listed=listed)
        row = rows[1]
        assert A._unrated(row), ("ENT.3 left out", how, row)
        assert row["exclusion_reasons"] == ["asm_d"], ("ENT.3 reason", how,
                                                       row["exclusion_reasons"])
        assert seen == [3, 3, 3], ("ENT.3 counted", how, seen)
        assert (await _rdm(env, lob))["entered_at"] is None, ("ENT.3 not entered", how)
    R.run_env(monkeypatch, body)


def test_the_fields_each_step_requires(monkeypatch):
    """`bind` without a region or without an actor, and `entered` without an
    actor or without a game: 422, nothing written. The same `bind` with its
    region is then admitted."""
    async def body(env):
        lob = await R._held(env)
        await env.at(lob, 90.0)
        c = await _send(env, lob, _body(lob, 1, "claim"))
        assert c["status"] == "claimed", ("ENT.4 claim", c.status, c.body)
        await R._corroborate(env, lob, 1, ACTOR)
        before = await R._attempts(env, lob, 1)
        for name, kw in (("bind no region", {"step": "bind", "actor": ACTOR}),
                         ("bind no actor", {"step": "bind", "region": lob.region}),
                         ("entered no actor", {"step": "entered", "game": 1}),
                         ("entered no game", {"step": "entered", "actor": ACTOR})):
            step = kw.pop("step")
            a = await _send(env, lob, _body(lob, 1, step, **kw))
            assert a.status == 422, ("ENT.4 " + name, a.status, a.body)
        assert await R._attempts(env, lob, 1) == before, ("ENT.4 no attempt row",)
        row = await _rdm(env, lob)
        assert row["bound_at"] is None and row["entered_at"] is None, ("ENT.4 nothing written",)
        b = await _send(env, lob, _body(lob, 1, "bind", actor=ACTOR, region=lob.region))
        assert b.status == 200 and b["status"] == "admitted_late", ("ENT.4 bind", b.status, b.body)
    R.run_env(monkeypatch, body)


def test_entered_with_a_region_is_unchanged(monkeypatch):
    """A region sent with `entered`: one that is no region code is a 422;
    any region code is accepted, and the seat keeps the region it was bound
    with."""
    async def body(env):
        for region in ("eu", "us"):
            lob = await _bound(env)
            await R._corroborate(env, lob, 1, ACTOR)
            bad = await _send(env, lob, _body(lob, 1, "entered", actor=ACTOR, region="E1", game=1))
            assert bad.status == 422, ("ENT.5 not a code", bad.status, bad.body)
            assert (await _rdm(env, lob))["entered_at"] is None, ("ENT.5 not a code wrote",)
            a = await _send(env, lob, _body(lob, 1, "entered", actor=ACTOR, region=region, game=1))
            assert a.status == 200 and a["status"] == "entered", ("ENT.5 " + region, a.status,
                                                                  a.body)
            assert (await _rdm(env, lob))["entered_at"] is not None, ("ENT.5 stands", region)
            assert (await env.seat(lob, 1))["actor_region"] == "eu", ("ENT.5 seat region", region)
    R.run_env(monkeypatch, body)


def test_entered_without_a_region_keeps_every_other_check(monkeypatch):
    """Without a region the step's own checks answer: not_held before the
    bind, entered_mismatch on another game or actor, and uncorroborated while
    the other seats' stored censuses list the actor as not kept. None of them
    stamps entered_at; the same text is accepted once a census lists the
    actor kept."""
    async def body(env):
        lob = await R._held(env)
        await env.at(lob, 80.0)
        good = _body(lob, 1, "entered", actor=ACTOR, game=1)
        a = await _send(env, lob, good)
        assert a.status == 200 and a["reason"] == "not_held", ("ENT.6 before bind", a.status,
                                                               a.body)
        await R._claim_bind(env, lob, 1, 1, ACTOR)
        for name, raw in (("game", _body(lob, 1, "entered", actor=ACTOR, game=2)),
                          ("actor", _body(lob, 1, "entered", actor=ACTOR - 1, game=1))):
            a = await _send(env, lob, raw)
            assert a.status == 200 and a["reason"] == "entered_mismatch", ("ENT.6 " + name,
                                                                          a.status, a.body)
        await R._corroborate(env, lob, 1, ACTOR, kept=False)
        a = await _send(env, lob, good)
        assert a.status == 200 and a["reason"] == "uncorroborated" and a["retry"] == 1, \
            ("ENT.6 not kept", a.status, a.body)
        assert (await _rdm(env, lob))["entered_at"] is None, ("ENT.6 refused wrote",)
        await R._corroborate(env, lob, 1, ACTOR)
        a = await _send(env, lob, good)
        assert a.status == 200 and a["status"] == "entered", ("ENT.6 then kept", a.status, a.body)
        assert (await _rdm(env, lob))["entered_at"] is not None, ("ENT.6 stands",)
    R.run_env(monkeypatch, body)
