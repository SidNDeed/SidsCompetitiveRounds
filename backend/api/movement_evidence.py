"""1v1 movement evidence, server half (migration 477): it stores and keeps
records, and judges nothing.

What this module holds:

  * the envelope check of the 1v1 movement route: the contract word of this
    record, then the seat evidence envelope check (seat_evidence.parse_envelope),
    then this record's own byte bound; and the signing canonical, with its own
    prefix;
  * the accept switch, off unless its row says "1";
  * storage: the first record per (stable game key, seat), the conflict marker
    and the hourly cap;
  * the retention pass: attach each record to its ranked match, take the lists
    out of old records, remove records that no match was found for.

The record's form is not checked here. main.submit_movement_evidence calls
team_evidence.parse_team_record, the check of the team movement route, with the
one other fighter of a 1v1 game; mve_record_refusal turns its refusal into this
route's answer.

Statements here write only `movement_evidence`. They read `runtime_settings`
and `matches`, and touch no result, rating, gold or flag. A record is a
statement by the seat that sent it.
"""

from __future__ import annotations

import hashlib as _mve_hashlib
import hmac as _mve_hmac

from sqlalchemy import text as _mve_text

import seat_evidence as _mve_se

MVE_CONTRACT = "movement-evidence-v1"
MVE_SIGN_PREFIX = "movement-evidence:v1:"
MVE_PATH = "/api/v1/matches/movement-evidence"
# The team movement record's bound for one other fighter: 1536 for the self
# part and 1536 for the other part (team_evidence.record_cap("movement", 1)).
MVE_RECORD_MAX_BYTES = 3072
MVE_HOURLY_CAP = 40
MVE_SWITCH = "movement_evidence_accept"
MVE_OFF_WORD = "movement_evidence_off"   # the answer's word while the switch is off
MVE_EXPIRY_DAYS = 14                     # a record that no match was found for
MVE_LIST_DAYS = 120                      # the lists of any record
MVE_PASS_LOCK = "3s"         # a store holds its row for milliseconds; a longer hold is left to the next pass
MVE_PASS_STATEMENT = "15s"   # about two rows a ranked game: far under a second is usual, and the pass sends three

# The words a refused record is answered with: the place inside the record,
# the one other part written `o`. Any other place is answered `record`.
MVE_PLACES = (
    "keys", "schema", "s", "o", "x",
    "s.h", "s.pk", "s.pv", "s.ms", "s.n", "s.g", "s.omit", "s.key_order",
    "o.h", "o.pk", "o.pv", "o.ms", "o.n", "o.g", "o.omit", "o.key_order",
    "record_json", "record_dup", "record_number", "record_depth",
)


# -- the envelope and the signature --------------------------------------------

def mve_parse_envelope(payload) -> dict:
    """The envelope after its checks: 400 `body`, `body_dup` or `contract` here,
    then every rule and answer of seat_evidence.parse_envelope, then 413
    `record_bytes` over this record's own bound. A doubled name is asked for
    here because the copy below no longer carries the reader's mark. The answer
    also carries what team_evidence.parse_team_record reads: the kind, the
    others, the mode."""
    if not isinstance(payload, dict):
        raise _mve_se.EvidenceRefused(400, "body")
    if isinstance(payload, _mve_se.SevTwice):
        raise _mve_se.EvidenceRefused(400, "body_dup")
    if payload.get("contract") != MVE_CONTRACT:
        raise _mve_se.EvidenceRefused(400, "contract")
    env = _mve_se.parse_envelope(dict(payload, contract=_mve_se.CONTRACT))
    if len(env["record_bytes"]) > MVE_RECORD_MAX_BYTES:
        raise _mve_se.EvidenceRefused(413, "record_bytes")
    return dict(env, kind="movement", others=[env["other"]], mode="1v1")


def _mve_sha(b: bytes) -> str:
    return _mve_hashlib.sha256(b).hexdigest()


def mve_canonical(env: dict) -> str:
    """The seat evidence canonical's shape under this record's own prefix."""
    return (MVE_SIGN_PREFIX + env["seat"] + ":" + env["other"] + ":"
            + _mve_sha(env["stable"].encode("ascii")) + ":" + _mve_sha(env["attach"].encode("ascii")) + ":"
            + _mve_sha(env["record_bytes"]))


def mve_sign(key: str, env: dict) -> str:
    return _mve_hmac.new(key.encode(), mve_canonical(env).encode(), _mve_hashlib.sha256).hexdigest()


def mve_verify_sig(key: str, env: dict) -> bool:
    if not key:
        return False
    return _mve_hmac.compare_digest(env["sig"], mve_sign(key, env))


def mve_record_refusal(r) -> _mve_se.EvidenceRefused:
    """The refusal of the shared record check (status and place) as this
    route's own: the same status, and a word of MVE_PLACES or `record`."""
    place = r.at.replace("[0]", "", 1)
    return _mve_se.EvidenceRefused(r.status, place if place in MVE_PLACES else "record")


# -- the switch ------------------------------------------------------------------

async def mve_open(db) -> bool:
    """Whether the route stores. No row, or any value but "1", is off."""
    row = (await db.execute(_mve_text("SELECT value FROM runtime_settings WHERE key = :k"),
                            {"k": MVE_SWITCH})).first()
    return row is not None and str(row[0]) == "1"


# -- storage (called by main.submit_movement_evidence) -----------------------------

async def mve_store_record(db, env: dict, seat_id, other_id, header_version) -> dict:
    """Insert the first record for (stable game key, seat), or answer the
    repeat: the same attach key, other seat and record bytes are
    `already_recorded`; anything else is 409 `conflict`, stamped once on the
    stored row, which is otherwise left as it is. The seat's transaction
    advisory lock is taken first, so one seat's count and insert run one
    transaction at a time. Raises EvidenceRefused(409/429)."""
    from sqlalchemy import text   # by its own name: the census of advisory locks reads the key beside text()
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                     {"k": "movement_evidence:" + str(seat_id)})
    digest = _mve_sha(env["record_bytes"])
    prior = (await db.execute(_mve_text(
        "SELECT id, attach_key, other_player_id, payload_sha256 FROM movement_evidence "
        "WHERE stable_game_key = :k AND seat_player_id = :s FOR NO KEY UPDATE"),
        {"k": env["stable"], "s": seat_id})).mappings().first()
    if prior is not None:
        if (prior["attach_key"] == env["attach"] and prior["other_player_id"] == other_id
                and prior["payload_sha256"] == digest):
            return {"status": "already_recorded"}
        kind = ("attach_key" if prior["attach_key"] != env["attach"]
                else "other_seat" if prior["other_player_id"] != other_id else "payload")
        await db.execute(_mve_text(
            "UPDATE movement_evidence SET conflict_at = COALESCE(conflict_at, now()), "
            "  conflict_kind = COALESCE(conflict_kind, :ck) WHERE id = :i"),
            {"ck": kind, "i": prior["id"]})
        await db.commit()
        raise _mve_se.EvidenceRefused(409, "conflict")
    recent = (await db.execute(_mve_text(
        "SELECT count(*) FROM movement_evidence WHERE seat_player_id = :s "
        "AND received_at > now() - make_interval(hours => 1)"), {"s": seat_id})).scalar_one()
    if recent >= MVE_HOURLY_CAP:
        raise _mve_se.EvidenceRefused(429, "seat_hourly_cap")
    await db.execute(_mve_text(
        "INSERT INTO movement_evidence (stable_game_key, attach_key, seat_player_id, other_player_id, "
        "  header_mod_version, payload, payload_sha256, payload_bytes) "
        "VALUES (:k, :a, :s, :o, :hv, CAST(:p AS jsonb), :dg, :n)"),
        {"k": env["stable"], "a": env["attach"], "s": seat_id, "o": other_id, "hv": header_version,
         "p": env["record_text"], "dg": digest, "n": len(env["record_bytes"])})
    await db.commit()
    return {"status": "recorded"}


# -- retention (primary only; the last step of main.review_worker_pass) --------------

# A record belongs to the ranked match of its two seats whose photon_room_id is
# the record's own attach key, once that match ended READY_LAG_S ago: the rule
# of the seat evidence worker. The earliest such match is taken, and a record
# that has a match keeps it.
_MVE_ATTACH_SQL = (
    "WITH found AS ("
    "  SELECT DISTINCT ON (e.id) e.id AS eid, m.id AS mid "
    "    FROM movement_evidence e "
    "    JOIN matches m ON m.photon_room_id = e.attach_key AND m.is_ranked IS TRUE "
    "     AND ((m.player1_id = e.seat_player_id AND m.player2_id = e.other_player_id) "
    "       OR (m.player1_id = e.other_player_id AND m.player2_id = e.seat_player_id)) "
    "     AND m.ended_at <= now() - make_interval(secs => CAST(:lag AS int)) "
    "   WHERE e.match_id IS NULL "
    "   ORDER BY e.id, m.ended_at, m.id) "
    "UPDATE movement_evidence t SET match_id = found.mid FROM found "
    " WHERE t.id = found.eid AND t.match_id IS NULL")

# The four lists leave both parts; `n`, `g`, `omit`, `schema` and `x` stay.
_MVE_LISTS_SQL = (
    "UPDATE movement_evidence SET payload = payload "
    "  #- '{s,h}' #- '{s,pk}' #- '{s,pv}' #- '{s,ms}' "
    "  #- '{o,0,h}' #- '{o,0,pk}' #- '{o,0,pv}' #- '{o,0,ms}', lists_purged_at = now() "
    " WHERE lists_purged_at IS NULL "
    "   AND received_at < now() - make_interval(days => CAST(:d AS int))")

_MVE_EXPIRE_SQL = (
    "DELETE FROM movement_evidence WHERE match_id IS NULL "
    "   AND received_at < now() - make_interval(days => CAST(:d AS int))")


async def mve_keep_records(db, purge: bool) -> dict:
    """The retention steps in the caller's transaction: attach, and with
    `purge` the two time limits after it, so a record whose match is there is
    attached before the expiry looks at it. Returns the row counts."""
    out = {"attached": (await db.execute(_mve_text(_MVE_ATTACH_SQL),
                                         {"lag": _mve_se.READY_LAG_S})).rowcount}
    if purge:
        out["lists"] = (await db.execute(_mve_text(_MVE_LISTS_SQL), {"d": MVE_LIST_DAYS})).rowcount
        out["expired"] = (await db.execute(_mve_text(_MVE_EXPIRE_SQL), {"d": MVE_EXPIRY_DAYS})).rowcount
    return out


async def mve_retention_pass(session_factory, purge: bool) -> dict:
    """mve_keep_records in one transaction of its own. The accept switch is not
    read: stored records keep their limits while the route is off. Without the
    table it does nothing. Each statement ends at the two limits, which last as
    long as the transaction. An error, a limit reached too, is returned as its
    class name and not raised: the worker prints it, goes on to the 2v2 and FFA
    step, and the next pass does what this one left."""
    try:
        async with session_factory() as db:
            await db.execute(_mve_text(
                "SELECT set_config('lock_timeout', CAST(:lt AS text), true), "
                "set_config('statement_timeout', CAST(:st AS text), true)"),
                {"lt": MVE_PASS_LOCK, "st": MVE_PASS_STATEMENT})
            if not (await db.execute(_mve_text(
                    "SELECT to_regclass('movement_evidence') IS NOT NULL"))).scalar():
                return {"no_table": 1}
            out = await mve_keep_records(db, purge)
            await db.commit()
            return out
    except Exception as ex:   # noqa: BLE001 -- the count line names it
        return {"error": type(ex).__name__}
