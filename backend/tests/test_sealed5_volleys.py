"""Contacts counted by volley beside the count by bullet: the pellets of one
shotgun shot are one volley. Every number here is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402

BULLETS = ("rec.b5_tot.contacts", "rec.b5_tot.contacts_in_own_window")
VOLLEYS = ("rec.b5_vol.contacts", "rec.b5_vol.contacts_in_own_window")
# (projectile, its shot's stamp, time since the own block): one shot before any
# block, three pellets of one shot and a single one soon after a block, one late
CONTACTS = [(16, 6000, -1), (11, 7000, 40), (12, 7000, 40), (13, 7000, 45), (15, 7100, 200),
            (14, 8000, 5000)]


def read(names, contacts=CONTACTS, total=6, window=4, cut=0):
    rec = fx.empty_record()
    rec["b5_c"] = [fx.named_row("b5_c", pid=pid, s_init=s, cord=0, tc=s + 90, since_c=since)
                   for pid, s, since in contacts]
    rec["b5_tot"] = fx.named_row("b5_tot", contacts=total, contacts_in_own_window=window)
    rec["omit"]["b5_c"] = cut
    (row,) = cm.combat_subjects(cm.pair_view(fx.records(rec, None)))["combat.record"]
    return tuple(rm.REGISTRY[n].impl[0](row, None) for n in names)


def test_the_pellets_of_one_shot_are_one_volley_and_the_bullet_counts_stay():
    assert read(BULLETS) == (6, 4)
    assert read(VOLLEYS) == (4, 2)


def test_no_contact_is_no_volley():
    assert read(VOLLEYS, [], 0, 0) == (0, 0)


def test_a_cut_list_is_not_known():
    assert read(VOLLEYS, total=7, cut=1) == (None, None)
    assert read(VOLLEYS, total=7) == (None, None)                # fewer rows than contacts counted


def test_a_projectile_that_is_not_known_leaves_its_count_open():
    late = CONTACTS[:-1] + [(14, 0, 5000)]
    assert read(VOLLEYS, late) == (None, 2)                      # outside the window: only the first
    soon = [(16, 6000, -1), (11, 0, 40)] + CONTACTS[2:]
    assert read(VOLLEYS, soon) == (None, None)


def test_a_repeated_contact_leaves_the_window_open():
    twice = CONTACTS[:-1] + [(15, 7100, 200)]
    assert read(VOLLEYS, twice, window=5) == (3, None)
