"""The commit whose api was live before set 5: the ground that set 5 was joined
with.

The join is one merge. Its first parent holds set 5, its second parent is the
ground: the tip of the landing before set 5, whose tree is that of main at that
time. The proofs that need "the old api" ask for it here and name no commit, so
they hold for a trial of the join and for the join itself.

Merges that come later, main into the branch or other work on top, are younger
than the join and are not taken: the oldest one counts.
"""
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CLONE = os.path.normpath(os.path.join(HERE, "..", ".."))
SET5 = "3959d6268b4d72574166daa399b03a5ae1aec17f"          # set 5's api as it was frozen, before any join


def _git(*args):
    return subprocess.run(["git", "-C", CLONE, *args], capture_output=True, text=True)


def _holds_set5(commit):
    said = _git("merge-base", "--is-ancestor", SET5, commit)
    assert said.returncode in (0, 1), said.stderr
    return said.returncode == 0


def old_api():
    """The full id of the ground. Fails where the clone has no join."""
    said = _git("rev-list", "--merges", "--parents", "--topo-order", "--reverse", "--ancestry-path", SET5 + "..HEAD")
    assert said.returncode == 0, said.stderr
    for line in said.stdout.splitlines():
        _merge, first, *others = line.split()
        if len(others) == 1 and _holds_set5(first) and not _holds_set5(others[0]):
            return others[0]
    raise AssertionError("no merge that joins set 5 with another tip stands in this history")


def has(commit, path):
    """Whether the commit holds the file."""
    return _git("cat-file", "-e", "%s:%s" % (commit, path)).returncode == 0
