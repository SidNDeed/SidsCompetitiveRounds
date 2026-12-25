"""What a kept copy of a match report holds (schemas.KeptReport). No database.

A copy on file is compared with the same report sent again, and for a while the
api before this one does the comparing: on the other box during a deploy, on
both after a way back. That api counts a null key and a missing key as two
reports. So a key that came later is in a copy only with a value, and every
older key is in it as before.
"""
import copy
import json
import typing

import pytest
from pydantic import BaseModel, Field

import main
import schemas
import test_observation_not_recorded as obs

PAIR = ("blocks_strict", "blocks_strict_presses")
# The keys of each part, in their order, as the api before migration 520 wrote them. Written out here, never read
# from the module under test.
OLD = {
    schemas.PlayerMatchData: "steam_id display_name cards card_offers end_stats",
    schemas.TeamPlayerTelemetry:
        "fps_timeline ping_timeline ping_avg hit_timeline block_timeline damage_dealt_timeline bullets_fired "
        "bullets_hit blocks_activated blocks_successful keys_pressed active_seconds damage_dealt kills deaths "
        "kill_timeline death_times",
    schemas.TeamMatchReport:
        "series_id t1a t1b t2a t2b t1_rounds_won t2_rounds_won t1_points_total t2_points_total winner_team "
        "photon_room_id game_version region match_duration started_at hmac_signature is_ranked "
        "reported_by_steam_id t1a_fps t1b_fps t2a_fps t2b_fps t1a_telemetry t1b_telemetry t2a_telemetry "
        "t2b_telemetry game_id game_id_sig point_timeline point_times t1_game_points t2_game_points",
    schemas.OvtMatchReport:
        "series_id solo duo_a duo_b solo_rounds_won duo_rounds_won solo_points_total duo_points_total winner_side "
        "photon_room_id game_version region match_duration started_at hmac_signature is_ranked "
        "reported_by_steam_id solo_fps duo_a_fps duo_b_fps solo_damage_timeline duo_a_damage_timeline "
        "duo_b_damage_timeline game_id game_id_sig solo_telemetry duo_a_telemetry duo_b_telemetry point_timeline "
        "point_times solo_game_points duo_game_points",
    schemas.FfaPlayerEntry:
        "steam_id display_name slot rounds_won points_total kills damage_dealt kill_timeline damage_dealt_timeline "
        "left_early absent game_points_at_leave fps cards card_offers telemetry end_stats",
    schemas.FfaMatchReport:
        "lobby_id players winner_steam_id photon_room_id game_version region match_duration started_at "
        "hmac_signature is_ranked reported_by_steam_id timeline self_lag",
}
# These two are parts of answers as well, so they carry no rule of their own. A key added to one of them would stand in
# every kept copy: whoever adds it decides here how the older api compares the two copies.
CARDS = {schemas.CardPick: "card_name card_rarity pick_order round_number rolled",
         schemas.CardOfferEntry: "card_name round_number was_picked"}
KINDS = ("2v2", "1v2", "FFA")

_json = json


def _quarantine_same_payload(stored, incoming: str) -> bool:
    # The comparison of the api before migration 441, its lines word for word.
    try:
        left = _json.loads(stored) if isinstance(stored, (str, bytes)) else stored
    except Exception:
        return False
    if left is None:
        return False
    try:
        right = _json.loads(incoming)
    except Exception:
        return False
    return left == right


def _one_report(same, one, two):
    """Whether `same` takes the two copies for one report, whichever is on file
    and in whichever of its two forms; the four answers have to agree."""
    said = set()
    for stored, incoming in ((one, two), (two, one)):
        incoming = json.dumps(incoming, default=str)
        stored = json.dumps(stored, default=str)
        said |= {same(stored, incoming), same(json.loads(stored), incoming)}
    assert len(said) == 1, "the comparison depends on which copy is on file"
    return said.pop()


def _body(kind, **more):
    """A report as today's client sends it: telemetry with the older counts on
    every seat but the last, a card on one player. `more` goes to the first."""
    body = obs._base(kind)
    seats = [path for mode, path in obs._slots() if mode == kind]
    for i, path in enumerate(seats[:-1]):
        obs._put(body, path, {"blocks_successful": 4, "hit_timeline": "", **(more if i == 0 else {})})
    player = {"2v2": lambda: body["t1a"], "1v2": lambda: body["solo"], "FFA": lambda: body["players"][0]}[kind]()
    player["cards"] = [{"card_name": "Leach", "pick_order": 1, "round_number": 1}]
    player["card_offers"] = [{"card_name": "Leach", "round_number": 1}]
    return body


def _report(kind, **more):
    return obs.REPORTS[kind].model_validate(_body(kind, **more))


def _older_copy(value):
    """What the older api keeps of this report: of each part the keys it knew,
    null or not. Read from the values themselves, not from the dump."""
    if isinstance(value, BaseModel):
        held = dict(value)
        return {name: _older_copy(held[name]) for name in {**OLD, **CARDS}[type(value)].split()}
    return [_older_copy(v) for v in value] if isinstance(value, list) else value


def _with_null_pair(node):
    if isinstance(node, dict):
        out = {k: _with_null_pair(v) for k, v in node.items()}
        return {**dict.fromkeys(PAIR), **out} if "blocks_successful" in out else out
    return [_with_null_pair(v) for v in node] if isinstance(node, list) else node


@pytest.mark.parametrize("kind", KINDS)
def test_a_report_without_the_counts_is_kept_as_before_and_found_by_the_older_api(kind):
    report = _report(kind)
    new, old = report.model_dump(), _older_copy(report)
    assert new == old, "a kept copy of today's report has changed"
    assert json.loads(report.model_dump_json()) == json.loads(json.dumps(old)), "the text form has changed"
    assert report.model_dump(mode="json") == json.loads(json.dumps(old))
    assert _one_report(_quarantine_same_payload, old, new), "the older api takes one report for two"
    assert _one_report(main._quarantine_same_payload, old, new)
    # control: with the pair as null the older api does take it for two, and this build does not
    assert not _one_report(_quarantine_same_payload, old, _with_null_pair(new))
    assert _one_report(main._quarantine_same_payload, old, _with_null_pair(new))


@pytest.mark.parametrize("sent", [{"blocks_strict": 3, "blocks_strict_presses": 7}, {"blocks_strict": 0},
                                  {"blocks_strict_presses": 5}])
@pytest.mark.parametrize("kind", KINDS)
def test_a_count_that_was_sent_is_kept_and_makes_another_account_of_the_older_copy(kind, sent):
    """As it is, not as one would like it: the older api keeps the report
    without the counts, so a copy with them is another account for both apis,
    and the review list shows one more row. Two copies of this build are one."""
    report = _report(kind, **sent)
    new, old = report.model_dump(), _older_copy(report)
    assert new != old
    seat = [path for mode, path in obs._slots() if mode == kind][0]
    held = new
    for step in seat:
        held = held[step]
    assert {k: v for k, v in held.items() if k in PAIR} == sent
    for same in (_quarantine_same_payload, main._quarantine_same_payload):
        assert not _one_report(same, old, new)
        assert _one_report(same, new, copy.deepcopy(new))


def test_a_refused_count_leaves_no_key():
    """A value that the field's rule drops is no value: the copy of the older api."""
    report = _report("FFA", blocks_strict=-1, blocks_strict_presses="7")
    assert report.model_dump() == _older_copy(report)


class _Later(schemas.TeamPlayerTelemetry):
    """The next build's telemetry, with nothing done but the three fields."""
    seen: int | None = None
    count: int = 0
    marks: list[str] = Field(default_factory=list)


@pytest.mark.parametrize("dump", [lambda m: m.model_dump(), lambda m: json.loads(m.model_dump_json())])
def test_the_next_new_key_needs_nothing_of_its_own(dump):
    """Left out until it is sent, whatever its default is; sent, it is kept."""
    older = OLD[schemas.TeamPlayerTelemetry].split()
    assert dump(_Later()) == dict.fromkeys(older)
    assert dump(_Later(seen=None)) == dict.fromkeys(older)
    assert dump(_Later(seen=0, count=0, marks=[])) == {**dict.fromkeys(older), "seen": 0, "count": 0, "marks": []}


def _models_in(annotation):
    """The models named anywhere in `annotation`."""
    here = [annotation] if isinstance(annotation, type) and issubclass(annotation, BaseModel) else []
    return here + [m for arg in typing.get_args(annotation) for m in _models_in(arg)]


def _parts(model, found=None):
    """Every model that a report of this class is made of, itself included."""
    found = set() if found is None else found
    if model not in found:
        found.add(model)
        for info in model.model_fields.values():
            for inner in _models_in(info.annotation):
                _parts(inner, found)
    return found


@pytest.mark.parametrize("kind", KINDS)
def test_every_part_of_a_kept_report_has_the_rule(kind):
    parts = _parts(obs.REPORTS[kind])
    assert len(parts) >= 4 and parts <= set(OLD) | set(CARDS), sorted(p.__name__ for p in parts)
    for part in parts:
        if part in CARDS:
            assert list(part.model_fields) == CARDS[part].split(), part.__name__
        else:
            assert issubclass(part, schemas.KeptReport), part.__name__
            assert part.KEPT_BEFORE == frozenset(OLD[part].split()), part.__name__
