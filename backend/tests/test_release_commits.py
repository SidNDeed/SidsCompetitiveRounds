"""release_commits.py names the releases it says it names.

What each test sees, with release tags and without them:
- HEAD's history holds every listed commit, and the list has its fixed size:
  the same with tags and without; it reads no tag.
- Each listed tree names its release: the version constant in that commit's
  plugin/Plugin.cs, read for all listed commits by one git process, is the
  release's own number, except for the trees named in NAMES_ANOTHER with the
  reason. The same with tags and without; it reads no tag. This is the test
  that sees two listed commits that changed places in a clone with no tags.
- A listed tag names the listed commit, and no tagged release up to the newest
  listed one is missing: with tags, a real comparison; without tags, there is
  nothing to compare and it passes on an empty list.
- The comparisons themselves see a wrong commit, a missing release and a tree
  that names another version: on made-up data, the same with tags and without.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from release_commits import COMMITS, before, number

REPO = Path(__file__).resolve().parents[2]

# The list's fixed size moves only with the list. Read this before you change a number.
CLOSED = ("the list is closed at 1.41.0: a newer release needs no entry. An entry is added only "
          "when a test reads that release by content, and then these numbers move with it")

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


def _tags() -> dict[str, str]:
    """The release tags of this clone, each with its commit."""
    out = {}
    for line in _git("for-each-ref", "--format=%(refname:strip=2) %(objectname) %(*objectname)",
                     "refs/tags").splitlines():
        name, sha, *peeled = line.split()
        if re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", name):
            out[name] = peeled[0] if peeled else sha
    return out


def _differences(listed: dict[str, str], tags: dict[str, str]) -> list[str]:
    newest = max(number(name) for name in listed)
    moved = [f"{name} is {tags[name]}, listed {sha}" for name, sha in listed.items() if tags.get(name, sha) != sha]
    return moved + [f"{name} is not listed" for name in tags if name not in listed and number(name) <= newest]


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


def test_heads_history_holds_every_listed_commit():
    held = set(_git("rev-list", "HEAD").split())
    assert [name for name, sha in COMMITS.items() if sha not in held] == []
    assert len(COMMITS) == 83, CLOSED
    assert COMMITS["v1.18.6"] == COMMITS["v1.18.7"], "the one shared commit"
    assert len(set(COMMITS.values())) == 82, CLOSED


def test_each_listed_tree_names_its_release():
    assert set(NAMES_ANOTHER) <= set(COMMITS), sorted(set(NAMES_ANOTHER) - set(COMMITS))
    named = _named_versions(COMMITS.values())
    assert _misnamed(COMMITS, named, NAMES_ANOTHER) == []


def test_the_releases_before_1_41_0_are_the_list_without_its_newest():
    older = before("v1.41.0")
    assert len(older) == 82, CLOSED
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
