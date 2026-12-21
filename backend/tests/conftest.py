"""Shared import paths for backend contract tests.

The production modules intentionally use flat imports (``from models import``),
so tests mirror the process layout used by uvicorn and the Discord bot.
"""

import os
import sys

# Install before pytest, review_boot, and every collected test module. Plain
# Python review drivers import this conftest too; a pytest plugin is too late.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import review_tripwire  # noqa: E402

from pathlib import Path
import contextlib
import hashlib
import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[1]
API_ROOT = BACKEND_ROOT / "api"
TESTS_ROOT = Path(__file__).resolve().parent

for path in (str(API_ROOT), str(BACKEND_ROOT), str(TESTS_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

# ── The review closure executes from source only ─────────────────────────
#
# review_boot must be installed before any review closure module
# (review_measures, review_rules) is imported, or the rules loader refuses
# every revision in the process (review_boot.py). Importing it here, before
# any test module is collected, installs it for the whole run.
import review_boot  # noqa: E402,F401


_REVIEW_SESSION = pytest.StashKey[object]()
_REVIEW_EXITSTATUS = pytest.StashKey[object]()


def _review_finish_status(session):
    """Refuse success without replacing an existing error or interruption."""
    trips = review_tripwire.verdict()
    if session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = session.config.stash.get(_REVIEW_EXITSTATUS, pytest.ExitCode.OK)
    if trips and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    return trips


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_sessionfinish(session, exitstatus):
    """Report the runtime verdict and retain the incoming outcome for cleanup."""
    session.config.stash[_REVIEW_SESSION] = session
    session.config.stash[_REVIEW_EXITSTATUS] = exitstatus
    yield
    trips = _review_finish_status(session)
    if trips:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_line("review tripwire: non-clean verdict (%d trips)" % len(trips))
            for line in _tripwire_rows(trips):
                reporter.write_line(line)


_TRIP_ROWS_MAX = 40
_TRIP_ROW_CHARS = 300
CHECKOUT_ROOT = BACKEND_ROOT.parent


def _trip_path(filename, root=None):
    """A trip's file relative to the checkout; a file outside it (or a
    pseudo-file such as <review-witness:...>) by its last component only,
    so no local path leaves the run."""
    # String operations only: no filesystem query runs inside the verdict.
    text = str(filename)
    base = os.path.normpath(str(CHECKOUT_ROOT if root is None else root))
    path = os.path.normpath(text)
    if (os.path.isabs(text)
            and os.path.normcase(path).startswith(os.path.normcase(base) + os.sep)):
        return path[len(base) + 1:].replace("\\", "/")
    return "<outside>/" + text.replace("\\", "/").rsplit("/", 1)[-1]


def _tripwire_rows(trips, root=None):
    """One printable line per trip row: kind, guarded name and the code
    location only (review_tripwire records no arguments, results or file
    contents). At most _TRIP_ROWS_MAX rows, each cut to _TRIP_ROW_CHARS."""
    lines = []
    for i, row in enumerate(trips[:_TRIP_ROWS_MAX], 1):
        caller = row.get("caller") or {}
        line = "review tripwire: trip %d: %s %s at %s:%s in %s" % (
            i, row.get("kind"), row.get("name"), _trip_path(caller.get("file", "?"), root),
            caller.get("line", "?"), caller.get("function", "?"))
        lines.append(line[:_TRIP_ROW_CHARS])
    if len(trips) > _TRIP_ROWS_MAX:
        lines.append("review tripwire: %d more trip rows not shown" % (len(trips) - _TRIP_ROWS_MAX))
    return lines


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config):
    """Recheck after sessionfinish; later unconfigure mutations are outside this bound."""
    session = config.stash.get(_REVIEW_SESSION, None)
    if session is None:
        # A configure/sessionstart error can skip sessionfinish entirely.
        session = config.pluginmanager.get_plugin("session")
    if session is not None:
        _review_finish_status(session)


# Synthetic read failures and count-cap instrumentation replace these exact
# bindings. Their positive expected-trip scopes preserve the original assertions.
# The r3 errno-hash test replaces then restores os.walk before observation;
# monkeypatch undo replays that pair too. Neither interval requires a trip.
_REVIEW_FAULTS = {
    ("test_review_rules", "test_l3_enumeration_is_incremental_under_the_count_cap"):
        ("os.scandir",),
    ("test_review_needles_r3", "test_m5_a_status_failure_is_the_exit_3_refusal_never_absence"):
        ("os.stat", "os.lstat"),
    ("test_review_needles_r3", "test_m5_an_unreadable_directory_under_a_scan_refuses"):
        ("os.scandir",),
    ("test_review_needles_r3", "test_m5_the_build_tool_does_not_read_an_unreadable_draft_table_dir_as_absent"):
        ("os.stat",),
    ("test_review_needles_r5", "test_m4b_fix5_every_entry_that_is_not_a_regular_file_or_directory_is_refused"):
        ("os.lstat",),
}


def _review_fault_scope(module, test):
    names = _REVIEW_FAULTS.get((module, test))
    return review_tripwire.expected_trip(*names) if names else contextlib.nullcontext()


@pytest.fixture(autouse=True)
def _review_expected_fault(request, monkeypatch):
    # This fixture depends on monkeypatch so it closes before undo restores the
    # deliberate replacements. Only the named fault tests can consume trips.
    with _review_fault_scope(request.module.__name__, request.node.originalname):
        yield


# ── The tree this run is reading ─────────────────────────────────────────
#
# Several gates in this suite read SOURCE, and `inspect.getsource` resolves
# the line numbers recorded when a module was IMPORTED against the file as it
# is WHEN THE ASSERTION RUNS. Edit a module while its own suite is in flight
# -- another session working in the same worktree is enough -- and those gates
# compare real text against text from a different part of the file. The
# failures that come back are confident and specific, and they quote symbols
# the test never mentions (#676).
#
# What makes the class expensive is that it survives both disproofs anyone
# reaches for. Re-running the same ordering passes, which reads as "flaky".
# Re-running a DIFFERENT ordering also passes, which reads as "order-dependent,
# now fixed". Neither is true and both are reassuring. Freezing the tree is the
# only thing that discriminates, and nobody freezes a tree without already
# suspecting this -- so the run says it rather than waiting to be asked.
#
# This reports; it does not fail. A suite must not go red because someone
# saved a file, and a run whose numbers are worth quoting is a standing-start
# run on a tree nobody is touching.

REPO_ROOT = BACKEND_ROOT.parent
SQL_ROOT = BACKEND_ROOT / "sql"
TOOLS_ROOT = REPO_ROOT / "tools"
ASSETS_ROOT = API_ROOT / "assets"
PLUGIN_ROOT = REPO_ROOT / "plugin"

# WHAT A SOURCE-READING GATE IN THIS SUITE CAN ACTUALLY REACH, which is a much
# larger set than `backend/**/*.py`. The gates in this repo read, between them:
# api and test modules (`inspect.getsource`, AST walks), the SQL migrations
# (every "the migration says X" assertion), `tools/*.py` and its JSON (the
# theme generator, the i18n source), the renderer's JSON assets and fonts
# (face layout, catalogue, the font lock), and `plugin/*.cs` (the client-side
# contract checks). An earlier version of this walk globbed `*.py`
# NON-recursively over three directories, so a change to any of the rest moved
# the tree under a running suite and this check reported nothing -- a guard
# that cannot fail over most of what it claims to watch (#342/#441).
#
# Directories are walked RECURSIVELY and filtered by suffix; `__pycache__` and
# `.git` are pruned because neither is an input any gate reads and both churn
# on their own during a run, which would make the report cry wolf.
#
# FONT BINARIES ARE DELIBERATELY OUT. The two font files alone are 29 MiB, no
# gate reads a font's BYTES, and the set of fonts that is meant to be present
# is pinned by `fonts.lock.json` -- which IS stamped, so a font swapped under
# a running suite still shows up as a moved lock file. Adding 29 MiB to two
# passes per session to watch something nothing reads is how a diagnostic
# becomes the reason people turn diagnostics off. Card PNGs stay: the face
# tests load them.
_SOURCE_TREES = (
    (API_ROOT, (".py", ".json")),
    (TESTS_ROOT, (".py", ".json")),
    (SQL_ROOT, (".sql",)),
    (TOOLS_ROOT, (".py", ".json")),
    (ASSETS_ROOT, (".json", ".png")),
    (PLUGIN_ROOT, (".cs",)),
)
# Files sitting directly in backend/ (discord_bot.py, Dockerfile.bot, the
# compose file) rather than in one of the trees above.
_SOURCE_FILES_IN = ((BACKEND_ROOT, (".py", ".yml", ".sql")),)
_PRUNED_DIRS = {"__pycache__", ".git", ".pytest_cache", "node_modules", "bin", "obj"}

_TREE_STAMPS = pytest.StashKey[object]()


def _source_stamps() -> dict[str, tuple[int, str]]:
    """(size, content digest) for every input a source-reading gate can reach.

    CONTENT, not mtime: the edit this exists to catch is a comment splice, and
    a splice can preserve the byte count and land inside one timestamp tick.

    The volume is deliberately NOT asserted in this comment. An earlier
    version put a number here ("roughly 20 MB per pass") that was about three
    times the truth, and the set has since widened, so any number written down
    is a claim that rots. `test_conftest_tree_walk.py` measures it instead and
    fails if a pass grows past a stated ceiling -- a number that is checked
    rather than one that is asserted in prose.
    """
    stamps: dict[str, tuple[int, str]] = {}

    def _stamp(path):
        try:
            data = path.read_bytes()
        except OSError:                # deleted or locked mid-walk
            return
        stamps[str(path)] = (len(data), hashlib.blake2b(data, digest_size=16).hexdigest())

    for root, suffixes in _SOURCE_FILES_IN:
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for path in entries:
            if path.is_file() and path.suffix in suffixes:
                _stamp(path)

    for root, suffixes in _SOURCE_TREES:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in _PRUNED_DIRS)
            base = Path(dirpath)
            for name in sorted(filenames):
                path = base / name
                if path.suffix in suffixes:
                    _stamp(path)
    return stamps


def pytest_configure(config):
    # Nothing here may fail a run. pytest turns an exception raised in
    # configure into an internal error that reports no tests at all, and a
    # diagnostic that can do that is worse than no diagnostic. The failure is
    # kept rather than swallowed, so the summary can say the check is not
    # armed -- a guard that is silently dead reads exactly like one that passed.
    try:
        config.stash[_TREE_STAMPS] = _source_stamps()
    except Exception as exc:           # noqa: BLE001 - reported, never raised
        config.stash[_TREE_STAMPS] = exc


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    # Not dispatched under `--no-summary`, with the terminal plugin disabled,
    # or on an internal error. Such a run goes without the check rather than
    # getting a wrong answer from it.
    try:
        before = config.stash.get(_TREE_STAMPS, None)
        if isinstance(before, Exception):
            terminalreporter.write_line(
                f"(tree-movement check was not armed: {before!r})")
            return
        if not before:
            return
        after = _source_stamps()
        moved = sorted(name for name in set(before) | set(after)
                       if before.get(name) != after.get(name))
        if not moved:
            return
        terminalreporter.write_sep("=", "TREE MOVED DURING THIS RUN", red=True)
        terminalreporter.write_line(
            "These files changed on disk while the suite was running. Any assertion "
            "that reads source may have been compared against the wrong lines, and "
            "a green result certifies nothing about the tree as it now stands. "
            "Re-run from a standing start before quoting these numbers:"
        )
        for name in moved:
            terminalreporter.write_line(f"  {name}")
    except Exception as exc:           # noqa: BLE001 - reported, never raised
        try:
            terminalreporter.write_line(f"(tree-movement check did not run: {exc!r})")
        except Exception:
            pass


@pytest.fixture(autouse=True)
def _read_gate_stage_known():
    """Verified reads: production reads the read gate's stage through its own
    short session on `database.async_session`, and a node that has never read
    it answers 503 read_gate_unavailable on gated GETs (requirement 14). A
    test harness that points only `get_db` at its own database leaves that
    session aimed at nothing, so every gated GET it sends would 503 -- or not,
    depending on whether an earlier test in the process happened to load the
    stage. Each test therefore starts with the stage known as `off`, the
    production default; a failed refresh keeps a known stage, so it stays
    `off`. The read gate's own tests set the stage they exercise themselves
    (read_gate_testkit.gate_env, mode_cache_set) after this runs. The cache is
    restored whole afterwards.

    Only when `read_gate` is already imported, like the fixture below."""
    rg = sys.modules.get("read_gate")
    if rg is None or not hasattr(rg, "_mode_cache"):
        yield
        return
    before = dict(rg._mode_cache)
    rg._mode_cache.update({"value": "off", "loaded": True, "at": rg._mono()})
    try:
        yield
    finally:
        rg._mode_cache.clear()
        rg._mode_cache.update(before)


@pytest.fixture(autouse=True)
def _review_activation_in_a_test_tree():
    """An api with no rule pointer makes no claim on the active revision and judges nothing
    (seat_evidence.activation_of; ruling R3). A test tree holds its revisions in a store with no
    `current` pointer unless the test writes one, so here, and only while the rule root has no pointer
    at all, a claim takes a fresh stamp from the clock, as a re-point would. A pointer that exists is
    always read as production reads it. A test of the production answer puts back
    `seat_evidence.activation_of.real` (the function itself) with its own monkeypatch.

    Only when `seat_evidence` is already imported (as for `main` below)."""
    se = sys.modules.get("seat_evidence")
    if se is None or not hasattr(se, "activation_of"):
        yield
        return
    real = getattr(se.activation_of, "real", se.activation_of)
    import time as _time
    import review_rules as _rr

    def stamped(rs):
        got = real(rs)
        if got is not None or os.path.lexists(os.path.join(_rr.rules_root(), _rr.POINTER)):
            return got
        return _time.time_ns()

    stamped.real = real
    mp = pytest.MonkeyPatch()           # its own: a test that undoes its monkeypatch keeps the stamp
    mp.setattr(se, "activation_of", stamped)
    try:
        yield
    finally:
        mp.undo()


@pytest.fixture(autouse=True)
def _pc_card_themes_loaded():
    """Production loads the card -> ink map once at startup and every face
    route refuses while it is empty, because that colour is part of
    `face_rev`. A test process never runs that startup, so it stands in here
    -- from the migration's own rows, not from a literal.

    Only when `main` is already imported: this is autouse, and importing a
    3 MB module for tests that do not touch it would cost every run."""
    main = sys.modules.get("main")
    if main is None or not hasattr(main, "_PC_CARD_THEMES"):
        yield
        return
    from pc_themes_data import rgb_map
    before = dict(main._PC_CARD_THEMES)
    main._PC_CARD_THEMES.clear()
    main._PC_CARD_THEMES.update(rgb_map())
    try:
        yield
    finally:
        main._PC_CARD_THEMES.clear()
        main._PC_CARD_THEMES.update(before)


@pytest.fixture(autouse=True)
def _pc_trade_schema_unlatched():
    """main caches a FOUND trading schema for the life of the process
    (_PC_TRADE_SCHEMA_FOUND): migration 353 is additive, and production runs
    one database per process. A test process runs many databases and
    scripted sessions in one process, so a test that finds the schema on a
    real database (any harness that applies every migration, 353 included)
    would otherwise decide what a later test's probe answers for a scripted
    session that carries no trading column. Every test starts with the latch
    clear, and it is put back as it was found.

    Only when `main` is already imported, as above."""
    main = sys.modules.get("main")
    if main is None or not hasattr(main, "_PC_TRADE_SCHEMA_FOUND"):
        yield
        return
    before = main._PC_TRADE_SCHEMA_FOUND
    main._PC_TRADE_SCHEMA_FOUND = False
    try:
        yield
    finally:
        main._PC_TRADE_SCHEMA_FOUND = before


@pytest.fixture(autouse=True)
def _pc_steam_sweep_state_isolated():
    """The sweep's health word (main._pc_steam_sweep_word) is computed from
    process state AND the clock: _PC_STEAM_SWEEP_STATE's clean_at and
    started_at are time.monotonic() stamps that read `stale` once more than
    _PC_STEAM_STALE_S has passed, and the breaker's pause expires on the
    same clock. A test that runs the real batch, process or loop stamps
    them, so a later test's word depended on how long ago that earlier test
    ran -- a whole suite read `running` and then `stale` inside one test.
    At the end of every test the dict and the breaker's fields are put back
    as that test found them (a task the test leaves running past its end can
    still stamp them afterwards; none is known to).

    Only when `main` is already imported, as above."""
    main = sys.modules.get("main")
    if main is None or not hasattr(main, "_PC_STEAM_SWEEP_STATE"):
        yield
        return
    state = main._PC_STEAM_SWEEP_STATE
    before = dict(state)
    breaker = getattr(main, "_pc_steam_breaker", None)
    breaker_before = None
    if breaker is not None:
        breaker_before = {k: (dict(v) if isinstance(v, dict) else v) for k, v in vars(breaker).items()}
    try:
        yield
    finally:
        state.clear()
        state.update(before)
        if breaker is not None:
            vars(breaker).clear()
            vars(breaker).update(breaker_before)

