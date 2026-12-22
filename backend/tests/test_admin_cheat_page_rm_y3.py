"""Lane rm-Y3: the full game view (`/game?full=1`) and the game's record
columns, where round rm found them still wrong. Each test is named after its
item of codex-rm/RM-JUDGED.md: R12 and R13 (a sitting row sharing a finding
key and rule id with a game row), R26 (the view's own fields when no key is
followed), R28 (a stored jsonb string of ordinary text), R29 (a value named
`findings` inside a finding's details or a record), R37 (records with one
receipt time keep the id order).

No database: the lane views are made-up views that read their rows through
the session the page hands them and decode stored values the way the four
real admin views do (json.loads on a str: seat_evidence._jsonv,
combat_evidence._jsonv). The page asks for a view's stored JSON as its own
text (admin_cheat_page._cp_view_as_text), and the stand-in answers it so. Rules, players and keys are MADE UP; the
Steam ids are Sid's own test accounts."""
import json

import pytest
from sqlalchemy import text

import admin_cheat_page as cp
import cp_active  # noqa: E402
import test_admin_cheat_page_fix_a as fa
import test_admin_cheat_page_r2_XS as xs

PA, PB, MID, ROOM = xs.PA, xs.PB, xs.MID, xs.ROOM
STEAM_A, STEAM_B = xs.STEAM_A, xs.STEAM_B
OTHER_MID = "1b2c3d4e-0000-4000-8000-000000000002"
LANES = ("seat", "card", "combat", "identity_clock")       # written out: the four lanes of the page
OBJ = {"items": [{"seat": 0, "n": 1}]}
R_ONE, R_TWO = "r0y3a0001", "r0y3a0002"

# the made-up views' own statements (answered by _World below)
V_FIND = ("SELECT rule_id, rules_rev, details, flag_id FROM seat_evidence_findings "
          "WHERE scope = 'game' AND dedup_key = :k ORDER BY rule_id")
V_REC = ("SELECT id, attach_key, seat_player_id, other_player_id, payload FROM made_up_lane_records "
         "WHERE stable_game_key = :k")


def _rule(rid):
    return xs._Rule(id=rid, when=xs._cmp("ic.seat.gdig_not_ok"), show=[("n", xs._m("ic.seat.gdig_not_ok"))])


def _dk(lane):
    return cp.view_finding_key(lane, "key1", PA, PB)


class _World(fa._World):
    """fa._World (the page's own statements), plus the views' statements:
    V_FIND answers the GAME-scope stored rows of a finding key from `store`
    (every stored row, of any game: the real views' WHERE scope = 'game' AND
    dedup_key = :k), V_REC the lane's records' payloads."""

    def __init__(self, listed, store, payloads=()):
        super().__init__(findings=listed)
        self.store = list(store)
        self.payloads = list(payloads)

    def answer(self, sql, p):
        if sql in (cp._cp_view_as_text(V_FIND), cp._cp_view_as_text(V_REC)):
            assert "AS text)" in sql, sql
        if sql == cp._cp_view_as_text(V_FIND):
            return [dict({k: v for k, v in r.items() if k != "details"}, cp_text_details=json.dumps(r["details"]))
                    for r in self.store if r["scope"] == "game" and r["dedup_key"] == p["k"]]
        if sql == cp._cp_view_as_text(V_REC):
            return [{"id": 10 + i, "attach_key": ROOM, "seat_player_id": PA, "other_player_id": PB,
                     "cp_text_payload": json.dumps(x)} for i, x in enumerate(self.payloads)]
        return super().answer(sql, p)


def _views(monkeypatch):
    """Each lane's admin view replaced by a made-up view that reads through
    the session it is handed. A read naming neither a match nor a key (the
    real views then read no key) answers the view's own fields alone."""
    import card_evidence
    import combat_evidence
    import identity_clock_evidence
    import seat_evidence as se
    mods = {"seat": (se, "admin_view"), "card": (card_evidence, "admin_view"),
            "combat": (combat_evidence, "admin_view"), "identity_clock": (identity_clock_evidence, "ice_admin_view")}
    calls = []

    def view_of(lane):
        async def view(db, **kw):
            calls.append((lane, kw.get("match_id"), kw.get("stable_game_key")))
            shell = {"review_rules": "rev1", "shell_of": lane, "labels": {"findings": [6]}, "games": []}
            if kw.get("match_id") is None and kw.get("stable_game_key") is None:
                return shell
            fs = (await db.execute(text(V_FIND), {"k": _dk(lane)})).mappings().all()
            recs = (await db.execute(text(V_REC), {"k": "key1"})).mappings().all()
            game = {"stable_game_key": "key1", "match_id": MID, "comparison": {"findings": [4, 5]},
                    "records": [{"seat_steam_id": STEAM_A, "other_steam_id": STEAM_B,
                                 "attach_key": r["attach_key"],
                                 "record": se._jsonv(r["payload"])} for r in recs],
                    "findings": [{"rule_id": f["rule_id"], "rules_rev": f["rules_rev"],
                                  "details": se._jsonv(f["details"]), "posted_flag_id": None} for f in fs]}
            return dict(shell, games=[game])
        return view
    for lane, (mod, name) in mods.items():
        monkeypatch.setattr(mod, name, view_of(lane))
    return calls


def _full_game(monkeypatch, listed, store, payloads=(), rules=(R_ONE, R_TWO)):
    _views(monkeypatch)
    rs = xs._RS([_rule(r) for r in rules])
    cp_active.use(monkeypatch, lambda: ("loaded", rs, None))

    async def _no_audit(*a, **k):
        return None
    monkeypatch.setattr(cp, "audit", _no_audit)
    body = xs._run(cp.build_game(fa._DB(_World(listed, store, payloads)), xs._Req(match_id=MID, full="1"),
                                 {"account_id": "x"}))
    items = {it["id"]: it for it in body["both"] + [x for c in body["columns"]
                                                    for x in c["findings"] + c["witnessed"]]}
    return body, items


def _shown(body, lane):
    return [(f["rule_id"], f) for g in body["views"][lane]["games"] for f in g["findings"]]


# -- R12: the allowlist is the game's GAME-scope rows ----------------------------------------------

def test_rm_y3_r12_a_sitting_row_sharing_key_and_rule_admits_no_other_games_finding(monkeypatch):
    # B (MID) lists a SITTING row whose finding key and rule id equal those of A's retained GAME row (stored
    # with OTHER_MID). The lane views list game-scope rows by finding key alone, so the view shows A's row;
    # B's answer may show only findings stored with B's id (ORDER-R2 ruling 12).
    for lane in LANES:
        a_game = xs._row(R_ONE, OBJ, scope="game", dk=_dk(lane), id=900, match_id=OTHER_MID)
        b_sit = xs._row(R_ONE, OBJ, scope="sitting", dk=_dk(lane), id=901)
        b_game = xs._row(R_TWO, OBJ, scope="game", dk=_dk(lane), id=902)
        body, items = _full_game(monkeypatch, [b_game, b_sit], [a_game, b_sit, b_game])
        assert sorted(items) == [901, 902], lane           # baseline: B's page lists its own two rows
        # control: B's own game row under the same key is shown; A's is not
        assert [rid for rid, _f in _shown(body, lane)] == [R_TWO], (lane, _shown(body, lane))


# -- R13: the id lookup is the game's GAME-scope rows ----------------------------------------------

def test_rm_y3_r13_an_older_readable_sitting_row_lends_no_id_to_an_unreadable_game_finding(monkeypatch):
    # B lists its game row 950 (stored details a jsonb STRING holding object text: the page reads it
    # unreadable) and an older sitting row 940 with the same finding key and rule id, readable. The newest-
    # first list puts 940 last; the view's entry for the game row must still be shown unreadable (C25).
    for lane in LANES:
        game = xs._row(R_ONE, json.dumps(OBJ), scope="game", dk=_dk(lane), id=950)
        sit = xs._row(R_ONE, OBJ, scope="sitting", dk=_dk(lane), id=940)
        body, items = _full_game(monkeypatch, [game, sit], [game, sit])
        assert items[950]["unreadable"] is True, lane       # baseline: the page reads the game row unreadable
        shown = _shown(body, lane)
        assert [rid for rid, _f in shown] == [R_ONE], (lane, shown)
        assert shown[0][1]["details"] is None and shown[0][1]["unreadable"] is True, (lane, shown)


def test_rm_y3_r13_an_older_unreadable_sitting_row_lends_no_id_to_a_readable_game_finding(monkeypatch):
    # the same lookup the other way round (red on 253d5f39 too): the sitting row's id made the view show the
    # readable game finding unreadable
    game = xs._row(R_ONE, OBJ, scope="game", dk=_dk("seat"), id=950)
    sit = xs._row(R_ONE, json.dumps(OBJ), scope="sitting", dk=_dk("seat"), id=940)
    body, items = _full_game(monkeypatch, [game, sit], [game, sit])
    assert items[950]["unreadable"] is False
    shown = _shown(body, "seat")
    assert shown[0][1]["details"] == OBJ and "unreadable" not in shown[0][1], shown


# -- R26: no key followed, the view's own fields stay ----------------------------------------------

def test_rm_y3_r26_a_lane_with_every_key_over_the_pair_cap_keeps_its_views_own_fields(monkeypatch):
    calls = _views(monkeypatch)
    follow = {"seat": ([], 1), "card": (["key1"], 1), "combat": ([], 0), "identity_clock": ([], 3)}
    db = fa._DB(_World([], []))
    out = xs._run(cp.lane_views(db, MID, None, ROOM, {STEAM_A, STEAM_B}, follow, (PA, PB), frozenset()))
    for lane in ("seat", "identity_clock"):              # every key cut
        assert out[lane]["review_rules"] == "rev1" and out[lane]["shell_of"] == lane, (lane, out[lane])
        assert out[lane]["labels"] == {"findings": [6]}, out[lane]
        assert out[lane]["games"] == [] and out[lane]["keys_cut"] is True, out[lane]
    # the shell read names no key: no key over the cap was read
    assert [c for c in calls if c[0] in ("seat", "identity_clock")] == [("seat", None, None),
                                                                     ("identity_clock", None, None)], calls
    # controls: a followed key and a match read carry the view's own fields as before
    assert out["card"]["review_rules"] == "rev1" and out["card"]["keys_cut"] is False
    assert out["combat"]["review_rules"] == "rev1" and out["combat"]["keys_total"] == 0


# -- R28: a stored jsonb string of ordinary text ---------------------------------------------------

def test_rm_y3_r28_a_stored_string_of_ordinary_text_leaves_the_lanes_other_findings_shown(monkeypatch):
    # the driver hands a jsonb STRING scalar over as a Python str; ordinary text is no JSON text, and each
    # real view decodes it again with json.loads. The lane must stay, the healthy finding shown as read.
    for lane in LANES:
        bad = xs._row(R_ONE, "plain made-up words", scope="game", dk=_dk(lane), id=960)
        ok = xs._row(R_TWO, OBJ, scope="game", dk=_dk(lane), id=961)
        body, items = _full_game(monkeypatch, [ok, bad], [ok, bad])
        assert "error" not in body["views"][lane], (lane, body["views"][lane])
        shown = dict(_shown(body, lane))
        assert items[960]["unreadable"] is True and items[961]["unreadable"] is False, lane
        assert shown[R_TWO]["details"] == OBJ and "unreadable" not in shown[R_TWO], (lane, shown)
        assert shown[R_ONE]["details"] is None and shown[R_ONE]["unreadable"] is True, (lane, shown)


def test_rm_y3_r28_a_record_payload_of_ordinary_text_is_shown_as_the_stored_string(monkeypatch):
    ok = xs._row(R_TWO, OBJ, scope="game", dk=_dk("seat"), id=961)
    import seat_evidence_fixtures as sfx
    good = sfx.base_record()                  # rw SV5: the one stored shape check reads a whole record
    body, _items = _full_game(monkeypatch, [ok], [ok],
                              payloads=["plain made-up words", json.dumps({"a": 1}), {"a": 1}, good])
    assert "error" not in body["views"]["seat"], body["views"]["seat"]
    recs = [(r["record"], r.get("record_unreadable")) for g in body["views"]["seat"]["games"] for r in g["records"]]
    # rt T14: a stored string is that string, whatever its text, and is unreadable (RV-JUDGED item 2: not an
    # object); an object without the key the pair comparison reads is unreadable too (item 3, cp_record_fault);
    # control: an object holding it is the object, unmarked
    assert recs == [("plain made-up words", True), ('{"a": 1}', True), ({"a": 1}, True), (good, None)], recs
    assert body["views"]["seat"]["records_unreadable"] == 3


# -- R29: only a game entry's own findings list is cut ---------------------------------------------

def test_rm_y3_r29_a_value_named_findings_inside_details_or_a_record_is_shown_whole(monkeypatch):
    det = {"items": [{"seat": 0, "n": 1, "findings": [1, 2]}]}
    for lane in LANES:
        row = xs._row(R_ONE, det, scope="game", dk=_dk(lane), id=970)
        body, items = _full_game(monkeypatch, [row], [row], payloads=[{"findings": [3]}])
        assert items[970]["unreadable"] is False, lane
        view = body["views"][lane]
        shown = _shown(body, lane)
        assert [rid for rid, _f in shown] == [R_ONE], (lane, shown)
        assert shown[0][1]["details"] == det, (lane, shown)
        g = view["games"][0]
        assert g["records"][0]["record"] == {"findings": [3]}, (lane, g["records"])
        assert g["comparison"] == {"findings": [4, 5]}, (lane, g["comparison"])
        assert view["labels"] == {"findings": [6]}, (lane, view["labels"])


def test_rm_y3_r29_control_the_game_entrys_findings_list_is_still_cut(monkeypatch):
    # a finding of another revision and an element that is not a finding object stay out of the list
    row = xs._row(R_ONE, OBJ, scope="game", dk=_dk("seat"), id=971)
    old = xs._row(R_TWO, OBJ, scope="game", dk=_dk("seat"), id=972, rules_rev="rev0")
    body, _items = _full_game(monkeypatch, [row], [row, old])
    assert [rid for rid, _f in _shown(body, "seat")] == [R_ONE]


# -- R37: equal receipt times keep the id order ----------------------------------------------------

@pytest.mark.parametrize("lane", LANES)
def test_rm_y3_r37_the_records_final_order_keeps_the_id_tie_break(lane):
    sql = cp._records_sql(lane)
    inner = sql[:sql.rindex(") x WHERE")]
    assert inner.startswith("SELECT x.seat_player_id, x.received_at, x.header_mod_version, x.conflict_at, x.n, "
                            "x.id FROM (SELECT e.seat_player_id, e.received_at, e.header_mod_version, "
                            "e.conflict_at, e.id, "), inner
    assert sql.endswith(") x WHERE x.rn <= CAST(:lim AS int) "
                        "ORDER BY x.seat_player_id, x.received_at DESC, x.id DESC"), sql
