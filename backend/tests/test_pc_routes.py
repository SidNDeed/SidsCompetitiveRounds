"""Player Cards portrait pivot — the routes in main.py (v22 §2.2, §3.2, §6 +
the r18 dispositions), exercised against the scripted session of
test_player_cards_server and pinned on their source where the order of two
statements is the whole guarantee."""
import ast
import asyncio
import hashlib
import json
import hmac
import inspect
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import main  # noqa: E402
import models  # noqa: E402
import pc_portrait as P  # noqa: E402
from sqlalchemy import select  # noqa: E402
from test_player_cards_server import Scripted, _run  # noqa: E402

MAIN_SRC = inspect.getsource(main)
STEAM = "76561198040410653"
PID = UUID("0b7d2f8e-3c4a-4c2a-9b1e-2f3a4b5c6d7e")
DESC = "v1|face=1000:1002:1004:1005|off=0,0;0,0;0,0;0,0|color=:|effect=|skin=0|anim=1|g=1.2.3|r=1"
DESC_COSMETIC = DESC.replace("color=:", "color=color_azure:3fa9f5").replace("effect=|", "effect=effect_embers|")
# Pinned to the grammar at import. Without this, a field added to
# DESCRIPTOR_RE turns every upload test in this file into a 422 on a route that
# is working exactly as asked -- eleven failures that name a status code and
# not the constant that caused them.
assert P.descriptor_parse(DESC) is not None, "DESC is off-grammar"
assert P.descriptor_parse(DESC_COSMETIC) is not None, "DESC_COSMETIC is off-grammar"
SKU_KEY = " ".join(str(select(models.ShopItem.sku)).split())[:24]
NOW = datetime(2026, 9, 12, 3, 0, tzinfo=timezone.utc)


def _src(fn):
    return inspect.getsource(fn)


# ── fakes ────────────────────────────────────────────────────────────────────

class _Req:
    def __init__(self, body=b"", headers=None):
        self._body = body
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}

    async def body(self):
        return self._body


class _Face:
    """The renderer contract the routes rely on (pc_face.py is Codex's)."""
    ENGLISH = {"pc.edition": "Edition", "pc.foil": "Foil", "pc.preview_footer": "Preview"}
    ASSETS_DIR = "."

    def __init__(self, ihdr=(1180, 1180, 8, 6, 0), canonical=b"canon", sha="ab" * 32, error=None,
                 coverage=0.2, ihdr_error=False):
        self.ihdr, self.canonical, self.sha, self.error, self.coverage = ihdr, canonical, sha, error, coverage
        self.ihdr_error = ihdr_error
        self.prepared = 0
        self.rendered = []

    def png_ihdr(self, body):
        if self.ihdr_error:
            raise ValueError("not a png")
        return self.ihdr

    def prepare_portrait(self, body):
        self.prepared += 1
        if self.error is not None:
            raise self.error
        # The real helper applies the cap to the canonical encoding and RAISES
        # (pc_face.py: `raise ValueError("portrait_too_large")`). A fake that
        # returned the oversized bytes instead modelled a case that cannot
        # happen and left the case that does happen untested.
        if len(self.canonical) > P.PC_PORTRAIT_MAX_BYTES:
            raise ValueError("portrait_too_large")
        return self.canonical, {"sha256": self.sha, "width": 1180, "height": 1180, "coverage": self.coverage}

    def renderer_fingerprint(self):
        return "f" * 16

    def runtime_provenance(self):
        # A healthy box. `_pc_raqm` reads `layout_engine`, never a top-level
        # "raqm" key — `test_raqm_is_read_from_the_engine_actually_in_use`
        # is what holds that, with the shapes this fake cannot carry.
        return {"features": {"raqm": {"available": True, "version": "0.10.1"}},
                "layout_engine": "raqm"}

    def render_face(self, spec, labels, pbytes, size):
        self.rendered.append((spec, size, pbytes))
        return b"\x89PNG" + size.encode()

    def render_back(self):
        return b"\x89PNGback"

    # The top cards whose art the fake's bundle carries (Discord card render
    # parity): the routes ask the renderer, never decide it themselves.
    art = frozenset({"Leach"})

    def card_art_drawn(self, spec):
        return (spec.get("top_card") or "").strip() in self.art


def _png_body(n=2000):
    return b"\x89PNG\r\n\x1a\n" + bytes(n - 8)


def _headers(body, ct="image/png", cl=None):
    return {"content-length": str(len(body) if cl is None else cl), "content-type": ct}


def _sig(secret, body, nonce, desc):
    canon = P.canon_portrait(STEAM, nonce, hashlib.sha256(body).hexdigest(), desc)
    return hmac.new(secret.encode(), canon.encode(), hashlib.sha256).hexdigest()


def _row(**over):
    row = {"pc_game_portrait_hash": "cd" * 32, "pc_game_portrait_descriptor": DESC + "0",
           "since_last": 100.0, "lock_left": None, "pc_game_portrait_locked_until": None, "banned": False,
           "active_player_color_id": None, "active_player_effect_id": None}
    row.update(over)
    return row


def _writer(monkeypatch, face=None, row=None, nonce_used=True, player=None, script_extra=None):
    """The upload route wired to fakes: MATCH_HMAC_SECRET, the renderer, the
    actor gate (recorded in the session log as ACTOR) and the scripted rows."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "secret")
    face = face or _Face()
    monkeypatch.setattr(main, "_pcf", face)
    player = player or SimpleNamespace(id=PID, active_player_color_id=None, active_player_effect_id=None)

    async def actor(request, steam_id, sig, canon, db):
        db.log.append(("ACTOR", {"steam_id": steam_id, "canon": canon}))
        return player
    monkeypatch.setattr(main, "_pc_verified_actor", actor)
    row = row if row is not None else _row()
    script = {
        # the unlocked read P is taken on, answered FROM THE SAME ROW so the
        # fixture cannot invent the mismatch the route refuses on
        "SELECT pc_game_portrait_hash, pc_steam_portrait_hash FROM players": [[{"pc_game_portrait_hash": row["pc_game_portrait_hash"], "pc_steam_portrait_hash": None}]],
        "AS lock_left": [[row]],
        "INSERT INTO pc_portrait_nonces": [[{"nonce": "n"}] if nonce_used else []],
        "RETURNING pc_game_portrait_at": [[{"at": NOW}]],
    }
    script.update(script_extra or {})
    return face, Scripted(script)


def _upload(db, body, nonce="nonce-0001", desc=DESC, sig=None, headers=None, secret="secret"):
    req = _Req(body, headers if headers is not None else _headers(body))
    return _run(main.pc_portrait_upload(request=req, steam_id=STEAM, sig=sig or _sig(secret, body, nonce, desc),
                                        nonce=nonce, descriptor=desc, db=db))


def _idx(db, needle):
    for i, (sql, _) in enumerate(db.log):
        if needle in sql:
            return i
    raise AssertionError(f"{needle!r} never executed: {[s[:60] for s, _ in db.log]}")


# ── the portrait writer ─────────────────────────────────────────────────────

def test_upload_happy_path_orders_lock_actor_reread_nonce_plocks_blob_row_delete(monkeypatch):
    face, db = _writer(monkeypatch)
    body = _png_body()
    ans = _upload(db, body)
    assert ans["applied"] is True and ans["portrait_hash"] == "ab" * 32 and ans["portrait_descriptor"] == DESC
    assert ans["portrait_at"] == NOW.isoformat() and "bytes" not in ans
    assert db.committed == 1 and db.rolled_back == 0 and face.prepared == 1
    # the exclusive identity lock is the FIRST statement, before the actor gate and its shared form
    assert db.log[0][0] == "SELECT pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))" and db.log[0][1] == {"sid": STEAM}
    order = [_idx(db, k) for k in ("pg_advisory_xact_lock(hashtext", "ACTOR", "CAST(:cls AS integer)", "AS lock_left",
                                   "INSERT INTO pc_portrait_nonces", "INSERT INTO pc_portraits",
                                   "RETURNING pc_game_portrait_at", "UPDATE pc_portraits SET unreferenced_since")]
    assert order == sorted(order), order   # P BEFORE R — I → C → P → R
    # the re-read locks the row and excludes deleted accounts
    reread = db.log[_idx(db, "AS lock_left")]
    assert "FOR NO KEY UPDATE" in reread[0] and "deleted_at IS NULL" in reread[0] and reread[1] == {"pid": str(PID)}
    # per-hash P locks: both hashes, deduplicated, sorted, under the one class
    plocks = [p for s, p in db.log if "CAST(:cls AS integer)" in s]
    assert [p["h"] for p in plocks] == sorted({"cd" * 32, "ab" * 32}) and {p["cls"] for p in plocks} == {P.PC_P_LOCK_CLASS}
    blob = db.log[_idx(db, "INSERT INTO pc_portraits")]
    assert "ON CONFLICT (hash) DO UPDATE SET unreferenced_since = NULL" in blob[0] and blob[1]["h"] == "ab" * 32 and blob[1]["b"] == b"canon"
    upd = db.log[_idx(db, "RETURNING pc_game_portrait_at")]
    assert upd[1] == {"h": "ab" * 32, "d": DESC, "pid": str(PID)} and "deleted_at IS NULL" in upd[0]
    dele = db.log[_idx(db, "UPDATE pc_portraits SET unreferenced_since")]
    assert "NOT EXISTS" in dele[0] and dele[1] == {"h": "cd" * 32}


def test_upload_same_bytes_and_inputs_answer_200_before_the_pacing_gate(monkeypatch):
    face, db = _writer(monkeypatch, row=_row(pc_game_portrait_hash="ab" * 32, pc_game_portrait_descriptor=DESC,
                                              since_last=5.0))
    ans = _upload(db, _png_body())
    assert ans == {"applied": False, "reason": "same", "portrait_hash": "ab" * 32, "portrait_descriptor": DESC}
    assert db.rolled_back == 1 and db.committed == 0
    assert db.count("pc_portrait_nonces") == 0 and db.count("INSERT INTO pc_portraits") == 0


def test_upload_pacing_answers_409_with_the_remaining_seconds_and_consumes_no_nonce(monkeypatch):
    face, db = _writer(monkeypatch, row=_row(since_last=5.0))
    with pytest.raises(HTTPException) as ex:
        _upload(db, _png_body())
    assert ex.value.status_code == 409 and ex.value.detail == {"error": "retry_after", "retry_after": 26}
    assert db.rolled_back == 1 and db.count("pc_portrait_nonces") == 0


def test_upload_refused_for_a_banned_subject(monkeypatch):
    # A ban is the one refusal left beside the admin lock: there has been no
    # opt-out to refuse on since 2026-09-13.
    face, db = _writer(monkeypatch, row=_row(banned=True))
    with pytest.raises(HTTPException) as ex:
        _upload(db, _png_body())
    assert ex.value.status_code == 403 and ex.value.detail == {"error": "portrait_refused"}
    assert db.rolled_back == 1 and db.count("pc_portrait_nonces") == 0


def test_upload_refused_while_an_admin_lock_is_live(monkeypatch):
    until = NOW + timedelta(days=3)
    face, db = _writer(monkeypatch, row=_row(lock_left=3600.0, pc_game_portrait_locked_until=until))
    with pytest.raises(HTTPException) as ex:
        _upload(db, _png_body())
    assert ex.value.status_code == 403
    assert ex.value.detail == {"error": "portrait_locked", "locked_until": until.isoformat()}


def test_upload_descriptor_must_name_the_equipped_cosmetics(monkeypatch):
    # nothing equipped, cosmetics named → 422 and no nonce consumed
    face, db = _writer(monkeypatch)
    with pytest.raises(HTTPException) as ex:
        _upload(db, _png_body(), desc=DESC_COSMETIC)
    assert ex.value.status_code == 422 and ex.value.detail == {"error": "descriptor_mismatch"}
    assert db.rolled_back == 1 and db.count("pc_portrait_nonces") == 0
    # The equipped skus are read from shop_items by the ids in the LOCKED ROW.
    # `player` is the pre-lock ORM object and carries NOTHING equipped, which
    # is what an equip committing between the actor gate and the row lock looks
    # like from before the lock. Reading it would find no skus and refuse the
    # correct descriptor with 422; reading the locked row finds 7 and 9.
    stale = SimpleNamespace(id=PID, active_player_color_id=None, active_player_effect_id=None)
    face, db = _writer(monkeypatch, player=stale,
                       row=_row(active_player_color_id=7, active_player_effect_id=9),
                       script_extra={SKU_KEY: [[{"sku": "color_azure"}], [{"sku": "effect_embers"}]]})
    assert _upload(db, _png_body(), desc=DESC_COSMETIC)["applied"] is True
    assert db.count(SKU_KEY) == 2


def test_upload_a_replayed_nonce_is_refused_after_the_reread_and_before_any_write(monkeypatch):
    face, db = _writer(monkeypatch, nonce_used=False)
    with pytest.raises(HTTPException) as ex:
        _upload(db, _png_body())
    assert ex.value.status_code == 403 and ex.value.detail == {"error": "nonce_replayed"}
    assert db.rolled_back == 1
    # P is taken before the row is read, so the replay refusal has already
    # taken it; what it must not have done is write anything.
    assert db.count("INSERT INTO pc_portraits") == 0 and db.count("RETURNING pc_game_portrait_at") == 0


def test_upload_transport_and_container_refusals_touch_no_database(monkeypatch):
    body = _png_body()
    cases = [
        (dict(headers={"content-type": "image/png"}), 411),
        (dict(headers={"content-length": str(len(body)), "transfer-encoding": "chunked", "content-type": "image/png"}), 411),
        (dict(headers={"content-length": "x", "content-type": "image/png"}), 411),
        (dict(headers=_headers(body, cl=P.PC_PORTRAIT_MAX_BYTES + 1)), 413),
        (dict(headers=_headers(body, ct="text/plain")), 415),
        (dict(headers=_headers(body, cl=len(body) + 1)), 400),
        (dict(desc="v1|garbage"), 422),
        (dict(sig="0" * 64), 403),
    ]
    for kwargs, status in cases:
        face, db = _writer(monkeypatch)
        with pytest.raises(HTTPException) as ex:
            _upload(db, body, **kwargs)
        assert ex.value.status_code == status, kwargs
        assert db.log == [] and face.prepared == 0, kwargs
    # the container: not a PNG, or not 1180x1180 RGBA 8-bit non-interlaced
    for face in (_Face(ihdr_error=True), _Face(ihdr=(1000, 1000, 8, 6, 0)), _Face(ihdr=(1180, 1180, 8, 2, 0))):
        face, db = _writer(monkeypatch, face=face)
        with pytest.raises(HTTPException) as ex:
            _upload(db, body)
        assert ex.value.status_code == 422 and ex.value.detail == {"error": "portrait_invalid"}
        assert db.log == [] and face.prepared == 0


def test_upload_decode_failures_and_the_post_canonical_cap(monkeypatch):
    """A picture whose CANONICAL encoding is over the cap is too large, not
    invalid: the client's retry path reads the two differently, and 413 is
    what the route promises."""
    for face, detail, status in (
        (_Face(error=ValueError("portrait_coverage")), {"error": "portrait_coverage"}, 422),
        (_Face(error=ValueError("anything else")), {"error": "portrait_invalid"}, 422),
        # how the real helper reports it...
        (_Face(error=ValueError("portrait_too_large")), "portrait_too_large", 413),
        # ...and the route's own re-check of the bytes it was handed
        (_Face(canonical=bytes(P.PC_PORTRAIT_MAX_BYTES + 1)), "portrait_too_large", 413),
    ):
        face, db = _writer(monkeypatch, face=face)
        with pytest.raises(HTTPException) as ex:
            _upload(db, _png_body())
        assert ex.value.status_code == status and ex.value.detail == detail
        assert db.log == []   # decode runs BEFORE the identity lock: nothing was held


def test_upload_decode_timeout_is_422_and_leaves_the_slot_to_the_worker(monkeypatch):
    face, db = _writer(monkeypatch)

    async def slow(fn, *args, budget=None):
        raise asyncio.TimeoutError()
    monkeypatch.setattr(main._pcp, "in_pool", slow)
    with pytest.raises(HTTPException) as ex:
        _upload(db, _png_body())
    assert ex.value.status_code == 422 and ex.value.detail == {"error": "portrait_invalid", "reason": "decode_timeout"}
    assert db.log == []


def test_upload_without_a_renderer_is_503(monkeypatch):
    monkeypatch.setattr(main, "_pcf", None)
    db = Scripted({})
    with pytest.raises(HTTPException) as ex:
        _upload(db, _png_body())
    assert ex.value.status_code == 503 and db.log == []


def test_upload_source_holds_the_exclusive_lock_before_the_actor_gate_and_the_sig_before_decode():
    src = _src(main.pc_portrait_upload)
    assert src.index("_pc_hmac_ok(sig, canon)") < src.index("_pcp.in_pool(_pcf.prepare_portrait")
    assert src.index("_pcp.in_pool(_pcf.prepare_portrait") < src.index("pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))")
    assert src.index("pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))") < src.index("_pc_verified_actor(request")
    assert src.count("pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))") == 1
    assert src.index('"reason": "same"') < src.index("_pcp.PACING_SECONDS")
    assert "del body" in src


# ── the None write, the discard and the deletion sweep (static pins) ─────────

def test_the_settings_writer_touches_no_picture_and_takes_no_lock_of_its_own():
    """Since 2026-09-13 neither setting can withdraw a picture, so the writer
    has no exclusive-lock half and no lease wait: actor, row lock, the CAS
    write, commit. A key that could move the resolution would need the old
    None writer back (r18 H2), which is why the SQL is pinned to the
    announce columns and card trading's switch (migration 353, which moves
    no picture either) and the surface to those three keys. The route BODY takes
    no advisory lock; the SHARED identity hold every player route takes
    inside `_pc_verified_actor` (c3) is kept on purpose, so a settings
    write of a player mid-deletion waits for that deletion instead of
    racing it -- pinned positively here so the claim can fail either way
    (r5 L10)."""
    src = _src(main.pc_set_setting)
    assert "pg_advisory_xact_lock_shared(hashtext(CAST(:sid AS text)))" in _src(main._pc_verified_actor)
    c = src.index("_pc_verified_actor(request")
    d = src.index("FOR NO KEY UPDATE")
    f = src.index("_PC_SETTINGS_SQL[key]")
    assert c < d < f
    for absent in ("pg_advisory_xact_lock", "_pc_lease_wait", "_pc_lock_portrait_blobs",
                   "_pc_release_portrait_blob", "none_write", "_pc_setting_revokes_picture"):
        assert absent not in src, absent
    assert tuple(main._PC_SETTINGS_SQL) == main._pc.SETTINGS_KEYS == ("collection_public", "announce",
                                                                      "trades_open")
    for key, sql in main._PC_SETTINGS_SQL.items():
        flat = " ".join(sql.split())
        assert ("WHERE id = CAST(:pid AS uuid) AND pc_settings_revision = CAST(:rev AS integer) "
                "RETURNING pc_settings_revision") in flat, key
        for col in ("pc_steam", "pc_game_portrait", "pc_opted_out", "pc_portrait_source"):
            assert col not in flat, (key, col)


def test_the_settings_surface_is_exactly_the_two_announce_keys():
    # a key added here without a decision about the picture would silently
    # ride the lock-free writer above. trades_open (migration 353) is card
    # trading's consent switch: decided in the trading design, it moves no
    # picture and takes no card out of a binder.
    assert set(main._pc.SETTINGS_KEYS) == {"collection_public", "announce", "trades_open"}


def test_a_ban_deletes_the_subjects_leases_under_the_identity_lock():
    src = _src(main._apply_ban_core)
    assert "DELETE FROM pc_delivery_leases WHERE subject_id IN" in src
    assert src.index("DELETE FROM pc_delivery_leases") < src.index('"status": "already_banned"')
    # and first it WAITS for the lines in flight naming the player (r7 H2), before the announce write
    assert src.index("waited = await _pc_lease_drain(db, str(_bpid))") < src.index("pc_announce = false")
    assert src.index("pg_advisory_xact_lock(hashtext(:sid))") < src.index("_pc_lease_drain(")   # under the identity lock


def test_a_discard_deletes_the_prints_leases_after_the_discard_write():
    src = _src(main.pc_discard_print)
    assert src.index("discarded_at") < src.index("DELETE FROM pc_delivery_leases WHERE print_id = CAST(:print AS uuid)")


def test_account_deletion_sweeps_leases_nonces_and_the_portrait_unit():
    src = _src(main.delete_player_data)
    assert "DELETE FROM pc_delivery_leases WHERE subject_id" in src
    # first it WAITS for the lines in flight naming the player (r7 H2): before the pc_events DELETE the
    # naming query joins, under the identity lock
    assert src.index("waited = await _pc_lease_drain(db, str(pid))") < src.index("DELETE FROM pc_events WHERE player_id = :pid")
    assert src.index("pg_advisory_xact_lock(hashtext(:sid))") < src.index("_pc_lease_drain(")
    assert "DELETE FROM pc_portrait_nonces WHERE player_id" in src
    assert "_pc_clear_portrait_unit(db, str(pid), lock_days=None)" in src
    # 2026-09-13: the deletion is the one way a card leaves every binder
    assert "DELETE FROM pc_prints WHERE card_id IN (SELECT id FROM pc_cards WHERE subject_player_id = :pid)" in src
    assert "DELETE FROM pc_cards WHERE subject_player_id = :pid" in src


class _GateDb(Scripted):
    """The ban-rate gate reads with .scalar() and audits under a savepoint; the shared harness has
    neither."""

    async def execute(self, statement, params=None):
        res = await super().execute(statement, params)
        res.scalar = res.scalar_one_or_none
        return res

    def begin_nested(self):
        return self


def test_a_repeat_ban_is_answered_before_the_velocity_gate_refuses_it():
    """r8 M2 (D4, 2026-09-13), executed: the retry of a ban whose caller timed out while the server
    waited for a Discord line in flight finds the target already banned -- the gate returns without
    counting or refusing (the core then runs the repeat cleanup and answers already_banned); a fifth
    ban of a target NOT banned is still refused 429, audited, and flagged once."""
    db = _GateDb({"FROM player_bans WHERE steam_id": [[("x",)]], "COUNT(*) FROM player_bans": [5]})
    assert _run(main._ban_rate_gate_or_raise(db, "adm", "tgt")) is None
    assert db.count("COUNT(*) FROM player_bans") == 0 and db.count("ban-rate:") == 0 and db.committed == 0
    db = _GateDb({"FROM player_bans WHERE steam_id": [[]], "COUNT(*) FROM player_bans": [5],
                  "COUNT(*) FROM admin_actions": [1]})
    with pytest.raises(HTTPException) as ex:
        _run(main._ban_rate_gate_or_raise(db, "adm", "tgt"))
    assert ex.value.status_code == 429
    assert db.count("ban-rate:") == 1 and db.count("INSERT INTO admin_actions") == 1 and db.committed == 1
    assert db.count("INSERT INTO pending_channel_posts") == 1


class _UnbanDb(_GateDb):
    """admin_unban reads the UPDATE's rowcount and adds an ORM audit row; the shared harness has
    neither."""

    def __init__(self, script):
        super().__init__(script)
        self.added = []

    async def execute(self, statement, params=None):
        res = await super().execute(statement, params)
        res.rowcount = 1
        return res

    def add(self, obj):
        self.added.append(obj)


def test_the_unban_takes_the_identity_lattice_before_it_writes(monkeypatch):
    """r9 M2 (2026-09-13), executed: the unban takes the identity locks of both parties in the
    canonical order -- the ban's lattice, the ban's order -- BEFORE its UPDATE, so a ban's repeat
    check and its insert (one serialised step under the target's identity) cannot be split by an
    unban landing between them and turn the repeat into a fresh, ungated insert; the admin's own
    identity is optional there, as on the ban."""
    async def _admin_ok(*a, **k):
        return None
    monkeypatch.setattr(main, "_require_admin", _admin_ok)
    db = _UnbanDb({})
    res = _run(main.admin_unban(main._AdminUnbanReq(admin_steam_id="9", target_steam_id="1", hmac_signature="x"), db=db))
    assert res == {"status": "unbanned", "steam_id": "1", "rows": 1}
    assert [p["sid"] for sql, p in db.log if "pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))" in sql] == ["1", "9"]
    assert _idx(db, "pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))") < _idx(db, "UPDATE player_bans SET unbanned_at")
    # MODLOG-1: the record goes through _modlog_write (one INSERT), not the ORM
    assert db.committed == 1 and not db.added
    assert [(p["act"], list(p["aff"])) for sql, p in db.log if "INSERT INTO admin_actions" in sql] == \
        [("unban", [])]   # "1" is not a 17-digit Steam id, so the writer names no one
    src = inspect.getsource(main.admin_unban)
    assert src.index("_require_admin(") < src.index("_mail_lock_identities(") < src.index("UPDATE player_bans")
    assert "optional=(req.admin_steam_id, req.target_steam_id)" in src


def test_the_ack_releases_leases_by_event_and_by_id():
    src = _src(main.internal_pc_events_ack)
    assert "event_ids && CAST(:ids AS bigint[])" in src and "leases" in src
    assert '"released"' in src


def test_the_janitor_sweeps_expired_leases_and_used_nonces():
    src = _src(main._pc_snapshot_janitor_step)
    assert "DELETE FROM pc_delivery_leases WHERE until < NOW() - INTERVAL '1 hour'" in src
    assert "DELETE FROM pc_portrait_nonces WHERE used_at < NOW() - INTERVAL '1 day'" in src


def test_the_face_route_has_its_own_rate_bucket_and_health_reports_the_renderer():
    # The buckets live in _rl_charge, which rate_limit_gate calls for every
    # /api/v1/ request that is not internal or bypassed.
    assert "refusal = _rl_charge(request)" in _src(main.rate_limit_gate)
    src = _src(main._rl_charge)
    assert "_RL_FACE_PREFIX" in src and '|f"' in src
    assert main._RL_FACE_PREFIX == "/api/v1/pc-face/" and main._RL_FACE[0] >= 60
    assert "pc_renderer_fp=await _pcp.in_lookup(_pc_renderer_fp)" in _src(main.health_check)


def test_the_print_face_select_carries_every_resolver_input():
    for col in ("portrait_hash", "steam_portrait_hash", "subject_banned", "subject_deleted"):
        assert f"AS {col}" in main._PC_PRINT_FACE_SELECT, col


def _pc_functions():
    """Every Player Cards function in main.py, derived from the module — not a
    list of four names. A leak added to a fifth answer, or to a shared dict
    builder like `_pc_print_dict`, is only caught if the subject set grows with
    the code."""
    tree = ast.parse(MAIN_SRC)
    out = []
    lines = MAIN_SRC.splitlines()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and re.match(r"_?(internal_)?pc_", node.name):
            out.append((node.name, "\n".join(lines[node.lineno - 1:node.end_lineno])))
    return out


def test_no_player_cards_answer_carries_a_steam_or_discord_identifier():
    subjects = _pc_functions()
    assert len(subjects) >= 50, len(subjects)      # a deriver that finds nothing proves nothing
    for name, body in subjects:
        for key in ('"owner_steam_id"', '"subject_steam_id"', '"puller_steam_id"', '"puller_discord_id"',
                    '"subject_discord_id"', '"steam_id":', '"discord_id":'):
            assert key not in body, (name, key)


# keys that end in `name` and are not a player's name
_NOT_A_PLAYER_NAME = ("rank_name", "font_name", "file_name", "band_name")

# A payload key that ends in `name`, and the value it answers on its line.
_NAME_ANSWER = re.compile(r'"([a-z_]*name)"\s*:\s*(.+?),?\s*$')

# The neutral label is not a name: `_pc_neutral_name` answers the locale's
# `pc.unnamed` label or the built-in, never a stored name, so a value that is
# that call and nothing else discloses nothing. The collection reveal's gone
# roster entry answers it, as its design states (build notes, FINDING 9). Only the
# exact call is admitted, as the whole value (R1 LOW Finding 3): the value ends
# at the call - what follows it starts with a comma or a closing bracket - so a
# concatenation, a fallback such as `x or _pc_neutral_name()`, a conditional or
# a slice around the call still needs its projection. The rest of the line may
# carry no `name` and no `**` spread: a second name key on the same line is
# never checked by the caller, and a spread can replace the key the call answers.
_NEUTRAL_CALL = re.compile(r"_pc_neutral_name\([a-z_]*\)")


def _neutral_only(expr):
    s = expr.strip()
    m = _NEUTRAL_CALL.match(s)
    if not m:
        return False
    rest = s[m.end():].lstrip()
    return rest == "" or (rest[0] in ",)]}" and "name" not in rest and "**" not in rest)


def test_the_neutral_exemption_admits_the_exact_call():
    """R1 LOW Finding 3, the control: the exact call is admitted, alone or as
    the value a key answers before the next key of its line, and so is every
    line a Player Cards function answers it on today."""
    for expr in ("_pc_neutral_name(ctx)", "_pc_neutral_name()", "  _pc_neutral_name(ctx)  ",
                 '_pc_neutral_name(ctx), "face_rev": None})'):
        assert _neutral_only(expr), expr
    found = []
    for _name, body in _pc_functions():
        for line in body.splitlines():
            m = _NAME_ANSWER.search(line)
            if m and m.group(2).strip().startswith("_pc_neutral_name("):
                found.append(m.group(2))
    assert found and all(_neutral_only(e) for e in found), found


def test_the_neutral_exemption_refuses_a_stored_name_beside_the_call():
    """R1 LOW Finding 3: a value that is the call and something more is not
    the call. A concatenation, a fallback, a conditional, a slice, a second
    name key on the line and a spread after the call all still need the
    projection, so none of them is admitted."""
    refused = ('_pc_neutral_name(ctx) + row["subject_name"]',
               '_pc_neutral_name(ctx) or row["owner_name"]',
               '_pc_neutral_name(ctx) if gone else row["subject_name"]',
               '_pc_neutral_name(ctx) if row["owner_name"] is None else row["owner_name"]',
               '_pc_neutral_name(ctx)[:0] + row["subject_name"]',
               '_pc_neutral_name(ctx), "owner_name": row["owner_name"]}',
               '_pc_neutral_name(ctx), **row}')
    admitted = [e for e in refused if _neutral_only(e)]
    assert admitted == [], f"admitted as the neutral label: {admitted}"


def test_the_player_cards_boundary_applies_the_coverage_projection_too():
    """`public_name` is P alone, which is correct for the global display name
    and wrong here: a Player Cards payload or a face must also lose what the
    renderer cannot draw. `public_render_name` is both halves, in order."""
    for name, body in _pc_functions():
        for line in body.splitlines():
            if "_pcp.public_name(" in line:
                raise AssertionError(
                    "%s emits P alone; the boundary wants public_render_name: %s"
                    % (name, line.strip()))
    assert MAIN_SRC.count("_pcp.public_render_name(") >= 8
    # and the labels a face draws go through the coverage removal
    assert "_pcp.coverage_strip(" in _src(main._pc_labels)


def test_every_player_cards_name_answer_goes_through_the_public_projection():
    """A display name is a constructor fallback when the account never set one,
    and that fallback is the Steam ID. Emitting a stored name unprojected is
    the same disclosure as emitting the ID, so the projection is required at
    the emission or on the local it emits."""
    checked = 0
    for name, body in _pc_functions():
        projected = set(re.findall(
            r"^\s*([a-z_]+)\s*=\s*_pcp\.public_(?:render_)?name\(", body, re.M))
        for line in body.splitlines():
            m = _NAME_ANSWER.search(line)
            if not m or m.group(1) in _NOT_A_PLAYER_NAME:
                continue
            checked += 1
            expr = m.group(2)
            ok = ("public_name" in expr or "public_render_name" in expr
                  or any(re.match(rf"{p}\b", expr.strip()) for p in projected)
                  or _neutral_only(expr))
            assert ok, (name, line.strip())
    assert checked >= 8, checked


def _print_row(**over):
    """A row in the shape `_PC_PRINT_FACE_SELECT` returns."""
    row = {"print_id": uuid4(), "card_id": uuid4(), "subject_player_id": PID, "edition_id": 1,
           "owner_player_id": PID, "minted_at": NOW, "snapshot_id": 3, "rarity": "epic",
           "foil": False, "signed": False, "pool_rank": 4, "rating": 2100.0, "peak_rating": 2200.0,
           "board_rank": 4, "series_wins": 20, "series_losses": 5, "top_card": "Leach",
           "title": "Master II", "source": "bought", "pack_id": uuid4(), "slot": 0,
           "discarded_at": None, "discard_shards": None, "subject_name": "Ace",
           "subject_deleted": False}
    row.update(over)
    return row


def test_a_renderer_that_cannot_key_a_face_refuses_instead_of_inventing_one(monkeypatch):
    """`renderer_fp` used to fall back to sixteen zeroes, so two builds with
    different pixels keyed one `face_rev` and one URL marked `immutable` — the
    cache then served whichever build wrote the file first, for a year."""
    face = _Face()
    monkeypatch.setattr(main, "_pcf", face)
    async def labels(db, locale):
        return {"pc.edition": "Edition"}

    async def colors(db):
        return {}
    monkeypatch.setattr(main, "_pc_labels", labels)
    monkeypatch.setattr(main, "_rank_colors", colors)

    ctx = _run(main._pc_face_ctx(None, "en"))
    assert ctx["renderer_fp"] == "f" * 16 and main._pc_renderer_unavailable() is None

    monkeypatch.setattr(main, "_pc_renderer_fp", lambda: None)
    ctx = _run(main._pc_face_ctx(None, "en"))
    assert ctx["renderer_fp"] is None, "a placeholder key is a promise this box cannot make"
    assert main._pc_face_inputs(_print_row(), ctx)[3] is None, "no fingerprint, no revision"
    assert main._pc_renderer_unavailable() == "renderer_fingerprint_unavailable"
    with pytest.raises(HTTPException) as ex:
        main._pc_require_renderer()
    assert ex.value.status_code == 503


def test_the_face_surface_refuses_when_the_box_cannot_shape_or_project(monkeypatch):
    """The coverage projection admits Arabic, Hebrew, Thai and Devanagari
    because the renderer carries fonts for them — and those are READABLE only
    through a shaper. Pillow falls back to the basic engine silently, so the
    choice is refusing or serving a picture of a name nobody wrote. Same for a
    coverage manifest that will not load: the projection cannot run at all."""
    monkeypatch.setattr(main, "_pcf", _Face())
    assert main._pc_renderer_unavailable() is None

    monkeypatch.setattr(main, "_pc_raqm", lambda: False)
    assert main._pc_renderer_unavailable() == "text_shaping_unavailable"
    monkeypatch.setattr(main, "_pc_raqm", lambda: True)

    monkeypatch.setattr(main._pcp, "coverage_ready", lambda: "manifest gone")
    assert main._pc_renderer_unavailable() == "name_coverage_unavailable"
    monkeypatch.setattr(main._pcp, "coverage_ready", lambda: None)

    # ...and the card -> ink map, for the same reason one step further on.
    # That colour is part of `face_rev`, so a box that could not read it does
    # not draw a duller badge -- it keys every top-card face differently from
    # the box that could, and both answer 200. Refusing is the only way that
    # disagreement is visible.
    monkeypatch.setattr(main, "_PC_CARD_THEMES", {})
    assert main._pc_renderer_unavailable() == "card_themes_unavailable"
    monkeypatch.setattr(main, "_PC_CARD_THEMES", {"Poison": (0, 147, 76)})
    assert main._pc_renderer_unavailable() is None
    monkeypatch.setattr(main, "_pcf", None)
    assert main._pc_renderer_unavailable() == "image_processing_unavailable"


def test_the_pack_writer_refuses_before_it_debits(monkeypatch):
    """The route commits a debit and THEN builds an answer that projects names
    and keys faces. A box that cannot do either charged the player, minted the
    prints and raised 500 on the way out — and the recovery route raised the
    same 500. A precondition is only one if it is checked while refusing is
    still free."""
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "secret")
    monkeypatch.setattr(main, "_pcf", _Face())
    monkeypatch.setattr(main, "_pc_raqm", lambda: False)
    db = Scripted({})
    with pytest.raises(HTTPException) as ex:
        _run(main.pc_open_pack(request=_Req(), steam_id=STEAM, sig="x", nonce="nonce-0001",
                               pay="gold", expected_price=100, pack_id=None, db=db))
    assert ex.value.status_code == 503 and ex.value.detail == "text_shaping_unavailable"
    assert db.log == [], "a refusal that reached the database is not a precondition"
    assert db.committed == 0


def test_the_neutral_label_passes_the_predicate_the_name_failed(monkeypatch):
    """§2.4 step 3. `pc.unnamed` is the string a card shows when the NAME was
    empty, or its own Steam ID, or nothing but joiners — so a catalogue target
    that fails the same predicate cannot be the answer, and the built-in label
    (which passes by construction) is."""
    face = _Face()
    face.ENGLISH = dict(face.ENGLISH, **{"pc.unnamed": "Unnamed player"})
    monkeypatch.setattr(main, "_pcf", face)

    def labels_for(target):
        rows = [{"msgctxt": f"Unnamed playerpc.unnamed", "target": target}]
        return _run(main._pc_labels(Scripted({"FROM i18n_entries": [rows],
                                              "SELECT": [rows]}), "uk"))["pc.unnamed"]

    assert labels_for("Гравець без імені") == "Гравець без імені"
    assert labels_for(STEAM) == "Unnamed player", "a Steam-ID-shaped target is not a label"
    assert labels_for("   ") == "Unnamed player"
    assert labels_for("‍‍") == "Unnamed player", "joiners paint nothing"
    assert labels_for("AB") == "AB", "undrawable removed, the rest kept"


def test_a_payload_names_a_nameless_card_the_way_its_face_does(monkeypatch):
    """The face drew the LOCALISED `pc.unnamed`, the payload carried null, the
    client substituted its own string and Discord printed a built-in English
    one: three surfaces, three answers, one card."""
    row = _print_row(subject_name=STEAM)
    ctx = _ctx(labels={"pc.unnamed": "Гравець без імені", "pc.edition": "Видання"})
    assert main._pc_print_dict(row, ctx)["subject_name"] == "Гравець без імені"
    assert main._pc_neutral_name(ctx) == "Гравець без імені"
    # without a context there is no locale to be right about, and the built-in
    # is the string the DLL falls back to — the same bytes, not a translation
    # that happens to match
    assert main._pc_print_dict(row, None)["subject_name"] is None
    assert main._pc_neutral_name() == "Unnamed player" == main._PC_NEUTRAL_NAME


def test_the_pack_answer_carries_the_copy_count_the_mint_took():
    """`dup_at_pull` was written to pc_events and to the pack row's stored
    answer, and `_pc_pack_answer` rebuilds its prints FROM THE PRINTS TABLE,
    which has no such column — so the field the reveal strip labels NEW and
    DUPLICATE with never reached the client, and every test that touched it
    asserted `_pc_mint`'s return value instead of the wire answer."""
    ids = [uuid4() for _ in range(3)]
    stored = {"prints": [{"print_id": str(ids[0]), "dup_at_pull": 0},
                         {"print_id": str(ids[1]), "dup_at_pull": 3},
                         {"print_id": str(ids[2])}]}          # a slot from before the field
    rows = [_print_row(print_id=i, slot=n) for n, i in enumerate(ids)]

    def run(answer):
        db = Scripted({"WHERE pr.pack_id": [rows],
                       "SELECT result FROM pc_packs": [[{"result": answer}]]})
        return [p.get("dup_at_pull", "absent")
                for p in _run(main._pc_prints_of_pack(db, uuid4()))]

    assert run(stored) == [0, 3, "absent"]
    # the join is by id, not by position: the same answer in the other order
    assert run({"prints": list(reversed(stored["prints"]))}) == [0, 3, "absent"]
    # a JSON string (asyncpg hands jsonb back as text on some drivers) reads the same
    assert run(json.dumps(stored)) == [0, 3, "absent"]
    # and a pack with no stored answer at all says nothing rather than 0
    assert run(None) == ["absent"] * 3
    # ...and one query for the pack, not one per print
    db = Scripted({"WHERE pr.pack_id": [rows],
                   "SELECT result FROM pc_packs": [[{"result": stored}]]})
    _run(main._pc_prints_of_pack(db, uuid4()))
    assert db.count("SELECT result FROM pc_packs") == 1


def test_the_mint_counts_the_copies_the_opener_already_held(monkeypatch):
    """`dup_at_pull` was selected by the events route and emitted to the bot,
    and nothing wrote it — so a sixth identical copy announced exactly like
    the first. It is counted BEFORE the slot's own insert, sequentially, so
    two identical slots in one pack read 0 and then 1."""
    db = Scripted({
        "INSERT INTO pc_cards": [[{"id": uuid4()}]],
        "SELECT COUNT(*) FROM pc_prints pr JOIN pc_cards c": [[{"n": n}] for n in (0, 1, 4)],
        "INSERT INTO pc_prints": [[{"id": uuid4(), "minted_at": NOW}] for _ in range(3)],
    })
    rolled = [{"player_id": str(PID), "slot": i, "rarity": "legendary", "rolled": "legendary",
               "foil": False, "signed": False, "pool_rank": 1, "rating": 1800.0, "peak_rating": 1800.0,
               "board_rank": 2, "series_wins": 1, "series_losses": 0, "top_card": None, "title": None}
              for i in range(3)]
    out = _run(main._pc_mint(db, PID, 1, 9, uuid4(), "pack", rolled))
    assert [o["dup_at_pull"] for o in out] == [0, 1, 4]
    # the count runs BEFORE the print insert of its own slot
    first_count = _idx(db, "SELECT COUNT(*) FROM pc_prints pr JOIN pc_cards c")
    assert first_count < _idx(db, "INSERT INTO pc_prints")
    # ...and every event row carries it
    events = [p for sql, p in db.log if "INSERT INTO pc_events" in sql]
    assert events and all("dup" in p for p in events)
    # two kinds per slot here (legendary, and the opener pulled their own
    # card), and BOTH rows of a slot carry that slot's count
    assert [p["dup"] for p in events] == [0, 0, 1, 1, 4, 4]
    # a discarded copy is not one the opener holds
    sql = [s for s, _ in db.log if "SELECT COUNT(*) FROM pc_prints pr JOIN pc_cards c" in s][0]
    assert "discarded_at IS NULL" in sql and "c.subject_player_id" in sql
    assert "pr.rarity" in sql and "pr.foil" in sql and "pr.signed" in sql


def test_the_public_pool_answers_no_identifier_and_projects_the_names():
    """/pc/pool takes no signature, no session and no key: it answers anyone."""
    # ONE statement answers bands and top (r6 M3): the snapshot counted three,
    # one is banned or deleted since, so the live word is two.
    db = Scripted({
        "FROM pc_pool_snapshots ORDER BY id DESC": [[{"id": 4, "taken_at": NOW, "member_count": 3}]],
        "WITH live AS": [[
            {"kind": "band", "rarity": "legendary", "n": 1, "pool_rank": None, "board_rank": None, "rating": None, "display_name": None},
            {"kind": "top", "rarity": "rare", "n": None, "pool_rank": 2, "board_rank": 9, "rating": 1700.0, "display_name": STEAM},
            {"kind": "band", "rarity": "rare", "n": 1, "pool_rank": None, "board_rank": None, "rating": None, "display_name": None},
            {"kind": "top", "rarity": "legendary", "n": None, "pool_rank": 1, "board_rank": 3, "rating": 1800.0, "display_name": "Sid"},
        ]],
    })
    ans = _run(main.pc_pool_summary(db=db))
    assert [t["display_name"] for t in ans["top"]] == ["Sid", "Unnamed player"]   # by pool rank, whatever order the union came in
    assert ans["snapshot"]["member_count"] == 2 and ans["bands"]["legendary"] == 1 and ans["bands"]["rare"] == 1
    assert "steam_id" not in json.dumps(ans) and STEAM not in json.dumps(ans)
    # the identifier is not projected either — an answer key can be dropped
    # while the column keeps travelling into logs and tracebacks; the ban
    # predicate compares it (b.steam_id = p.steam_id) and the pool's id rule
    # tests it (v4.13), and those are its only uses
    select = [s for s, _ in db.log if "FROM pc_pool_members m JOIN players p" in s][0]
    assert len([s for s, _ in db.log if "pc_pool_members" in s]) == 1, "one read for bands and top"
    assert "steam_id" not in select[:select.index(" FROM pc_pool_members")], select
    rule = " ".join(main._PC_POOL_STEAM_ID_SQL.split())
    assert select.count("steam_id") == 2 + rule.count("steam_id") and "b.steam_id = p.steam_id" in select, select
    assert select.count(rule) == 1 and " ".join(main._PC_POOL_MEMBER_SQL.split()) in select, select


def test_raqm_is_read_from_the_engine_actually_in_use(monkeypatch):
    """`runtime_provenance()` has no top-level "raqm" key: it reports the
    capability under features.raqm.available and the engine in use under
    layout_engine. Reading the top level answered false for every image ever
    built — including a compliant one a deploy assertion would then reject."""
    prov = {"features": {"raqm": {"available": True, "version": "0.10.1"}}, "layout_engine": "raqm"}
    monkeypatch.setattr(main, "_pcf", SimpleNamespace(runtime_provenance=lambda: prov))
    assert main._pc_raqm() is True
    prov["layout_engine"] = "basic"      # the feature is built in but not in use
    assert main._pc_raqm() is False
    monkeypatch.setattr(main, "_pcf", SimpleNamespace(runtime_provenance=lambda: (_ for _ in ()).throw(RuntimeError())))
    assert main._pc_raqm() is False
    monkeypatch.setattr(main, "_pcf", None)
    assert main._pc_raqm() is False


@pytest.mark.parametrize("days,expect", [
    (None, "untouched"),        # the deletion path: an admin lock is not the deleter's business
    (0, "NULL"),                # "0 = no lock", which means the earlier one goes
    (7, "interval"),
])
def test_the_clear_unit_reads_lock_days_as_leave_alone_clear_or_set(days, expect):
    db = Scripted({"SELECT pc_game_portrait_hash, pc_steam_portrait_hash FROM players": [[{"pc_game_portrait_hash": None, "pc_steam_portrait_hash": None}]],
                   "RETURNING pc_game_portrait_locked_until": [[{"l": None}]]})
    _run(main._pc_clear_portrait_unit(db, str(PID), lock_days=days))
    upd = db.log[_idx(db, "UPDATE players SET")]
    sets = upd[0].split("RETURNING")[0]
    if expect == "untouched":
        assert "pc_game_portrait_locked_until" not in sets, sets
    elif expect == "NULL":
        assert "pc_game_portrait_locked_until = NULL" in sets and "make_interval" not in sets
    else:
        assert "make_interval(days =>" in sets and upd[1]["days"] == 7


def test_the_admin_clear_passes_lock_days_through_without_folding_zero():
    src = _src(main.admin_pc_portrait_clear)
    assert "lock_days=lock_days" in src and "lock_days or None" not in src


def test_the_portrait_lock_class_is_the_only_two_argument_advisory_class():
    assert P.PC_P_LOCK_CLASS == 770902
    numeric = re.findall(r"pg_(?:try_)?advisory(?:_xact)?_lock(?:_shared)?\(\s*(\d+)\s*,", MAIN_SRC)
    assert numeric == [], numeric
    for name, value in re.findall(r"^([A-Z_]*LOCK_CLASS[A-Z_]*)\s*=\s*(\d+)", MAIN_SRC, re.M):
        assert int(value) != P.PC_P_LOCK_CLASS, name
    two_arg = re.findall(r"pg_advisory_xact_lock\(CAST\(:cls AS integer\), hashtext\(CAST\(:h AS text\)\)\)", MAIN_SRC)
    assert len(two_arg) >= 1
    assert MAIN_SRC.count('"cls": _pcp.PC_P_LOCK_CLASS') == len(two_arg)
    # and P has exactly ONE statement, `_pc_lock_blob`, with two callers: the
    # per-player set `_pc_lock_portrait_blobs` (which is what keeps "P before
    # R" a property of the code rather than of each caller) and the blob
    # janitor, which takes P before its guarded delete (Steam pictures v2 §6)
    body = _src(main._pc_lock_blob)
    assert body.count("CAST(:cls AS integer)") == len(two_arg) == 1
    assert _src(main._pc_lock_portrait_blobs).count("await _pc_lock_blob(") == 1
    assert _src(main._pc_portrait_blob_janitor).count("await _pc_lock_blob(") == 1
    assert MAIN_SRC.count("await _pc_lock_blob(") == 2


def test_the_acquire_and_the_revalidation_read_the_same_resolver_inputs():
    """`portrait_for` decides what a lease authorises. If the two statements
    that feed it selected different columns, one of them would resolve from a
    default and the two would disagree about the same subject."""
    # deleted, the rig hash, the Steam hash (Steam pictures v2 §1), banned — and
    # nothing else: no opt-out and no source since 2026-09-13
    assert main._PC_PORTRAIT_RESOLVE_COLS.count(" AS ") == 4
    for col in ("subject_deleted", "portrait_hash", "steam_portrait_hash", "subject_banned"):
        assert f"AS {col}" in main._PC_PORTRAIT_RESOLVE_COLS, col
    for dead in ("pc_opted_out_at", "pc_portrait_source"):
        assert dead not in main._PC_PORTRAIT_RESOLVE_COLS, dead
    for fn in (main.internal_pc_lease, main.internal_pc_lease_check):
        src = _src(fn)
        assert "_PC_PORTRAIT_RESOLVE_COLS" in src and "_pcp.portrait_for(" in src, fn.__name__


# ── the lease primitive ─────────────────────────────────────────────────────

def _sub(**over):
    row = {"subject_deleted": False, "portrait_hash": "ef" * 32, "subject_banned": False}
    row.update(over)
    return row


# the lease subject's id: a SteamID64, which the acquisition requires (v4.13, review r15)
LEASE_STEAM = "76561198000000765"


def _lease_db(steam=LEASE_STEAM, got=True, sub=None, depicts=True, events=(3, 4), held=True, pullers=("766",)):
    """`events`: the ids the named-events read answers with (each pulled by "766" from the subject
    `steam`); `held`: the SHARED try-lock on the other party (r7 H2). The shared key is listed before
    the exclusive one: the scripted answer is the first key the statement contains."""
    lease_id = uuid4()
    return Scripted({
        "SELECT steam_id FROM players": [[{"steam_id": steam}] if steam else []],
        "pg_try_advisory_xact_lock_shared": [[{"held": h}] for h in (held if isinstance(held, tuple) else (held,))],
        "pg_try_advisory_xact_lock": [[{"got": got}]],
        "AS subject_banned": [[sub if sub is not None else _sub()]],
        # the print named must depict the subject named
        "FROM pc_prints pr JOIN pc_cards c": [[{"one": 1}] if depicts else []],
        # every named event must resolve, and names its two parties (r7 H1/H2)
        "SELECT e.id, pl.steam_id AS puller": [[{"id": i, "puller": pullers[k % len(pullers)], "subject": steam}
                                                for k, i in enumerate(events)]],
        "INSERT INTO pc_delivery_leases": [[{"id": lease_id, "until": NOW + timedelta(seconds=60)}]],
    }), lease_id


def test_lease_acquire_refuses_a_print_that_does_not_depict_the_subject(monkeypatch):
    """A binder is mostly other people's cards. Leasing its owner for a print
    of someone else puts the owner's permission, ban state and portrait in
    place of the subject's, so the pair is checked here rather than trusted."""
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    db, _ = _lease_db(depicts=False)
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_lease({"subject_ref": str(PID), "print_id": str(PID)}, "k", db))
    assert ex.value.status_code == 404 and ex.value.detail == {"error": "print_not_of_subject"}
    assert db.rolled_back == 1 and db.count("INSERT INTO pc_delivery_leases") == 0
    # the check is made UNDER the identity lock, not before it
    assert _idx(db, "pg_try_advisory_xact_lock") < _idx(db, "FROM pc_prints pr JOIN pc_cards c")
    # a lease naming no print does not consult pc_prints at all
    db, _ = _lease_db()
    _run(main.internal_pc_lease({"subject_ref": str(PID)}, "k", db))
    assert db.count("FROM pc_prints pr JOIN pc_cards c") == 0


def test_lease_acquire_try_locks_the_identity_then_resolves_under_it(monkeypatch):
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    db, lease_id = _lease_db()
    ans = _run(main.internal_pc_lease({"subject_ref": str(PID), "print_id": str(PID), "event_ids": [3, "4"]}, "k", db))
    assert ans == {"lease_id": str(lease_id), "until": (NOW + timedelta(seconds=60)).isoformat(),
                   "portrait_kind": "game", "portrait_hash": "ef" * 32}
    order = [_idx(db, k) for k in ("SELECT steam_id FROM players", "pg_try_advisory_xact_lock", "AS subject_banned",
                                   "FROM pc_prints pr JOIN pc_cards c", "SELECT e.id, pl.steam_id AS puller",
                                   "pg_try_advisory_xact_lock_shared", "INSERT INTO pc_delivery_leases")]
    assert order == sorted(order)
    ins = db.log[_idx(db, "INSERT INTO pc_delivery_leases")]
    assert ins[1] == {"sid": str(PID), "print": str(PID), "ids": [3, 4], "h": "ef" * 32, "secs": 60.0}
    assert "make_interval(secs =>" in ins[0] and db.committed == 1
    assert db.log[_idx(db, "pg_try_advisory_xact_lock")][1] == {"sid": LEASE_STEAM}
    # the named events' OTHER party is try-locked SHARED, once; the subject (already held) is skipped (r7 H2)
    shared = [(q, p) for q, p in db.log if "pg_try_advisory_xact_lock_shared" in q]
    assert [p for _, p in shared] == [{"sid": "766"}]
    assert db.log[_idx(db, "SELECT e.id, pl.steam_id AS puller")][1] == {"ids": [3, 4]}


def test_lease_acquire_refuses_a_named_event_that_is_gone_and_a_party_that_is_held(monkeypatch):
    """r7 H1/H2: a named id that does not resolve is 404 event_gone (not transient: the next handout
    resolves it); a party whose identity a writer holds is 409 subject_busy (transient)."""
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    db, _ = _lease_db(events=(3,))
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_lease({"subject_ref": str(PID), "event_ids": [3, 4]}, "k", db))
    assert ex.value.status_code == 404 and ex.value.detail == {"error": "event_gone"}
    assert db.rolled_back == 1 and db.count("INSERT INTO pc_delivery_leases") == 0
    assert db.count("pg_try_advisory_xact_lock_shared") == 0   # refused before any party lock
    db, _ = _lease_db(held=False)
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_lease({"subject_ref": str(PID), "event_ids": [3, 4]}, "k", db))
    assert ex.value.status_code == 409 and ex.value.detail == {"error": "subject_busy", "retry_after": 2}
    assert db.rolled_back == 1 and db.count("INSERT INTO pc_delivery_leases") == 0
    # a lease naming no events reads no events and locks no party
    db, _ = _lease_db()
    _run(main.internal_pc_lease({"subject_ref": str(PID)}, "k", db))
    assert db.count("SELECT e.id, pl.steam_id AS puller") == 0 and db.count("pg_try_advisory_xact_lock_shared") == 0


def test_lease_acquire_try_locks_every_party_in_order_and_stops_at_the_first_one_held(monkeypatch):
    """r8 (tests, 2026-09-13): two pullers of the named events -> two SHARED try-locks in canonical
    order; the second one held by a writer is 409 after both were tried and the lease is never written;
    both free, the lease is written after both."""
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    db, _ = _lease_db(pullers=("767", "766"), held=(True, False))
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_lease({"subject_ref": str(PID), "event_ids": [3, 4]}, "k", db))
    assert ex.value.status_code == 409
    assert [p["sid"] for q, p in db.log if "pg_try_advisory_xact_lock_shared" in q] == ["766", "767"]
    assert db.count("INSERT INTO pc_delivery_leases") == 0
    db, _ = _lease_db(pullers=("767", "766"), held=(True, True))
    _run(main.internal_pc_lease({"subject_ref": str(PID), "event_ids": [3, 4]}, "k", db))
    assert [p["sid"] for q, p in db.log if "pg_try_advisory_xact_lock_shared" in q] == ["766", "767"]
    assert db.count("INSERT INTO pc_delivery_leases") == 1


def test_lease_acquire_answers_409_subject_busy_when_the_identity_is_held(monkeypatch):
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    db, _ = _lease_db(got=False)
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_lease({"subject_ref": str(PID)}, "k", db))
    assert ex.value.status_code == 409 and ex.value.detail == {"error": "subject_busy", "retry_after": 2}
    assert db.rolled_back == 1 and db.count("INSERT INTO pc_delivery_leases") == 0


def test_lease_acquire_resolves_none_for_a_pictureless_subject_and_404s_a_deleted_one(monkeypatch):
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    db, _ = _lease_db(sub=_sub(portrait_hash=None))   # no rig, no Steam column: the plate
    ans = _run(main.internal_pc_lease({"subject_ref": str(PID)}, "k", db))
    assert ans["portrait_kind"] == "none" and ans["portrait_hash"] is None
    assert db.log[_idx(db, "INSERT INTO pc_delivery_leases")][1]["h"] is None
    db, _ = _lease_db(steam=None)
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_lease({"subject_ref": str(PID)}, "k", db))
    assert ex.value.status_code == 404 and db.count("pg_try_advisory_xact_lock") == 0
    db, _ = _lease_db(sub=_sub(subject_deleted=True))
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_lease({"subject_ref": str(PID)}, "k", db))
    assert ex.value.status_code == 404 and db.rolled_back == 1


def test_lease_acquire_validates_its_payload_before_any_database_work(monkeypatch):
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    for payload in ({"subject_ref": "not-a-uuid"}, {"subject_ref": str(PID), "print_id": "x"},
                    {"subject_ref": str(PID), "event_ids": ["a"]}):
        db = Scripted({})
        with pytest.raises(HTTPException) as ex:
            _run(main.internal_pc_lease(payload, "k", db))
        assert ex.value.status_code == 422 and db.log == [], payload
    db, _ = _lease_db(events=range(200))
    _run(main.internal_pc_lease({"subject_ref": str(PID), "event_ids": list(range(500))}, "k", db))
    assert len(db.log[_idx(db, "INSERT INTO pc_delivery_leases")][1]["ids"]) == 200


def _check_row(**over):
    """What the revalidation reads: the lease, and the subject's resolver
    inputs as they stand NOW."""
    row = {"until": NOW, "unexpired": True, "leased_hash": "ef" * 32, "print_deliverable": True,
           "subject_deleted": False, "portrait_hash": "ef" * 32, "subject_banned": False, "events_ok": True,
           "subject_id_ok": True}
    row.update(over)
    return row


@pytest.mark.parametrize("over,live", [
    ({}, True),
    ({"unexpired": False}, False),                                   # the clock
    ({"subject_deleted": True}, False),
    ({"print_deliverable": False}, False),                           # discarded, gone, or not theirs
    ({"subject_banned": True}, False),                               # banned since the acquire
    ({"subject_id_ok": False}, False),                               # the subject's id is not a SteamID64 (v4.13, review r15)
    ({"events_ok": False}, False),                                 # an event it names stopped being deliverable for either party (r6 H1)
    ({"subject_banned": True, "leased_hash": None, "portrait_hash": None}, False),   # a ban is said outright, not through the hash (r6 M2)
    ({"portrait_hash": "ab" * 32}, False),                           # replaced since the acquire
    ({"leased_hash": None, "portrait_hash": None}, True),            # no picture then, none now
    ({"leased_hash": None, "portrait_hash": None, "steam_portrait_hash": "ab" * 32}, False),   # none then, Steam now
    ({"leased_hash": None}, False),                                  # none then, a picture now
])
def test_lease_check_answers_live_only_while_it_still_authorises_that_picture(monkeypatch, over, live):
    """The lease is not "a row that exists": it is the resolution recorded at
    acquire, re-resolved. Every writer that moves the resolution revokes it
    without having to find the row — including the one that cannot see it, a
    discard committing under a DIFFERENT subject's identity lock."""
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    lid = str(uuid4())
    db = Scripted({"FROM pc_delivery_leases l JOIN players p": [[_check_row(**over)]]})
    if live:
        assert _run(main.internal_pc_lease_check(lid, "k", db)) == {
            "lease_id": lid, "until": NOW.isoformat(), "live": True}
    else:
        with pytest.raises(HTTPException) as ex:
            _run(main.internal_pc_lease_check(lid, "k", db))
        assert ex.value.status_code == 404 and ex.value.detail == {"error": "lease_gone"}


def test_lease_check_and_release(monkeypatch):
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    lid = str(uuid4())
    db = Scripted({"FROM pc_delivery_leases l JOIN players p": [[_check_row()]]})
    assert _run(main.internal_pc_lease_check(lid, "k", db)) == {"lease_id": lid, "until": NOW.isoformat(), "live": True}
    # the print's deliverability is decided in the same statement, so it cannot
    # be read from a snapshot the lease row was not read in
    sql = db.log[0][0]
    assert "print_deliverable" in sql and "pc_prints" in sql and "pc_cards" in sql
    assert "events_ok" in sql and "FROM unnest(l.event_ids) AS named(id)" in sql and "subject_banned" in sql   # the events (per named id, r7 H1) and the ban, in the same statement (r6 H1/M2)
    for rows in ([_check_row(unexpired=False)], []):
        db = Scripted({"FROM pc_delivery_leases l JOIN players p": [rows]})
        with pytest.raises(HTTPException) as ex:
            _run(main.internal_pc_lease_check(lid, "k", db))
        assert ex.value.status_code == 404 and ex.value.detail == {"error": "lease_gone"}
    db = Scripted({})
    with pytest.raises(HTTPException):
        _run(main.internal_pc_lease_check("nope", "k", db))
    assert db.log == []
    db = Scripted({"DELETE FROM pc_delivery_leases WHERE id": [[{"id": lid}]]})
    assert _run(main.internal_pc_lease_release(lid, "k", db=db)) == {"released": 1} and db.committed == 1
    db = Scripted({})
    assert _run(main.internal_pc_lease_release("nope", "k", db=db)) == {"released": 0} and db.log == []


def test_the_internal_key_gate_is_the_first_statement_of_every_internal_pc_route():
    import ast
    import textwrap
    for fn in (main.internal_pc_lease, main.internal_pc_lease_check, main.internal_pc_lease_release,
               main.internal_pc_face_print, main.internal_pc_face_preview, main.internal_pc_face_back,
               main.internal_pc_motion_preview):
        body = ast.parse(textwrap.dedent(_src(fn))).body[0].body
        if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]   # the docstring
        first = body[0]
        assert isinstance(first, ast.Expr) and isinstance(first.value, ast.Call), fn.__name__
        assert getattr(first.value.func, "id", None) == "_require_internal_key", fn.__name__


# ── the clear unit and the admin clear ──────────────────────────────────────

def test_lease_wait_reads_only_live_leases():
    db = Scripted({"FROM pc_delivery_leases": [[{"left": 12}]]})
    assert _run(main._pc_lease_wait(db, str(PID))) == 12
    assert "until > now()" in db.log[0][0] and db.log[0][1] == {"pid": str(PID)}
    assert _run(main._pc_lease_wait(Scripted({"FROM pc_delivery_leases": [[{"left": None}]]}), str(PID))) is None
    assert _run(main._pc_lease_wait(Scripted({"FROM pc_delivery_leases": [[{"left": 0.4}]]}), str(PID))) == 1


def test_clear_unit_locks_hash_then_row_then_writes_then_deletes_the_orphan():
    """P BEFORE R (the order is V → I → C → P → R).

    This test used to assert the opposite, because that is what the code did:
    the hash was read with FOR NO KEY UPDATE and the blob lock taken after. Two
    players sharing a portrait then deadlock — one deletion holds R(A) and
    waits for P(H) while the other holds P(H) and waits for R(A) to refund A's
    bets. A test that pins the defect turns red on the fix and green on the
    bug, which is worse than no test (#441), so the order assertion is now the
    right way round and the unlocked key read is named explicitly."""
    until = NOW + timedelta(days=7)
    db = Scripted({"SELECT pc_game_portrait_hash, pc_steam_portrait_hash FROM players": [[{"pc_game_portrait_hash": "old" * 20, "pc_steam_portrait_hash": None}]],
                   "RETURNING pc_game_portrait_locked_until": [[{"l": until}]]})
    assert _run(main._pc_clear_portrait_unit(db, str(PID), lock_days=7)) == ("old" * 20, until)
    order = [_idx(db, k) for k in ("CAST(:cls AS integer)", "FOR NO KEY UPDATE", "UPDATE players SET", "UPDATE pc_portraits SET unreferenced_since")]
    assert order == sorted(order), db.log
    # the key read that P is taken on carries no row lock of its own
    assert "FOR NO KEY UPDATE" not in db.log[0][0]
    assert "SELECT pc_game_portrait_hash, pc_steam_portrait_hash FROM players" in db.log[0][0]
    plock = db.log[_idx(db, "CAST(:cls AS integer)")]
    assert plock[1] == {"cls": P.PC_P_LOCK_CLASS, "h": "old" * 20}
    upd = db.log[_idx(db, "UPDATE players SET")]
    assert "make_interval(days => CAST(:days AS integer))" in upd[0] and upd[1]["days"] == 7
    assert "pc_portrait_source" not in upd[0] and "src" not in upd[1]   # no source to force since 2026-09-13
    assert "pc_game_portrait_hash = NULL" in upd[0] and "pc_game_portrait_descriptor = NULL" in upd[0]
    assert "NOT EXISTS" in db.log[_idx(db, "UPDATE pc_portraits SET unreferenced_since")][0]
    # no previous blob: no hash lock, no delete; no lock_days: no lock clause
    db = Scripted({"SELECT pc_game_portrait_hash, pc_steam_portrait_hash FROM players": [[{"pc_game_portrait_hash": None, "pc_steam_portrait_hash": None}]],
                   "RETURNING pc_game_portrait_locked_until": [[{"l": None}]]})
    assert _run(main._pc_clear_portrait_unit(db, str(PID), lock_days=None)) == (None, None)
    assert db.count("CAST(:cls AS integer)") == 0 and db.count("UPDATE pc_portraits SET unreferenced_since") == 0
    upd = db.log[_idx(db, "UPDATE players SET")]
    assert "make_interval" not in upd[0] and "pc_portrait_source" not in upd[0]


def test_admin_clear_verifies_then_locks_then_waits_out_leases(monkeypatch):
    calls = []

    async def admin(db, admin_id, action, target, sig):
        calls.append((admin_id, action, target, sig))
        db.log.append(("ADMIN", None))
    monkeypatch.setattr(main, "_require_admin", admin)
    db = Scripted({"SELECT id FROM players WHERE steam_id": [[{"id": PID}]],
                   "FROM pc_delivery_leases": [[{"left": None}]],
                   "SELECT pc_game_portrait_hash, pc_steam_portrait_hash FROM players": [[{"pc_game_portrait_hash": "old" * 20, "pc_steam_portrait_hash": None}]],
                   "RETURNING pc_game_portrait_locked_until": [[{"l": NOW}]]})
    ans = _run(main.admin_pc_portrait_clear({"admin_steam_id": "1", "steam_id": STEAM, "lock_days": 99999,
                                             "signature": "s"}, db))
    assert ans == {"cleared": True, "had_portrait": True, "locked_until": NOW.isoformat()}
    assert calls == [("1", "pc_portrait_clear", f"{STEAM}:3650", "s")]
    order = [_idx(db, k) for k in ("ADMIN", "pg_advisory_xact_lock(hashtext", "SELECT id FROM players WHERE steam_id",
                                   "FROM pc_delivery_leases", "UPDATE players SET")]
    assert order == sorted(order) and db.committed == 1
    assert db.log[_idx(db, "UPDATE players SET")][1]["days"] == 3650
    # a live lease: 409 with its remaining seconds, nothing written
    db = Scripted({"SELECT id FROM players WHERE steam_id": [[{"id": PID}]],
                   "FROM pc_delivery_leases": [[{"left": 7}]]})
    with pytest.raises(HTTPException) as ex:
        _run(main.admin_pc_portrait_clear({"admin_steam_id": "1", "steam_id": STEAM, "lock_days": 0, "signature": "s"}, db))
    assert ex.value.status_code == 409 and ex.value.detail == {"error": "retry_after", "retry_after": 7}
    assert db.rolled_back == 1 and db.count("UPDATE players SET") == 0
    # lock_days 0 → no lock clause; a non-string signature is treated as absent
    db = Scripted({"SELECT id FROM players WHERE steam_id": [[{"id": PID}]],
                   "FROM pc_delivery_leases": [[{"left": None}]],
                   "SELECT pc_game_portrait_hash, pc_steam_portrait_hash FROM players": [[{"pc_game_portrait_hash": None, "pc_steam_portrait_hash": None}]],
                   "RETURNING pc_game_portrait_locked_until": [[{"l": None}]]})
    _run(main.admin_pc_portrait_clear({"admin_steam_id": "1", "steam_id": STEAM, "lock_days": -4, "signature": 5}, db))
    assert calls[-1] == ("1", "pc_portrait_clear", f"{STEAM}:0", "")
    assert "make_interval" not in db.log[_idx(db, "UPDATE players SET")][0]


# ── faces ───────────────────────────────────────────────────────────────────

def _face_row(**over):
    row = {"subject_deleted": False, "subject_banned": False,
           "portrait_hash": None, "subject_name": "Sid", "rating": None, "title": None, "rarity": "rare",
           "foil": False, "signed": False, "minted_at": NOW, "pool_rank": 12, "board_rank": None,
           "series_wins": 3, "series_losses": 1, "edition_id": 1, "print_id": PID, "top_card": "Leach",
           "discarded_at": None}
    row.update(over)
    return row


def _ctx(**over):
    ctx = {"locale": "en", "renderer_fp": "f" * 16, "labels": {"pc.edition": "Edition"}, "cat_rev": "0" * 16, "colors": {}}
    ctx.update(over)
    return ctx


def test_face_inputs_draw_the_public_name_and_key_every_input():
    spec, kind, phash, rev = main._pc_face_inputs(_face_row(subject_name="<b>Sid</b>"), _ctx())
    assert spec["name"] == "Sid" and kind == "none" and phash is None and re.match(r"^[0-9a-f]{16}$", rev)
    assert spec["edition_label"] == "Edition 1" and spec["minted_on"] == "2026-09-12"
    assert spec["print_short"] == "#" + str(PID).replace("-", "")[:6] and spec["title"] is None
    assert main._pc_face_inputs(_face_row(subject_name=STEAM), _ctx())[0]["name"] == ""
    assert main._pc_face_inputs(_face_row(portrait_hash="ab" * 32), _ctx())[1:3] == ("game", "ab" * 32)
    assert main._pc_face_inputs(_face_row(portrait_hash="ab" * 32, subject_banned=True), _ctx())[1:3] == ("none", None)
    assert main._pc_face_inputs(_face_row(), _ctx(cat_rev="1" * 16))[3] != rev


def test_face_inputs_carry_the_signature_style_for_signed_prints_only():
    """Sept 14 batch, S5: the subject's nametag SKUs become the spec's `sign`
    on a signed print (so the rev moves with a restyle), and nothing on an
    unsigned one (so its immutable URL never moves for a restyle)."""
    skus = ["nametag_bold", "nametag_neon_cyan"]
    plain = main._pc_face_inputs(_face_row(signed=True), _ctx())
    styled = main._pc_face_inputs(_face_row(signed=True, subject_nametag_skus=skus), _ctx())
    assert plain[0]["sign"] is None and styled[0]["sign"] == main._pcsig.signature_style(skus)
    assert styled[0]["sign"]["rgb"] == "#1FF0FF" and styled[0]["sign"]["bold"] is True
    assert styled[3] != plain[3]
    unsigned = main._pc_face_inputs(_face_row(), _ctx())
    assert main._pc_face_inputs(_face_row(subject_nametag_skus=skus), _ctx()) == unsigned
    assert unsigned[0]["sign"] is None
    # the floating name has no still form: the same style, the same rev
    assert main._pc_face_inputs(_face_row(signed=True, subject_nametag_skus=skus + ["nametag_float"]), _ctx())[3] == styled[3]
    # the SKU list rides the face row's own select: one read, no second query
    select = main._PC_PRINT_FACE_SELECT
    assert "AS subject_nametag_skus" in select and "si.kind = 'nametag'" in select and "ANY(s.nametag_style_ids)" in select
    assert "array_agg(si.sku ORDER BY si.sku)" in select
    # the probe and the preview draw unsigned faces: no style, the same key set as a print's spec
    assert set(styled[0]) == set(main._pc_face_inputs(_face_row(), _ctx())[0])


def test_render_face_answers_none_on_a_revision_mismatch_before_any_render(monkeypatch, tmp_path):
    face = _Face()
    monkeypatch.setattr(main, "_pcf", face)
    monkeypatch.setattr(main, "_pc_face_cache", P.FaceCache(str(tmp_path)))
    row, ctx = _face_row(), _ctx()
    rev = main._pc_face_inputs(row, ctx)[3]
    db = Scripted({"SELECT bytes FROM pc_portraits": [[{"bytes": b"portrait"}]]})
    assert _run(main._pc_render_face(db, row, ctx, "card", want="0" * 16)) == (rev, None)
    assert db.log == [] and face.rendered == []
    got = _run(main._pc_render_face(db, row, ctx, "tile", want=rev))
    assert got == (rev, b"\x89PNGtile") and face.rendered[0][1] == "tile" and face.rendered[0][2] is None
    assert os.path.exists(os.path.join(str(tmp_path), P.face_key(str(PID), rev, "en", "tile")))
    # a game portrait: its bytes are read by hash and handed to the renderer
    row2 = _face_row(portrait_hash="ab" * 32)
    got2 = _run(main._pc_render_face(db, row2, ctx, "card"))
    assert face.rendered[-1][2] == b"portrait" and got2[1] == b"\x89PNGcard"
    assert db.log[-1][1] == {"h": "ab" * 32}


def test_public_face_route_validates_shape_and_locale_before_the_row_read(monkeypatch, tmp_path):
    face = _Face()
    monkeypatch.setattr(main, "_pcf", face)
    monkeypatch.setattr(main, "_pc_face_cache", P.FaceCache(str(tmp_path)))
    monkeypatch.setattr(main, "_pc_served_locales", lambda: {"uk"})
    reads = []
    row = _face_row()

    async def face_row(db, print_id):
        reads.append(print_id)
        return row

    async def ctx(db, locale):
        return _ctx(locale=locale)
    monkeypatch.setattr(main, "_pc_face_row", face_row)
    monkeypatch.setattr(main, "_pc_face_ctx", ctx)
    rev = main._pc_face_inputs(row, _ctx(locale="uk"))[3]
    db = Scripted({})
    for args in ((str(PID).upper(), rev, "uk", "card"), (str(PID), rev, "fr", "card"), (str(PID), rev, "uk", "huge"),
                 (str(PID), "A" * 16, "uk", "card")):
        with pytest.raises(HTTPException) as ex:
            _run(main.pc_face_png(*args, db=db))
        assert ex.value.status_code == 404 and reads == [], args
    with pytest.raises(HTTPException) as ex:
        _run(main.pc_face_png(str(PID), "0" * 16, "uk", "card", db=db))
    assert ex.value.status_code == 404 and reads == [str(PID)] and face.rendered == []
    resp = _run(main.pc_face_png(str(PID), rev, "uk", "card", db=db))
    assert resp.media_type == "image/png" and resp.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert resp.body == b"\x89PNGcard" and resp.headers["content-length"] == str(len(resp.body))
    # A discarded print's face is served like a live one (Sept 14 batch, S3):
    # the owner's pack history and binder keep the picture under the stamp...
    row["discarded_at"] = NOW
    resp = _run(main.pc_face_png(str(PID), rev, "uk", "card", db=db))
    assert resp.media_type == "image/png" and resp.body == b"\x89PNGcard"
    # ...and the bot's internal route still refuses it: nothing announces or
    # shows a discarded print outside its owner's own history.
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_face_print(str(PID), "uk", "card", "k", Scripted({})))
    assert ex.value.status_code == 404


def test_internal_print_face_answers_the_current_revision_in_a_header(monkeypatch, tmp_path):
    face = _Face()
    monkeypatch.setattr(main, "_pcf", face)
    monkeypatch.setattr(main, "_pc_face_cache", P.FaceCache(str(tmp_path)))
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    row = _face_row()

    async def face_row(db, print_id):
        return row

    async def ctx(db, locale):
        return _ctx(locale=locale)
    monkeypatch.setattr(main, "_pc_bot_face_row", face_row)   # the public read with the subject's id rule (v4.13, review r15)
    monkeypatch.setattr(main, "_pc_face_ctx", ctx)
    resp = _run(main.internal_pc_face_print(str(PID), "fr", "card", "k", Scripted({})))
    assert resp.headers["x-face-rev"] == main._pc_face_inputs(row, _ctx(locale="en"))[3]
    assert resp.headers["cache-control"] == "private, max-age=60"
    # Discord card render parity: whether the face carries the top card's art
    # and which still it shows, from the row the pixels were drawn from.
    assert resp.headers["x-face-art"] == "drawn" and resp.headers["x-face-still"] == "none"
    row.update(top_card="Not In The Bundle", portrait_hash="ab" * 32)

    async def still(_db, _phash):
        return b"still"
    monkeypatch.setattr(main, "_pc_portrait_bytes", still)
    resp =_run(main.internal_pc_face_print(str(PID), "fr", "card", "k", Scripted({})))
    assert resp.headers["x-face-art"] == "none" and resp.headers["x-face-still"] == "base"
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_face_print(str(PID), "en", "poster", "k", Scripted({})))
    assert ex.value.status_code == 404


def test_the_bot_face_row_is_the_motion_select_with_the_subject_id_rule(monkeypatch):
    """LOW 1: the bot's face read is ONE statement carrying the face columns
    AND the servable columns, so the still header and the pixels come from the
    same row snapshot; there is no second read for the still."""
    seen = []

    class _Db:
        async def execute(self, statement, params=None):
            seen.append(" ".join(str(statement).split()))
            return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: None))
    assert _run(main._pc_bot_face_row(_Db(), str(PID))) is None
    assert len(seen) == 1
    motion = " ".join(main._PC_PRINT_MOTION_SELECT.split())
    assert seen[0].startswith(motion) and main._PC_FACE_SUBJECT_ID_SQL.split()[0] in seen[0]
    for column in ("m_hash", "m_static", "m_descriptor", "m_item", "active_dance_id", "subject_sid"):
        assert column in motion, column


def test_preview_face_reapplies_the_card_gate_before_the_member_read(monkeypatch):
    monkeypatch.setattr(main, "_pcf", _Face())
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    for sub in (_sub(subject_banned=True), _sub(subject_deleted=True)):
        db = Scripted({"AS subject_banned": [[{"display_name": "Sid", **sub}]]})
        with pytest.raises(HTTPException) as ex:
            _run(main.internal_pc_face_preview(str(PID), "en", "k", db))
        assert ex.value.status_code == 404 and ex.value.detail == {"error": "not_in_pool"}
        assert db.count("pc_pool_members") == 0
    db = Scripted({"AS subject_banned": [[{"display_name": "Sid", **_sub()}]], "FROM pc_pool_members": [[]]})
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_face_preview(str(PID), "en", "k", db))
    assert ex.value.status_code == 404 and db.count("pc_pool_members") == 1


def test_the_back_is_served_from_the_bundle_with_its_length(monkeypatch, tmp_path):
    face = _Face()
    face.ASSETS_DIR = str(tmp_path)
    with open(os.path.join(str(tmp_path), "Back.png"), "wb") as f:
        f.write(b"\x89PNG-back-bytes")
    monkeypatch.setattr(main, "_pcf", face)
    monkeypatch.setattr(main, "_pc_back_cache", {"bytes": None})
    monkeypatch.setattr(main, "_require_internal_key", lambda k: None)
    resp = _run(main.internal_pc_face_back("k"))
    assert resp.body == b"\x89PNG-back-bytes" and resp.headers["content-length"] == "15"


def test_labels_overlay_the_composite_msgctxt_rows_of_the_client_namespace(monkeypatch):
    face = _Face()
    face.ENGLISH = {"pc.edition": "Edition", "pc.foil": "Foil"}
    monkeypatch.setattr(main, "_pcf", face)
    db = Scripted({"FROM i18n_entries": [[{"msgctxt": "Edition\x04pc.edition", "target": "Видання\n"},
                                          {"msgctxt": "Foil\x04pc.foil", "target": "  "}]]})
    labels = _run(main._pc_labels(db, "uk"))
    assert labels == {"pc.edition": "Видання", "pc.foil": "Foil"}
    sql, params = db.log[0]
    assert "k.namespace = 'client'" in sql and "(k.sensitive IS FALSE OR e.state = 'approved')" in sql
    assert params == {"lang": "uk", "ctxs": ["Edition\x04pc.edition", "Foil\x04pc.foil"]}
    db = Scripted({})
    assert _run(main._pc_labels(db, "en")) == {"pc.edition": "Edition", "pc.foil": "Foil"} and db.log == []


def test_request_locale_is_the_effective_locale_of_the_informational_header(monkeypatch):
    monkeypatch.setattr(main, "_pc_served_locales", lambda: {"uk", "sv"})
    assert main._pc_locale(SimpleNamespace(headers={"X-Locale": "uk-UA"})) == "uk"
    assert main._pc_locale(SimpleNamespace(headers={"X-Locale": "fr"})) == "en"
    assert main._pc_locale(SimpleNamespace(headers={})) == "en"


def test_the_card_and_its_preview_read_one_snapshot():
    """r7 L1 (2026-09-13): /card returns the snapshot it read; the preview pins its member read to
    that snapshot when told (COALESCE to the latest otherwise), so a daily rotation between the two
    reads cannot pair an old-rank embed with a new-rank picture."""
    card = _src(main.internal_pc_card)
    assert "s.id AS snapshot_id" in card and '"snapshot_id": int(row["snapshot_id"])' in card
    # the member read is the one preview read both preview routes call (dance
    # cards B13, round 2): the face preview and the motion preview GIF pin the
    # same snapshot the same way, each passing the snapshot it was told
    read = _src(main._pc_preview_read)
    assert "AND m.snapshot_id = COALESCE(CAST(:snap AS bigint), (SELECT MAX(id) FROM pc_pool_snapshots))" in read
    assert '{"pid": player_ref, "snap": snapshot_id}' in read
    # the face preview hands its snapshot to the drawing helper (board row 24),
    # which hands it to the read; the motion preview hands it to the read itself
    prev = _src(main.internal_pc_face_preview)
    assert "snapshot_id: int | None = Query(None, ge=1)" in prev
    assert prev.count("await _pc_preview_face(db, player_ref, loc, snapshot_id)") == 1
    assert "pc_pool_members" not in prev
    for fn in (main._pc_preview_face, main.internal_pc_motion_preview):
        src = _src(fn)
        assert src.count("await _pc_preview_read(db, player_ref, loc, snapshot_id") == 1, fn.__name__
        assert "pc_pool_members" not in src, fn.__name__
    assert "snapshot_id: int | None = Query(None, ge=1)" in _src(main.internal_pc_motion_preview)


@pytest.mark.parametrize("gone, lookups, admin_w, target_w", [
    ("target", ["pid-1", None], "9", "deleted:abc"),   # the target's deletion committed first
])
def test_the_unban_persists_the_identities_the_lattice_re_read(monkeypatch, gone, lookups, admin_w, target_w):
    """r10 M1 (2026-09-13), executed: the identities the unban PERSISTS are the ones its locked re-read
    returned -- a participant whose deletion committed before the unban's lock is written as the
    tombstone, on the ban row's unbanned_by and on the audit row -- while the raw target id stays the
    UPDATE's lookup key (the ban row was written with it) and the answer to the caller. The target may be
    the deleted one; a deleted ACTOR is refused instead (r11, the next test). The lookups run in canonical
    order: the target "1", then the admin "9"."""
    async def _admin_ok(*a, **k):
        return None
    monkeypatch.setattr(main, "_require_admin", _admin_ok)
    db = _UnbanDb({"SELECT id FROM players WHERE steam_id": list(lookups),
                   "SELECT id, steam_id, deleted_at FROM players WHERE id = :pid": [
                       [{"id": [p for p in lookups if p][0], "steam_id": "deleted:abc", "deleted_at": "2026-09-13"}]]})
    res = _run(main.admin_unban(main._AdminUnbanReq(admin_steam_id="9", target_steam_id="1", hmac_signature="x"), db=db))
    assert res == {"status": "unbanned", "steam_id": "1", "rows": 1}
    update = [p for sql, p in db.log if "UPDATE player_bans SET unbanned_at" in sql]
    assert update == [{"admin": admin_w, "sid": "1"}], update
    # MODLOG-1: the record goes through _modlog_write, not the ORM
    rec = [p for sql, p in db.log if "INSERT INTO admin_actions" in sql]
    assert db.added == [] and [(p["a"], p["t"], p["act"]) for p in rec] == [(admin_w, target_w, "unban")]
    assert db.committed == 1
    assert _idx(db, "pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))") < _idx(db, "FOR NO KEY UPDATE") < _idx(db, "UPDATE player_bans")
    src = inspect.getsource(main.admin_unban)
    assert "rows = await _mail_lock_identities(" in src
    assert src.index("_mail_identity_to_write(rows, req.admin_steam_id)") < src.index("UPDATE player_bans")
    assert src.index("_mail_identity_to_write(rows, req.target_steam_id)") < src.index("UPDATE player_bans")
    assert '{"admin": admin_w, "sid": req.target_steam_id}' in src
    assert "actor=admin_w, action=\"unban\", target_steam_id=target_w" in src


def test_the_unban_refuses_an_actor_whose_deletion_committed_first(monkeypatch):
    """r11 M1/M4 (2026-09-13), executed: the unban's ACTOR must be live -- an admin whose own deletion
    committed while the unban waited for its lock is re-read as the tombstone and refused 403
    account_deleted before the UPDATE; nothing is written or committed. (A deleted account does not
    act; on the ban the row's banned_by references the raw admin_users id.)"""
    async def _admin_ok(*a, **k):
        return None
    monkeypatch.setattr(main, "_require_admin", _admin_ok)
    db = _UnbanDb({"SELECT id FROM players WHERE steam_id": [None, "pid-9"],
                   "SELECT id, steam_id, deleted_at FROM players WHERE id = :pid": [
                       [{"id": "pid-9", "steam_id": "deleted:abc", "deleted_at": "2026-09-13"}]]})
    with pytest.raises(HTTPException) as ex:
        _run(main.admin_unban(main._AdminUnbanReq(admin_steam_id="9", target_steam_id="1", hmac_signature="x"), db=db))
    assert (ex.value.status_code, ex.value.detail) == (403, "account_deleted")
    assert db.count("UPDATE player_bans") == 0 and db.added == [] and db.committed == 0
    assert db.count("FOR NO KEY UPDATE") == 1   # refused by the re-read, after the lock
    src = inspect.getsource(main.admin_unban)
    assert src.index("_mail_lock_identities(") < src.index("_mail_actor_live_or_raise(rows, req.admin_steam_id)") < src.index("UPDATE player_bans")
    # the helper itself: a tombstone row refuses, a live row and no row pass
    with pytest.raises(HTTPException):
        main._mail_actor_live_or_raise({"9": {"id": "p", "steam_id": "deleted:x", "deleted_at": "2026-09-13"}}, "9")
    assert main._mail_actor_live_or_raise({"9": {"id": "p", "steam_id": "9", "deleted_at": None}}, "9") is None
    assert main._mail_actor_live_or_raise({}, "9") is None and main._mail_actor_live_or_raise({"9": None}, "9") is None


def test_the_rate_refusal_audits_and_alerts_the_re_read_target_and_looks_up_the_raw_one():
    """r11 M2 (2026-09-13), executed: the ban-velocity refusal looks the target's ban up, takes the rate
    lock and counts by the RAW ids, but its audit row and its alert carry the identity the caller's
    lattice re-read -- the tombstone when the target's deletion committed first; without `target_w`
    the raw id is written, as before."""
    db = _GateDb({"FROM player_bans WHERE steam_id": [[]], "COUNT(*) FROM player_bans": [5],
                  "COUNT(*) FROM admin_actions": [1]})
    with pytest.raises(HTTPException) as ex:
        _run(main._ban_rate_gate_or_raise(db, "adm", "tgt", target_w="deleted:abc"))
    assert ex.value.status_code == 429
    assert [p["sid"] for sql, p in db.log if "FROM player_bans WHERE steam_id" in sql] == ["tgt"]
    assert [p["adm"] for sql, p in db.log if "ban-rate:" in sql] == ["adm"]
    assert [p["adm"] for sql, p in db.log if "COUNT(*) FROM player_bans" in sql] == ["adm"]   # the count is the admin's too (r12)
    audit = [p for sql, p in db.log if "INSERT INTO admin_actions" in sql]
    assert len(audit) == 1 and (audit[0]["a"], audit[0]["t"]) == ("adm", "deleted:abc")
    alert = [p for sql, p in db.log if "INSERT INTO pending_channel_posts" in sql]
    assert len(alert) == 1 and "`deleted:abc`" in alert[0]["c"] and "`tgt`" not in alert[0]["c"]
    db = _GateDb({"FROM player_bans WHERE steam_id": [[]], "COUNT(*) FROM player_bans": [5],
                  "COUNT(*) FROM admin_actions": [1]})
    with pytest.raises(HTTPException):
        _run(main._ban_rate_gate_or_raise(db, "adm", "tgt"))
    assert [p["t"] for sql, p in db.log if "INSERT INTO admin_actions" in sql] == ["tgt"]
    src = inspect.getsource(main.admin_ban)
    assert src.index("_mail_actor_live_or_raise(rows, req.admin_steam_id)") < src.index("_ban_rate_gate_or_raise(")
    assert "target_w=target_w" in src


def test_the_ack_executed_releases_by_event_and_by_id_then_marks_posted(monkeypatch):
    """r11 (2026-09-13), executed on the scripted session: the ack deletes the leases naming any acked
    event, then the leases it names by id, THEN marks the events posted, and commits once; ids alone,
    leases alone and neither each do only their part; a non-canonical lease id is refused before any
    statement."""
    monkeypatch.setattr(main, "_require_internal_key", lambda key: None)
    l1, l2 = str(uuid4()), str(uuid4())
    db = Scripted({"DELETE FROM pc_delivery_leases WHERE event_ids && CAST(:ids AS bigint[])": [[("a",), ("b",)]],
                   "DELETE FROM pc_delivery_leases WHERE id = ANY(CAST(:ids AS uuid[]))": [[("c",)]],
                   "UPDATE pc_events SET posted_at = now()": [[(1,), (2,)]]})
    res = _run(main.internal_pc_events_ack(ids="1,2", leases=l1 + "," + l2, x_internal_key="k", db=db))
    assert res == {"acked": 2, "released": 3} and db.committed == 1
    assert _idx(db, "event_ids && CAST(:ids AS bigint[])") < _idx(db, "id = ANY(CAST(:ids AS uuid[]))") < _idx(db, "UPDATE pc_events SET posted_at")
    assert [p for sql, p in db.log if "id = ANY(CAST(:ids AS uuid[]))" in sql] == [{"ids": [l1, l2]}]
    assert [p for sql, p in db.log if "event_ids &&" in sql] == [{"ids": [1, 2]}]
    assert all(sql.endswith("RETURNING id") for sql, _ in db.log if "DELETE FROM pc_delivery_leases" in sql)   # counted rows are returned rows (r12)
    assert [sql for sql, _ in db.log if "UPDATE pc_events" in sql][0].endswith("RETURNING id")
    # ids only (r12): the poll after a failed ack sends the ids with no lease list -- the event-overlap DELETE and
    # the UPDATE run, the explicit-lease DELETE does not, one commit
    db = Scripted({"DELETE FROM pc_delivery_leases WHERE event_ids && CAST(:ids AS bigint[])": [[("a",)]],
                   "UPDATE pc_events SET posted_at = now()": [[(1,), (2,)]]})
    assert _run(main.internal_pc_events_ack(ids="1,2", leases=None, x_internal_key="k", db=db)) == {"acked": 2, "released": 1}
    assert db.count("id = ANY(CAST(:ids AS uuid[]))") == 0 and db.count("event_ids &&") == 1 and db.count("UPDATE pc_events") == 1
    assert db.committed == 1 and _idx(db, "event_ids &&") < _idx(db, "UPDATE pc_events SET posted_at")
    assert [p for sql, p in db.log if "event_ids &&" in sql or "UPDATE pc_events" in sql] == [{"ids": [1, 2]}, {"ids": [1, 2]}]
    db = Scripted({"DELETE FROM pc_delivery_leases WHERE id = ANY(CAST(:ids AS uuid[]))": [[("c",)]]})
    assert _run(main.internal_pc_events_ack(ids="", leases=l1, x_internal_key="k", db=db)) == {"acked": 0, "released": 1}
    assert db.count("UPDATE pc_events") == 0 and db.count("event_ids &&") == 0 and db.committed == 1
    db = Scripted({})
    assert _run(main.internal_pc_events_ack(ids="", leases=None, x_internal_key="k", db=db)) == {"acked": 0, "released": 0}
    assert db.committed == 0 and db.log == []
    db = Scripted({})
    with pytest.raises(HTTPException) as ex:
        _run(main.internal_pc_events_ack(ids="1", leases="not-a-uuid", x_internal_key="k", db=db))
    assert ex.value.status_code == 422 and db.log == []


def test_the_rate_refusal_alerts_once_per_window_and_keys_its_lock_and_count_on_the_admin():
    """r12 (2026-09-13), executed: the second refusal of one admin within the window -- another target --
    is audited but not alerted again (the alert is once per burst, keyed on the admin's audit rows); the
    rate lock and the count are keyed on the admin on both attempts."""
    db = _GateDb({"FROM player_bans WHERE steam_id": [[]], "COUNT(*) FROM player_bans": [5],
                  "COUNT(*) FROM admin_actions": [1, 2]})
    for target in ("tgt", "tgt2"):
        with pytest.raises(HTTPException) as ex:
            _run(main._ban_rate_gate_or_raise(db, "adm", target))
        assert ex.value.status_code == 429
    assert db.count("INSERT INTO admin_actions") == 2 and db.count("INSERT INTO pending_channel_posts") == 1
    assert [p["t"] for sql, p in db.log if "INSERT INTO admin_actions" in sql] == ["tgt", "tgt2"]
    assert [p["adm"] for sql, p in db.log if "ban-rate:" in sql] == ["adm", "adm"]
    assert [p["adm"] for sql, p in db.log if "COUNT(*) FROM player_bans" in sql] == ["adm", "adm"]
    assert [p["adm"] for sql, p in db.log if "COUNT(*) FROM admin_actions" in sql] == ["adm", "adm"]
    assert db.committed == 2
    # r13: the dedup's predicate and its place -- the scripted counts [1, 2] alone would pass a count keyed on
    # the target or a count taken before the audit row was written; the predicate is pinned normalised and the
    # order on BOTH attempts: audit, count, audit, count
    assert [sql for sql, _ in db.log if "COUNT(*) FROM admin_actions" in sql] == [
        "SELECT COUNT(*) FROM admin_actions WHERE admin_steam_id = :adm AND action = 'ban_rate_blocked' "
        "AND created_at > NOW() - INTERVAL '5 minutes'"] * 2
    audits = [i for i, (sql, _) in enumerate(db.log) if "INSERT INTO admin_actions" in sql]
    counts = [i for i, (sql, _) in enumerate(db.log) if "COUNT(*) FROM admin_actions" in sql]
    assert len(audits) == len(counts) == 2 and audits[0] < counts[0] < audits[1] < counts[1], (audits, counts)


def test_a_restriction_target_outside_the_domain_is_refused_before_the_signature_and_the_gate(monkeypatch):
    """r13 (2026-09-13), rationale corrected by v4.13 (r14): admin_ban's target is the key the ban row is written
    with, and a target outside the moderation target's domain -- one to twenty ASCII digits, the whole string, the
    pattern migration 319 puts on every ACTIVE player_bans row -- is refused 422 before the signature check, any
    read, any lock and the ban-rate gate. Both ends of the length are pinned (one and twenty digits pass, none and
    twenty-one are refused), digits are [0-9] (Arabic-Indic and fullwidth digits refused), the match is the whole
    string (a trailing newline refused), and a NUL character -- PostgreSQL text cannot hold one, so the gate's
    best-effort refusal audit would fail on it silently (#656) -- is refused, as is every value no text bind can
    carry (UNBINDABLE below, a lone surrogate among them; review r15). A target that passes reaches the
    signature check unchanged. The unban makes no domain check before its UPDATE (the next test)."""
    reached = []

    async def admin(db, adm, action, target, sig):
        reached.append((action, target))
        raise HTTPException(status_code=403, detail="Bad admin signature")   # the probe stops at the signature check

    monkeypatch.setattr(main, "_require_admin", admin)

    def ban(target, db):
        return main.admin_ban(main._AdminBanReq(admin_steam_id="9", target_steam_id=target), db=db)

    for bad in ("7656119800000000x", "9" * 21, "", " 76561198000000008", "76561198000000008 ", "76561198000000008\n",
                "7656119800000000\x00",
                "\u0667\u0666\u0665\u0666\u0661\u0661\u0669\u0668\u0660\u0660\u0660\u0660\u0660\u0660\u0660\u0660\u0668",
                "\uff11", "photon_1", *UNBINDABLE):
        db = Scripted({})
        with pytest.raises(HTTPException) as ex:
            _run(ban(bad, db))
        assert ex.value.status_code == 422 and db.log == [] and db.committed == 0 and reached == [], repr(bad)
        assert main._mod_target_ok(bad) is False, repr(bad)
    for good in ("1", "76561198000000008", "9" * 20):
        db = Scripted({})
        with pytest.raises(HTTPException) as ex:
            _run(ban(good, db))
        assert (ex.value.status_code, reached[-1] if reached else None) == (403, ("ban", good)), repr(good)
        assert db.log == [] and db.committed == 0
        assert main._mod_target_or_422(good) == good and main._mod_target_ok(good) is True
    assert len(reached) == 3
    src = inspect.getsource(main.admin_ban)
    assert src.count('_mod_target_or_422(req.target_steam_id, "target_steam_id")') == 1
    assert src.index("_mod_target_or_422(") < src.index("_require_admin(") < src.index("_mail_lock_identities(")
    assert "_mod_target_or_422(" not in inspect.getsource(main.admin_unban)


class _ReleaseDb(_UnbanDb):
    """The unban's UPDATE releases `released` rows (the shared _UnbanDb always answers one)."""

    def __init__(self, script, released):
        super().__init__(script)
        self.released = released

    async def execute(self, statement, params=None):
        res = await super().execute(statement, params)
        res.rowcount = self.released
        return res


@pytest.mark.parametrize("key", ["9" * 21, "photon_1", "7656119800000000x", " 76561198000000008", ""])
def test_the_unban_releases_a_key_outside_the_domain_only_when_a_row_carries_it(monkeypatch, key):
    """v4.13 (r14 LOW, NO-GO 2): a ban stored under a key outside the domain (admin_ban took any string before
    v4.11) must stay releasable, so the unban makes no domain check before its UPDATE. When that UPDATE releases a
    row, the key -- whatever it is -- is the signature's, the UPDATE's, the audit row's and the answer's, verbatim,
    and the release commits. When it releases none, a key outside the domain is refused 422 by _mod_release_or_422
    after the UPDATE and before the audit row: no audit, no commit (once migration 319 is applied no ACTIVE row
    outside the domain exists, so from then on such a key never releases a row). An in-domain key that releases
    nothing still answers rows 0 with its audit row. The identity lattice locks the non-empty ids in canonical
    order; an empty key takes no identity lock (the lattice skips it)."""
    seen = []

    async def admin(db, adm, action, target, sig):
        seen.append((adm, action, target, sig))

    monkeypatch.setattr(main, "_require_admin", admin)

    def unban(target, db):
        req = main._AdminUnbanReq(admin_steam_id="9", target_steam_id=target, hmac_signature="x")
        return main.admin_unban(req, db=db)

    db = _ReleaseDb({}, 1)
    assert _run(unban(key, db)) == {"status": "unbanned", "steam_id": key, "rows": 1}
    assert seen == [("9", "unban", key, "x")]
    # CANONICAL order is (length, ordinal), not bare lexical. The two agree on
    # 17-digit ids and diverge on everything else, which this parametrisation is
    # full of: "7656119800000000x" and " 76561198000000008" both sort BEFORE "9"
    # lexically and AFTER it canonically. Before A1 round 2 the lattice sorted
    # for itself with bare sorted() while the formation paths used (length,
    # ordinal) -- two total orders in one advisory-lock class, which is a
    # deadlock between any two transactions sharing a mixed-length pair. The
    # rule is written out here rather than imported from main so this test
    # still fails if the production key changes underneath it.
    assert [p["sid"] for sql, p in db.log
            if "pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))" in sql] == sorted({"9", key} - {""}, key=lambda s: (len(s), s))
    assert [p for sql, p in db.log if "UPDATE player_bans SET unbanned_at" in sql] == [{"admin": "9", "sid": key}]
    # MODLOG-1: one record through _modlog_write; a key outside the 17-digit
    # form is the record's target but names no one in affected_steam_ids
    rec = [p for sql, p in db.log if "INSERT INTO admin_actions" in sql]
    assert db.added == [] and len(rec) == 1
    assert (rec[0]["act"], rec[0]["t"], json.loads(rec[0]["d"]), list(rec[0]["aff"])) == ("unban", key, {"rows": 1}, [])
    assert db.committed == 1
    db = _ReleaseDb({}, 0)
    with pytest.raises(HTTPException) as ex:
        _run(unban(key, db))
    assert (ex.value.status_code, ex.value.detail) == (422, "target_steam_id must be a numeric steam id")
    assert db.count("UPDATE player_bans SET unbanned_at") == 1 and db.count("INSERT INTO admin_actions") == 0
    assert db.committed == 0
    db = _ReleaseDb({}, 0)
    assert _run(unban("76561198000000008", db)) == {"status": "unbanned", "steam_id": "76561198000000008", "rows": 0}
    rec = [p for sql, p in db.log if "INSERT INTO admin_actions" in sql]
    assert len(rec) == 1 and json.loads(rec[0]["d"]) == {"rows": 0} and db.committed == 1
    assert list(rec[0]["aff"]) == ["76561198000000008"]   # ruling G: an unban that lifts nothing keeps its record
    src = inspect.getsource(main.admin_unban)
    assert "_mod_target_or_422(" not in src
    assert (src.index("UPDATE player_bans") < src.index("_mod_release_or_422(req.target_steam_id, res.rowcount)")
            < src.index("_modlog_write("))


# strings no text bind can carry: a NUL character (PostgreSQL text holds none) and lone surrogates (no UTF-8 encoding)
UNBINDABLE = ("\x00", "7656119800000000\x00", "photon_\x00", "\ud800", "76561198000000008\udfff")


def test_the_unban_refuses_a_key_no_text_bind_can_carry_before_any_statement(monkeypatch):
    """v4.13 (review r15 LOW): the unban makes no domain check before its UPDATE (the test above): a NUL key with a
    valid signature failed the identity lattice's first statement that binds it, its pre-read (500; the lattice
    pre-reads the admin's and the target's ids in sorted order), and a lone surrogate failed (500) in the admin
    check's canonical encode -- reached only once the admin id passes _is_admin and a signature is sent: the check
    refuses a non-admin 403 at _is_admin first, and _verify_admin_hmac returns False (403) before the encode when
    the secret is unset or no signature is sent. _mod_bindable_or_422 is the route's first statement: such a key
    is refused 422 with the
    domain's detail before the admin check, any statement, any audit row and any commit. No row can be keyed by such
    a string, so no release is refused that could have happened. Every key a text bind carries -- in the domain,
    outside it, empty, or a noncharacter -- reaches the admin check unchanged."""
    reached = []

    async def admin(db, adm, action, target, sig):
        reached.append((action, target))
        raise HTTPException(status_code=403, detail="Bad admin signature")   # the probe stops at the admin check

    monkeypatch.setattr(main, "_require_admin", admin)

    def unban(target, db):
        return main.admin_unban(main._AdminUnbanReq(admin_steam_id="9", target_steam_id=target, hmac_signature="x"),
                                db=db)

    for bad in UNBINDABLE:
        db = _ReleaseDb({}, 1)
        with pytest.raises(HTTPException) as ex:
            _run(unban(bad, db))
        assert (ex.value.status_code, ex.value.detail) == (422, "target_steam_id must be a numeric steam id"), repr(bad)
        assert db.log == [] and db.added == [] and db.committed == 0 and reached == [], repr(bad)
        assert main._pg_text_ok(bad) is False, repr(bad)
    carried = ("76561198000000008", "9" * 21, "photon_1", "", "￾", "\U0010ffff", "٧" * 17)
    for key in carried:
        db = _ReleaseDb({}, 1)
        with pytest.raises(HTTPException) as ex:
            _run(unban(key, db))
        assert (ex.value.status_code, reached[-1]) == (403, ("unban", key)), repr(key)
        assert db.log == [] and main._pg_text_ok(key) is True, repr(key)
    assert len(reached) == len(carried)
    fn = ast.parse(inspect.getsource(main.admin_unban)).body[0]
    assert ast.unparse(fn.body[0]) == "_mod_bindable_or_422(req.target_steam_id)"


def test_the_admin_portrait_clear_refuses_a_target_no_text_bind_can_carry_before_any_statement(monkeypatch):
    """v4.13 (review r15 sweep): the admin portrait clear signs its target and binds it in the identity lock and the
    players read, as the route's existing slice of it, its first 20 characters. A lone surrogate there failed in the
    admin check's canonical encode (500) -- reached only once the admin id passes _is_admin and a signature is
    sent: the check refuses a non-admin 403 at _is_admin first, and _verify_admin_hmac returns False (403) before
    the encode when the secret is unset or no signature is sent -- and a NUL character there with a valid
    signature failed the identity
    lock's bind (500). Such a target is refused 422 before the admin check, any statement and any commit. Every
    target whose slice a text bind carries -- a Steam id, outside the domain, empty, a noncharacter -- reaches the
    admin check as that slice; the new check alters nothing."""
    reached = []

    async def admin(db, adm, action, target, sig):
        reached.append((action, target))
        raise HTTPException(status_code=403, detail="Bad admin signature")   # the probe stops at the admin check

    monkeypatch.setattr(main, "_require_admin", admin)

    def clear(target, db):
        return main.admin_pc_portrait_clear({"admin_steam_id": "1", "steam_id": target, "lock_days": 0,
                                             "signature": "s"}, db)

    for bad in UNBINDABLE:
        db = Scripted({})
        with pytest.raises(HTTPException) as ex:
            _run(clear(bad, db))
        assert (ex.value.status_code, ex.value.detail) == (422, "steam_id is not storable text"), repr(bad)
        assert db.log == [] and db.committed == 0 and reached == [], repr(bad)
    carried = (STEAM, "9" * 20, "photon_1", "", "\ufffe", "\U0010ffff", "\u0667" * 17)
    for key in carried:
        db = Scripted({})
        with pytest.raises(HTTPException) as ex:
            _run(clear(key, db))
        assert (ex.value.status_code, reached[-1]) == (403, ("pc_portrait_clear", f"{key}:0")), repr(key)
        assert db.log == [] and main._pg_text_ok(key) is True, repr(key)
    assert len(reached) == len(carried)


def test_migration_319_puts_the_target_domain_on_active_bans_in_the_helpers_spelling():
    """v4.13 (r14 LOW): player_bans.steam_id is TEXT in the applied schema (028), so the api's check was the only
    boundary and nothing tied it to the table. Migration 319 adds the helper's pattern, anchored at both ends, as a
    CHECK on ACTIVE rows -- an unbanned row keeps whatever key it was written with, and an unban (which sets
    unbanned_at) always leaves a row the CHECK admits. (PostgreSQL's `$` is the end of the string, the boundary
    fullmatch has: measured on the primary 2026-09-14 for twenty and twenty-one digits, a trailing newline,
    Arabic-Indic and fullwidth digits.) The file counts the active rows outside the pattern and raises a named
    error with that count (ADD CONSTRAINT's own validation would fail on them too, without the count), adds the
    constraint only when it is absent, validates it (no NOT VALID) and is one explicit transaction. The domain is
    spelled once: no moderation route or core calls fullmatch itself."""
    with open(os.path.join(HERE, "..", "sql", "319_player_bans_active_key_numeric.sql"), encoding="utf-8") as fh:
        body = "\n".join(line for line in fh.read().splitlines() if not line.lstrip().startswith("--"))
    assert main._MOD_TARGET_PATTERN == "[0-9]{1,20}"
    anchored = "^" + main._MOD_TARGET_PATTERN + "$"
    assert re.findall(r"CHECK \((.*?)\);", body, re.S) == [f"unbanned_at IS NOT NULL OR steam_id ~ '{anchored}'"]
    assert body.count(f"WHERE unbanned_at IS NULL AND steam_id !~ '{anchored}'") == 1
    assert body.count("RAISE EXCEPTION") == 1
    assert (body.index("WHERE unbanned_at IS NULL AND steam_id !~") < body.index("RAISE EXCEPTION")
            < body.index("IF NOT EXISTS (SELECT 1 FROM pg_constraint")
            < body.index("ADD CONSTRAINT player_bans_active_key_numeric"))
    assert "conname = 'player_bans_active_key_numeric'" in body and "NOT VALID" not in body
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    assert lines[0] == "BEGIN;" and lines[-1] == "COMMIT;"
    for value, ok in (("1", True), ("9" * 20, True), ("9" * 21, False), ("", False), ("12\n", False),
                      ("\u0661\u0662", False), ("\uff11", False), ("photon_1", False)):
        assert main._mod_target_ok(value) is ok, repr(value)
    for fn in (main.admin_ban, main.admin_unban, main._moderation_case_act, main.chat_moderate_mute,
               main.chat_moderate_unmute, main._chat_mute_apply):
        assert "fullmatch(" not in inspect.getsource(fn), fn.__name__


def test_the_audit_rows_carry_the_whole_actor(monkeypatch):
    """v4.13 (D-g): admin_actions.admin_steam_id is TEXT in the applied schema (028) -- the String(20) in models.py
    is a declaration -- and a Discord moderator is recorded as `discord:<id>`, so the `[:20]` both audit writers
    applied kept only twelve digits of the id. Both writers, and the two Discord call sites (the lockdown and the
    context-menu mute), bind the whole actor; no call site in main.py slices an admin_steam_id it passes."""
    discord_id = "1234567890" * 2
    actor = "discord:" + discord_id   # 28 characters

    def audited(db):
        return [p["a"] for sql, p in db.log if "INSERT INTO admin_actions" in sql]

    # MODLOG-1: one writer remains
    db = _GateDb({})
    _run(main._modlog_write(db, actor=actor, action="chat_lockdown", details={}))
    assert audited(db) == [actor]
    db = _GateDb({})
    _run(main._set_chat_lockdown(db, True, actor))
    assert audited(db) == [actor]

    async def apply(db, row, **kw):
        return {"status": "ok", "muted": row["steam_id"], "purged": 0, "purged_rows": []}

    async def broadcast(rows):
        return None

    monkeypatch.setattr(main, "_apply_mute_for_row", apply)
    monkeypatch.setattr(main, "_broadcast_deletes", broadcast)
    monkeypatch.setattr(main, "_require_internal_key", lambda key: None)
    row = {"id": 7, "source": "game", "channel": "global", "steam_id": "76561198000000008", "discord_id": None,
           "display_name": "x", "origin_user_id": None, "origin_login": None, "author_verified": True,
           "deleted_at": None}
    db = _GateDb({"FROM chat_mirrors mr JOIN chat_messages cm": [[row]]})
    res = _run(main.internal_chat_discord_mute({"message_id": "m-1", "actor_discord_id": discord_id},
                                               x_internal_key="k", db=db))
    assert res["muted"] == "76561198000000008" and audited(db) == [actor] and db.committed == 1
    src = inspect.getsource(main)
    assert re.search(r'"a": admin_steam_id\[:', src) is None
    assert re.search(r"admin_steam_id=\w+\[:\d*\]", src) is None



def test_every_face_spec_carries_the_theme_colour():
    """Three places in main.py build a face spec, and they are 1500 lines
    apart: the print builder, the Discord preview route and the always-on
    Steam render probe. Updating one and missing another is invisible --
    the missed surface keeps drawing the band colour and every test stays
    green, because no test renders a Discord preview.

    So this asserts the CLASS rather than the three lines: every dict literal
    in main.py that is a face spec carries the colour beside the name.

    A face spec is identified by the fields only a face has -- `band` and
    `print_short` -- which separates the three from the four JSON wire dicts
    that also carry `top_card` and must NOT grow a colour."""
    import ast
    from pathlib import Path

    source = Path(main.__file__).read_text(encoding="utf-8")
    offenders, seen = [], []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Dict):
            continue
        keys = {k.value for k in node.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        if not {"band", "print_short"} <= keys:
            continue
        seen.append(node.lineno)
        if "top_card" in keys and "top_card_rgb" not in keys:
            offenders.append(node.lineno)
    assert len(seen) == 3, f"expected exactly 3 face specs, found {len(seen)} at {seen}"
    assert not offenders, f"face specs without top_card_rgb at lines {offenders}"


def test_the_spec_builder_feeds_the_real_renderer():
    """The seam nothing else covers. Every builder test substitutes `_Face`
    and every renderer test hands in a hand-built literal, so `pc_face` can
    ship the new badge while `main` still ships a boolean: full suite green,
    health ok, every face drawn with an empty column.

    This takes the spec the production builder actually produces and hands
    that exact dict to the real renderer."""
    import io as _io
    import pc_face as _real
    from PIL import Image as _Image
    from pc_themes_data import rgb_map as _map

    themes = _map()
    spec = main._pc_face_inputs(_face_row(rarity="common", top_card="Poison"), _ctx())[0]
    assert spec["top_card"] == "Poison"
    assert spec["top_card_rgb"] == themes["Poison"]

    png = _real.render_face(spec, _real._effective_labels({}), None, "card")
    with _Image.open(_io.BytesIO(png)) as image:
        box = tuple(_real.LAYOUT["rects"]["badge_name"])
        crop = image.convert("RGBA").crop(box)
        px = [p for p in crop.getdata() if p[3] > 128]
        assert px, "the builder's own spec drew no name"
        core = max(px, key=lambda p: sum((p[i] - (18, 20, 26)[i]) ** 2 for i in range(3)))[:3]
        assert core == themes["Poison"]
