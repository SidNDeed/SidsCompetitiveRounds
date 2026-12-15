"""release_commits.py names the releases it says it names.

In every clone, HEAD's history holds each listed commit. In a clone with release
tags, a listed tag names the listed commit, and no release up to the newest
listed one is missing. A clone without tags has nothing to compare there; the
last test shows that the comparison sees a wrong commit and a missing release.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from release_commits import COMMITS, before, number

REPO = Path(__file__).resolve().parents[2]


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


def test_heads_history_holds_every_listed_commit():
    held = set(_git("rev-list", "HEAD").split())
    assert [name for name, sha in COMMITS.items() if sha not in held] == []
    assert len(COMMITS) == 83
    assert COMMITS["v1.18.6"] == COMMITS["v1.18.7"] and len(set(COMMITS.values())) == 82  # the one shared commit


def test_the_releases_before_1_41_0_are_the_list_without_its_newest():
    older = before("v1.41.0")
    assert len(older) == 82 and set(COMMITS) - set(older) == {"v1.41.0"}
    assert list(older) == sorted(older, key=number)


def test_where_a_release_tag_stands_it_names_the_listed_commit():
    assert _differences(COMMITS, _tags()) == []


def test_the_comparison_sees_a_wrong_commit_and_a_missing_release():
    listed = {"v1.0.0": "a", "v1.2.0": "b"}
    assert _differences(listed, {}) == []
    assert _differences(listed, {"v1.0.0": "a", "v1.2.1": "z"}) == []
    assert _differences(listed, {"v1.0.0": "c"}) == ["v1.0.0 is c, listed a"]
    assert _differences(listed, {"v1.1.0": "c"}) == ["v1.1.0 is not listed"]
