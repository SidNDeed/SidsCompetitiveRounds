"""EVIDENCE-FORGET-1, second commit: what an account's deletion takes out of the
fair-play records (backend/api/evidence_forget.py), and what it leaves.

It wants LADDER_TEST_PG_DSN. The scene is
deletion_scene.py's: G is deleted, L played G, C and D are the control.
"""
import json
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import deletion_scene as ds
import evidence_forget as ef
import flag_evidence
import flag_unfound_pg as fuf
import main
import review_rules as rr
import team_evidence_fixtures as tfx
import test_alt_signals_delete_pg as ad
import test_title_ladder_hooks_live as lh
from test_alt_signals_delete_pg import case, secret  # noqa: F401 -- fixtures

LEFT_OF_L = {"both", "combat", "window_b", "pair_b"}         # the findings of the scene that stay for L


@pytest.fixture(autouse=True)
def _fresh(case, monkeypatch):  # noqa: F811
    """No deletion of an earlier test is owed, held or remembered in this one. The second look for a Steam id
    comes in the first sweep, and every deletion here is one from before the file came into force."""
    monkeypatch.setattr(ef, "LATER_S", 0)
    monkeypatch.setattr(ef, "IN_FORCE", datetime.now(timezone.utc) + timedelta(days=1))

    async def body(sm):
        for t in (*ds.OWN, "seat_evidence_findings", "flagged_matches", "player_bans", "deleted_steam_ids"):
            await ds.do(sm, "DELETE FROM " + t)
    ad._with(case, body)
    ef._LATER.clear()


async def _sweep(sm):
    out = await ef.sweep(sm, main._hash_steam_id, main._modlog_scrub_records)
    assert "done" in out, out
    return out


async def _name(sm, pid):
    return await ds.one(sm, "SELECT steam_id FROM players WHERE id = :p", p=pid)


async def _later(sm, days):
    """Time passes: every deletion and every flag were `days` earlier."""
    for sql in ("UPDATE players SET deleted_at = deleted_at - make_interval(days => :d) WHERE deleted_at IS NOT NULL",
                "UPDATE deleted_steam_ids SET deleted_at = deleted_at - make_interval(days => :d)",
                "UPDATE flagged_matches SET created_at = created_at - make_interval(days => :d)"):
        await ds.do(sm, sql, d=days)


async def _before_the_patch(sm, pid, sid):
    """An account deleted before this file: renamed, in the ledger, nothing else."""
    at = datetime.now(timezone.utc)
    await ds.do(sm, "UPDATE players SET steam_id = :t, deleted_at = :a WHERE id = :p",
                t="deleted_" + uuid.uuid4().hex[:8], a=at, p=pid)
    await ds.do(sm, "INSERT INTO deleted_steam_ids (steam_id_hash, deleted_at) VALUES (:h, :a)",
                h=main._hash_steam_id(sid), a=at)


async def _review(sm, flag, word):
    await ds.do(sm, "UPDATE flagged_matches SET reviewed_at = now(), review_action = :w WHERE id = :f", w=word, f=flag)


async def _flag(sm, flag):
    async with sm() as db:
        r = (await db.execute(text(
            "SELECT player_steam_ids ids, flag_details d, discord_posted_at at, reviewed_by_steam_id by_ "
            "  FROM flagged_matches WHERE id = :i"), {"i": flag})).mappings().one()
    return types.SimpleNamespace(ids=list(r["ids"]), det=ds.jv(r["d"]), at=r["at"], by=r["by_"])


async def _found(sm, game):
    async with sm() as db:
        return {n: ds.jv(d) for n, i in game.found.items() for (d,) in (await db.execute(
            text("SELECT details FROM seat_evidence_findings WHERE id = :i"), {"i": i})).all()}


async def _all_of(sm, pid):
    """The account's rows, and the findings that say something of it."""
    return sum((await ds.own(sm, pid)).values()) + sum((await ds.said_of(sm, pid)).values())


# -- the account's own ------------------------------------------------------------------------------

@pytest.mark.parametrize("table", sorted(ds.OWN))
def test_the_accounts_own_rows_go_and_the_others_stay(case, secret, table):  # noqa: F811
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        before = [await ds.own(sm, p[n]) for n in "GLC"]
        ans = await ad._delete(sm, s["G"])
        dealt = await ds.one(sm, "SELECT count(*) FROM card_hand_outside WHERE dealer_player_id = :p", p=p["G"])
        return ans, before, [await ds.own(sm, p[n]) for n in "GLC"], dealt
    ans, before, (gone, living, control), dealt = ad._with(case, body)
    assert ans["status"] == "anonymized" and before[0][table] > 0
    assert gone[table] == 0 and dealt == 0
    # of L goes only the hand that G dealt
    assert living[table] == before[1][table] - (table == "card_hand_outside") and control[table] == before[2][table]


def test_what_is_about_the_other_player_alone_stays_byte_for_byte(case, secret):  # noqa: F811
    """L's records of games with G hold no text of G here, so they stay whole."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm)
        got = []
        for _n in range(2):
            rows = [await ds.about(sm, p["L"], but=p["G"])]
            for kind in ds.KINDS:
                rows.append(await ds.one(sm, "SELECT CAST(e AS text) FROM %s e WHERE id = :i" % ds.TABLE[kind],
                                         i=one.recs[kind]))
                rows.append(await ds.one(sm, "SELECT CAST(e AS text) FROM team_evidence e WHERE id = :i",
                                         i=one.team[kind]))
            got.append(rows)
            if not _n:
                await ad._delete(sm, s["G"])
        return got
    before, after = ad._with(case, body)
    assert None not in before and sum(map(len, before[0].values())) > 5
    assert after == before


def test_a_finding_keeps_what_it_says_of_the_other_player(case, secret):  # noqa: F811
    async def body(sm):
        s, _p, one, two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        return await _found(sm, one), await _found(sm, two)
    living, control = ad._with(case, body)
    assert set(living) == LEFT_OF_L and len(control) == 7
    assert living["both"]["items"] == living["combat"]["items"] == [{"v": 2}]
    assert len(living["both"]["subject_is_lo"]) == 1 and control["both"]["items"] == [{"v": 1}, {"v": 2}]


def test_the_items_of_a_pair_are_told_apart_by_the_side():
    lo, hi = "a" * 8, "b" * 8
    day = types.SimpleNamespace(rule=lambda _r: types.SimpleNamespace(
        sitting=(types.SimpleNamespace(name="sitting.rate_vs_own"),)))

    def cut(domain, scope, key, pid, gone, sides=(True, False, None), rs=day):
        det = {"items": [{"v": i + 1} for i in range(len(sides))], "subject_is_lo": list(sides)}
        if domain == "mode":
            det["player"] = key.split("|")[-1]
        out = ef.finding_without(rs, {"rule_id": "r1", "domain": domain, "scope": scope, "dedup_key": key,
                                      "details": det}, pid, gone)
        return [i["v"] for i in out["items"]] if out else out
    pair = "%s|%s" % (lo, hi)
    assert cut("seat", "game", "k|" + pair, lo, {lo}) == [2, 3]            # who is not named stays with L
    assert cut("seat", "game", "k|" + pair, lo, {lo, hi}) == [2]           # nobody is left for item 3
    assert cut("seat", "game", "k|" + pair, lo, {lo}, (True,)) is None
    assert cut("seat", "sitting", pair + "|2026-12-01", hi, {hi}) == [1, 3]
    assert cut("seat", "sitting", pair + "|2026-12-01", hi, {hi}, rs=None) is False   # not told without the rule
    assert cut("seat", "sitting", pair + "|2026-12-01", hi, {lo, hi}, rs=None) is False   # who is held is not known here
    assert cut("card", "sitting", "card win %s|self|one|p|2026-12-01" % lo, lo, {lo}) is None
    assert cut("mode", "game", "pair 2v2|g|combat|%s" % lo, lo, {lo}) is None
    assert cut("mode", "game", "pair 2v2|g|combat|%s" % lo, hi, {hi}) == [1, 2, 3]        # about somebody else


def test_a_days_finding_waits_for_its_rule(case, secret, monkeypatch):  # noqa: F811
    """Without a rule set nobody can say whom an item of a day is about: the finding stays and is owed."""
    rule = types.SimpleNamespace(sitting=(types.SimpleNamespace(name="sitting.rate_vs_own"),))
    loaded = {"rs": None}
    monkeypatch.setattr(rr, "current_rules", lambda: types.SimpleNamespace(ruleset=loaded["rs"]))

    async def body(sm):
        s, p, one, _two = await ds.scene(sm)
        key = "|".join([*sorted((str(p["G"]), str(p["L"]))), str(ds.DAY)])
        async with sm() as db:
            await ds.finding(db, "sitting", "seat", key, {"items": [{"subject_is_lo": True}, {"subject_is_lo": False}]},
                             one.match)
            await db.commit()
        await ad._delete(sm, s["G"])

        async def day():
            return ds.jv(await ds.one(sm, "SELECT details FROM seat_evidence_findings WHERE dedup_key = :k", k=key))["items"]
        first = await _sweep(sm), await day()
        loaded["rs"] = types.SimpleNamespace(rule=lambda _i: rule)
        return first, (await _sweep(sm), await day()), str(p["L"]) < str(p["G"])
    (out, items), (again, cut), l_lo = ad._with(case, body)
    assert (out["left"], out["done"]) == (1, 0) and len(items) == 2
    assert (again["left"], again["done"]) == (0, 1) and cut == [{"subject_is_lo": l_lo}]


# Every kind of finding: (scope, domain, the form of its key, how many of its three items the first of the two
# deletions leaves). `pair` is the two players, `b` the one who is deleted last.
FINDING_KINDS = {
    "seat, a game": ("game", "seat", "made_up_000001|{pair}", 2),
    "seat, a day": ("sitting", "seat", "{pair}|{day}", 3),        # told by its rule: it waits whole
    "identity clock, a game": ("game", "seat", "identity made_up_000001|{pair}", 2),
    "card, a game": ("game", "card", "card made_up_000001|{pair}", 2),
    "card, a window": ("sitting", "card", "card win {b}|other|one|p|{day}", 3),
    "combat, a game": ("game", "combat", "combat made_up_000001|{pair}", 2),
    "team, a game": ("game", "mode", "pair 2v2|{game}|combat|{b}", 3),
    "mode rule, a day": ("sitting", "mode", "mode ffa|{b}|{day}", 3),
}


@pytest.mark.parametrize("review", ["false_positive", "confirmed_cheat", "none"])
@pytest.mark.parametrize("kind", sorted(FINDING_KINDS))
def test_a_finding_of_a_retired_rule_goes_with_the_last_of_its_players(  # noqa: F811
        case, secret, monkeypatch, kind, review):
    """The rule set that is loaded does not have the finding's rule. G deletes, then L does. Behind the second one no
    finding stands, of any kind; a flag it raised keeps its row, its rule and its verdict."""
    scope, domain, form, items_left = FINDING_KINDS[kind]
    monkeypatch.setattr(rr, "current_rules", lambda: types.SimpleNamespace(
        ruleset=types.SimpleNamespace(rule=lambda _i: None)))

    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=review)
        lo, hi = sorted((str(p["G"]), str(p["L"])))
        g_lo, game = lo == str(p["G"]), uuid.uuid4()
        key = form.format(pair="%s|%s" % (lo, hi), day=ds.DAY, b=p["L"], game=game)
        said = {"items": [{"v": 1}, {"v": 2}, {"v": 3}], "subject_is_lo": [g_lo, not g_lo, None]}
        if domain == "mode":
            said["player"] = str(p["L"])
        async with sm() as db:
            i = await ds.finding(db, scope, domain, key, said, None if domain == "mode" else one.match, one.flag,
                                 **({"mode": "2v2", "game": game} if domain == "mode" else {}))
            await db.commit()

        async def now():
            det = await ds.one(sm, "SELECT details FROM seat_evidence_findings WHERE id = :i", i=i)
            return None if det is None else [it["v"] for it in ds.jv(det)["items"]]
        out = []
        for who in "GL":
            await ad._delete(sm, s[who])
            swept = await _sweep(sm)
            out.append((await now(), swept["left"]))
        flag = None if one.flag is None else (await _flag(sm, one.flag), await ds.one(
            sm, "SELECT review_action FROM flagged_matches WHERE id = :i", i=one.flag))
        return out, flag, await _sweep(sm)
    ((first, owed), (last, _n)), flag, again = ad._with(case, body)
    assert first == ([2, 3] if items_left == 2 else [1, 2, 3]) and owed == int(kind == "seat, a day")
    assert last is None and again["left"] == 0, "%s: the finding stands when nobody is left" % kind
    if flag is not None:
        assert flag[0].det["rule_id"] == "r1" and flag[1] == review and flag[0].at is not None


def test_a_days_finding_of_a_retired_rule_waits_for_the_one_a_flag_holds(case, secret, monkeypatch):  # noqa: F811
    """Both are deleted, and an open flag about L holds L's records: the finding is among them. It goes when the hold
    ends, with G's sweep before and behind that."""
    monkeypatch.setattr(rr, "current_rules", lambda: types.SimpleNamespace(ruleset=None))

    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=None, about_="b")
        key = "|".join([*sorted((str(p["G"]), str(p["L"]))), str(ds.DAY)])
        async with sm() as db:
            await ds.finding(db, "sitting", "seat", key, {"items": [{"subject_is_lo": True}, {"subject_is_lo": False}]},
                             one.match)
            await db.commit()
        for who in "GL":
            await ad._delete(sm, s[who])
        out = []
        for days in (0, ef.HOLD_DAYS - 1, 2):
            await _later(sm, days)
            swept = await _sweep(sm)
            out.append((swept["held"], await ds.one(
                sm, "SELECT count(*) FROM seat_evidence_findings WHERE dedup_key = :k", k=key)))
        return out
    assert ad._with(case, body) == [(1, 1), (1, 1), (0, 0)]


# -- the games' own rows, and the notes ---------------------------------------------------------------

def test_an_older_deletion_loses_the_words_about_its_record_once(case, secret):  # noqa: F811
    """Deleted before this file: the first sweep takes the words of the ranked game's row, and no later one comes back
    for the account. The other player's words stay."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm)
        lo, hi = sorted((p["G"], p["L"]), key=str)
        async with sm() as db:
            await lh._insert(db, "combat_games", {
                "stable_game_key": one.key, "pair_lo": lo, "pair_hi": hi,
                "record_faults": json.dumps({str(p[n]): {"own_gun": ["units"]} for n in "GL"})})
            await db.commit()
        await _before_the_patch(sm, p["G"], s["G"])
        await _later(sm, 5)
        done = [(await _sweep(sm))["done"] for _n in range(3)]
        words = ds.jv(await ds.one(
            sm, "SELECT record_faults FROM combat_games WHERE stable_game_key = :k", k=one.key))
        async with sm() as db:                                # and one that nothing but a team game names
            await lh._insert(db, "team_evidence_games", {
                "mode": "ffa", "game_id": uuid.uuid4(), "seen": json.dumps({str(p["G"]): {"mod_version": "1.41.0"}})})
            await db.commit()
        return done, str(p["L"]), words, [(await _sweep(sm))["done"] for _n in range(2)]
    done, living, words, team = ad._with(case, body)
    assert done == [1, 0, 0] and words == {living: {"own_gun": ["units"]}}
    assert team == [1, 0]


def test_a_team_games_row_keeps_which_players_it_had_and_no_more_of_the_account(case, secret):  # noqa: F811
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        g, el, game, bare = str(p["G"]), str(p["L"]), uuid.uuid4(), uuid.uuid4()
        fault = {"word": "record.twice", "kind": "combat"}
        full = {
            "seen": {g: {"mod_version": "1.41.0"}, el: {"mod_version": "1.41.0"}},
            "states": {g: {"combat": "twice"}, el: {"combat": "given"}},
            "faults": [dict(fault, player=g), dict(fault, player=el)],
            "judged": {"combat": {"records": {g: "twice", el: "given"}, "counts": {"pairs": 1}, "faults_n": 2,
                                  "answered": sorted((g, el)), "raised": [g],
                                  "faults": [{"word": "x", "players": [g, el]}, {"word": "y", "players": [el]}]}}}
        async with sm() as db:
            for gid, doc in ((game, full), (bare, {"seen": full["seen"], "judged": {"put_off": "cut"}})):
                await lh._insert(db, "team_evidence_games", {
                    "mode": "2v2", "game_id": gid, **{k: json.dumps(v) for k, v in doc.items()}})
            await db.commit()
        await ad._delete(sm, s["G"])
        got = []
        async with sm() as db:
            for gid in (game, bare):
                row = (await db.execute(text("SELECT seen, states, faults, judged FROM team_evidence_games "
                                             " WHERE game_id = :i"), {"i": gid})).mappings().one()
                got.append({k: ds.jv(v) for k, v in row.items()})
        return g, el, full, got
    g, el, full, (row, bare) = ad._with(case, body)
    seen = {g: {}, el: {"mod_version": "1.41.0"}}
    assert row["seen"] == seen and row["states"] == {g: {}, el: {"combat": "given"}}
    assert row["faults"] == full["faults"][1:]
    assert row["judged"] == {"combat": {"records": {el: "given"}, "counts": {"pairs": 1}, "faults_n": 2,
                                        "answered": [el], "raised": [], "faults": [{"word": "y", "players": [el]}]}}
    assert bare == {"seen": seen, "states": None, "faults": [], "judged": {"put_off": "cut"}}


@pytest.mark.parametrize("sides,left", [((True, False), [2]), ((False, False), [1, 2])])
def test_the_notes_of_a_finding_go_with_the_account(sides, left):
    """Also when no item was about it: a note says something of the game, and not from whose record."""
    lo, hi, kept = "a" * 8, "b" * 8, ef.se.KEPT_NOTE
    row = {"rule_id": "r1", "domain": "card", "scope": "game", "dedup_key": "card k|%s|%s" % (lo, hi), "details": {
        "items": [{"v": 1, "notes": ["n"]}, {"v": 2, "notes": ["n"]}], "subject_is_lo": list(sides), "notes": ["n", kept]}}
    out = ef.finding_without(None, row, lo, {lo})
    assert out == {"items": [{"v": v, "notes": []} for v in left], "subject_is_lo": [False] * len(left), "notes": [kept]}
    assert ef.finding_without(None, dict(row, details=out), lo, {lo}) == out, "the sweep would find it for ever"


@pytest.mark.parametrize("about,left", [(["11", "22"], ["22"]), (["22", None], ["22", None])])
def test_the_notes_of_a_flag_go_with_the_account(about, left):
    heads = {"11": "(about player 11) v", "22": "(about player 22) v", None: "(about both players, or not known which) v"}
    flag = {"items": [{"v": 1}, {"v": 2}], "about_steam_ids": about,
            "line": "\n".join([ef.se.CUT_WORDS] + [heads[a] for a in about] + ["a note of the game"])}
    out = ef.flag_without(flag, ["11", "22"], "11")
    assert out["about_steam_ids"] == left and len(out["items"]) == len(left)
    assert out["line"] == "\n".join([ef.se.CUT_WORDS] + [heads[a] for a in left])
    assert ef.flag_without(out, ["11", "22"], "11") == out


# -- others' texts ------------------------------------------------------------------------------------

def _fill(v, what):
    """`v` with `what` added to every string in it."""
    if isinstance(v, str):
        return (v + " " + what).strip()
    if isinstance(v, dict):
        return {k: _fill(x, what) for k, x in v.items()} or {"x": what}
    return ([_fill(x, what) for x in v] or [what]) if isinstance(v, list) else v


def test_no_record_of_another_player_holds_the_steam_id(case, secret):  # noqa: F811
    """In every text field of every kind, 1v1 and 2v2; the rest of the record is what it was."""
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        sid, rows = s["G"], {}
        async with sm() as db:
            for kind in ds.KINDS:
                key = "ranked_%s_000009" % uuid.uuid4().hex[:8]
                rec = dict(_fill(ds.single(kind), sid), planted=[sid])
                rows[kind, "single"] = ds.TABLE[kind], rec, await ds.record(
                    db, kind, key, key + "_r1", p["L"], p["G"], rec)
                rec = dict(_fill(tfx.record_for(kind, "2v2", 3), sid), planted=[sid])
                rows[kind, "team"] = "team_evidence", rec, await ds.team(
                    db, key, kind, p["L"], [p["C"], p["G"], None], rec)
            await db.commit()
        await ad._delete(sm, sid)
        out = {}
        for what, (table, rec, rid) in rows.items():
            out[what] = rec, ds.jv(await ds.one(sm, "SELECT payload FROM %s WHERE id = :i" % table, i=rid))
        return sid, await _name(sm, p["G"]), out
    sid, tomb, out = ad._with(case, body)
    for what, (was, now) in out.items():
        said = json.dumps(was, ensure_ascii=False)
        assert said.count(sid) >= 1 and sid not in json.dumps(now), what
        assert now == json.loads(said.replace(sid, tomb)), what


@pytest.mark.parametrize("name", ["System", "m", "lost", "1.41.0", "Made Up Card"])
def test_the_name_is_not_looked_for(case, secret, name):  # noqa: F811
    """A player may be called like a program part, a word of the layout, a build or a card: L's lists stay."""
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ds.do(sm, "UPDATE players SET display_name = :n WHERE id = :p", n=name, p=p["G"])
        recs = {"identity_clock": {"asm": [[name, "4.0", 1]], "plug": [name], "ldir": {"plugins": [1, 1, 0, [[name, "a"]]]},
                                   "hp_all": [1, 1, [name]], "rpc_o": [[name, 3]]},
                "card": {"cards": [[1, name, 0]], "end": name}, "seat": {"build": [name, "", ""], "other_build": name}}
        got = {}
        async with sm() as db:
            for kind, rec in recs.items():
                got[kind] = await ds.record(db, kind, uuid.uuid4().hex[:20], "r", p["L"], p["G"], rec)
            await db.commit()
        await ad._delete(sm, s["G"])
        await _sweep(sm)
        return recs, {k: ds.jv(await ds.one(sm, "SELECT payload FROM %s WHERE id = :i" % ds.TABLE[k], i=i))
                      for k, i in got.items()}
    was, now = ad._with(case, body)
    assert now == was


def test_the_steam_id_alone_and_only_where_no_digit_stands_beside_it():
    rx = ef.id_rx("11")
    assert [rx.sub("t", v) for v in ("11", "911", "at 11.", "11a", "119")] == ["t", "911", "at t.", "ta", "119"]


# -- what was written while the deletion ran ------------------------------------------------------------

@pytest.mark.parametrize("review", [None, "false_positive"])
def test_a_flag_written_beside_the_deletion_loses_the_steam_id(case, secret, review):  # noqa: F811
    """Its writer read the player before the deletion and committed after the deletion had looked."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        async with sm() as db:
            flag = await ds.flag_of(db, one.match, s["G"], s["L"], True, review)
            await db.commit()
        out = await _sweep(sm)
        return s, await _name(sm, p["G"]), out, await _flag(sm, flag)
    s, tomb, out, flag = ad._with(case, body)
    assert flag.ids == [tomb, s["L"]] and s["G"] not in json.dumps(flag.det) and flag.at is not None
    assert (out["held"], out["unsure"]) == (int(review is None), 0) and ef._LATER == {}
    assert len(flag.det["items"]) == (2 if review is None else 1)


def test_a_record_and_a_log_line_written_beside_the_deletion_lose_the_steam_id(case, secret):  # noqa: F811
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        async with sm() as db:
            rec = await ds.record(db, "seat", uuid.uuid4().hex[:20], "r", p["L"], p["G"], {"other_build": s["G"]})
            line = (await lh._insert(db, "admin_actions", {"reason": "about %s here" % s["G"]}))["id"]
            await db.commit()
        await _sweep(sm)
        return (await _name(sm, p["G"]), ds.jv(await ds.one(sm, "SELECT payload FROM seat_evidence WHERE id = :i", i=rec)),
                await ds.one(sm, "SELECT reason FROM admin_actions WHERE id = :i", i=line))
    tomb, rec, line = ad._with(case, body)
    assert rec == {"other_build": tomb} and line == "about %s here" % tomb


def test_the_second_look_waits_and_the_account_waits_with_it(case, secret, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ef, "LATER_S", 60)

    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        async with sm() as db:
            await lh._insert(db, "combat_player_daily", {"subject_player_id": p["G"]})
            await db.commit()
        first = await _sweep(sm), set(ef._LATER), await _all_of(sm, p["G"])
        monkeypatch.setattr(ef, "LATER_S", 0)
        return str(p["G"]), first, (await _sweep(sm), set(ef._LATER), await _all_of(sm, p["G"]))
    pid, (out, later, left), (again, none, after) = ad._with(case, body)
    assert (out["unsure"], out["done"], later, left) == (1, 0, {pid}, 1)
    assert (again["unsure"], again["done"], none, after) == (0, 1, set(), 0)


def test_a_deletion_that_did_not_commit_changes_nothing_later(case, secret):  # noqa: F811
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review="false_positive")
        was = await _flag(sm, one.flag), await _all_of(sm, p["G"])
        ef._LATER[str(p["G"])] = s["G"], datetime.now(timezone.utc)
        out = await _sweep(sm)
        return was, (await _flag(sm, one.flag), await _all_of(sm, p["G"])), out["failed"]
    was, now, failed = ad._with(case, body)
    assert now == was and failed == 0 and ef._LATER == {}


@pytest.mark.parametrize("reporter", "GL")
def test_the_late_writer_of_a_macro_flag_asks_the_ledger(case, secret, reporter):  # noqa: F811
    """It holds the Steam ids it was given before the deletion and may write them seconds later."""
    async def body(sm):
        s, _p, one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        async with sm() as db:
            word = await main._macro_evidence_attach_once(db, {
                "match_id": one.match, "series_id": None, "player_steam_ids": [s["G"], s["L"]],
                "reporter_steam": s[reporter], "fingerprint": uuid.uuid4().hex,
                "details": {"suspect_steam": s[reporter], "reporter_steam": s[reporter]}}, True)
        async with sm() as db:
            return s, word, (await db.execute(text(
                "SELECT player_steam_ids, CAST(flag_details AS text) FROM flagged_matches WHERE match_id = :m"),
                {"m": one.match})).all()
    s, word, rows = ad._with(case, body)
    if reporter == "G":
        assert word == "already_recorded" and rows == []
    else:
        assert word == "recorded" and [list(r[0]) for r in rows] == [["deleted", s["L"]]] and s["G"] not in rows[0][1]


# -- flags ------------------------------------------------------------------------------------------

def test_a_flag_keeps_its_row_without_the_account_and_is_not_posted_again(case, secret):  # noqa: F811
    async def body(sm):
        s, _p, one, two = await ds.scene(sm, review="false_positive")
        await ds.do(sm, "UPDATE flagged_matches SET reviewed_by_steam_id = :s WHERE id = :i", s=s["G"], i=two.flag)
        was = await _flag(sm, one.flag)
        await ad._delete(sm, s["G"])
        return s, was, await _flag(sm, one.flag), await _flag(sm, two.flag)
    s, was, living, control = ad._with(case, body)
    assert living.ids[0].startswith("deleted_") and living.ids[1] == s["L"]
    assert living.det["items"] == [{"v": 2}] and living.det["about_steam_ids"] == [s["L"]]
    assert living.det["line"] == "(about player %s) v=2" % s["L"] and s["G"] not in json.dumps(living.det)
    assert living.at == was.at and was.at is not None
    assert control.ids == [s["C"], s["D"]] and len(control.det["items"]) == 2
    assert control.by.startswith("deleted_"), "a deleted admin is not named as the reviewer"




async def _revision_trigger(sm):
    """Migration 148's own trigger, which the harness passes over: a change of a flag's details raises its revision and
    empties the time it was posted."""
    (made,) = [q for q in lh._split_sql(fuf.read("148_cosmetic_placement_and_macro_evidence.sql"))
               if "CREATE TRIGGER trg_flag_discord_evidence_revision" in q]
    async with sm() as db:
        await (await db.connection()).exec_driver_sql(made)
        await db.commit()


@pytest.mark.parametrize("about_", ["ab", "b"], ids=["both-named", "the-other-one-named"])
def test_a_post_that_waits_for_its_acknowledgement_is_not_made_again(  # noqa: F811
        case, secret, monkeypatch, about_):
    """The bot fetched the flag and Discord took the post; then the deletion takes the name out, and the acknowledgement
    comes after it, with the revision the bot was given. It counts, and the feed has nothing left. Control: new
    evidence, written by anybody else, still raises the revision and makes the flag due."""
    monkeypatch.setenv("API_SECRET_KEY", "made-up")

    async def body(sm):
        await _revision_trigger(sm)
        try:
            return await told(sm)
        finally:
            await ds.do(sm, "DROP TRIGGER trg_flag_discord_evidence_revision ON flagged_matches")

    async def told(sm):
        s, _p, one, two = await ds.scene(sm, review=None, about_=about_)
        await ds.do(sm, "UPDATE flagged_matches SET discord_posted_at = NULL, discord_evidence_revision = 3 WHERE id = :i",
                    i=one.flag)

        async def state(flag):
            async with sm() as db:
                return tuple((await db.execute(text(
                    "SELECT discord_evidence_revision, discord_posted_at IS NULL FROM flagged_matches WHERE id = :i"),
                    {"i": flag})).one())
        fetched, was = await state(one.flag), await _flag(sm, one.flag)
        await ad._delete(sm, s["G"])
        now = await _flag(sm, one.flag)
        between = await state(one.flag)
        async with sm() as db:
            said = await main.acknowledge_recent_flag(
                flag_id=one.flag, evidence_revision=fetched[0], x_internal_key="made-up", db=db)
        before = await state(two.flag)
        await ds.do(sm, "UPDATE flagged_matches SET flag_details = flag_details || CAST(:d AS jsonb) WHERE id = :i",
                    d='{"n": 1}', i=two.flag)
        return s, was, now, fetched, between, said["status"], await state(one.flag), before, await state(two.flag)
    s, was, now, fetched, between, said, after, before, changed = ad._with(case, body)
    assert s["G"] in json.dumps([was.ids, was.det]) and s["G"] not in json.dumps([now.ids, now.det])
    assert now.det != was.det or about_ == "b", "the details did not change: this proves nothing"
    assert fetched == between == (3, True), "the flag must stay due until the post is acknowledged"
    assert said == "acknowledged" and after == (3, False)
    assert before[1] is False and changed == (before[0] + 1, True)


@pytest.mark.parametrize("details,kept", [
    ({"steam_id": "11", "median": 90}, False),                       # about the deleted account
    ({"steam_id": "22", "median": 90}, True),                        # about the other player
    ({"suspect_steam": "22", "reporter_steam": "11", "n": 3}, True),  # the reporter was deleted
    ({"duration_seconds": 40, "triggered_by_match": "m"}, True),      # nobody named, the other one is there
])
def test_the_older_flags_forms(details, kept):
    out = ef._swap(ef.flag_without(details, ["11", "22"], "11"), ef.id_rx("11"), "deleted_x")
    assert "11" not in json.dumps(out) and out.get("account_deleted", False) is (not kept)
    assert out.get("triggered_by_match") == details.get("triggered_by_match")
    # the other one goes too: nobody is left whom it is about
    assert ef.flag_without(out, ["deleted_x", "22"], "22").get("account_deleted") is True


# -- the one hold: an open flag -------------------------------------------------------------------------

@pytest.mark.parametrize("review,about_,held", [
    ("none", "ab", False), ("false_positive", "ab", False), ("confirmed_cheat", "ab", False), (None, "b", False),
    (None, "ab", True), (None, "a", True)])
def test_what_an_open_flag_holds(case, secret, review, about_, held):  # noqa: F811
    """Held or gone, no flag has the Steam id after the deletion: the row's new name stands there."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=review, about_=about_)
        before = await _all_of(sm, p["G"]), await _found(sm, one)
        assert (await ad._delete(sm, s["G"]))["status"] == "anonymized"
        now = await _all_of(sm, p["G"]), await _found(sm, one)
        flag = None if one.flag is None else await _flag(sm, one.flag)
        out = await _sweep(sm)
        return s, await _name(sm, p["G"]), before, now, out, await _all_of(sm, p["G"]), flag
    s, tomb, before, now, out, left, flag = ad._with(case, body)
    assert now == before if held else (now[0] == 0 and set(now[1]) == LEFT_OF_L), "in the deletion itself"
    assert (out["held"], out["done"]) == (int(held), 0) and (left > 0) is held
    if flag is not None:
        said = json.dumps(flag.det)
        assert flag.ids == [tomb, s["L"]] and s["G"] not in said and flag.at is not None
        assert (tomb in said) is held and len(flag.det["items"]) == (len(about_) if held else 1)


@pytest.mark.parametrize("details,said", [
    ({"steam_id": "11"}, True), ({"steam_id": "22"}, False), ({"n": 1}, True),
    ({"items": [1], "about_steam_ids": [None]}, True), ({"items": [1], "about_steam_ids": ["22"]}, False),
    ({"line": "x", "account_deleted": True}, False)])
def test_whom_an_open_flag_is_about(details, said):
    assert ef.holds(details, "11") is said


@pytest.mark.parametrize("how", ["29 days", "31 days", "no cheat", "a cheat", "a ban"])
def test_what_ends_the_hold(case, secret, how):  # noqa: F811
    """The verdict, whichever it is, or 30 days. A ban given after the deletion changes nothing."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=None)
        await ad._delete(sm, s["G"])
        await _later(sm, {"29 days": 29, "31 days": 31}.get(how, 1))
        if how.endswith("cheat"):
            await _review(sm, one.flag, "false_positive" if how == "no cheat" else "confirmed_cheat")
        if how == "a ban":
            await ds.ban(sm, s["G"], hours=99, given=0)
        out, again = await _sweep(sm), await _sweep(sm)
        return (s, await _name(sm, p["G"]), out, again, await _all_of(sm, p["G"]), await _found(sm, one),
                await _flag(sm, one.flag))
    s, tomb, out, again, left, found, flag = ad._with(case, body)
    goes = how not in ("29 days", "a ban")
    assert (out["done"], out["held"], out["unsure"]) == ((1, 0, 0) if goes else (0, 1, 0))
    assert again["done"] == 0 and (left == 0) is goes and (set(found) == LEFT_OF_L) is goes
    assert flag.ids == [tomb, s["L"]] and flag.at is not None
    assert flag.det["items"] == ([{"v": 2}] if goes else [{"v": 1}, {"v": 2}])


def test_a_decided_flag_ends_nothing_while_another_is_open(case, secret):  # noqa: F811
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=None)
        async with sm() as db:
            mid = await ds.match(db, p["G"], p["L"], "ranked_%s" % uuid.uuid4().hex[:8])
            await ds.flag_of(db, mid, s["G"], s["L"], True, "false_positive")
            await db.commit()
        await ad._delete(sm, s["G"])
        first = (await _sweep(sm))["held"]
        await _review(sm, one.flag, "false_positive")
        return first, (await _sweep(sm))["done"], await _all_of(sm, p["G"])
    assert ad._with(case, body) == (1, 1, 0)


def test_the_staffs_page_shows_the_flag_and_no_ban_can_be_put_on_the_name(case, secret):  # noqa: F811
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=None)
        await ad._delete(sm, s["G"])
        async with sm() as db:
            (row,) = await flag_evidence.fetch_flag_context_rows(
                db, "fm.id = CAST(:id AS uuid)", {"id": str(one.flag)}, "fm.created_at", 1)
        return s, await _name(sm, p["G"]), flag_evidence.flag_payload(row)
    s, tomb, page = ad._with(case, body)
    assert sorted(page["suspect_steam_ids"]) == sorted([tomb, s["L"]]) and s["G"] not in json.dumps(page, default=str)
    assert main._mod_target_ok(s["L"]) and not main._mod_target_ok(tomb)
    assert main._modlog_named([tomb, s["L"]]) == [s["L"]]


def test_a_banned_accounts_deletion_is_refused_and_nothing_goes(case, secret):  # noqa: F811
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review="confirmed_cheat")
        await ds.ban(sm, s["G"], hours=99)
        was = await _all_of(sm, p["G"]), await _flag(sm, one.flag)
        with pytest.raises(ad.HTTPException) as e:
            await ad._delete(sm, s["G"])
        await _sweep(sm)
        return e.value.status_code, was, (await _all_of(sm, p["G"]), await _flag(sm, one.flag))
    status, was, now = ad._with(case, body)
    assert status == 409 and now == was and was[0] > 0


# -- the sweep ----------------------------------------------------------------------------------------------

def test_a_living_player_and_an_id_never_deleted_are_left_alone(case, secret):  # noqa: F811
    async def body(sm):
        s, p, one, two = await ds.scene(sm, review="false_positive")
        await ds.do(sm, "UPDATE flagged_matches SET flag_details = flag_details || jsonb_build_object('x', "
                        "CAST(:x AS text)) WHERE id = :i", x=ad._sid(), i=two.flag)
        was = await _flag(sm, one.flag), await _flag(sm, two.flag), await _all_of(sm, p["G"])
        out = await _sweep(sm)
        return was, (await _flag(sm, one.flag), await _flag(sm, two.flag), await _all_of(sm, p["G"])), out["done"]
    was, now, done = ad._with(case, body)
    assert now == was and done == 0


def test_a_sum_made_while_the_deletion_ran_goes(case, secret):  # noqa: F811
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await ad._delete(sm, s["G"])
        async with sm() as db:
            await lh._insert(db, "combat_player_daily", {"subject_player_id": p["G"]})
            await db.commit()
        first, left = await _sweep(sm), await _all_of(sm, p["G"])
        return first["done"], left, (await _sweep(sm))["done"]
    assert ad._with(case, body) == (1, 0, 0)


@pytest.mark.parametrize("what,taken", [
    ("nothing", True), ("a decided flag", True), ("an open flag", False), ("an open flag, 31 days", True),
    ("a ban from before", False), ("a ban from before that ended", True), ("a ban from after", True)])
def test_older_deletions_go_together_or_wait_together(case, secret, what, taken):  # noqa: F811
    """G and L were deleted before this file. What holds one of them holds both, since nobody can say whose row it is."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=(None if "open" in what else "false_positive" if "flag" in what
                                                     else "none"), about_="a")
        for n in "GL":
            await _before_the_patch(sm, p[n], s[n])
        await _later(sm, 31 if what.endswith("31 days") else 5)
        if "ban" in what:
            await ds.ban(sm, s["G"], hours=-1 if "ended" in what else 99, given=2 if "after" in what else 9)
        out = await _sweep(sm)
        flag = None if one.flag is None else await _flag(sm, one.flag)
        return s, out, [await _all_of(sm, p[n]) for n in "GL"], flag, (await _sweep(sm))["done"]
    s, out, left, flag, again = ad._with(case, body)
    assert out["unsure"] == (0 if taken else 2) and [n == 0 for n in left] == [taken, taken] and again == 0
    if flag is not None:
        assert flag.ids == ["deleted" if taken else s["G"], "deleted"] and flag.at is not None   # it is about G alone
        assert flag.det.get("account_deleted", False) is taken


def test_a_ban_from_before_keeps_a_decided_flag_too_until_it_ends(case, secret):  # noqa: F811
    """While the ban stands the id in the flag is what tells that there is something to wait for."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review="confirmed_cheat", about_="a")
        await _before_the_patch(sm, p["G"], s["G"])
        await _later(sm, 5)
        await ds.ban(sm, s["G"], hours=99, given=9)
        was = await _flag(sm, one.flag)
        out, now = await _sweep(sm), await _flag(sm, one.flag)
        await ds.ban(sm, s["G"], hours=-1, given=9)
        return s, was, now, out, await _sweep(sm), await _flag(sm, one.flag), await _all_of(sm, p["G"])
    s, was, now, out, again, after, left = ad._with(case, body)
    assert now == was and out["unsure"] == 1
    assert again["unsure"] == 0 and left == 0 and after.ids == ["deleted", s["L"]]


def test_an_open_flag_about_the_other_player_makes_nobody_wait(case, secret):  # noqa: F811
    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review=None, about_="b")
        await _before_the_patch(sm, p["G"], s["G"])
        await _later(sm, 5)
        out = await _sweep(sm)
        return s, out, await _all_of(sm, p["G"]), await _flag(sm, one.flag)
    s, out, left, flag = ad._with(case, body)
    assert out["unsure"] == 0 and left == 0
    assert flag.ids == ["deleted", s["L"]] and flag.det["items"] == [{"v": 2}]


def test_a_deletion_after_this_file_waits_for_nobody(case, secret, monkeypatch):  # noqa: F811
    """G's open flag holds the raw id. C, deleted in the time of this file, has nothing to do with it."""
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm, review=None, about_="a")
        for n in "GC":
            await _before_the_patch(sm, p[n], s[n])
        monkeypatch.setattr(ef, "IN_FORCE", datetime.now(timezone.utc) - timedelta(days=1))
        await ds.do(sm, "DELETE FROM flagged_matches WHERE player_steam_ids @> :c", c=[s["C"]])
        out = await _sweep(sm)
        return out, await _all_of(sm, p["C"])
    out, left = ad._with(case, body)
    assert out["unsure"] == 0 and left == 0


def test_a_flag_about_a_player_seen_again_makes_no_older_account_wait(case, secret):  # noqa: F811
    """The purged id plays again and is flagged now: that flag is about the new row, not about a nameless one. It
    stands with its id while it is open, and loses it when it is decided."""
    async def body(sm):
        s, p, one, _two = await ds.scene(sm)
        for n in "GC":
            await _before_the_patch(sm, p[n], s[n])
        await _later(sm, 5)
        back = await ds.seen_again(sm, s["G"])
        async with sm() as db:
            flag = await ds.flag_of(db, one.match, s["G"], s["L"], True, None, "a")
            await db.commit()
        was = await _flag(sm, flag)
        out, now = await _sweep(sm), await _flag(sm, flag)
        left = [await _all_of(sm, x) for x in (p["G"], p["C"], back)]
        await _review(sm, flag, "false_positive")
        await _sweep(sm)
        return s, was, now, out, left, await _flag(sm, flag)
    s, was, now, out, left, after = ad._with(case, body)
    assert out["unsure"] == 0 and left == [0, 0, 0] and out["held"] == 1 and now == was
    assert after.ids == ["deleted", s["L"]] and s["G"] not in json.dumps(after.det)


def test_the_shared_row_of_nameless_players_is_never_swept(case, secret):  # noqa: F811
    """deleted_nameless stands for many accounts; its age is that of the first need."""
    assert ef.NAMELESS == "deleted_nameless"

    async def body(sm):
        _s, p, one, _two = await ds.scene(sm)
        row = await ad._player(sm, ef.NAMELESS)
        await ds.do(sm, "UPDATE players SET deleted_at = now() - interval '40 days' WHERE id = :p", p=row)
        flags = []
        async with sm() as db:
            for review in (None, "false_positive"):
                mid = await ds.match(db, row, p["L"], "ranked_%s" % uuid.uuid4().hex[:8])
                flags.append(await ds.flag_of(db, mid, ef.NAMELESS, one.sb, True, review))
            await lh._insert(db, "combat_player_daily", {"subject_player_id": row})
            await db.commit()
        was = [await _flag(sm, f) for f in flags], await _all_of(sm, row)
        out = await _sweep(sm)
        now = [await _flag(sm, f) for f in flags], await _all_of(sm, row)
        await ds.do(sm, "UPDATE players SET steam_id = :s WHERE id = :p", s="deleted_" + uuid.uuid4().hex[:8], p=row)
        return was, now, out
    was, now, out = ad._with(case, body)
    assert now == was and [out[k] for k in ("done", "held", "unsure", "left", "failed")] == [0] * 5


@pytest.mark.parametrize("banned", [True, False])
def test_a_deleted_player_seen_again_is_deleted_too(case, secret, banned):  # noqa: F811
    """The row has the raw Steam id (get_or_create_player). A ban from before its deletion holds it like the older ones."""
    async def body(sm):
        sid, other = ad._sid(), ad._sid()
        await ad._player(sm, sid)
        x = await ad._player(sm, other)
        await ad._delete(sm, sid)
        back = await ds.seen_again(sm, sid)
        async with sm() as db:
            await ds.record(db, "seat", uuid.uuid4().hex[:20], "r1", back, x)
            await db.commit()
        if banned:
            await ds.ban(sm, sid, hours=99)
        out = await _sweep(sm)
        return out["unsure"], out["done"], await _all_of(sm, back)
    assert ad._with(case, body) == ((1, 0, 1) if banned else (0, 1, 0))


def test_without_the_server_key_nothing_is_taken(case, secret):  # noqa: F811
    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        await _before_the_patch(sm, p["G"], s["G"])
        return await ef.sweep(sm, None, main._modlog_scrub_records), await _all_of(sm, p["G"]) > 0
    assert ad._with(case, body) == ({"off": "key"}, True) and ef.health_word() == "off=key"


# -- a clean-up that fails ------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["an error", "a held row", "in the texts", "in the flags", "no time left"])
def test_a_failure_costs_the_clean_up_and_never_the_deletion(case, secret, monkeypatch, how):  # noqa: F811
    monkeypatch.setattr(ef, "DELETION_S", 0.5)
    names = how in ("in the texts", "in the flags")

    async def body(sm):
        s, p, one, _two = await ds.scene(sm, review="false_positive")
        await ds.do(sm, "UPDATE seat_evidence SET payload = payload || jsonb_build_object('other_build', "
                        "CAST(:s AS text)) WHERE id = :i", s=s["G"], i=one.recs["seat"])
        failed = word = None
        async with sm() as holder:
            with monkeypatch.context() as m:
                if how == "an error":
                    m.setattr(ef, "FINDINGS_HELD", text("SELECT no_such_column FROM players WHERE :ids IS NULL"))
                elif how == "no time left":
                    m.setattr(ef, "KEPT_S", 99)               # as if the budget left were under what is kept
                elif how == "in the texts":
                    m.setitem(ef.FIND, "seat_evidence", text("SELECT no_such_column FROM players"))
                elif how == "in the flags":
                    m.setattr(ef, "FLAGS", text("SELECT no_such_column FROM players"))
                else:
                    await holder.execute(text("SELECT id FROM seat_evidence_findings FOR UPDATE"))
                ans = await ad._delete(sm, s["G"])
                left = await _all_of(sm, p["G"])
                if names:
                    failed = (await _sweep(sm))["failed"]
                    word = ef.health_word()
            await holder.rollback()
        await _sweep(sm)
        return (ans["status"], left > 0, failed, word, await _all_of(sm, p["G"]), await _name(sm, p["G"]),
                ds.jv(await ds.one(sm, "SELECT payload FROM seat_evidence WHERE id = :i",
                                   i=one.recs["seat"]))["other_build"], await _flag(sm, one.flag), s)
    status, left, failed, word, after, tomb, name, flag, s = ad._with(case, body)
    assert status == "anonymized" and left is (how != "in the texts") and after == 0
    if names:
        assert failed >= 1 and word.startswith("owed=%d failed=%d " % (failed, failed))
    assert name == tomb and flag.ids == [tomb, s["L"]] and flag.det["items"] == [{"v": 2}] and ef._LATER == {}


def test_one_account_that_fails_does_not_stop_the_next(case, secret, monkeypatch):  # noqa: F811
    real = ef.take_out

    async def body(sm):
        s, p, _one, _two = await ds.scene(sm)
        for n in "GC":
            await _before_the_patch(sm, p[n], s[n])
        await _later(sm, 5)

        async def out_(db, pid, *rest):
            if pid == str(p["G"]):
                raise RuntimeError("planted")
            return await real(db, pid, *rest)
        monkeypatch.setattr(ef, "take_out", out_)
        out = await _sweep(sm)
        return out, await _all_of(sm, p["G"]) > 0, await _all_of(sm, p["C"])
    out, left, other = ad._with(case, body)
    assert (out["failed"], out["done"]) == (1, 1) and left and other == 0 and out["oldest_m"] >= 5 * 1440


def test_the_health_word_holds_numbers_alone(case, secret):  # noqa: F811
    async def body(sm):
        s, _p, _one, _two = await ds.scene(sm, review=None)
        await ad._delete(sm, s["G"])
        await _sweep(sm)
    ad._with(case, body)
    parts = [w.split("=") for w in ef.health_word().split()]
    assert [k for k, _v in parts] == ["owed", "failed", "oldest_m", "held", "unsure", "closed_today", "unlooked"]
    assert all(v.isdigit() for _k, v in parts) and dict(parts)["held"] == "1" and int(dict(parts)["closed_today"]) >= 1
