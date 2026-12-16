"""release_commits.py names the releases it says it names.

What each test sees, with release tags and without them:
- The list is the one that was held against the tags: its digest is fixed in
  LISTED. The same with tags and without. This is the test that sees an entry
  that the two below cannot tell from the right one, in a clone with no tags or
  with a few.
- HEAD's history holds every listed commit, and the list has its fixed size:
  the same with tags and without; it reads no tag.
- Each listed tree names its release: the version constant in that commit's
  plugin/Plugin.cs, read for all listed commits by one git process, is the
  release's own number, except for the trees named in NAMES_ANOTHER with the
  reason. The same with tags and without; it reads no tag.
- A listed tag names the listed commit, and no tagged release up to the newest
  listed one is missing, however its tag is spelled: with tags, a real
  comparison; without tags, there is nothing to compare and it passes on an
  empty list.
- The comparisons themselves see a wrong commit, a missing release, a release
  tag in another spelling and a tree that names another version: on made-up
  data, the same with tags and without.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

from release_commits import COMMITS, before, number

REPO = Path(__file__).resolve().parents[2]

# The list's fixed size moves only with the list. Read this before you change a number.
CLOSED = ("the list is closed at 1.41.0: a newer release needs no entry. An entry is added only "
          "when a test reads that release by content, and then these numbers move with it")

# sha256 of the list, one line "<name> <commit>" for each entry. Read this before you change it.
LISTED = "7e9cde47e76db004d727793f1907c612eb670a98fe9219c87d5625b9af321d0d"
HOLD_AGAINST_THE_TAGS = ("the list is not the one that was held against the release tags. A clone without them "
                         "cannot tell a wrong entry from a right one: run this file in a clone that has every "
                         "release tag, and only when its tag test passes there write the new digest")

# The release tags that are spelled another way, each with the name that the list gives its release.
SPELLED = {"v.1.18.5": "v1.18.5"}

# The version constant as every listed tree writes it (from v1.18.4 to v1.41.0 alike).
VERSION = re.compile(r'const string ModVersion = "([^"]*)"')

# The listed trees whose version constant is not the release's own number, each by
# name, with what it names and why. Every other listed tree must name its release.
NAMES_ANOTHER = {
    "v1.18.4": ("1.18.3", "the v1.18.4 tag stands on the commit titled V1.18.3, whose tree "
                          "still names 1.18.3"),
    "v1.18.7": ("1.18.6", "v1.18.6 and v1.18.7 share one commit (titled v1.18.6), whose tree "
                          "names 1.18.6"),
}


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout


def _digest(listed: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{name} {sha}\n" for name, sha in listed.items()).encode("ascii")).hexdigest()


def _version(tag: str) -> tuple[int, ...] | None:
    """The version number of a release tag, however it writes its "v"; None for a tag that is no version number
    alone (a backup, a release candidate)."""
    got = re.fullmatch(r"[vV]?[._-]*([0-9]+)\.([0-9]+)\.([0-9]+)", tag)
    return tuple(int(part) for part in got.groups()) if got else None


def _tags() -> dict[str, str]:
    """The release tags of this clone in any spelling, each with its commit."""
    out = {}
    for line in _git("for-each-ref", "--format=%(refname:strip=2) %(objectname) %(*objectname)",
                     "refs/tags").splitlines():
        name, sha, *peeled = line.split()
        if _version(name) is not None:
            out[name] = peeled[0] if peeled else sha
    return out


def _differences(listed: dict[str, str], tags: dict[str, str]) -> list[str]:
    """What the tags say against the list. A tag in another spelling than the list's is one of SPELLED or is named
    here: then give its release an entry, and SPELLED its name."""
    newest, out = max(number(name) for name in listed), []
    for tag, sha in tags.items():
        name = SPELLED.get(tag, tag)
        if name in listed and sha != listed[name]:
            out.append(f"{tag} is {sha}, listed {listed[name]}")
        elif name not in listed and _version(tag) <= newest:
            out.append(f"{tag} is not listed")
    return out


def _named_versions(commits) -> dict[str, list[str] | str]:
    """Each commit's plugin/Plugin.cs, read by ONE `git cat-file --batch`: the
    versions its constant names, or git's own line when it has no such file."""
    shas = sorted(set(commits))
    got = subprocess.run(["git", "-C", str(REPO), "cat-file", "--batch"],
                         input="".join(f"{sha}:plugin/Plugin.cs\n" for sha in shas).encode("ascii"),
                         capture_output=True, check=True).stdout
    out, at = {}, 0
    for sha in shas:
        end = got.index(b"\n", at)
        header = got[at:end].decode("utf-8", "replace").split()
        if len(header) != 3 or header[1] != "blob":     # "<name> missing", or not a file
            out[sha], at = " ".join(header), end + 1
            continue
        size = int(header[2])
        out[sha] = VERSION.findall(got[end + 1:end + 1 + size].decode("utf-8", "replace"))
        at = end + 1 + size + 1                          # the blob, then one newline
    assert at == len(got), ("git cat-file answered more than was asked", len(got) - at)
    return out


def _misnamed(listed: dict[str, str], named: dict, another: dict) -> list[str]:
    """Each listed release whose tree does not name exactly the version it must."""
    out = []
    for name, sha in listed.items():
        want = another[name][0] if name in another else name[1:]
        if named.get(sha) != [want]:
            out.append(f"{name} at {sha}: plugin/Plugin.cs names {named.get(sha)!r}, want [{want!r}]")
    return out


def test_the_list_is_the_one_that_was_held_against_the_tags():
    """The digest, then why it is needed: the commit after a release's own can stand in the same history and name
    the same version. For v1.35.2 such a commit passes every check that reads no tag, and the digest refuses it."""
    assert _digest(COMMITS) == LISTED, HOLD_AGAINST_THE_TAGS
    after = "72a023e4c1a93593cc21d1256252d1637c3bbe49"
    wrong = dict(COMMITS, **{"v1.35.2": after})
    assert _git("rev-parse", after + "^").strip() == COMMITS["v1.35.2"]
    assert _misnamed(wrong, _named_versions(wrong.values()), NAMES_ANOTHER) == [] and len(wrong) == len(COMMITS)
    assert _differences(wrong, {}) == [] and _digest(wrong) != LISTED


def test_heads_history_holds_every_listed_commit():
    held = set(_git("rev-list", "HEAD").split())
    assert [name for name, sha in COMMITS.items() if sha not in held] == []
    assert len(COMMITS) == 84, CLOSED
    assert COMMITS["v1.18.6"] == COMMITS["v1.18.7"], "the one shared commit"
    assert len(set(COMMITS.values())) == 83, CLOSED


def test_each_listed_tree_names_its_release():
    assert set(NAMES_ANOTHER) <= set(COMMITS), sorted(set(NAMES_ANOTHER) - set(COMMITS))
    named = _named_versions(COMMITS.values())
    assert _misnamed(COMMITS, named, NAMES_ANOTHER) == []


def test_the_releases_before_1_41_0_are_the_list_without_its_newest():
    older = before("v1.41.0")
    assert len(older) == 83, CLOSED
    assert set(COMMITS) - set(older) == {"v1.41.0"}, CLOSED
    assert list(older) == sorted(older, key=number)


def test_where_a_release_tag_stands_it_names_the_listed_commit():
    assert _differences(COMMITS, _tags()) == []


def test_the_comparison_sees_a_wrong_commit_and_a_missing_release():
    listed = {"v1.0.0": "a", "v1.2.0": "b"}
    assert _differences(listed, {}) == []
    assert _differences(listed, {"v1.0.0": "a", "v1.2.1": "z"}) == []
    assert _differences(listed, {"v1.0.0": "c"}) == ["v1.0.0 is c, listed a"]
    assert _differences(listed, {"v1.1.0": "c"}) == ["v1.1.0 is not listed"]


def test_the_comparison_sees_a_release_tag_in_another_spelling():
    """Made-up data: the tag that SPELLED names is held against its release's entry, and every other spelling of a
    version number up to the newest listed one is named. A tag that is more or less than one is no release tag."""
    listed = {"v1.18.5": "a", "v1.20.0": "b"}
    assert _differences(listed, {"v.1.18.5": "a"}) == []
    assert _differences(listed, {"v.1.18.5": "c"}) == ["v.1.18.5 is c, listed a"]
    assert _differences({"v1.20.0": "b"}, {"v.1.18.5": "a"}) == ["v.1.18.5 is not listed"]
    for tag in ("v.1.20.0", "V1.20.0", "1.20.0", "v-1.19.3"):
        assert _version(tag) and _differences(listed, {tag: "b"}) == [f"{tag} is not listed"], tag
    assert _differences(listed, {"v.1.20.1": "z"}) == []
    assert [_version(tag) for tag in ("backup/main-1022", "pre-1.20.0", "v1.20.0-rc1", "v1.20")] == [None] * 4


def test_the_version_comparison_sees_two_commits_that_changed_places():
    """Made-up data: the right trees pass, the same two commits swapped are both
    named, a tree with two constants or none is named, and a release in
    NAMES_ANOTHER passes on its own version alone."""
    named = {"a": ["1.0.0"], "b": ["1.0.1"], "c": ["1.0.1", "1.0.2"], "d": []}
    assert _misnamed({"v1.0.0": "a", "v1.0.1": "b"}, named, {}) == []
    swapped = _misnamed({"v1.0.0": "b", "v1.0.1": "a"}, named, {})
    assert [line.split(" ")[0] for line in swapped] == ["v1.0.0", "v1.0.1"], swapped
    assert len(_misnamed({"v1.0.2": "c", "v1.0.3": "d"}, named, {})) == 2
    assert _misnamed({"v1.0.2": "b"}, named, {"v1.0.2": ("1.0.1", "made up")}) == []
    assert len(_misnamed({"v1.0.2": "a"}, named, {"v1.0.2": ("1.0.1", "made up")})) == 1
