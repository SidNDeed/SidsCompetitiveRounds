"""apt.lock has one parser: what the image build refuses, the manifest's check refuses too (build_manifest, apt_lock).

  AP1  a lock that names nothing, or a line whose fields have another shape, is a fault in the manifest's check;
  AP2  the lock that this tree carries is read as the build reads it, and the fault keeps the parser's words."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.join(HERE, "..", "api")
sys.path.insert(0, API)

import apt_lock  # noqa: E402
import build_manifest as bm  # noqa: E402

SHA = "a" * 64
NOTHING = {"python": [], "apt": []}
WRONG = {"no package": "# nothing here\n", "a name in capitals": "LibX 1.0 amd64 %s\n" % SHA,
         "an architecture with a dot": "libx 1.0 am.d64 %s\n" % SHA,
         "a package twice": "libx 1.0 amd64 %s\nlibx 1.0 amd64 %s\n" % (SHA, SHA)}


@pytest.mark.parametrize("text", list(WRONG.values()), ids=[k.replace(" ", "-") for k in WRONG])
def test_what_the_build_refuses_the_check_refuses(text):
    with pytest.raises(apt_lock.Refused) as built:
        apt_lock.read_lock(text)
    assert bm.identity_problems(NOTHING, "", text) == [str(built.value)], "AP1"


def test_the_trees_own_lock_is_read_alike():
    with open(os.path.join(API, "apt.lock"), encoding="utf-8") as f:
        text = f.read()
    entries = apt_lock.read_lock(text)
    assert entries and bm.apt_locked(text) == {p: (v, a, s) for p, v, a, s in entries}, "AP2"
