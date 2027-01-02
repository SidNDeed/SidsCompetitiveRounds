"""Operator keys: a key whose answer was lost is ended and given again in one request (`replaces`), on PostgreSQL.

  KR1  both slots live: the named key ends, the new one takes its slot, and the gate reads the new and refuses the old at once;
  KR2  an id that is unknown, ended already, or another operator's: 404, and every live key stays;
  KR3  the signature covers the id: one for the name alone is refused;
  KR4  the seat's tool signs what the route asks for."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE, os.path.join(HERE, "..", "..", "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import main  # noqa: E402
import read_gate  # noqa: E402
import read_gate_testkit as K  # noqa: E402
import read_gate_tools as tools  # noqa: E402
from mail_watch_kit import mutated_source, red  # noqa: E402
from test_operator_keys import _issue, _revoke, client, lane  # noqa: E402,F401

PATH = "/api/v1/admin/operators/keys"


def again(client, name, key_id, signed=None):
    return client.post(PATH, json={
        "admin_steam_id": K.ADMIN_ID, "operator_name": name, "contact": "ops@example.invalid", "replaces": key_id,
        "hmac_signature": K.admin_sign("operator_key_issue", signed or "%s:%s" % (name, key_id))})


def live(lane):
    return sorted((r[0], r[1], r[2]) for r in lane.fetch(
        "SELECT operator_name, slot, id FROM api_operator_keys WHERE revoked_at IS NULL"))


def reads(client, key):
    return client.get(read_gate.PROBE_PATH, headers={"X-Operator-Key": key, "X-Mod-Version": K.LIVE_VERSION}).status_code


def reissued(client, lane):
    kept, lost = _issue(client, "scrmod").json(), _issue(client, "scrmod").json()
    read_gate.mode_cache_set("enforce")
    assert reads(client, lost["key"]) == 200, "KR1 the key is read before"
    r = again(client, "scrmod", lost["id"])
    assert r.status_code == 200, ("KR1", r.text)
    new = r.json()
    assert (new["slot"], new["id"] != lost["id"]) == (lost["slot"], True), ("KR1", new["slot"])
    assert live(lane) == sorted([("scrmod", kept["slot"], kept["id"]), ("scrmod", new["slot"], new["id"])]), ("KR1", live(lane))
    got = tuple(reads(client, k["key"]) for k in (kept, new, lost))
    assert got == (200, 200, 401), ("KR1", got)
    lines = [r[0] for r in lane.fetch("SELECT action FROM admin_actions WHERE admin_steam_id = $1 ORDER BY created_at DESC,"
                                      " id DESC LIMIT 2", K.ADMIN_ID)]
    assert sorted(lines) == ["operator_key_issue", "operator_key_revoke"], ("KR1", lines)


def refused(client, lane):
    mine, other, ended = (_issue(client, n).json() for n in ("scrmod", "another", "scrmod"))
    _revoke(client, ended["id"])
    before = live(lane)
    for key_id in (other["id"], ended["id"], mine["id"] + 10 ** 6):
        r = again(client, "scrmod", key_id)
        assert (r.status_code, r.json()["detail"]) == (404, "no_live_key"), ("KR2", key_id, r.text)
        assert live(lane) == before, ("KR2", live(lane))


def unsigned(client, lane):
    mine = _issue(client, "scrmod").json()
    r = again(client, "scrmod", mine["id"], signed="scrmod")
    assert r.status_code == 403, ("KR3", r.status_code)
    assert [k[2] for k in live(lane)] == [mine["id"]], ("KR3", live(lane))


def test_a_lost_answer_is_one_request(client, lane):
    reissued(client, lane)


def test_only_a_live_key_of_that_operator_is_replaced(client, lane):
    refused(client, lane)


def test_the_signature_covers_the_id(client, lane):
    unsigned(client, lane)


def test_the_tool_signs_it():
    sent = []
    caller = tools.AdminCaller(lambda *a, **kw: sent.append((a, kw["body"])), K.ADMIN_ID, K.ADMIN_SECRET)
    caller.issue_key(" ScrMod ", "c", replaces=7)
    caller.issue_key("scrmod", "c")
    (where, one), (_w, plain) = sent
    assert where == ("POST", PATH) and one["replaces"] == 7 and "replaces" not in plain, "KR4"
    assert one["hmac_signature"] == K.admin_sign("operator_key_issue", "scrmod:7"), "KR4"
    assert plain["hmac_signature"] == K.admin_sign("operator_key_issue", "scrmod"), "KR4"


@pytest.mark.parametrize("tag,scene,pairs", [
    ("KR1", reissued, [("read_gate.forget_operator_key_id(req.replaces)", "pass")]),
    ("KR2", refused, [(" AND operator_name = :n AND revoked_at IS NULL", " AND CAST(:n AS text) IS NOT NULL AND revoked_at IS NULL")]),
    ("KR3", unsigned, [('f"{name}:{req.replaces}"', "name")]),
], ids=["the-old-key-is-remembered", "any-operators-key", "the-name-alone-is-signed"])
def test_each_rule_is_seen(client, lane, monkeypatch, tag, scene, pairs):
    ns = {}
    exec(compile(mutated_source(main.admin_operator_key_issue, pairs), "<mutant>", "exec"), main.__dict__, ns)
    (route,) = [r for r in main.app.routes if getattr(r, "path", "") == PATH]
    monkeypatch.setattr(route.dependant, "call", ns["admin_operator_key_issue"])
    with red(tag):
        scene(client, lane)
