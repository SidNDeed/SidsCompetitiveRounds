"""The cheat page (admin_cheat_page.py): the page token's checks, the read
seam, the public measure table and the sitting checks' sense.

No database: the seam's two lookups are replaced by stand-ins, and the read
behind the seam is a recorder, so each refusal test also shows the read was
never reached. Rules here are MADE UP (made-up ids, made-up levels); no level
of the real private rule store appears in this file."""
import asyncio
import base64
import hashlib
import hmac
import json
import time
import types

import pytest
from fastapi import HTTPException

import admin_cheat_page as cp
import read_gate
import review_measures as rm

SECRET = "made-up-internal-key-for-tests"
ACCOUNT = "00000000-0000-4000-8000-0000000000aa"
STEAM = "76561198040410653"          # Sid's own test account


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", SECRET)


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _forge(payload, key):
    """A token in the page's form over `payload`, signed with `key`."""
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(key, ("cp1." + body).encode("ascii"), hashlib.sha256).digest()
    return "cp1.%s.%s" % (body, _b64(sig))


def _derived():
    return hmac.new(SECRET.encode("utf-8"), b"scr-cheat-page-token-v1", hashlib.sha256).digest()


def _payload(**over):
    now = int(time.time())
    p = {"v": 1, "a": ACCOUNT, "s": STEAM, "d": "123456789", "iat": now, "exp": now + 3600,
         "n": "00112233aabbccdd"}
    p.update(over)
    return p


# -- the token ----------------------------------------------------------------------

def test_token_round_trip_control():
    tok, exp = cp.mint_token(ACCOUNT, STEAM, "123456789", 12)
    p = cp.verify_token(tok)
    assert p["s"] == STEAM and p["a"] == ACCOUNT and p["exp"] == exp
    assert p["exp"] - p["iat"] == 12 * 3600
    assert set(tok) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-")
    assert len(tok) < 400


def test_token_hand_forged_with_the_derived_key_is_accepted_control():
    """The forge helper writes the page's exact form: the negative tests below
    differ from this one by one field each."""
    assert cp.verify_token(_forge(_payload(), _derived()))["s"] == STEAM


def test_missing_token_refused():
    for t in (None, ""):
        with pytest.raises(cp.TokenRefused) as e:
            cp.verify_token(t)
        assert e.value.cls == "missing"


def test_malformed_token_refused():
    good = _forge(_payload(), _derived())
    for t in ("cp1.abc", "cp2." + good[4:], good + ".x", "cp1.!!.??", good.replace("cp1.", "cp1..", 1)):
        with pytest.raises(cp.TokenRefused) as e:
            cp.verify_token(t)
        assert e.value.cls == "malformed", t


def test_bad_signature_refused():
    good = _forge(_payload(), _derived())
    head, body, sig = good.split(".")
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    with pytest.raises(cp.TokenRefused) as e:
        cp.verify_token("%s.%s.%s" % (head, body, flipped))
    assert e.value.cls == "signature"
    # a payload changed under the old signature (another steam id)
    other = _forge(_payload(s="76561198720512419"), _derived()).split(".")[1]
    with pytest.raises(cp.TokenRefused) as e:
        cp.verify_token("%s.%s.%s" % (head, other, sig))
    assert e.value.cls == "signature"


def test_token_signed_with_the_raw_secret_is_refused():
    """The raw API_SECRET_KEY never signs a token: only the derived key does."""
    with pytest.raises(cp.TokenRefused) as e:
        cp.verify_token(_forge(_payload(), SECRET.encode("utf-8")))
    assert e.value.cls == "signature"


def test_expired_token_refused():
    tok = _forge(_payload(), _derived())
    exp = cp.verify_token(tok)["exp"]
    assert cp.verify_token(tok, now=exp - 1)["exp"] == exp           # control: one second before
    with pytest.raises(cp.TokenRefused) as e:
        cp.verify_token(tok, now=exp)
    assert e.value.cls == "expired"


def test_unknown_version_refused():
    for v in (2, 0, True, "1"):
        with pytest.raises(cp.TokenRefused) as e:
            cp.verify_token(_forge(_payload(v=v), _derived()))
        assert e.value.cls == "version", v


def test_no_secret_refuses_every_token(monkeypatch):
    tok = _forge(_payload(), _derived())
    monkeypatch.setenv("API_SECRET_KEY", "")
    with pytest.raises(cp.TokenRefused) as e:
        cp.verify_token(tok)
    assert e.value.cls == "no_secret"
    with pytest.raises(ValueError):
        cp.mint_token(ACCOUNT, STEAM, "1")


# -- the read seam: the token, then the account live and on the roster -------------------

class _Req:
    """A read request as the edge's TLS entry passes it: X-Forwarded-Proto "https" on every request here (the
    https check itself is tested in test_admin_cheat_page_https.py); the scheme of the hop to the api is plain."""
    def __init__(self, token):
        self.headers = {"X-Forwarded-Proto": "https"}
        if token is not None:
            self.headers[cp.TOKEN_HEADER] = token
        self.query_params = {}
        self.url = types.SimpleNamespace(scheme="http")


def _seam(monkeypatch, live=True, admin=True):
    reached = []

    async def account_facts(db, a, s, d=None):
        # round 2, finding 13: the link and the roster are one statement (live, on the roster)
        return live, admin

    async def snapshot(db):
        pass

    async def build_overview(db, now=None):
        reached.append("read")
        return {"ok": True}
    monkeypatch.setattr(cp, "_account_facts", account_facts)
    monkeypatch.setattr(cp, "begin_snapshot", snapshot)
    monkeypatch.setattr(cp, "build_overview", build_overview)
    return reached


def _call(token):
    return asyncio.run(cp.cheat_page_overview(_Req(token), db=None))


def test_read_seam_control_valid_token_on_roster_reads(monkeypatch):
    reached = _seam(monkeypatch)
    assert _call(_forge(_payload(), _derived())) == {"ok": True}
    assert reached == ["read"]


@pytest.mark.parametrize("case", ["missing", "malformed", "signature", "expired", "version"])
def test_read_seam_refuses_a_bad_token_before_any_read(monkeypatch, case):
    reached = _seam(monkeypatch)
    tok = {"missing": None,
           "malformed": "cp1.x",
           "signature": _forge(_payload(), b"another-key"),
           "expired": _forge(_payload(iat=int(time.time()) - 7200, exp=int(time.time()) - 1), _derived()),
           "version": _forge(_payload(v=9), _derived())}[case]
    with pytest.raises(HTTPException) as e:
        _call(tok)
    assert e.value.status_code == 401 and e.value.detail == "cheat_page_token"
    assert reached == []


def test_read_seam_refuses_an_account_no_longer_on_the_roster(monkeypatch):
    reached = _seam(monkeypatch, admin=False)
    with pytest.raises(HTTPException) as e:
        _call(_forge(_payload(), _derived()))
    assert e.value.status_code == 401 and e.value.detail == "cheat_page_token"
    assert reached == []


def test_read_seam_refuses_an_account_no_longer_live(monkeypatch):
    reached = _seam(monkeypatch, live=False)
    with pytest.raises(HTTPException) as e:
        _call(_forge(_payload(), _derived()))
    assert e.value.status_code == 401 and e.value.detail == "cheat_page_token"
    assert reached == []


# -- routing: the version gate's exact paths and the read gate's class -------------------

def test_the_six_reads_pass_the_version_gate_and_are_their_own_read_gate_class():
    six = {"/api/v1/admin/cheat-page/" + r for r in
           ("overview", "cheats", "findings", "game", "player", "players")}
    assert cp.VERSION_GATE_PATHS == six
    assert set(read_gate.CHEAT_PAGE) == six
    for p in six:
        assert read_gate.route_class(p) == read_gate.C_CHEAT_PAGE, p
    assert read_gate.C_CHEAT_PAGE in read_gate.UNGATED_CLASSES
    assert read_gate.route_class("/admin/cheats") == read_gate.C_OPEN


# -- the public measure table ----------------------------------------------------------

def test_measure_table_examples():
    assert cp.measure_info("b2.refill.d_rl_g")[0] == "instant_reload"
    assert cp.measure_info("b2.cycle.excess")[0] == "extra_shots"
    assert cp.measure_info("ic.seat.conn_class")[0] == "vpn_shared"
    assert cp.measure_info("ic.seat.gclk_rate_ppm")[0] == "game_speed"
    assert cp.measure_info("ic.seat.asm_added")[0] == "modified_client"
    assert cp.measure_info("b4.rar.obs.rare")[0] == "card_draw"
    assert cp.measure_info("b4.hand.size")[0] == "extra_cards"
    assert cp.measure_info("seat.blocks_case_b")[0] == "auto_block"
    assert cp.measure_info("b1.react.first")[0] == "aimbot"
    assert cp.measure_info("no.such.measure") == ("other", None, None)


def test_every_table_prefix_names_a_registered_measure():
    import card_measures  # noqa: F401  (registers its measures)
    import combat_measures  # noqa: F401
    import identity_clock_measures  # noqa: F401
    names = [n for n, e in rm.REGISTRY.items() if e.kind == "measure"]
    assert len(names) > 100
    dead = [p for p, _c, _w, _u in cp.MEASURES if not any(n.startswith(p) for n in names)]
    assert dead == []
    assert {c for _p, c, _w, _u in cp.MEASURES} <= set(cp.CHEAT_KEYS)
    assert cp.CHEAT_KEYS == ("extra_cards", "card_draw", "auto_block", "aimbot", "game_speed",
                             "extra_shots", "instant_reload", "modified_client", "vpn_shared", "other")


# -- made-up rules ------------------------------------------------------------------------

class _Rule:
    def __init__(self, **kw):
        self.id = kw.get("id", "r0a1b2c3d")
        self.scope = kw.get("scope", "combat")
        self.effect = kw.get("effect", "flag")
        self.post = kw.get("post", False)
        self.post_since = None
        self.when = kw.get("when")
        self.sitting = kw.get("sitting")
        self.show = kw.get("show", [])
        self.raw = {"line": kw.get("line", "made-up line {x}")}


def _cmp(measure, rel, level):
    op = rm.Entry("operator", "op.cmp", args=(("a", "expr"), ("rel", "rel"), ("b", "expr")))
    return ("op", op, [("m", rm.Entry("measure", measure)), ("v", rel), ("v", level)])


def test_a_made_up_rule_maps_to_its_cheat_and_shows_its_level():
    rule = _Rule(when=("all", [_cmp("b2.refill.d_rl_g", "lt", 7), _cmp("rec.faults", "eq", 0)]))
    assert cp.rule_measures(rule) == ["b2.refill.d_rl_g", "rec.faults"]
    assert cp.rule_cheat(rule) == "instant_reload"
    cond = cp.rule_condition(rule)
    assert "< 7" in cond and " and " in cond
    doc = cp.rule_doc(rule)
    assert doc["lane"] == "combat" and doc["effect"] == "flag" and doc["about"] is None
    # a rule over measures that map to no cheat is "other"
    assert cp.rule_cheat(_Rule(when=_cmp("rec.faults", "gt", 1))) == "other"


def _sitting(kind, **args):
    return _Rule(scope="sitting", sitting=(rm.Entry("sitting", kind), args, {}),
                 show=[("s", "successes"), ("t", "trials"), ("p", "p"), ("r", "rate"), ("o", "own_rate")])


def test_binomial_sitting_marks_the_opponent_and_names_the_subject_the_witness():
    rule = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful",
                    trials="side.blocks_activated")
    # the key's lower id first, as the sitting pass writes it (R2 finding 4); player ids as str(uuid) (rm R24)
    marked, witness = cp.marked_of(rule, "%s|%s|2026-12-01" % (PA, PB), {"items": [{"subject_is_lo": True}]},
                                   (PA, PB))
    assert marked == {PB} and witness == {PA}
    line = cp.sitting_sentence(rule, {"subject_is_lo": True, "s": 12, "t": 230, "p": 0.14},
                               ("PlayerA", "PlayerB"), "2026-12-01")
    assert "PlayerA's blocks worked far less often than usual against PlayerB" in line
    assert "12 of 230" in line and "14.0 percent" in line
    assert line.endswith("This points at PlayerB's shots, not at PlayerA.")


def test_rate_sitting_marks_the_subject_control():
    rule = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    marked, witness = cp.marked_of(rule, "%s|%s|2026-12-01" % (PA, PB), {"items": [{"subject_is_lo": False}]},
                                   (PA, PB))
    assert marked == {PB} and witness == set()
    line = cp.sitting_sentence(rule, {"subject_is_lo": False, "r": 0.54, "o": 0.31},
                               ("PlayerA", "PlayerB"), "2026-12-01")
    assert line == ("PlayerA hit 54.0 percent of their shots against PlayerB on 2026-12-01; "
                    "their own rate elsewhere is 31.0 percent.")
    assert cp.rule_cheat(rule) == "aimbot"


def test_a_card_window_finding_names_no_player():
    assert cp.marked_of(None, "card win card.window|x|y|z|2026-12-01", {"items": [{"subject_is_lo": True}]}) \
        == (None, None)


# -- plugin findings: what was found is named --------------------------------------------

CLEAN = ["com.competitiverounds.mod", "org.bepinex.fixes.harmonyinterop",
         "harmony-auto-0a1b2c", "harmony-auto-3d4e5f"]
MADE_UP = "com.example.madeup.helper"


def _plug_rule(show_names=True):
    show = [("plugins", rm.Entry("measure", "ic.seat.plug_names"))] if show_names else \
        [("n", rm.Entry("measure", "ic.seat.plug_count"))]
    return _Rule(id="r0f0f0f0f", scope="identity", when=_cmp("ic.seat.plug_names", "ne", 0), show=show)


def test_clean_client_names_are_left_out_and_a_digest_name_is_described():
    assert cp.foreign_names(CLEAN) == []
    assert cp.foreign_names(CLEAN + [MADE_UP, MADE_UP]) == [MADE_UP]
    assert cp.name_words("h:0123456789ab") == "a plugin whose name the client did not send in clear"
    assert cp.name_words("h:short") == "h:short"


def test_plugin_finding_names_the_stored_plugin():
    rule = _plug_rule()
    assert cp.is_plugin_rule(rule) and cp.rule_cheat(rule) == "modified_client"
    block = cp.plugin_block(rule, [{"plugins": sorted(CLEAN + [MADE_UP])}])
    assert (block["names"], block["source"], block["by_player"]) == ([MADE_UP], "finding", {})
    assert cp.plugin_sentence("PlayerA's", block["names"]) == (
        "PlayerA's client had a plugin loaded that is not part of the mod: " + MADE_UP + ".")


def test_plugin_finding_without_stored_names_shows_none_control():
    # ORDER-5 N1: the page never reads the game's records for names
    rule = _plug_rule(show_names=False)
    block = cp.plugin_block(rule, [{"n": 5}])
    assert (block["names"], block["source"]) == ([], None)
    assert "not in the stored finding" in cp.plugin_sentence("A", [])
    assert not hasattr(cp, "seat_names") and not hasattr(cp, "plugin_found")


def test_player_view_puts_the_plugin_finding_first_with_games_and_days():
    def item(i, plugin, day, steam_marked):
        return {"id": i, "sentence": "s%d" % i, "game": {"match_id": "g%d" % i, "ended_at": day + "T10:00:00Z"},
                "plugin": ({"names": [MADE_UP], "shown": [MADE_UP], "source": "finding"} if plugin else None),
                "players": [{"steam_id": STEAM, "marked": steam_marked}]}
    items = [item(3, False, "2026-12-18", None), item(2, True, "2026-12-17", True),
             item(1, True, "2026-12-15", True), item(0, True, "2026-12-16", False)]
    got = cp.player_plugins(STEAM, items)
    assert len(got) == 1 and got[0]["games"] == 2
    assert (got[0]["first_day"], got[0]["last_day"]) == ("2026-12-15", "2026-12-17")
    assert got[0]["finding_ids"] == [2, 1]


def test_every_finding_read_is_of_the_loaded_rule_set_only():
    for name in ("FINDINGS_SQL", "GAME_FINDINGS_SQL", "PLAYERS_SQL", "RULE_STATS_SQL", "RULE_DAILY_SQL",
                 "CHEATS_NAMED_SQL", "GAME_FINDINGS_TOTAL_SQL", "PLAYER_FINDINGS_SQL",
                 "PLAYER_FINDINGS_TOTAL_SQL", "DAYS_SQL", "PLUGIN_FINDINGS_SQL"):
        sql = getattr(cp, name)
        assert sql.count("seat_evidence_findings") == 1, name
        assert sql.count("f.rules_rev = CAST(:rev AS varchar)") == 1, name
    assert "IS DISTINCT FROM CAST(:rev AS varchar)" in cp.HISTORY_SQL


# -- CONTRACT v3 ---------------------------------------------------------------------------

def test_grade_of_each_kind_of_check_and_the_overview_counts():
    posts = _Rule(id="r01", effect="flag", post=True)
    rec = _Rule(id="r02", effect="flag", post=False)
    note = _Rule(id="r03", effect="note", post=False)
    assert [cp.rule_grade(r) for r in (posts, rec, note)] == ["posts", "recorded", "context"]
    assert cp.rule_doc(posts)["grade"] == "posts" and cp.rule_doc(posts)["grade_words"] == "Posts to admins"
    assert cp.rule_doc(note)["grade_words"] == "Context note"

    class _RS:
        rules = [posts, rec, rec, note]
    assert cp.rule_grades(_RS, 11) == {"posts": 1, "recorded": 2, "context": 1, "held": 11}
    assert cp.rule_grades(None, None) == {"posts": 0, "recorded": 0, "context": 0, "held": None}


PA = "00000000-0000-4000-8000-00000000000a"
PB = "00000000-0000-4000-8000-00000000000b"
STEAM_A, STEAM_B = "76561198040410653", "76561198720512419"   # Sid's own test accounts


def _ix_rule(key="seat", measure="ic.seat.index", scope="identity"):
    return _Rule(id="r0e0e0e0e", scope=scope, when=_cmp("ic.seat.gdig_not_ok", "gt", 0),
                 show=[(key, rm.Entry("measure", measure)), ("n", rm.Entry("measure", "ic.seat.gdig_not_ok"))])


def test_record_order_is_the_attached_records_by_row_id_in_both_orders():
    room, dk = "room-x", "identity key1|%s|%s" % (PA, PB)
    a = {"id": 7, "k": "key1", "seat": PA, "other": PB, "room": room}
    b = {"id": 9, "k": "key1", "seat": PB, "other": PA, "room": room}
    # a record with ANOTHER attach key and the smallest id is not counted and shifts no index
    stray = {"id": 5, "k": "key1", "seat": PB, "other": PA, "room": "room-other"}
    assert cp.record_order("identity_clock", dk, room, [b, stray, a]) == [PA, PB]
    a2, b2 = dict(a, id=9), dict(b, id=7)            # the same two records, ids the other way round
    assert cp.record_order("identity_clock", dk, room, [a2, stray, b2]) == [PB, PA]
    assert cp.record_order("identity_clock", "key1|%s|%s" % (PA, PB), room, [a]) == []   # not an identity key


MID = "1b2c3d4e-0000-4000-8000-000000000001"


def test_the_order_is_read_only_while_the_game_row_still_counts_the_same_records():
    room, dk = "room-x", "identity key1|%s|%s" % (PA, PB)
    recs = [{"id": 7, "k": "key1", "seat": PA, "other": PB, "room": room},
            {"id": 9, "k": "key1", "seat": PB, "other": PA, "room": room}]
    # fin/ev/pat and the finding's frev/fat (ORDER-R2 lane A, proof b): the last evaluation's game row
    game = {"k": "key1", "lo": PA, "hi": PB, "n": 2, "mid": MID, "fin": 1, "ev": "rev1", "pat": 1, "frev": "rev1",
            "fat": 1}
    assert cp.checked_order("identity_clock", dk, room, MID, recs, [game]) == [PA, PB]       # control
    assert cp.checked_order("identity_clock", dk, room, MID, recs, [dict(game, n=1)]) == []  # records_n differs
    # one record of one player: proof (a) of ORDER-R2 lane A reads it whatever the count says
    assert cp.checked_order("identity_clock", dk, room, MID, recs[:1], [game]) == [PA]
    assert cp.checked_order("identity_clock", dk, room, MID, recs, []) == []                 # game row gone
    assert cp.checked_order("identity_clock", dk, room, MID, recs, [dict(game, mid=None)]) == []
    assert cp.checked_order("identity_clock", dk, room, "00000000-0000-4000-8000-0000000000ff",
                            recs, [game]) == []                                               # another match


def test_by_check_lists_the_rarest_check_first_and_at_most_four():
    rules = {rid: _Rule(id=rid, effect="flag", post=(rid == "r05"), when=_cmp("b2.refill.d_rl_g", "lt", 1))
             for rid in ("r01", "r02", "r03", "r04", "r05")}
    # r01 names players in 9 games of the window, r05 in 1: by rule id r01 would come first
    check_games = {"r01": set(range(9)), "r02": set(range(5)), "r03": set(range(4)),
                   "r04": set(range(3)), "r05": {0}}
    mine = {"r01": {1, 2}, "r02": {1}, "r03": {1}, "r04": {1}, "r05": {0}}
    got = cp.by_check_rows(mine, check_games, rules)
    assert [g["rule_id"] for g in got] == ["r05", "r04", "r03", "r02"]
    assert got[0] == {"rule_id": "r05", "label": "A refill against the gun's stated reload time",
                      "grade": "posts", "games": 1}
    assert cp.by_check_rows({}, check_games, rules) == []


def test_title_is_the_checks_own_line_with_placeholders_as_an_ellipsis():
    r = _Rule(line="This client fired {shots} shots in {secs:.1f} s.")
    assert cp.rule_title(r) == "This client fired \u2026 shots in \u2026 s."
    assert cp.rule_doc(r)["title"] == cp.rule_title(r)


def test_title_is_absent_for_a_line_of_the_old_family_form():
    assert cp.rule_title(_Rule(line="Made-up family, check MF-2: raised for review.")) is None
    assert cp.rule_title(_Rule(line="Made-up family, check MF-2 fired: see the record.")) is not None   # control


def test_title_is_absent_for_an_empty_line():
    assert cp.rule_title(_Rule(line="   ")) is None
    assert cp.rule_title(_Rule(line="{only}")) is None
    # with a full stop, so that only the no-word rule refuses them (K11's full-stop rule refuses the two above too)
    assert cp.rule_title(_Rule(line="{only}.")) is None
    assert cp.rule_title(_Rule(line=" . ")) is None
    assert cp.rule_title(_Rule(line=" Made-up {x} done. ")) == "Made-up \u2026 done."      # control: trimmed


def test_a_long_title_is_cut_at_a_word_to_at_most_160():
    words = ("One player kept a steady made-up rhythm across every recorded round of the game " * 4).rstrip() + "."
    t = cp.rule_title(_Rule(line=words))
    assert len(t) <= 160 and t.endswith("\u2026")
    assert words.startswith(t[:-1]) and words[len(t) - 1] == " "    # cut where a word ends


# -- K11: a heading is a plain sentence or a good label, never a raw line ---------------------

def test_a_plain_sentence_with_three_placeholder_forms_is_a_title():
    r = _Rule(line="One player fired {n} times in {secs:.1f} s by {side|their} record.")
    assert cp.rule_title(r) == "One player fired \u2026 times in \u2026 s by \u2026 record."


def test_a_sentence_without_its_full_stop_is_no_title():
    assert cp.rule_title(_Rule(line="One player fired {n} times in {secs:.1f} s by {side|their} record")) is None
    assert cp.rule_title(_Rule(line="One player fired {n} times.")) == "One player fired \u2026 times."  # control


def test_a_line_with_an_underscore_word_is_no_title():
    assert cp.rule_title(_Rule(line="Made-up count: made_up_index {i}; other_name {j}.")) is None
    assert cp.rule_title(_Rule(line="Made-up count: index {i}; other name {j}.")) is not None   # control


def test_a_line_opening_with_a_lowercase_word_and_a_colon_is_no_title():
    assert cp.rule_title(_Rule(line="day: one player played {n|some} games far above their own rate.")) is None
    assert cp.rule_title(_Rule(line="Day: one player played {n|some} games far above their own rate.")) \
        == "Day: one player played \u2026 games far above their own rate."                      # control


def test_a_default_placeholder_inside_a_plain_sentence_leaves_no_brace():
    t = cp.rule_title(_Rule(line="One player played {n|some} games far above their own rate."))
    assert t == "One player played \u2026 games far above their own rate."
    assert "{" not in t and "}" not in t and "|" not in t


def test_the_old_family_form_is_still_no_title():
    assert cp.rule_title(_Rule(line="Made-up family, check MF-2: raised for review.")) is None


def test_a_long_plain_sentence_is_cut_at_a_word_and_ends_with_the_ellipsis():
    words = ("One player kept a steady made-up rhythm across every round {n} of the game " * 4).rstrip() + "."
    t = cp.rule_title(_Rule(line=words))
    full = " ".join(words.replace("{n}", "\u2026").split())
    assert len(t) <= 160 and t.endswith("\u2026") and not t.endswith(".\u2026")
    assert full.startswith(t[:-1]) and full[len(t) - 1] == " "


def test_the_label_is_the_first_measure_of_the_rules_own_cheat():
    rule = _Rule(scope="card", when=("all", [_cmp("b4.hand.meas", "eq", 0), _cmp("b4.hand.deal", "gt", 1)]))
    assert cp.rule_measures(rule) == ["b4.hand.meas", "b4.hand.deal"]
    assert cp.rule_cheat(rule) == "card_draw"
    assert cp.rule_label(rule) == "The deal of the offered hand"


def test_a_rule_whose_measures_are_all_other_is_labelled_by_the_first_worded_control():
    rule = _Rule(scope="card", when=("all", [_cmp("b4.hand.meas", "eq", 0), _cmp("b4.hand.notrun", "gt", 1)]))
    assert cp.rule_cheat(rule) == "other"
    assert cp.rule_label(rule) == "The seat whose offered hand is measured"


def test_a_null_index_names_nobody():
    rule = _ix_rule("seat")
    assert cp.index_about(rule, [{"seat": None, "n": 2}], [PA, PB], (PA, PB)) is None
    assert cp.index_about(rule, [{"seat": 1.0, "n": 2}], [PA, PB], (PA, PB)) is None


def test_seat_key_marks_the_records_player_in_both_record_orders():
    rule = _ix_rule("seat")
    assert cp.index_keys(rule) == ("seat",)
    assert cp.index_about(rule, [{"seat": 0, "n": 2}], [PA, PB], (PA, PB)) == ({PA}, set(), {PA})
    assert cp.index_about(rule, [{"seat": 0, "n": 2}], [PB, PA], (PA, PB)) == ({PB}, set(), {PB})


def test_witness_key_marks_the_other_player_and_the_recorder_saw_it():
    rule = _ix_rule("witness")
    assert cp.index_about(rule, [{"witness": 0, "n": 2}], [PA, PB], (PA, PB)) == ({PB}, {PA}, {PA})
    assert cp.index_about(rule, [{"witness": 1, "n": 2}], [PA, PB], (PA, PB)) == ({PA}, {PB}, {PB})


def test_an_index_key_counts_only_as_the_lanes_index_measure_control():
    # the label `seat` on another measure, a combat check, a missing key, an index outside the records:
    # each names nobody
    assert cp.index_about(_ix_rule("seat", "ic.seat.gdig_ok"), [{"seat": 0}], [PA, PB], (PA, PB)) is None
    assert cp.index_about(_ix_rule("seat", "ic.seat.index", "combat"), [{"seat": 0}], [PA, PB], (PA, PB)) is None
    assert cp.index_about(_ix_rule("seat"), [{"n": 2}], [PA, PB], (PA, PB)) is None
    assert cp.index_about(_ix_rule("seat"), [{"seat": 2}], [PA, PB], (PA, PB)) is None
    assert cp.index_about(_ix_rule("seat"), [{"seat": True}], [PA, PB], (PA, PB)) is None


def _row(rule, items, scope="game", dk=None):
    return {"id": 501, "rule_id": rule.id, "scope": scope, "domain": "seat",
            "dedup_key": dk or "identity key1|%s|%s" % (PA, PB), "rules_rev": "rev1",
            "match_id": "1b2c3d4e-0000-4000-8000-000000000001", "details": {"items": items},
            "computed_at": None, "changed_at": None, "flag_id": None, "ended_at": None,
            "is_ranked": True, "series_id": None, "player1_id": PA, "player2_id": PB, "room": "room-x",
            "s1": STEAM_A, "n1": "PlayerA", "s2": STEAM_B, "n2": "PlayerB"}


def test_finding_item_about_state_roles_and_no_index_among_numbers():
    rule = _ix_rule("witness")
    it = cp.finding_item(_row(rule, [{"witness": 1, "n": 3}]), {rule.id: rule}, None, orders={501: [PA, PB]})
    assert it["about_state"] == "named"
    assert [(p["side"], p["role"], p["marked"]) for p in it["players"]] == [("p1", "marked", True),
                                                                             ("p2", "witness", False)]
    assert it["recorded_by"] == [{"steam_id": STEAM_B, "name": "PlayerB", "side": "p2"}]
    assert [n["name"] for n in it["numbers"][0]] == ["n"]
    assert it["check"]["grade"] == "recorded"
    plain = cp.finding_item(_row(rule, [{"n": 3}]), {rule.id: rule}, None, orders={501: [PA, PB]})
    assert plain["about_state"] == "unknown" and plain["recorded_by"] == []
    assert [(p["role"], p["marked"]) for p in plain["players"]] == [(None, None), (None, None)]


def test_players_split_counts_each_game_once_under_its_strongest_class_and_orders_by_it():
    assert cp.player_class("named", "marked") == "named"
    assert cp.player_class("named", "witness") is None
    assert cp.player_class("named", None) is None
    assert cp.player_class("unknown", None) == "unnamed"
    got = cp.split_games({"g1": {"named", "unnamed"}, "g2": {"unnamed"}, "g3": {"named"}, "g4": {"source"}})
    assert got == {"games_named": 2, "games_source": 1, "games_unnamed": 1}
    rows = [{"steam_id": "1", "games_named": 0, "games_source": 0, "games_unnamed": 9, "findings": 9},
            {"steam_id": "2", "games_named": 1, "games_source": 0, "games_unnamed": 0, "findings": 1},
            {"steam_id": "3", "games_named": 1, "games_source": 0, "games_unnamed": 4, "findings": 4}]
    assert [r["steam_id"] for r in sorted(rows, key=cp.players_order)] == ["3", "2", "1"]


def test_overview_plugin_rows_one_per_named_player_most_games_first():
    import datetime as dt
    rule = _Rule(id="r0f0f0f0f", scope="identity", when=_cmp("ic.seat.plug_names", "ne", 0),
                 show=[("seat", rm.Entry("measure", "ic.seat.index")),
                       ("plugins", rm.Entry("measure", "ic.seat.plug_names"))])
    t = [dt.datetime(2026, 12, d, 10, tzinfo=dt.timezone.utc) for d in (1, 2, 3, 4)]

    def r(i, mid, when, a_has):
        # ORDER-5 N4: the marked player comes from the seat index alone (A's record is index 0)
        return dict(_row(rule, [{"seat": 0 if a_has else 1, "plugins": [MADE_UP]}], dk="identity k|%s|%s" % (PA, PB)),
                    id=i, match_id=mid, ended_at=when)
    # the newest row (fewest games) comes first, so only the sort puts the most games first
    rows = [r(4, "m4", t[3], False), r(1, "m1", t[0], True), r(2, "m2", t[2], True), r(3, "m3", t[1], True)]
    orders = {i: [PA, PB] for i in (1, 2, 3, 4)}
    got = cp.plugin_rows(rows, {rule.id: rule}, orders)
    assert [(g["steam_id"], g["games"]) for g in got] == [(STEAM_A, 3), (STEAM_B, 1)]
    assert got[0]["first_at"].startswith("2026-12-01") and got[0]["last_at"].startswith("2026-12-03")
    assert got[0]["names"] == [MADE_UP] and got[0]["shown"] == [MADE_UP]


def test_a_name_the_check_allows_is_never_found():
    allowed = "h:0123456789ab"
    op = rm.Entry("operator", "op.ic_any_outside", args=(("a", "expr"), ("set", "expr")))
    rule = _Rule(id="r0d0d0d0d", scope="identity",
                 when=("op", op, [("m", rm.Entry("measure", "ic.seat.plug_names")), ("v", [allowed])]),
                 show=[("plugins", rm.Entry("measure", "ic.seat.plug_names"))])
    assert cp.rule_allowed_names(rule) == {allowed}
    assert cp.plugin_block(rule, [{"plugins": [allowed, MADE_UP]}])["names"] == [MADE_UP]
    assert cp.item_names(rule, [{"plugins": [allowed]}]) == []


def test_no_environment_key_is_read_for_the_held_count():
    # held is 0 and comes from no environment key: the module reads only the
    # token secret and the page link's base
    import inspect
    import re
    src = inspect.getsource(cp)
    assert sorted(re.findall(r"getenv\(([^,)]+)", src)) == ['"API_SECRET_KEY"', "BASE_URL_ENV"]
    assert "environ" not in src
    assert not hasattr(cp, "held_checks") and not hasattr(cp, "HELD_ENV")
