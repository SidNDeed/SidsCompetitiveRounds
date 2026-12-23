"""The second schema of a card record: a phase row and a hand row one value
longer. Accepted in that form only, and read exactly as the first schema is."""

import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import card_evidence as ce  # noqa: E402
import card_measures as cm  # noqa: E402
import card_revision_kit as k  # noqa: E402


def second(rec, sk=0, rg=0):
    """The record in the second schema: the same facts, the added values last."""
    out = copy.deepcopy(rec)
    out["schema"] = 2
    out["ph"] = [e + [sk] for e in out["ph"]]
    out["hd"] = [e + [rg] for e in out["hd"]]
    return out


def told(view):
    """A view as values: for each record everything its RecFacts holds, and the record itself without what the
    second schema adds (its number and the last value of a phase row and of a hand row)."""
    def values(rf):
        rows = {key: [e[:cm.WIDTH[key]] for e in rf.rec[key]] for key in ("ph", "hd")}
        return dict(vars(rf), rec=dict(rf.rec, schema=None, **rows))
    return dict(view, facts=[values(rf) for rf in view["facts"]])


def refused(rec):
    with pytest.raises(cm.Refusal) as e:
        cm.check_record(rec)
    return e.value.field


@pytest.mark.parametrize("name", k.cases())
def test_both_schemas_of_every_fixture_are_accepted(name):
    rec = k.fixture_record(name)
    cm.check_record(rec)
    cm.check_record(second(rec))
    assert ce.card_record_fault(rec) is None and ce.card_record_fault(second(rec)) is None


@pytest.mark.parametrize("sk", [0, 1])
@pytest.mark.parametrize("rg", [0, 2, 3])
def test_every_stated_value_of_the_two_additions_is_accepted(sk, rg):
    cm.check_record(second(k.fixture_record("full_game"), sk, rg))


@pytest.mark.parametrize("sk", [2, -1, True, "0", None])
def test_another_value_at_the_end_of_a_phase_row_is_refused(sk):
    rec = second(k.fixture_record("full_game"))
    rec["ph"][1][7] = sk
    assert refused(rec) == "ph"


@pytest.mark.parametrize("rg", [1, 4, -1, False, "2", None])
def test_another_value_at_the_end_of_a_hand_row_is_refused(rg):
    rec = second(k.fixture_record("full_game"))
    rec["hd"][1][18] = rg
    assert refused(rec) == "hd"


@pytest.mark.parametrize("key", ["ph", "hd"])
def test_the_row_width_follows_the_records_own_schema(key):
    first = k.fixture_record("full_game")
    rec = second(first)
    rec[key][1] = rec[key][1][:-1]                               # a row of the first width in the second
    assert refused(rec) == key
    rec = second(first)
    rec[key][1] = rec[key][1] + [0]                              # one value too many
    assert refused(rec) == key
    rec = copy.deepcopy(first)
    rec[key][1] = rec[key][1] + [0]                              # a row of the second width in the first
    assert refused(rec) == key


@pytest.mark.parametrize("key,place,bad", [("ph", 1, 2), ("ph", 6, 2), ("hd", 2, 2), ("hd", 16, 3)])
def test_the_older_values_keep_their_bounds_in_the_second_schema(key, place, bad):
    rec = second(k.fixture_record("full_game"))
    rec[key][1][place] = bad
    assert refused(rec) == key


@pytest.mark.parametrize("schema", [0, 3, True, "2", None, [2]])
def test_any_other_schema_is_refused_by_name(schema):
    rec = second(k.fixture_record("full_game"))
    rec["schema"] = schema
    assert refused(rec) == "schema"


def test_the_longest_lists_keep_their_cap_in_the_second_schema():
    rec = second(k.fixture_record("full_game"))
    rec["ph"] = rec["ph"][:1] * 41
    assert refused(rec) == "ph"


@pytest.mark.parametrize("name", k.cases())
def test_the_same_facts_read_alike_in_either_schema(name):
    rec, c = k.fixture_record(name), k.fixture_census(name)
    rec = k.on_census(rec, c)
    first = k.view([("a", "b", rec)], [c], "off", k.WEIGHTS)
    for sk, rg in ((0, 0), (1, 3)):
        again = k.view([("a", "b", second(rec, sk, rg))], [c], "off", k.WEIGHTS)
        assert told(again) == told(first)
        assert cm.contributions(again) == cm.contributions(first)
    assert len(first["records"]) == len(first["facts"]) == 1     # there was something to compare


def test_a_pair_of_one_record_in_each_schema_reads_alike():
    rec = k.fixture_record("full_game")
    both = [("a", "b", rec), ("b", "a", k.mirror(rec))]
    mixed = [("a", "b", second(rec)), ("b", "a", k.mirror(rec))]
    assert k.view(mixed)["pairs"] and told(k.view(mixed)) == told(k.view(both))


def test_a_view_that_differs_in_one_held_value_is_not_alike():
    """What told() compares: a value of the record that no row shows, one that rows show, and every attribute that a
    RecFacts holds, by its name, so that a new one is compared too."""
    rec = k.fixture_record("full_game")
    first = told(k.view([("a", "b", rec)]))
    assert told(k.view([("a", "b", copy.deepcopy(rec))])) == first
    for changed in (dict(rec, g="another game"), dict(rec, ns=rec["ns"] + 1)):
        assert told(k.view([("a", "b", changed)]))["facts"] != first["facts"]
    names = set(first["facts"][0]) - {"rec"}
    assert {"seat", "other", "profile", "names", "census", "held_ok", "apps"} <= names
    for name in sorted(names):
        again = k.view([("a", "b", rec)])
        setattr(again["facts"][0], name, object())
        assert told(again) != first, name


def test_a_stored_record_of_the_second_schema_names_its_own_fault():
    rec = second(k.fixture_record("full_game"))
    rec["hd"][0][18] = 1
    assert ce.card_record_fault(rec) == "hd"
    purged = {key: v for key, v in second(k.fixture_record("full_game")).items() if key not in ce.LIST_KEYS}
    assert ce.card_record_fault(purged) is None                  # lists removed by age
