"""Lane rm-Y3: the full game view (`/game?full=1`) and the game's record
columns, where round rm found them still wrong. Each test is named after its
item of codex-rm/RM-JUDGED.md: R12 and R13 (a sitting row sharing a finding
key and rule id with a game row), R26 (the view's own fields when no key is
followed), R28 (a stored jsonb string of ordinary text), R29 (a value named
`findings` inside a finding's details or a record), R37 (records with one
receipt time keep the id order).

No database: the lane views are made-up views that read their rows through
the session the page hands them and decode stored values the way the four
real admin views do (json.loads on a str: seat_evidence._jsonv :632-634,
combat_evidence._jsonv :212-213). Rules, players and keys are MADE UP; the
Steam ids are Sid's own test accounts."""
import json

import pytest
from sqlalchemy import text

import admin_cheat_page as cp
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
V_REC = "SELECT payload FROM made_up_lane_records WHERE stable_game_key = :k"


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
        if sql == V_FIND:
            return [r for r in self.store if r["scope"] == "game" and r["dedup_key"] == p["k"]]
        if sql == V_REC:
            return [{"payload": x} for x in self.payloads]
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
                    "records": [{"seat_steam_id": STEAM_A, "other_steam_id": STEAM_B, "attach_key": ROOM,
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
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", rs, None))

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
