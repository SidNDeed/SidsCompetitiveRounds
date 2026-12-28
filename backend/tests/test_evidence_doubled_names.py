"""An evidence record whose JSON names one member twice is refused (R-027), without a database.

json keeps the later value of a doubled name, so the text that was signed and the value that was checked and
stored could differ. What this file shows, through the real route functions over a session that answers from
memory:
  1. each of the four 1v1 routes refuses such a record 422 `record_dup`, wherever the doubled name stands, with
     equal values too, the same way on a repeat, and binds nothing;
  2. a record without a doubled name is accepted, bound byte for byte as it was sent, and parsed as json parses it;
  3. a doubled name in the envelope is 400 `body_dup`, after the session check;
  4. the strict decode's words, and that the team routes decode through the same function;
  5. each rule taken out alone: the check named beside it fails by an assertion.
The team routes' own answers are in test_team_evidence_pure.py and test_team_evidence_pg.py; the 1v1 routes
through the whole app, on a database, in test_evidence_refusal_census_pg.py."""
import asyncio
import hashlib
import json
import os
import re
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API_DIR = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API_DIR, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import card_revision_kit as ckit  # noqa: E402
import combat_evidence_fixtures as cfx  # noqa: E402
import identity_clock_fixtures as ifx  # noqa: E402
import main  # noqa: E402
import seat_evidence as se  # noqa: E402
import seat_evidence_fixtures as sfx  # noqa: E402
import team_evidence as te  # noqa: E402

KINDS = ("card", "clock", "combat", "seat")
# kind -> (main's name of the route, main's name of the module, the module's file, the signing key)
ROUTE = {"seat": ("submit_seat_evidence", "_sev", "seat_evidence", sfx.KEY),
         "card": ("submit_card_evidence", "_cev", "card_evidence", ckit.KEY),
         "combat": ("submit_combat_evidence", "_cbev", "combat_evidence", cfx.KEY),
         "clock": ("submit_identity_clock_evidence", "_ice", "identity_clock_evidence", ifx.KEY)}


def _body(kind, text=None):
    """A signed envelope of a good record of this kind, or of exactly `text`."""
    if kind == "card":
        return ckit.envelope(ckit.fixture_record("full_game") if text is None else text)
    fx, rec = {"seat": (sfx, sfx.base_record), "clock": (ifx, ifx.base_record),
               "combat": (cfx, lambda: cfx.a24_pair()[0])}[kind]
    return fx.envelope(rec(), text=text)


class _Rows:
    def __init__(self, rows=()):
        self._rows = list(rows)

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._rows[0]


class _Db:
    """The session of one route call: every switch on, both accounts known, no other record this hour. It keeps
    the values of each insert, and answers the first-record look with the row that the last one made."""
    def __init__(self, *steams):
        self.steams, self.stored, self.prior, self.asked = steams, [], None, 0

    async def execute(self, stmt, params=None):
        self.asked += 1
        sql = " ".join(str(stmt).split())
        if sql.startswith("SELECT value FROM runtime_settings"):
            return _Rows([("1",)])
        if sql.startswith("SELECT players.id"):
            return _Rows(types.SimpleNamespace(id="id-" + s, steam_id=s) for s in self.steams)
        if sql.startswith("SELECT id, attach_key"):
            return _Rows([self.prior] if self.prior else [])
        if sql.startswith("SELECT count(*)"):
            return _Rows([0])
        if sql.startswith("INSERT INTO"):
            self.stored.append(params)
            self.prior = {"id": 1, "attach_key": params["a"], "other_player_id": params["o"],
                          "payload_sha256": params["dg"], "conflict_at": None}
        return _Rows()

    async def commit(self):
        pass


class _Request:
    def __init__(self, raw):
        self._raw, self.headers, self.client = raw, {"X-Mod-Version": "1.41.0"}, None
        self.state = types.SimpleNamespace()

    async def body(self):
        return self._raw


def _post(mp, kind, raw, db, session=True):
    """(status, answer, the census word left, the seats the session check was asked for) of the kind's route."""
    seats = []

    async def verified(_request, seat, _db):
        seats.append(seat)
        return session
    mp.setattr(main, "_strict_steam_session_ok", verified)
    mp.setattr(main, "MATCH_HMAC_SECRET", ROUTE[kind][3])
    mp.setattr(main._conn_ranges, "classify_address", lambda _address: ("unknown", "u"))
    request = _Request(raw)
    got = asyncio.run(getattr(main, ROUTE[kind][0])(request, db))
    word = getattr(request.state, "evc_field", None)
    if isinstance(got, dict):
        return 200, got, word, seats
    return got.status_code, json.loads(got.body), word, seats


def _db_for(body):
    return _Db(body["seat_steam_id"], body["other_steam_id"])


def _raw(body):
    return json.dumps(body, separators=(",", ":")).encode("ascii")


# -- 1: the record --------------------------------------------------------------------

def _doubled(text):
    """{place: `text` with one name written twice there}. Each kind's record begins with `schema`, a number, and
    ends with `omit`, an object."""
    first = re.match(r'\{"schema":([0-9]+),', text)
    omit = re.search(r'"omit":\{("[a-z0-9_]+":(?:[0-9]+|\[[0-9,]*\]))', text)
    assert first and omit and text.endswith("}"), text[:80]
    rest = text[1:]
    return {
        "top, another value": '{"schema":"unchecked",' + rest,
        "top, the same value": '{"schema":' + first.group(1) + "," + rest,
        "top, apart": text[:-1] + ',"schema":' + first.group(1) + "}",
        "top, another spelling": '{"\\u0073chema":' + first.group(1) + "," + rest,
        "a nested object": text.replace(omit.group(0), omit.group(0) + "," + omit.group(1), 1),
        "a list of objects": '{"schema":[{"a":1},{"b":1,"b":1}],' + text[first.end():],
    }


def _said(kind, word):
    """The accept answer of the kind's route: the 1v1 seat route also names the optional keys it takes."""
    return {"status": word, "takes": ["dll_id"]} if kind == "seat" else {"status": word}


def _check_record(mp, kind):
    """Each doubled record, sent twice, is refused with the one answer and nothing is bound; the good one is
    stored, and the same objects with two names in place of one name twice get the field's own word."""
    good = _body(kind)
    db = _db_for(good)
    for place, text in _doubled(good["record"]).items():
        assert text != good["record"], (kind, place)
        raw = _raw(_body(kind, text))
        for turn in ("first", "repeat"):
            got = _post(mp, kind, raw, db)[:3]
            assert (got, db.stored) == ((422, {"detail": "record_dup"}, "record_dup"), []), (kind, place, turn, got)
    listed = _doubled(good["record"])["a list of objects"].replace('{"b":1,"b":1}', '{"b":1,"c":1}')
    got = _post(mp, kind, _raw(_body(kind, listed)), db)[:3]
    assert (got, db.stored) == ((422, {"detail": "schema"}, "schema"), []), (kind, got)
    got = _post(mp, kind, _raw(good), db)[:3]
    assert (got, len(db.stored)) == ((200, _said(kind, "recorded"), None), 1), (kind, got)


@pytest.mark.parametrize("kind", KINDS)
def test_a_record_that_names_a_member_twice_is_refused_and_not_bound(monkeypatch, kind):
    _check_record(monkeypatch, kind)


# -- 2: a record without a doubled name -------------------------------------------------

@pytest.mark.parametrize("kind", KINDS)
def test_a_good_record_is_bound_as_it_was_sent_and_parsed_as_json_parses_it(monkeypatch, kind):
    """A name that stands once in each of two objects is no doubled name: the lists named in `omit` are names of
    the record too, in every kind."""
    body = _body(kind)
    text, db = body["record"], _db_for(body)
    plain = json.loads(text)
    assert set(plain) & set(plain["omit"]), kind
    assert _post(monkeypatch, kind, _raw(body), db)[:2] == (200, _said(kind, "recorded"))
    (bound,) = db.stored
    assert (bound["p"], bound["n"]) == (text, len(text))
    assert bound["dg"] == hashlib.sha256(text.encode("ascii")).hexdigest()
    assert _post(monkeypatch, kind, _raw(body), db)[:2] == (200, _said(kind, "already_recorded"))
    assert len(db.stored) == 1
    mod = getattr(main, ROUTE[kind][1])
    parse = getattr(mod, "ice_parse_record" if kind == "clock" else "parse_record")
    rec = parse({"record_text": text})
    assert rec == plain and json.dumps(rec) == json.dumps(plain)            # the order of the names too


# -- 3: the envelope ----------------------------------------------------------------------

def _check_envelope(mp, kind):
    good = _body(kind)
    raw = _raw(good)
    for name in good:
        again = json.dumps(name).encode() + b":" + json.dumps(good[name]).encode()
        for twice in (b"{" + again + b"," + raw[1:], b"{" + json.dumps(name).encode() + b":0," + raw[1:]):
            assert json.loads(twice) == good, name                          # json sees the good envelope
            db = _db_for(good)
            status, answer, word, seats = _post(mp, kind, twice, db)
            assert (status, answer, word, db.stored) == (400, {"detail": "body_dup"}, "body_dup", []), (kind, name)
            assert seats == [good["seat_steam_id"]], (kind, name, seats)
    db = _db_for(good)
    status, answer, word, seats = _post(mp, kind, twice, db, session=False)
    assert (status, answer, word, db.asked) == (401, {"detail": "seat_session"}, "seat_session", 0), (kind, answer)
    assert _post(mp, kind, raw, db)[0] == 200 and len(db.stored) == 1, kind      # control


@pytest.mark.parametrize("kind", KINDS)
def test_an_envelope_that_names_a_member_twice_is_refused_after_the_session(monkeypatch, kind):
    _check_envelope(monkeypatch, kind)


def test_the_body_reader_gives_what_json_gives_and_marks_a_doubled_body_alone():
    for raw in (b'{"a":[1,2.5,null,true,"\\u00e9"],"b":"c"}', b"[]", b"3", b"null", b"{}",
                '{"a":"\u00e9"}'.encode("utf-16")):
        got = se.sev_body(raw)
        assert got == json.loads(raw) and type(got) is type(json.loads(raw)), raw
    marked = se.sev_body(b'{"a":1,"a":2}')
    assert marked == {"a": 2} and isinstance(marked, se.SevTwice)
    with pytest.raises(ValueError):
        se.sev_body(b"{")


@pytest.mark.parametrize("kind", KINDS)
def test_an_object_in_a_field_of_the_envelope_keeps_the_field_s_own_word(monkeypatch, kind):
    """The reader leaves an object inside the body as a tuple of pairs; each field refuses it as it refused the
    dict that json makes. An object where the seat stands names no seat."""
    good = _body(kind)
    words = {"contract": "contract", "other_steam_id": "steam_ids", "stable_game_key": "stable_game_key",
             "attach_key": "attach_key", "record": "record", "sig": "sig"}
    assert set(words) | {"seat_steam_id"} == set(good)
    for reader in (se.sev_body, json.loads):                                 # this reader, then json's own
        monkeypatch.setattr(main._sev, "sev_body", reader)
        for name, word in words.items():
            for value in ({}, {"a": 1}):
                got = _post(monkeypatch, kind, _raw({**good, name: value}), _db_for(good))[:2]
                assert got == (400, {"detail": word}), (kind, name, value, got)
        got = _post(monkeypatch, kind, _raw({**good, "seat_steam_id": {"a": 1}}), _db_for(good))[:2]
        assert got == (401, {"detail": "seat_session"}), (kind, got)


def test_the_compat_outcome_route_reads_a_doubled_body_as_before():
    """It shares the body's reader and is no evidence record: its check takes the marked object as a dict."""
    body = {"seat_steam_id": sfx.SEAT_A, "outcome": "finding", "plugins": ["a.b.c"], "sig": "0" * 64}
    twice = b'{"outcome":"not_run",' + _raw(body)[1:]
    marked = se.sev_body(twice)
    assert isinstance(marked, se.SevTwice)
    assert se.check_compat(marked) == se.check_compat(body)


# -- 4: the strict decode -------------------------------------------------------------------

@pytest.mark.parametrize("text,word", [
    ('{"a":1,"a":1}', "record_dup"),
    ('[{"a":{"b":0,"b":0}}]', "record_dup"),
    ('{"":0,"":0}', "record_dup"),
    ('{"a":1,"a":1.5}', "record_number"),          # met before the object closes
    ('{"a":1e2}', "record_number"),
    ('{"a":NaN}', "record_number"),
    ('{"a":-Infinity}', "record_number"),
    ('{"a":1,"a":1', "record_json"),               # the object never closes
    ("", "record_json"),
    ('{"a":1}{"a":1}', "record_json"),
])
def test_the_strict_decode_refuses_each_text_with_its_word(text, word):
    with pytest.raises(se.EvidenceRefused) as ex:
        se.sev_loads(text)
    assert (ex.value.status, ex.value.field) == (422, word)


def test_the_strict_decode_takes_a_name_once_in_each_object():
    for text in ('{"a":{"a":{"a":1}}}', '[{"a":1},{"a":1}]', '{"a":1,"A":2}', "{}", "[]"):
        assert se.sev_loads(text) == json.loads(text), text


def test_the_team_routes_decode_through_the_same_function(monkeypatch):
    calls, real = [], se.sev_loads
    monkeypatch.setattr(se, "sev_loads", lambda text: calls.append(text) or real(text))
    assert te.strict_loads('{"a":1}', "body") == {"a": 1} and calls == ['{"a":1}']
    for text, place in (('{"a":1,"a":1}', "body_dup"), ('{"a":1.5}', "body_number"), ("{", "body_json")):
        with pytest.raises(te.TeamRefused) as ex:
            te.strict_loads(text, "body")
        assert (ex.value.status, ex.value.field, ex.value.at) == (422, "team.record", place)


def test_the_census_knows_both_words():
    assert {"record_dup", "body_dup"} <= main._EVC_FIELDS


# -- 5: each rule taken out alone -------------------------------------------------------------

_ENVELOPE = '    if isinstance(payload, %sSevTwice):\n        raise %sEvidenceRefused(400, "body_dup")\n'
MUTANTS = (
    ("the refusal in the hook", "seat",
     '    if len(out) != len(pairs):\n        raise EvidenceRefused(422, "record_dup")\n', "", _check_record),
    ("equal values count too", "seat", "    if len(out) != len(pairs):\n",
     "    if any(out[k] != v for k, v in pairs):\n", _check_record),
    ("every object, not the record alone", "seat", "object_pairs_hook=_sev_once",
     'object_pairs_hook=lambda p: _sev_once(p) if p and p[0][0] == "schema" else dict(p)', _check_record),
    ("the seat record's decode", "seat", '    rec = sev_loads(env["record_text"])\n',
     '    rec = json.loads(env["record_text"])\n', _check_record),
    ("the card record's decode", "card", '    rec = se.sev_loads(env["record_text"])',
     '    rec = cm.parse_record_text(env["record_text"])', _check_record),
    ("the combat record's decode", "combat", '    rec = _sev.sev_loads(env["record_text"])\n',
     '    rec = json.loads(env["record_text"])\n', _check_record),
    ("the identity clock record's decode", "clock", '    rec = se.sev_loads(env["record_text"])\n',
     '    rec = json.loads(env["record_text"])\n', _check_record),
    ("the mark on a doubled body", "seat", "return out if len(out) == len(value) else SevTwice(out)", "return out",
     _check_envelope),
    ("the seat envelope's check", "seat", _ENVELOPE % ("", ""), "", _check_envelope),
    ("the combat envelope's check", "combat", _ENVELOPE % ("_sev.", ""), "", _check_envelope),
    ("the identity clock envelope's check", "clock", _ENVELOPE % ("se.", "se."), "", _check_envelope),
)


def _copy(mp, kind, cut=None, put=None):
    """main's module of this kind, replaced by a copy run from its source, with the one occurrence of `cut`
    replaced by `put`."""
    _route, handle, name, _key = ROUTE[kind]
    path = os.path.join(API_DIR, name + ".py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    if cut is not None:
        assert src.count(cut) == 1, (name, cut, src.count(cut))
        src = src.replace(cut, put)
    mod = types.ModuleType(name + "_copy")
    mod.__file__ = path
    mp.setitem(sys.modules, mod.__name__, mod)
    exec(compile(src, "<%s.py, a copy>" % name, "exec"), mod.__dict__)
    mp.setattr(main, handle, mod)


@pytest.mark.parametrize("rule,kind,cut,put,check", MUTANTS, ids=[m[0].replace(" ", "-") for m in MUTANTS])
def test_each_rule_taken_out_alone_is_caught(monkeypatch, rule, kind, cut, put, check):
    """The check passes on a plain copy of the module and fails on the copy without the rule."""
    _copy(monkeypatch, kind)
    check(monkeypatch, kind)
    _copy(monkeypatch, kind, cut, put)
    with pytest.raises(AssertionError):
        check(monkeypatch, kind)


@pytest.mark.parametrize("kind", KINDS)
def test_the_routes_without_the_marking_reader_are_caught(monkeypatch, kind):
    """main._sev_claimed_seat reading the body with json.loads, as before."""
    monkeypatch.setattr(main._sev, "sev_body", json.loads)
    with pytest.raises(AssertionError):
        _check_envelope(monkeypatch, kind)
