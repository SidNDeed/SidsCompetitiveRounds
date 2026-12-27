"""The tree-movement check in conftest.py, checked.

conftest's `_source_stamps` exists so a suite that reads SOURCE can say when
the source moved under it. It reports; it never fails a run. That makes it the
exact shape of a guard that can rot silently: a narrowed walk produces the
same clean output as a tree nobody touched, and the output is "nothing to
report" either way.

So the walk's COVERAGE is asserted here instead, one named input class at a
time. The list is not decorative -- every entry is a file class that some gate
in this suite actually reads:

  * api modules              `inspect.getsource`, the AST walkers
  * test modules             the self-referential gates (janitor walker, the
                             hook-coverage scanner)
  * SQL migrations           every "the migration asserts X" test
  * tools/*.py and its JSON  the theme generator and the i18n source
  * renderer JSON assets     face layout, catalogue
  * plugin/*.cs              the client-contract checks
  * backend/discord_bot.py   sits directly in backend/, not in a subtree

An earlier version globbed `*.py` non-recursively over three directories, so
everything below the first two lines was unwatched while the check reported
clean.
"""
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import conftest as ct  # noqa: E402

REPO = Path(__file__).resolve().parents[2]

# (a file that must be stamped, why it is in the walk). Each is a real input,
# named by path rather than by pattern, so a suffix list that quietly drops
# one is a failure here rather than a silence.
REQUIRED = [
    (REPO / "backend" / "api" / "main.py", "the module every source gate reads"),
    (REPO / "backend" / "api" / "title_ladders.py", "an api module in the walk's root"),
    (REPO / "backend" / "tests" / "conftest.py", "the test tree reads its own source"),
    (REPO / "backend" / "sql" / "331_animal_title_ladders.sql",
     "migrations: every 'the migration says X' assertion reads one"),
    (REPO / "backend" / "sql" / "333_pc_card_themes.sql", "ditto"),
    (REPO / "tools" / "rounds_card_themes.py",
     "the theme generator, run and parsed by test_pc_card_themes"),
    (REPO / "tools" / "i18n_source.json", "JSON under tools/"),
    (REPO / "backend" / "api" / "assets" / "pc" / "face_layout_v1.json",
     "the renderer's layout, read by the face tests"),
    (REPO / "plugin" / "PlayerCardsUI.cs",
     "plugin sources, read by the client-contract checks"),
    (REPO / "backend" / "discord_bot.py",
     "a file directly in backend/, in no subtree"),
]


@pytest.fixture(scope="module")
def stamps():
    return ct._source_stamps()


@pytest.mark.parametrize("path,why", REQUIRED, ids=[p.name for p, _ in REQUIRED])
def test_the_walk_reaches(path, why, stamps):
    if not path.exists():
        pytest.skip("%s is not in this checkout" % path.name)
    assert str(path) in stamps, (
        "conftest's tree-movement walk does not stamp %s (%s). A change to it "
        "during a run would move the tree under every source-reading gate and "
        "this check would still report nothing." % (path, why))


def test_the_walk_is_recursive():
    """Nested modules, not just the top level of each root."""
    stamps = ct._source_stamps()
    nested = [p for p in stamps
              if (os.sep + "assets" + os.sep) in p or (os.sep + "pc" + os.sep) in p]
    assert nested, (
        "nothing below a first-level directory was stamped, so the walk is "
        "still non-recursive")


def test_the_walk_prunes_bytecode_and_git():
    """`__pycache__` churns on its own during a run. Stamping it would make
    the check report a moved tree on every second run -- a guard that cries
    wolf is turned off, which is the same outcome as one that is dead."""
    stamps = ct._source_stamps()
    noisy = [p for p in stamps if "__pycache__" in p or (os.sep + ".git" + os.sep) in p]
    assert not noisy, noisy


def test_a_changed_file_is_actually_detected(tmp_path, monkeypatch):
    """The negative control: the comparison must be able to say MOVED.

    Without this, every assertion above is about a dictionary's keys and none
    of them about the check doing its job.
    """
    root = tmp_path / "fake_api"
    (root / "nested").mkdir(parents=True)
    target = root / "nested" / "thing.py"
    target.write_text("x = 1\n", encoding="utf-8")

    monkeypatch.setattr(ct, "_SOURCE_TREES", ((root, (".py",)),))
    monkeypatch.setattr(ct, "_SOURCE_FILES_IN", ())

    before = ct._source_stamps()
    assert str(target) in before, before

    # Same LENGTH, different content: the splice this check exists to catch.
    target.write_text("x = 2\n", encoding="utf-8")
    after = ct._source_stamps()
    assert after[str(target)] != before[str(target)], (
        "a same-length content change was not detected -- the stamp is behaving "
        "like a size or an mtime rather than a digest")


# What one pass may read, and how much of it may be other than text. Both reasons
# and the day to look again: test_one_pass_stays_affordable.
PASS_CEILING = 112 * 1024 * 1024
PICTURES_CEILING = 16 * 1024 * 1024


def _volume(paths):
    """(bytes of the text files, bytes of the others), the same on every checkout.

    A core.autocrlf=true checkout writes each line end as two bytes. The size on
    disk therefore says where a tree was checked out, and a ceiling on it was
    crossed on one checkout and kept on the other by the same commit. Here CRLF
    counts as LF. A file with a NUL byte in its first 8000 is not text, which is
    git's own rule, and counts as it is.

    Counted from the files, not from git's blob sizes: a pass reads the working
    files, and a planted change or an untracked directory is in no commit.
    """
    text = other = 0
    for path in paths:
        data = Path(path).read_bytes()
        if b"\0" in data[:8000]:
            other += len(data)
        else:
            text += len(data) - data.count(b"\r\n")
    return text, other


def test_the_volume_is_the_same_on_every_checkout(tmp_path, monkeypatch):
    """One small made-up tree, checked out with LF and with CRLF line ends."""
    picture = b"\x89PNG\r\n\x1a\n\0\0\r\n\0"     # its line ends are data, on both
    volume, on_disk = {}, {}
    for name, end in (("lf", b"\n"), ("crlf", b"\r\n")):
        root = tmp_path / name
        (root / "nested").mkdir(parents=True)
        (root / "a.py").write_bytes(b"x = 1" + end + end + b"y = 2" + end)
        (root / "nested" / "b.sql").write_bytes(b"SELECT 1;" + end)
        (root / "nested" / "c.png").write_bytes(picture)
        monkeypatch.setattr(ct, "_SOURCE_TREES", ((root, (".py", ".sql", ".png")),))
        monkeypatch.setattr(ct, "_SOURCE_FILES_IN", ())
        stamps = ct._source_stamps()
        assert len(stamps) == 3, stamps
        volume[name] = _volume(stamps)
        on_disk[name] = sum(size for size, _digest in stamps.values())
    assert volume["lf"] == volume["crlf"] == (23, len(picture)), volume
    # The two trees do differ on disk, by their four line ends.
    assert on_disk["crlf"] - on_disk["lf"] == 4, on_disk


def test_one_pass_stays_affordable():
    """What one pass costs, held by the bytes it reads.

    WHAT THE NUMBERS ARE FOR. The walk runs twice in every pytest session, and
    the shortest sessions on a test seat last one to three seconds. One pass may
    cost a second and a half there, so three seconds a session: more, and the
    check is what people wait for. Seconds are not asserted, because the seats
    share one machine and a clock would turn red by its load; the bytes that fit
    into them are. Measured on the tree of 24 Dec 2026 (77.99 MiB across 1738
    files): a session of 30 cases ended after 0.99 s, its closing pass within
    it, so a pass reads at least 78 MiB a second. A second and a half of that is
    118 MiB, rounded down: PASS_CEILING, 112 MiB.

    PICTURES_CEILING is for the other fault, a directory of binaries added to a
    root, which would fit under the first number unseen. The Player Cards art is
    8.6 MiB, the same in every note below; 16 MiB is a little less than twice
    that, and the 29 MiB of fonts that the walk leaves out would cross it.

    BOTH COUNT CRLF AS LF (_volume). Until 24 Dec 2026 the sum was the size on
    disk: one tree had 80.6 MiB on a core.autocrlf=true checkout, over the 80 MiB
    of that day, and 79.4 MiB on an LF one, under it.

    WHEN TO LOOK AGAIN: when it is red, and not before. The side batch of 27 Dec
    2026 stands at 79.5 MiB; the tree has grown by 16 MiB in the 37 days before
    it, so that is about March 2027. The message then says how long the pass
    took. Under a second and a half on a test seat: raise the number by the rate
    measured that day. Over it: take something out of the walk, first of all
    what no gate reads. A raise without the seconds is not an answer.

    The measurements below are the older ceiling's, as sizes on disk.

    The number the removed comment used to assert, measured instead.

    A ceiling rather than an equality: the walk is meant to grow with the
    repo. It is here so that adding a directory of binaries to one of the
    roots shows up as a failing test rather than as two slow passes per run
    that nobody attributes.

    On main, the ceiling was 40 MiB until the verified-reads lane met main
    e9a3f1e1: the merged walk measured 40.09 MiB across 720 files as working
    files on a core.autocrlf=true checkout (39.58 MiB as committed blobs),
    every file tracked, no new binary directory; main moved to 46 MiB.

    Measured at the v1.41.0 beta's merge of main cd8d846: 42.3 MiB across 725
    files, every one tracked (main.py 3.7, I18nCatalogues.cs 3.3, the Player
    Cards art under backend/api/assets 8.8); the ceiling moved from 40 to 48
    MiB with it, and a directory of binaries still crosses it.

    Measured again at the merged hold 2 tip d3629b36 (the three client lanes
    folded; main 4395feda, 41.1 MiB across 729 files under its own 46 MiB
    ceiling, not yet folded): 49.6 MiB across 887 files, every one tracked
    (plugin 17.8 across 166 files, backend/tests 9.9 across 221, the Player
    Cards art 8.8 unchanged, backend/api 4.9, backend/sql 4.1, tools 1.3),
    no new binary directory; the ceiling moves from 48 to 56 MiB, about 6 MiB
    of headroom again, and the fold of this branch into main takes the
    larger value.

    Measured at the trunk fold (main 9267b1fe into the merged client lane at
    92f46014): 50.9 MiB across 918 files as working files on a
    core.autocrlf=true checkout, no new binary directory; the larger value is
    kept, and 56 MiB still leaves about 5 MiB of headroom.

    Measured at the tournament fence re-author (claude/fence-1410 over main
    070edb3c): main alone reads 56.67 MiB across 1106 files as working files
    on a core.autocrlf=true checkout (55.90 MiB as committed blobs), so it had
    already crossed 56 MiB on such a checkout; the lane adds 0.11 MiB (the
    bracket and fence tests, migration 393, the tournament module), for 56.78
    MiB across 1110 files (56.01 MiB as LF), every file tracked (plugin 18.4
    across 186, backend/tests 15.1 across 379, the Player Cards art 8.8
    unchanged, backend/api 6.1, backend/sql 4.4, tools 3.1), no new binary
    directory; the ceiling moves from 56 to 64 MiB, about 7 MiB of headroom
    again.

    Measured at the held-report digest lane (QDIG-1, claude/qdig-1116-jst at
    its test-only commit over the janitor self-test dcb80c81), 17 Nov 2026,
    by this function called outside pytest: main aef342ab reads 63.98 MiB
    across 1245 files as working files on a core.autocrlf=true checkout
    (63.07 MiB as committed blobs); the lane reads 64.20 MiB across 1252
    files (63.28 MiB as LF), so on such a checkout it crosses 64 MiB, every
    file tracked (backend/tests 20.5 across 487, up 5.4 MiB and 108 files
    since the last note; plugin 18.6 across 188, the Player Cards art 8.8
    unchanged, backend/api 6.5, backend/sql 5.6 across 418, up 1.2, tools
    3.2), no new binary directory; the ceiling moves from 64 to 72 MiB, about
    7.8 MiB of headroom.

    The account deletion lock lane (claude/mdpl-1116) had moved the same
    ceiling from 64 to 72 MiB on its own branch, measured at its round r2 over
    main 732d96b1 (64.28 MiB across 1249 files as working files on a
    core.autocrlf=true checkout, the lane's seven files 0.50 MiB of it). Its
    merge of main 234ea0f8 keeps main's 72 MiB.

    Measured at the client fold (its tip c861908f over main f6f351f1), 1 Dec
    2026: the fold reads 73.47 MiB across 1492 files as working files on the
    seat's checkout (72.37 MiB as committed blobs), every file tracked
    (backend/tests 26.47 across 646, plugin 19.85 across 227, the Player Cards
    art 8.80 across 29, unchanged, backend/api 7.11 across 51, backend/sql 5.83
    across 446, tools 3.28 across 89); main f6f351f1 is 69.27 MiB across 1413
    files as committed blobs. The fold adds 3.11 MiB and 79 files (tests +1.55,
    plugin +1.40), no new binary directory; the ceiling moves from 72 to 80
    MiB, about 6 MiB of headroom at the join, and the fold of this branch into
    main takes the larger value.

    Measured at the Cheats tab batch (claude/rz-tables-1221 on 8610c46c), 21
    Dec 2026, by a probe calling this function on the LXC test seat over the
    lane's synced tree (working files of a core.autocrlf=true checkout): 72.41
    MiB across 1504 files (75923583 bytes; 71.33 MiB as committed blobs, and
    main 98926126 reads 70.35 MiB as committed blobs over the 1446 of those
    paths it holds), so the batch crosses 72 MiB. Every file is tracked (each
    of the 1504 paths stands in git ls-tree of the measured commit), no new
    binary directory (the 21 .png files are the Player Cards art under
    backend/api/assets/pc; the rest are .py 737, .sql 449, .cs 191, .json
    104, .yml 2): backend/tests 26.96 across 688, up 6.5 MiB and 201 files
    since the last note; plugin 18.78 across 191, the Player Cards art 8.8
    unchanged, backend/api 7.63 across 54, backend/sql 5.89 across 449, tools
    3.28 across 89. The ceiling moves from 72 to 80 MiB, about 7.6 MiB of
    headroom.

    Measured at set 5's trial join, 24 Dec 2026, in front of its
    last register commits: 78.89 MiB across 1793 files (82721894 bytes). From
    here on no CR byte is counted, so the number is the same on every checkout;
    the sizes on disk are 78.92 MiB with LF line ends and 80.16 MiB, over the
    ceiling, with CRLF. By the new measure the last note's tree is 71.30 MiB
    across 1504 files. Since then backend/tests grew by 4.89 MiB and 186 files,
    plugin by 1.71 and 44, backend/api by 0.73 and 17, backend/sql by 0.20 and
    42, tools by 0.07; the Player Cards art is unchanged. The ceiling stays 80
    MiB: the measured number and one more join of the side batch's size (0.58
    MiB, 14 files), up to the next whole MiB. That leaves 1.11 MiB of room.
    """
    # Ceiling from the measured budget (fix pass 4, logs d4-fix4-walk-measure.log
    # and d4-fix4-walk-commit.log): the fix-pass-4 working tree on 9b8e3cb0 reads
    # 40.37 MiB over 735 files in one pass on a CRLF checkout (9b8e3cb0 is 39.93
    # MiB as committed blobs, trunk e9a3f1e1 39.29 MiB); this lane adds 0.82 MiB
    # over its merge base, every byte of it read by its tests (the largest: the
    # client's state-space fixture, 0.21 MiB). The ceiling is the measured total
    # plus about one lane of the same size per dependent lane still to land
    # (three), rounded up: 44 MiB.
    # Seat evidence LAND merge pass (2026-10-24): the merged walk (the lane
    # 44d5843b with main 93b84eb0) measures 42.80 MiB over 789 files on a CRLF
    # checkout (trunk 41.16 MiB over 742, the lane 41.19 MiB over 742), by this
    # function called outside pytest; the 2026-10-19 rehearsal (lane 520d5d31 with
    # main ca00e375) measured 42.74 MiB over 788. The trunk's 46 MiB ceiling holds
    # it with about 3 MiB of headroom and stands; the lane's 44 MiB is not carried.
    start = time.perf_counter()
    stamps = ct._source_stamps()
    seconds = time.perf_counter() - start
    text, pictures = _volume(stamps)
    said = ("one tree-movement pass now reads %.1f MiB across %d files, line ends "
            "counted as LF, %.1f MiB of it not text; it took %.2f s here and runs "
            "twice per session" % ((text + pictures) / 1048576.0, len(stamps),
                                   pictures / 1048576.0, seconds))
    assert text + pictures < PASS_CEILING, said
    assert pictures < PICTURES_CEILING, said


def test_font_binaries_are_out_of_the_walk():
    """The one deliberate exclusion, asserted so it stays deliberate.

    29 MiB of fonts that no gate reads, twice per run. What IS watched is the
    lock file that says which fonts are meant to be there.
    """
    stamps = ct._source_stamps()
    fonts = [p for p in stamps if p.endswith((".ttf", ".otf"))]
    assert not fonts, fonts
    lock = REPO / "backend" / "api" / "assets" / "fonts" / "fonts.lock.json"
    if lock.exists():
        assert str(lock) in stamps, (
            "fonts are excluded from the walk AND their lock file is not "
            "stamped, so a font change during a run is invisible either way")
