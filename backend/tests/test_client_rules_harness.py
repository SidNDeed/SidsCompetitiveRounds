"""Runs the client rule self-tests. Not a source-shape gate - an execution.

`plugin/LogScrub.cs` and `plugin/TopStripBand.cs` are kept free of Unity,
Photon and BepInEx so that what a log bundle stops carrying, and which y each
surface gets when several paint in the top-centre column at once, can be
EXECUTED rather than asserted about as source text -- the arrangement
`tools/h2h-harness` already uses for H2HRules, and the reason LogScrub's own
class comment gives for the shape it is written in. Until now nothing in the
repository ran the scrub: its self-test existed behind a Debug config lever
that fires once at startup on a developer's machine, so its numbers were not
reproducible from a checkout and no pytest run ever touched them. The column
allocator had no self-test at all -- it stored a plain maximum for a job that
needed a layout, and the only gate over it read the source.

Three separate ways this can look green while proving nothing, and one
assertion each: a suite that stopped running cases (run == the lines printed),
a case that ran and failed (fail == 0), and a harness that threw before its
summary (exit 0 and a PASS verdict).
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from _dotnet_opt_in import (HARNESS_OPT_IN, dotnet_opt_in,
                            require_dotnet_opt_in)

REPO = Path(__file__).resolve().parents[2]
HARNESS = REPO / "tools" / "client-rules-harness" / "client-rules-harness.csproj"
MAIN_CS = REPO / "tools" / "client-rules-harness" / "Main.cs"

SUMMARY = re.compile(
    r"^(\w[\w-]*)(?: suites=\d+)? run=(\d+) fail=(\d+) verdict=(\w+)$", re.M)


def _dotnet():
    """The dotnet CLI, or None. On the build seat it is user-local."""
    found = shutil.which("dotnet")
    if found:
        return found
    candidate = Path(os.path.expanduser("~")) / ".dotnet" / "dotnet.exe"
    return str(candidate) if candidate.exists() else None


# `dotnet run` builds the harness project, so it runs only where building is
# opted into (_dotnet_opt_in.py says where); elsewhere every harness test skips
# and says why.
@pytest.fixture(scope="module")
def harness_run():
    require_dotnet_opt_in()
    dotnet = _dotnet()
    if dotnet is None:
        pytest.skip("dotnet CLI not on this machine")
    proc = subprocess.run(
        [dotnet, "run", "--project", str(HARNESS), "-c", "Release", "--"],
        cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="strict", timeout=900,
    )
    return proc


def test_the_harness_builds_only_where_opted_in():
    assert dotnet_opt_in({}) is None
    assert dotnet_opt_in({"SCR_DECOMPILED_DIR": "C:/Users/x/decompiled"}) is None
    assert dotnet_opt_in({HARNESS_OPT_IN: "0"}) is None
    assert dotnet_opt_in({HARNESS_OPT_IN: "1"})
    assert dotnet_opt_in({"SCR_DECOMPILED_DIR": "/seat/stage/decompiled"})
    # the fixture asks before it looks for dotnet or runs anything
    src = (REPO / "backend" / "tests" / "test_client_rules_harness.py").read_text(encoding="utf-8")
    body = src[src.index("def harness_run():"):src.index("def _suites(proc):")]
    assert body.index("require_dotnet_opt_in()") < body.index("_dotnet()") < body.index("subprocess.run(")


def _suites(proc):
    return {m.group(1): (int(m.group(2)), int(m.group(3)), m.group(4))
            for m in SUMMARY.finditer(proc.stdout)}


def test_the_harness_ran_at_all(harness_run):
    assert harness_run.returncode == 0, (
        "client-rules-harness exited %d\n--- stdout ---\n%s\n--- stderr ---\n%s"
        % (harness_run.returncode, harness_run.stdout[-4000:], harness_run.stderr[-4000:]))
    suites = _suites(harness_run)
    assert "client-rules-harness" in suites, "no combined summary line was printed"
    _, fail, verdict = suites["client-rules-harness"]
    assert (fail, verdict) == (0, "PASS")


def test_the_log_scrub_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "logscrub" in suites, "the LogScrub suite did not report"
    run, fail, verdict = suites["logscrub"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    # A suite that quietly stops running cases still prints fail=0. The
    # per-case lines are the independent count.
    printed = len(re.findall(r"^\[logscrub\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # A floor, not an equality: cases get added. Below this, coverage that
    # exists today has been deleted.
    assert run >= 26, "the LogScrub suite shrank to %d cases" % run


def test_the_top_strip_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "topstrip" in suites, "the TopStripBand suite did not report"
    run, fail, verdict = suites["topstrip"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[topstrip\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    assert run >= 14, "the TopStripBand suite shrank to %d cases" % run


def test_the_ffa_report_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "ffareport" in suites, "the FfaReportRules suite did not report"
    run, fail, verdict = suites["ffareport"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[ffareport\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    assert run >= 21, "the FfaReportRules suite shrank to %d cases" % run


def test_the_roster_census_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "rostercensus" in suites, "the RosterCensusRules suite did not report"
    run, fail, verdict = suites["rostercensus"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[rostercensus\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    assert run >= 12, "the RosterCensusRules suite shrank to %d cases" % run


def test_the_binder_sort_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "bindersort" in suites, "the BinderSortRules suite did not report"
    run, fail, verdict = suites["bindersort"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[bindersort\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # A floor near the real count, not far below it: the suite ran 41 cases on
    # the commit that added it, and a floor 25 below that is a gate that cannot
    # fail (#342). 50 once bug 459 added the true-odds Rarity cases (nine, one
    # of them a negative control), 53 once its fix pass added the hand-written
    # order, the seeded binder and the tie, 62 once fix order 3 added the
    # wire-to-order case, the four refresh cases and their four mutants. The
    # floor is that count, and each bug 459 case is also required by name
    # below. Raise it when cases are added.
    assert run >= 62, "the BinderSortRules suite shrank to %d cases" % run


def test_the_quick_shard_suite_ran_every_case_and_none_failed(harness_run):
    """Item 18: the pull strip's per-card shard rules (PcQuickShardRules)."""
    suites = _suites(harness_run)
    assert "quickshard" in suites, "the PcQuickShardRules suite did not report"
    run, fail, verdict = suites["quickshard"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[quickshard\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The suite ran 27 cases on the commit that added it, 45 once fix pass 1
    # added the batch shard's generation cases (PcShardFlight, finding 2),
    # 60 once it added Shard dupes' duplicate cases (finding 3), 70 once fix
    # pass 2 added the read-back fence's recovery cases (PcCacheFence,
    # finding 1), 80 once it added the ownership cases (finding 2), 98 once
    # fix pass 3 added the tombstone path's cases (PcShardTombstones,
    # finding 2), 107 once it added the single-discard late-answer cases
    # (finding 4), 112 once it added the settings late-answer cases (finding
    # 5), 133 once fix pass 4 added the balance demand's cases (PcReadDemand,
    # finding 7), 155 once fix pass 5 added the dance selection's cases
    # (PcReadDemand's waiting callbacks, finding 10) (#342: a floor near the
    # real count). Raise it when cases are added.
    assert run >= 155, "the PcQuickShardRules suite shrank to %d cases" % run


# Item 18 fix pass 4, finding 7 (Q5): the balance read-back a failed, refused
# or unanswered shard asks for while a /pc/me read is already on the wire.
# The overlap is EXECUTED over PcReadDemand, the class FetchPcMe runs; each
# case must have run and passed, by name.
@pytest.mark.parametrize("name", [
    "me overlap: a balance read-back asked while the 30 s read flies is sent once that read lands, and the committed balance is cached",
    "me overlap: the older read never answers it: it lands its balance from before the commit, and a fresh read is scheduled",
    "me overlap: two reads in all, the 30 s one and the demand's own",
    "me overlap: the same when the older read fails",
    "control: without the latch (59fcf3f6's FetchPcMe) the read-back asked while the 30 s read flies is lost",
    "control: and the balance from before the commit stays cached",
    "me demand: a read-back asked with no read on the wire is sent at once: one read, the committed balance, no demand",
    "me demand: exactly as 59fcf3f6 sent it",
])
def test_q5_the_balance_demand_overlap_ran_and_each_case_passed(harness_run, name):
    line = _named_case(harness_run, name, "quickshard")
    assert line.startswith("[quickshard] PASS"), line


@pytest.mark.parametrize("name", [
    # the ordering rule itself
    "a ranked subject precedes an off-board subject",
    "off the board, the order flips (group key, not rating)",
    "rank 100 is in the front group",
    "rank 101 is NOT in the front group",
    "rank 5 AND inactive sorts to the back",
    "clearing inactive on the same fixture makes it front",
    "the back group orders by current rating, descending",
    "the frozen mint numbers order the SAME pair the other way",
    "an unrated subject sorts behind a rated one on 0",
    "two copies of one subject sit together, not split by a third",
    "copies order by the shared tail, and swapping rarity flips them",
    "a print compares equal to itself",
    # the cycler, and the "% 5" literal's grave
    "Next skips RatingPosition when the answer carried no standings",
    "Next skips RatingPosition before any answer has been read",
    "the same call returns RatingPosition once standings are present",
    "the cycle visits every member and returns to Name",
    "a hardcoded modulus cannot reach the sixth mode (control)",
    # the deferred restore
    "a pending RatingPosition SURVIVES the pre-fetch paint",
    "it applies once standings are present",
    "it is dropped for the session when the answer carried none",
    "folding Unknown into Absent would change the first outcome (control)",
    "Restore has exactly Keep/Apply/DropForSession and no write outcome",
    # the stored value
    "a stored member name round-trips",
    "a numeric string is not a member name",
    "the stored value is a name, never an ordinal",
    # bug 459: the Rarity sort by the chance of the kind of print
    "a foil Epic precedes a plain Legendary",
    "a signed Common precedes a plain Legendary",
    "a foil Rare precedes a foil Common",
    "a plain Legendary still precedes a plain Epic",
    "a signed Epic precedes a foil Legendary (1.75e-3 vs 2.5e-3 pct)",
    "a foil and signed Common precedes a signed Legendary",
    "an unknown band sorts after every known print, and two unknown bands skip the chance",
    "the twenty kinds of print have distinct chances",
    "control: the band-first order puts the Legendary first",
    # bug 459 fix pass: the order against independent expectations
    "the twenty kinds sort in the order written out by hand",
    "a seeded binder of 240 prints: the chance never falls among known prints, unknown bands come last, and the order is total",
    "two prints of one kind tie on the chance and are ordered by the tail",
    # bug 459 fix order 3: the production parse, key and refresh, executed
    "wire to order: the five bands, a missing key, JSON null, an unfamiliar band and an unrated Rare parse, key and sort as written by hand",
    "mutant 1, Rare and Uncommon swapped in RarityOrder, reds the wire-to-order case",
    "mutant 2, && s.Rated added to BandKnown, reds the wire-to-order case",
    "mutant 5, absent always false in ReadRarity, reds the wire-to-order case",
    "refresh, Apply: the first refresh after a restore sorts under the restored mode and emits its ids",
    "refresh, Keep: the restore stays pending and the current mode sorts",
    "refresh, DropForSession: the restore is cleared and the current mode sorts",
    "refresh with no collection yet: the restore still applies, and no ids are emitted",
    "mutant 3, the mode taken before Resolve, reds the Apply refresh case",
])
def test_the_binder_sort_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "bindersort")
    assert line.startswith("[bindersort] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_ladder_shop_suite_ran_every_case_and_none_failed(harness_run):
    """Item 12 follow-up: the title ladders as entries of the Shop's
    Titles section. TitleLadderRules decides which lines render (each once),
    which listing rows they replace, which tier is held and what the Buy /
    Upgrade / Maxed button says and why; its cases live in the harness-only
    TitleLadderRulesSelfTest.cs."""
    suites = _suites(harness_run)
    assert "laddershop" in suites, "the TitleLadderRules suite did not report"
    run, fail, verdict = suites["laddershop"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[laddershop\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The suite ran 38 cases on the commit that added it, 51 once the
    # popup's IMGUI event shield joined it (r2), and 38 again when the
    # five-tier build replaced the popup with a dropdown under the entry
    # (no modal, so no shield); the floor is that count, not one far below
    # it (#342). Raise it when cases are added.
    assert run >= 38, "the TitleLadderRules suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    # the section plan: every ladder exactly once, and what it folds
    "eight lines render eight entries, each once and in answer order",
    "every rung of every rendered line is folded",
    "a title outside every ladder is not folded",
    "a repeated line id renders once",
    "with no answer in hand nothing renders and nothing is folded",
    "a line past the pool renders nowhere and keeps its listing rows",
    "a pool the size of the answer renders and folds every line (control)",
    # Buy
    "nothing held, entry listed and affordable: Buy, enabled",
    "one gold short: Buy, disabled, not enough gold (control)",
    "a disabled button carries no target sku",
    "the entry is not in the listing: Buy, disabled, not on sale",
    "the listing has not answered: Buy, disabled, shop loading",
    "the stats have not answered: Buy, disabled, shop loading",
    "no account: Buy, disabled, no account",
    "the listing's price decides the funds check, not the answer's",
    "the same balance buys at the answer's price when the listing agrees (control)",
    # Upgrade
    "entry held, tier 2 granted by play: Upgrade, disabled, earned by play",
    "funds and a listing never enable a tier the answer does not sell",
    "seven series in: three to go",
    "past the threshold before the grant lands: zero to go, never negative",
    "a priced and listed next tier enables Upgrade (control)",
    # Maxed
    "top tier held: Maxed, disabled",
    "Maxed does not depend on the account, the listing or the stats",
    "the same line without its top rung is Upgrade toward tier 6 (control)",
    # the held tier
    "held is the highest OWNED tier, not the tier the games imply",
    "an account that owns nothing holds no tier and reads Buy",
    "owning only a tier-3 rung reads Upgrade toward tier 4",
    "either of two tier-4 rungs holds tier 4",
    "the worn rung names the held tier",
    "with none worn, the first owned rung of the tier names it (control)",
    "nothing held names no rung",
    # the dropdown's tier rows and bar
    "tier rows read Owned, Current, Next, then Locked",
    "not started: the entry rung is Next and every other rung Locked",
    "a line held at the top has one Current row and no Next row (control)",
    "80 series held at tier 4 fills 5 of 75",
    "not started draws an empty bar",
    "the top draws a full bar",
    "a line with no rungs: Buy, disabled, no rungs",
])
def test_the_ladder_shop_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "laddershop")
    assert line.startswith("[laddershop] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_settings_model_suite_ran_every_case_and_none_failed(harness_run):
    """Item 13: the settings page's split and reset-scope rules
    (plugin/SettingsModel.cs). Its cases live in the harness-only
    SettingsModelSelfTest.cs."""
    suites = _suites(harness_run)
    assert "settingsmodel" in suites, "the SettingsModel suite did not report"
    run, fail, verdict = suites["settingsmodel"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[settingsmodel\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The count on the commit that added the suite, not a floor far below
    # it (#342). Raise it when cases are added.
    assert run >= 44, "the SettingsModel suite shrank to %d cases" % run


# 1-17 the build's; fix pass 1: 18 and 23 F2 (the tap detector), 19 F3
# (prompt surface gate), 20 F5 (the loaded set), 21 F6 (the commit), 22 F7
# (capture reads the mouse for every row), 24 F4 (the board follows the
# bindings). Fix pass 2: 25 M1 (the independent keyboard-edge source), 26 M2
# (built help surfaces repaint after a binding revision), 27-29 M3 (the
# commit: a restore is read back, a missing entry refuses, an unsaved entry or
# a live set that did not take the change is never a success).
KEYBIND_MUTATIONS = tuple(range(1, 18)) + (18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29)


def test_the_keybinds_suite_ran_every_case_and_none_failed(harness_run):
    """Item 17, T1: plugin/KeybindRules.cs's SelfTest, executed - the sixteen
    defaults, the refusal rules, the token parse, the capture gesture, the
    key table and seventeen mutation cases, each with its control."""
    suites = _suites(harness_run)
    assert "keybinds" in suites, "the keybinds suite did not report"
    run, fail, verdict = suites["keybinds"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[keybinds\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The count on the commit that added the suite (#342).
    assert run >= KEYBIND_CASES, "the keybinds suite shrank to %d cases" % run


KEYBIND_CASES = 107


# Item 17 fix pass 2: the round-2 findings' controls, one instrument that
# compiles on the reviewed pin and on the fix tip (red there, green here).
KEYBIND_FIX2_CASES = 14


def test_the_keybind_fix2_controls_ran_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "keybindfix2" in suites, "the keybindfix2 suite did not report"
    run, fail, verdict = suites["keybindfix2"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[keybindfix2\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run == KEYBIND_FIX2_CASES, (run, printed)


# Item 17 fix pass 3: the round-3 findings' controls, one instrument that
# compiles on the reviewed pin (6e74c910) and on the fix tip (red there,
# green here): M1 the event-level keyboard accumulator (7), M2 a revision
# painted only after its repaint completed (3).
KEYBIND_FIX3_CASES = 10


def test_the_keybind_fix3_controls_ran_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "keybindfix3" in suites, "the keybindfix3 suite did not report"
    run, fail, verdict = suites["keybindfix3"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[keybindfix3\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run == KEYBIND_FIX3_CASES, (run, printed)


# Item 17 fix pass 4: the round-4 M2 controls, one instrument that compiles
# on the reviewed pin (9cff43c9) and on the fix tip (red there, green here):
# the keyboard guide's failure reaches the repaint gate unstamped (3) and two
# controls that hold at both (2).
KEYBIND_FIX4_CASES = 5


def test_the_keybind_fix4_controls_ran_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "keybindfix4" in suites, "the keybindfix4 suite did not report"
    run, fail, verdict = suites["keybindfix4"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[keybindfix4\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run == KEYBIND_FIX4_CASES, (run, printed)


@pytest.mark.parametrize("n", KEYBIND_MUTATIONS)
def test_each_keybind_mutation_reds_its_assertion_and_keeps_its_control(harness_run, n):
    """Every T1 mutation: unmutated green, the mutation reds the guarded
    assertion, the control stays green under it (#391)."""
    lines = [l for l in harness_run.stdout.splitlines()
             if l.startswith("[keybinds] ") and (" | case=T1 case %d " % n) in l]
    assert len(lines) == 3, (n, lines)
    assert all(l.startswith("[keybinds] PASS") for l in lines), lines
    assert any("(unmutated)" in l for l in lines)
    assert any("mutation %d reds the guarded assertion" % n in l for l in lines)
    assert any("the control stays green under mutation %d" % n in l for l in lines)


@pytest.mark.parametrize("name", [
    "the sixteen defaults equal today's keys exactly",
    "no two defaults conflict",
    "the defaults pass every rule on their own rows",
    "the key table has 132 rows in each column",
])
def test_the_keybind_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "keybinds")
    assert line.startswith("[keybinds] PASS"), line


@pytest.mark.parametrize("name", [
    # T2a, the design's four cases
    "T2a the ordinary case",
    "T2a parentheses in the value",
    "T2a a colon in the value half stays in the value (control)",
    "T2a a disclosure never splits",
    # A6, the legs the generated table decides
    "A6 every row has a reason",
    "A6 every row that stores no value has a when-to-press line",
    "A6 no row's help target is its own actuating control",
    # T5-g's selection half: one exact set per sub-tab, never a total
    "T5-g ingame writes exactly its 6",
    "T5-g chatmail writes exactly its 3",
    "T5-g sound writes exactly its 3",
    "T5-g visuals writes exactly its 9",
    "T5-g perf writes exactly its 11",
    "T5-g langmenus writes exactly its 2",
    "T5-g privacy writes exactly its 0",
    # M1 (design 6.3): a destructive row takes Enter only; each key keeps its source
    "M1 Space never arms or confirms a destructive row",
    "M1 Enter arms and confirms a destructive row",
    "M1 Enter activates an action row",
    "M1 Space activates an action row",
    "M1 Enter opens a dropdown",
    "M1 Space opens a dropdown",
    "M1 Enter and Space never activate a switch, a segmented row or a slider",
    # L3 (design 6.3): a disclosure steps with Left/Right, never Enter/Space
    "L3 Enter and Space never toggle a disclosure row",
    # L2 (design 6.3, W7's source route): the controller's buttons
    "L2 the shoulders move the sub-tab and the activate button activates the focused row",
    "L2 the shoulders wrap at both ends of the bar",
    "L2 the activate button never arms or confirms a destructive row",
    "L2 the activate button activates an action row",
    "L2 the activate button opens a dropdown",
    "L2 the activate button never activates a switch, a segmented row, a slider or a disclosure",
    "M1 the Space key reaches the row as Space, never as Enter",
    "M1 the Enter key reaches the row as Enter",
    "Tab moves to the next sub-tab and wraps",
    "Shift+Tab moves to the previous sub-tab and wraps",
    "Up/Down move the focus, Left/Right step the row, F1 pins, no key does nothing",
])
def test_the_settings_model_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "settingsmodel")
    assert line.startswith("[settingsmodel] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_secure_route_suite_ran_every_case_and_none_failed(harness_run):
    """Board row 27: the secure-route checks behind the Translate portal
    button and the timer that retries while the session runs on the plaintext
    backup. SecureRouteRules decides; its cases live in the harness-only
    SecureRouteRulesSelfTest.cs with a fake transport and a fake clock, and
    the sentences come from the shipped SecureRouteText.cs, looked up in the
    shipped catalogues."""
    suites = _suites(harness_run)
    assert "secureroute" in suites, "the SecureRouteRules suite did not report"
    run, fail, verdict = suites["secureroute"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[secureroute\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # 46 cases on the commit that added the suite, 72 since round 2 added
    # the J, O, R, K and H cases; the floor is that count, not one far
    # below it (#342). Raise it when cases are added (116 since round 5 added
    # O11-O11g).
    assert run >= 116, "the SecureRouteRules suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    # the portal button: on-demand check with a fake transport
    "P1 on the backup a press begins ONE check of the secure address with the 8 s timeout",
    "P2 the check answers: the session flips to the secure base and the portal opens in the same press",
    "P3 control: the check times out: the session stays on the backup and the press reports it",
    "P4 the failure toast names the host:port and the 8 s timeout, word for word",
    "P6 no sentence tells the player to restart, and every hole is filled",
    "P9 a second press while the check runs joins it and starts nothing",
    # the timer with a fake clock
    "T1 on the backup the timer checks at the 5-minute marks and at no other second",
    "T2 control: a session that never left the secure base never checks",
    "T3 a live check holds the timer past its mark: never a second check beside it",
    "T3c control: once the check has answered, the mark alone decides",
    "T5 the timer stops at the first answer and the session is back on the secure base",
    "T6 off the backup no check of any trigger begins, and a press opens at once",
    # the flip mid-flight
    "F1 a request queued on the backup before the flip completes against the backup",
    "F2 control: a request built after the flip goes to the secure base",
    # round 2: the probe body (MEDIUM 1)
    "J1 a compact mod-version body is usable and restores the secure route",
    "J2 a mod-version body with whitespace between its tokens is usable and restores the secure route",
    "J3 control: a JSON body without the version member is not the SCR server and keeps the backup",
    "J4 control: a body cut off inside the version string is not the SCR server and keeps the backup",
    # round 2: the outbox follows the route (HIGH 1)
    "O1 a report queued on the backup is sent to the secure base from the first send after the flip",
    "O1c control: before the flip the same report is sent to the backup",
    "O4 a failed retry that did not carry the session token spends no attempt",
    "O5 with enforcement armed a report queued on the backup is delivered once, with the token, after the restore",
    "O5c control: the queued URL kept, as in round 1, never reaches the secure base and is never delivered",
    # round 3: a restored retry goes out only with the session (Codex round 2 HIGH 1)
    "O4b over a transport that carries the token, a report without a fresh session waits and is not sent",
    "O7 restored without a session for 2 min: no send to the secure base, no attempt spent, the entry kept",
    "O7b then the session lands: exactly one send, with the token, one settlement, an empty outbox",
    "O8 a request sent without the token after the gate passed spends nothing and removes nothing",
    "O9 a backup 401 that lands after a restore keeps the entry due by the restore's promise (20 s)",
    # round 2: the portal press (LOW 1, LOW 2)
    "R1 both refusal wordings (the portal mint's and the enforced writes') read as a session refusal",
    "R2 a mint refused for its session re-mints once, and the second refusal is reported, never looped",
    "K1 a press on the backup while the local identity is unknown still starts the check and shows it",
    "K2 a press on an explicit plaintext address while the identity is unknown still names the address",
    "H1 a player's route never checks a plaintext address, loopback included",
    # round 3: the readiness wait outlasts its own auth exchange (Codex round 2 LOW 2)
    "W1 a session the exchange lands 16-19.9 s after the press is waited for: the one mint carries it",
    # round 3: the plaintext refusal says why in the log (Codex round 2 LOW 3)
    "N1 the plaintext refusal's log line names the base as scheme://host:port and the reason, with no credential",
    # round 3: the mint failure line is bounded and token-safe (Codex round 2 LOW 4)
    "M1 a 161+ character failure body with a token: the whole line is bounded, one line, and scrubbed",
    "M2 a bare token-shaped value, a session header, a token pair and a Steam ticket are all redacted",
    # round 3: the ticket latch is released only after the cancel (Codex round 2 LOW 5)
    "MT6 a cancel that throws once keeps the handle; the next tick cancels it, and no successor is requested before that",
    "MT6b both cancels throw: the handle stays held, no successor is requested (requested=1), one line",
    "MT7 a repeated end of a failed handle, and a late end of an old serial, change nothing",
    "MT8 a held ticket whose end never arrives is abandoned (cancelled) past the exchange's timeout, then superseded",
    # round 4 (Codex round 3 HIGH 1 and LOWs 1-5)
    "O4d a 2xx to a retry that did not carry the session token removes nothing and spends nothing",
    "O10 a tokenless 2xx without a row leaves the entry queued: nothing removed, no attempt spent, 0 rows",
    "O10b then the restore and the session: exactly one token-bearing settlement, one row, an empty outbox",
    "W1d a ticket callback later than 5 s and an exchange inside its 20 s: one press mints once, with the session",
    "N1d a valid 253-character host: the whole line stays within its declared maximum, the host cut with a marker",
    "M3 FormatRequestError's text into the mint line: an authorization= value and a credential straddling character 300 are both gone, 240 held",
    "MT9 a cancel that succeeds on the third attempt frees the latch, then exactly one successor",
    "MT9b a cancel that never succeeds: retried on its 30 s bound for an hour, never a successor, the log bounded",
    "M4 a tokenless 401 with CR/LF and JSON, header, key=value, bare-token and Steam-ticket sentinels: one bounded line, none of them",
    "M4b each sentinel first after a CR/LF, raw text: the line scrubs and flattens by itself",
    "M4c a credential straddling the line's own cut is scrubbed before the cut",
    # round 5 (Codex round 4 HIGH 1): a first send's 2xx settles only when it carried the token
    "O11 a first send answered 2xx without the token and without a row is not settled: one durable entry, 0 rows",
    "O11b then the restore and the session: exactly one token-bearing POST, one row, an empty outbox",
    "O11c attempt one fails and attempt two is a tokenless 2xx without a row: queued, then delivered once with the token",
    "O11d attempts one and two fail and attempt three is a tokenless 2xx: queued, then delivered once with the token",
    "O11e attempt one carried a stale token (401) and attempt two went out without it: its 2xx is not settled",
    "O11f control: a first send that carried the token and was answered 2xx settles at once, one row, nothing queued",
    "O11g control: against the enforcing sink the three tokenless attempts fail, the report is queued and delivered once",
    # every catalogue
    "L-es every secure-route sentence is translated in the es catalogue, holes filled",
    "L-ru every secure-route sentence is translated in the ru catalogue, holes filled",
    "L-uk every secure-route sentence is translated in the uk catalogue, holes filled",
    "L-sv every secure-route sentence is translated in the sv catalogue, holes filled",
])
def test_the_secure_route_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "secureroute")
    assert line.startswith("[secureroute] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_split_keeps_a_colon_that_belongs_to_the_value(harness_run):
    """T2a's control, asserted on the printed MEASUREMENT: the value half
    of "Label: <color=#88FF88>10:30</color>" keeps its own colon. A split at
    the last colon prints label=[Label: <color=#88FF88>10] instead."""
    line = _named_case(harness_run,
                       "T2a a colon in the value half stays in the value (control)",
                       "settingsmodel")
    assert "label=[Label] value=[<color=#88FF88>10:30</color>]" in line, line


def test_the_privacy_tab_reset_writes_nothing(harness_run):
    """No row whose home is Privacy & account is ever bulk-written, by rule
    (design section 6.4): consent, reporting and what leaves this PC are the
    player's own decisions. Asserted on the printed written set."""
    line = _named_case(harness_run, "T5-g privacy writes exactly its 0", "settingsmodel")
    assert "written=0 {}" in line, line


def test_the_session_report_suite_ran_every_case_and_none_failed(harness_run):
    """Board row 30a: the session report's envelope parser, executed against
    one envelope per kind that GET /api/v1/report produced for
    test_session_report_pg.py's seeded world (SessionReportRulesSelfTest.cs)."""
    suites = _suites(harness_run)
    assert "sessionreport" in suites, "the SessionReportRules suite did not report"
    run, fail, verdict = suites["sessionreport"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[sessionreport\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The suite ran 31 cases on the commit that added it, 35 once board row
    # 30b added the overlay rule's cases, 38 with 30c's builds layout, 59
    # with 30d's derived numbers, 63 with 30e's race axis, 67 with 30g's
    # broadcast playback, 71 with round 2's presence rules (M1), 73 with its
    # unknown race target (M2), 75 with its playback gate (M3), 77 with the
    # watched-set lever's api rule (M4), 80 with the missing-data
    # provenance (L1), 82 with round 3's score-race pairs for 2v2 and 1v2
    # (L1) and 85 with round 4's status-target rule (LOW 2); the floor is
    # that count (#342). Raise it when cases are added.
    assert run >= 85, "the SessionReportRules suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    # one envelope per kind, as the server's route produced it
    "ranked: kind, version and roster order",
    "ranked: three games in order with their scores",
    "ranked: game 1 picks in pick order with their pickers",
    "ranked: set rating before, after and delta",
    "casual: a truncated set counts the game it left out",
    "casual: totals are sparse - an unrecorded counter has no key, never a zero",
    "team: kind and two sides of two",
    "team: every seat carries its side's rounds",
    "team: a rating delta without before and after",
    "1v2: the solo is side 1 and the duo side 2",
    "1v2: game 2 scores and its one recorded stream",
    "ffa: kind, three games and the union roster in order",
    "ffa: a player who sat a game out has no score key in it",
    "ffa: the set rating and gold over the sitting",
    # the slicer, with its control
    "hostile strings: braces and quotes inside a name or card do not split members",
    "hostile strings (control): a string-blind matcher cuts the first player short",
])
def test_the_session_report_parse_has_a_case_per_kind(harness_run, name):
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


@pytest.mark.parametrize("name", [
    "overlay: an open report stands a search field down",
    "overlay (control): report closed, page open, field on its surface -> it draws",
    "overlay: a field off its surface stays down",
    "overlay: the page closed keeps a field down",
])
def test_the_search_fields_stand_down_under_the_report(harness_run, name):
    """Board row 30b: SessionReportRules.PageElementMayDraw, executed; every
    F5 search field, the ranked callout and the FFA and 1v2 tabs' row hover
    tooltips ask it (test_session_report_overlay_guard.py)."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


def test_the_binder_order_is_total_under_every_mode_the_button_offers(harness_run):
    """The tail that makes the order total is reached from every branch, so a
    mode added later cannot quietly forget it.

    The modes are COUNTED here rather than named: the cycle case prints how
    many members the button visits, so a sixth mode added without a totality
    case makes the two numbers disagree. Naming them would have to be edited
    by the same change that forgets the case.
    """
    total = [l for l in harness_run.stdout.splitlines()
             if l.startswith("[bindersort] ") and " | case=the order is total under " in l]
    assert total, "no totality cases were printed"
    for line in total:
        assert line.startswith("[bindersort] PASS"), line
    cycle = _named_case(harness_run, "the cycle visits every member and returns to Name",
                        "bindersort")
    m = re.search(r"visited=(\d+) of (\d+)", cycle)
    assert m, cycle
    modes = int(m.group(2)) + 1   # the cycle prints every member BUT Name
    assert len(total) == modes, (
        "%d modes are on the cycler but only %d have a totality case"
        % (modes, len(total)))


def test_a_widening_census_can_actually_discover_a_latched_fighter(harness_run):
    """The HIGH this suite exists for, asserted on the printed MEASUREMENT.

    A seat whose identity had not arrived when the roster was taken is latched
    as unresolved. The release test used to be evaluated over the set the latch
    itself filters, so the evidence that would release it was removed before it
    could be read: the seat could never be re-admitted, and it sat out every
    remaining game of the match.

    The two cases below are one control pair. The first feeds the RAW census
    (every actor in the room, latch not consulted) and the seat must be
    released; the second feeds the pre-filtered census the old code used and
    the same seat must NOT be released. A fix that widened only the roster
    test, or one that made the release unconditional, reds exactly one of them.
    """
    good = _named_case(harness_run,
                       "a widening census discovers a latched fighter and releases it",
                       "rostercensus")
    assert good.startswith("[rostercensus] PASS"), good
    got = good.split(" | got=", 1)[1].strip()
    m = re.match(r"^census=\{(.*)\} released=\{(.*)\}$", got)
    assert m, got
    assert m.group(2) == "3", (
        "the latched seat was not the one released: " + got)

    control = _named_case(harness_run,
                          "a census that pre-excludes the latched actor cannot release it",
                          "rostercensus")
    assert control.startswith("[rostercensus] PASS"), control
    cgot = control.split(" | got=", 1)[1].strip()
    cm = re.match(r"^census=\{(.*)\} released=\{(.*)\}$", cgot)
    assert cm, cgot
    assert cm.group(2) == "", (
        "a census that cannot see the latched seat still released it -- the "
        "case above then measures nothing: " + cgot)

    # The id the raw census contributes is DERIVED from the pair, never spelled
    # out here. Both cases latch the same seat; the only difference is which
    # census they are handed, so the id the good census has and the control
    # census lacks IS the latched seat's, whatever the fixtures call it. A
    # literal here went stale the moment the fixture ids moved out of the real
    # SteamID64 range, and a stale literal in an `in` test reds for a reason
    # that has nothing to do with the rule under test.
    good_ids = [i for i in m.group(1).split(",") if i]
    control_ids = [i for i in cm.group(1).split(",") if i]
    assert set(control_ids) < set(good_ids), (
        "the two cases are not the same room plus one: raw=" + got +
        " pre-filtered=" + cgot)
    extra = sorted(set(good_ids) - set(control_ids))
    assert len(extra) == 1, (
        "the widening admitted %d ids, so 'the latched seat' is not "
        "identified by this pair: %s" % (len(extra), extra))
    assert len(extra[0]) == 17 and extra[0].isdigit(), (
        "the id the raw census contributed is not a Steam ID, so the census "
        "is not carrying identities: " + repr(extra[0]))


@pytest.mark.parametrize("name", [
    "a late entrant is not admitted by the widening",
    "an unreadable identity is neither admitted nor released",
    "an impostor keeps its latch and adds nothing",
    "a spectator is not a fighter in either rule",
    "an unfrozen room takes the whole resolvable snapshot",
    "an absent roster member is not evicted by the census",
    "the census is order-independent",
    "degenerate inputs are empty, not exceptions",
    "a second freeze does not re-open the assembly window",
    "a re-taken window would admit the actor case 10 refuses",
])
def test_the_roster_census_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "rostercensus")
    assert line.startswith("[rostercensus] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_a_second_freeze_cannot_re_open_the_assembly_window(harness_run):
    """The widening's discriminator is "was this actor in the room when the
    roster was taken", so WHICH INSTANT that names is part of the rule. A later
    freeze re-taking the window moves the instant forward and every actor that
    joined in between becomes admissible -- the late entrant the freeze exists
    to refuse.

    Asserted as a PAIR on the printed measurements: the refusing case must show
    the window WITHOUT the late actor and a census of two, and its control --
    the same room with a window that WAS re-taken -- must show the same actor
    admitted. Without the control, the first case would pass equally well if D
    were being excluded for some reason of its own.
    """
    refused = _named_case(harness_run,
                          "a second freeze does not re-open the assembly window",
                          "rostercensus")
    admitted = _named_case(harness_run,
                           "a re-taken window would admit the actor case 10 refuses",
                           "rostercensus")
    assert refused.startswith("[rostercensus] PASS"), refused
    assert admitted.startswith("[rostercensus] PASS"), admitted

    m = re.search(r"window=\{([^}]*)\} census=\{([^}]*)\}", refused)
    assert m, refused
    window = [x for x in m.group(1).split(",") if x]
    kept = [x for x in m.group(2).split(",") if x]
    assert window == ["1", "2"], (
        "the window moved: the second freeze re-took it as " + repr(window))
    assert len(kept) == 2, (
        "the widening admitted %d ids from a window of two seats: %s"
        % (len(kept), kept))

    m2 = re.search(r"census=\{([^}]*)\}", admitted)
    assert m2, admitted
    widened = [x for x in m2.group(1).split(",") if x]
    assert len(widened) == len(kept) + 1, (
        "the control did not admit exactly one more seat than the case it "
        "controls: %s vs %s" % (widened, kept))
    extra = [x for x in widened if x not in kept]
    assert len(extra) == 1 and len(extra[0]) == 17 and extra[0].isdigit(), (
        "the seat the two cases differ by is not an identity: " + repr(extra))


def test_a_later_freeze_cannot_move_a_key_already_taken(harness_run):
    """First write wins. A second freeze is by definition later than the
    game-over edge -- a hook that fired twice, or a freeze that drifted back
    into the reporting path -- and by then the host may have rolled the
    property into the next game. Taking the later value gives two electors of
    one physical game two keys, which is a second settlement."""
    line = _named_case(harness_run, "a later freeze cannot move a key already taken",
                       "ffareport")
    assert line.startswith("[ffareport] PASS"), line
    got = line.split(" | got=", 1)[1].strip()
    assert got.endswith("_r7"), (
        "the second freeze moved the key: " + got)
    assert "_r8" not in got, ("the rolled-over number reached the key: " + got)
    # the negative control, so "_r7" is not simply the only number this rule
    # can produce
    control = _named_case(harness_run,
                          "a seat that froze after the rollover files a different game",
                          "ffareport")
    assert control.startswith("[ffareport] PASS"), control
    assert "_r8" in control, (
        "a snapshot taken after the rollover produced no distinguishable key: "
        + control)


def test_the_pc_trade_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "pctrade" in suites, "the PcTradeRules suite did not report"
    run, fail, verdict = suites["pctrade"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[pctrade\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The count at the last commit that added cases (round 3, TC-L5): a floor
    # far below it would be a gate that cannot fail (#342).
    assert run >= 47, "the PcTradeRules suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    # the digest: fixed vectors the server's own trade_items/trade_digest produced
    "items match the server's trade_items",
    "digest matches the server's trade_digest",
    "the counterparty's view hashes the same",
    "higher actor: items match the server",
    "higher actor: digest matches the server",
    "negative controls miss the server's digest",
    "a malformed id yields no digest",
    "canon_trade",
    "canon_read",
    # discovery and the lists
    "discovery classifies the four answers and keeps state on the rest",
    "discovery gates the tab, propose and reads",
    "buckets",
    # the refetch rule (round 2, TC-L3: V8 6.4/6.6 reconcile every refusal but busy)
    "a rate limit is a server refusal: the trades and the binder are re-read",
    "the version floor's outdated is a server answer: re-read",
    "every other server refusal is re-read",
    "busy is retried once instead and transport had no answer: neither is re-read",
    "the local short-circuits never reached the server: not re-read",
    "accept confirms only on the armed row inside six seconds",
    "new ids against the last summary, never against zero",
    "offered = give of sent open proposals only",
    "time left from the server clock",
    # the busy retry's fence, consulted before the retry is sent (round 2, TC-M1)
    "busy retry: Back during the delay drops it (the round-1 scenario)",
    "busy retry: a new compose with the same terms drops it",
    "busy retry: re-picked terms on the same compose drop it",
    "busy retry: an unchanged compose is sent, and only once",
    "busy retry: an identity edge drops any retry; an action retry has no compose fence",
    "the terms key sorts each side and keeps the target and the sides apart",
    # the trades cache's ordering fence (round 2, TC-L1)
    "cache fence: a late full answer does not overwrite a newer summary (the round-1 scenario)",
    "cache fence: every landing order of four reads ends on the newest and never goes back",
    "cache fence: a newer full answer is taken, answers in order are all taken, and a clear forgets",
    # the Trades view's entry edge (round 2, TC-L2)
    "entry edge: close and reopen inside five seconds forces the read (the round-1 scenario)",
    "entry edge: a leave and return between two ticks forces the read",
    "entry edge: an entry the session was not ready for is served on the next tick",
    "entry edge: staying on the view reads on entry, then on the 30 s cadence only",
    "entry edge: the five-second gap still re-arms a hide that skipped the close signal",
    # a deferred re-read and the identity generation (round 3, TC-M2)
    "deferred re-read: the scheduling generation passes, a newer one does not",
    "deferred re-read: an identity edge before the frame drops the re-ask (the round-2 scenario)",
    "deferred re-read: with no edge the kept-out answer re-asks once and the re-ask is taken",
    # state-bearing failures take the same fence (round 3, TC-L5)
    "failure fence: behind a newer answer a stale success, 404 or 503 is kept out alike",
    "failure fence: a stale 404 behind a newer success keeps the view and the 120 s cadence (the round-2 scenario)",
    "failure fence: a stale 503 behind a newer success keeps the reads and the 120 s cadence",
    "failure fence: a genuinely newer 404 or 503 is still taken and classifies, and a newer success recovers",
    "failure fence: only a success, a 404 and a 503 trading_unavailable bear state",
    "failure fence: an answer that bears no state neither decides nor keeps out an older answer",
    "failure fence: every landing order of four mixed answers ends on the newest that bears state",
])
def test_the_pc_trade_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "pctrade")
    assert line.startswith("[pctrade] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_pc_trade_digest_vectors_are_the_servers():
    """The two expected digests in PcTradeRules.cs are recomputed here from
    the inputs the file names, by the same algorithm the server's
    player_cards.trade_items / trade_digest implement, so a constant edited to
    match a broken client cannot pass."""
    import hashlib
    import uuid
    src = (REPO / "plugin" / "PcTradeRules.cs").read_text(encoding="utf-8")

    def const(name):
        m = re.search(r'internal const string ' + name + r' = "([^"]*)";', src)
        assert m, "constant %s not found" % name
        return m.group(1)

    def items(steam, give, to, get):
        def block(party, ids):
            return party + ":" + ",".join(sorted(str(uuid.UUID(v)) for v in ids))
        first, second = sorted(((steam, give), (to, get)), key=lambda side: side[0])
        return "pctl1|" + block(*first) + "|" + block(*second)

    s1, s2 = const("VecS1"), const("VecS2")
    a, b, c, d = const("VecA"), const("VecB"), const("VecC"), const("VecD")
    i1 = items(s1, [b, a], s2, [c])
    i3 = items(s2, [d, c], s1, [b])
    assert i1 == const("VecItems1")
    assert i3 == const("VecItems3")
    assert hashlib.sha256(i1.encode("ascii")).hexdigest() == const("VecDigest1")
    assert hashlib.sha256(i3.encode("ascii")).hexdigest() == const("VecDigest3")


def _named_case(proc, name, suite="topstrip"):
    """One case line, matched on its NAME.

    Safe to match on the name here (unlike the LogScrub cases, which are
    matched on their input): every case prints its name whatever its verdict,
    so a mutation that breaks the case reds it rather than making it vanish.
    """
    hits = [l for l in proc.stdout.splitlines()
            if l.startswith("[" + suite + "] ") and (" | case=" + name + " |") in l]
    assert len(hits) == 1, "expected one %r case, found %d" % (name, len(hits))
    return hits[0]


def test_two_electors_file_one_ffa_game_under_one_key(harness_run):
    """The HIGH this suite exists for.

    The election can return two reporters, deliberately: a seat that has
    received no witness property falls back while its peers do not, because
    nobody reporting loses the sitting outright. That is only survivable if
    the server can SEE the duplicate, and the key used to carry each seat's
    own clock and its own game counter -- so the two reports collided with
    nothing and one game settled twice.

    Asserted on the printed keys, not on the verdict: a case that stopped
    comparing would still say PASS.
    """
    line = _named_case(harness_run, "two seats agree on the key", "ffareport")
    assert line.startswith("[ffareport] PASS"), line
    got = line.split(" | got=", 1)[1]
    m = re.match(r"^a=(\S+) b=(\S+)$", got.strip())
    assert m, got
    assert m.group(1) == m.group(2), "the two seats produced different keys: " + got
    assert re.search(r"_r\d+$", m.group(1)), (
        "the key lost the suffix the server parses: " + m.group(1))


def test_the_report_key_still_satisfies_the_server_contract(harness_run):
    """backend/api/main.py's _ffa_room_game_no pulls the game number out of
    this key with an anchored `_r(\\d+)$` and settles that game's bets on it.
    A key ending any other way falls back to "games_played + 1", which settles
    the wrong game's wagers on an out-of-order report -- and nothing errors."""
    line = _named_case(harness_run, "the server can recover the game number", "ffareport")
    assert line.startswith("[ffareport] PASS"), line
    assert "value=11" in line, (
        "the server's own regex no longer recovers the number the key carries: " + line)
    # And the same regex the server uses, evaluated here on the production
    # source rather than on a copy of it.
    server = (REPO / "backend" / "api" / "main.py").read_text(encoding="utf-8")
    assert r'_re.search(r"_r(\d+)$", room_id or "")' in server, (
        "the server's room-id parser moved; the client key must move with it")


@pytest.mark.parametrize("name", [
    "the key is a pure function of its inputs",
    "a rollover after the freeze cannot change the key",
    "a seat keying the rolled-over number would file a different game",
    "an absent snapshot yields no key and no eligibility",
    "mixed snapshots: the unsnapshotted seat cannot file and the others are distinguishable",
    "different games get different keys",
    "the key fits the column",
    "degenerate inputs are legal or absent, never invented",
    "election is total without witnesses",
    "witnesses are the electorate",
    "election is order-independent",
    "an empty room elects nobody",
    "an unparseable electorate still elects one seat",
    "one parseable id outranks the ordinal fallback",
    "a settled refusal is recognised, a neighbour is not",
    "409 and 403 are terminal, 503 is not",
    "a later freeze cannot move a key already taken",
    "a seat that froze after the rollover files a different game",
    "a cleared snapshot files nothing",
])
def test_the_ffa_report_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "ffareport")
    assert line.startswith("[ffareport] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_column_lays_simultaneous_surfaces_out_disjointly(harness_run):
    """The MEDIUM this suite exists for: six surfaces painting in the same
    frame used to be given the same y, because the column stored only the
    maximum bottom edge. Asserted on the case's printed MEASUREMENT, not on its
    verdict alone -- a case that stopped measuring would otherwise still say
    PASS."""
    line = _named_case(harness_run, "six claimants are disjoint")
    assert line.startswith("[topstrip] PASS"), line
    got = line.split(" | got=", 1)[1]
    ys = [float(v) for v in got.split(",")]
    assert len(ys) == 6, got
    assert ys == sorted(ys) and len(set(ys)) == 6, (
        "the claimants were not given six distinct increasing positions: " + got)
    assert ys[0] == 0.0, "the first claimant no longer starts at the top: " + got


@pytest.mark.parametrize("name", [
    "two claims stack",
    "short close does not climb back",
    "close does not undo a claim made inside the band",
    "empty open band consumes nothing",
    "painted open band advances",
    "NaN claim consumes nothing",
    "band does not survive a frame tick",
    "stale frame reads zero",
])
def test_the_column_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name)
    assert line.startswith("[topstrip] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_suite_carries_its_own_two_way_control(harness_run):
    """Every PASS above is a measurement of nothing unless the SAME corpus,
    unscrubbed, still counts residues. The suite's last case is that control
    and it prints both numbers."""
    line = [l for l in harness_run.stdout.splitlines() if "CONTROL unscrubbed=" in l]
    assert line, "the corpus control no longer runs"
    m = re.search(r"unscrubbed=(-?\d+) scrubbed=(-?\d+)", line[0])
    assert m, line[0]
    assert int(m.group(1)) > 0, "the residue counter saw nothing to remove -- it is blind"
    assert int(m.group(2)) == 0, "residues survived the scrub"
    assert line[0].startswith("[logscrub] PASS")


def _cases(proc):
    """(verdict, input, output) per printed LogScrub case.

    Matched on the case's INPUT, never on its output. The identifier cases
    exist to prove a token SURVIVES the scrub, so searching the output for that
    token is a check that cannot fail: the mutation those cases exist to catch
    is exactly the one that removes it, and a line that no longer contains it
    then reads as "no such case" rather than as a failure.
    """
    out = []
    for line in proc.stdout.splitlines():
        if not line.startswith("[logscrub] "):
            continue
        if " | in=" not in line or " | out=" not in line:
            continue
        head, rest = line.split(" | in=", 1)
        given, produced = rest.split(" | out=", 1)
        out.append((head, given, produced))
    return out


def test_the_identifier_cases_are_in_the_corpus(harness_run):
    """The shapes an over-wide word boundary used to eat. They are NEGATIVE
    cases: the scrub must leave them byte-identical.

    The one-sided ones matter as much as the surrounded ones. A case with a
    joiner on BOTH sides survives a widening of either boundary alone, so it
    cannot tell which side broke; the last four touch the name on one side
    each, so a widened LEADING boundary reds two of them and a widened TRAILING
    boundary reds the other two.
    """
    cases = _cases(harness_run)
    assert cases, "no case lines were printed -- the reader stopped measuring"
    for needle in ("cr_testuser_ready", "Landfall.testuser.Config", "map-testuser-3",
                   "testuser_ready", "testuser.log", "cr_testuser", "map-testuser"):
        hits = [c for c in cases if needle in c[1]]
        assert hits, "no case covers %r" % needle
        for head, given, produced in hits:
            assert head.startswith("[logscrub] PASS"), "%s | in=%s" % (head, given)
            assert " reps=0" in head, (
                "%r was rewritten by the bare-name pass: %s" % (needle, head))
            assert needle in produced, (
                "%r did not survive the scrub: %r" % (needle, produced))


def test_the_harness_compiles_only_the_rule_files():
    """A default compile glob would drag in the whole plugin tree, which does
    not build without Unity -- and would make this harness quietly untestable.
    """
    csproj = HARNESS.read_text(encoding="utf-8")
    assert "<EnableDefaultCompileItems>false</EnableDefaultCompileItems>" in csproj
    included = re.findall(r'<Compile Include="([^"]+)"', csproj)
    assert "Main.cs" in included
    for rule_file in ("plugin/LogScrub.cs", "plugin/TopStripBand.cs",
                      "plugin/FfaReportRules.cs", "plugin/RosterCensusRules.cs",
                      "plugin/BinderSortRules.cs", "plugin/TitleLadderRules.cs",
                      "plugin/PcTradeRules.cs",
                      "plugin/RoomRulesStrip.cs", "plugin/MusicLevels.cs",
                      "plugin/SecureRouteRules.cs", "plugin/SecureRouteText.cs",
                      "plugin/NameGlyphs.cs",
                      "plugin/SessionReportRules.cs", "plugin/ShowcaseRules.cs",
                      "plugin/DamageNumberRules.cs",
                      "plugin/KeybindRules.cs", "plugin/ServerTextRules.cs",
                      "plugin/BanRules.cs"):
        assert any(p.endswith(rule_file) for p in included), (
            "%s is not compiled into the harness" % rule_file)
    # The ladder rules' cases are the harness's own half of the partial
    # class: compiled here, and never shipped in the plugin.
    assert "TitleLadderRulesSelfTest.cs" in included
    plugin_proj = (REPO / "plugin" / "CompetitiveRounds.csproj").read_text(encoding="utf-8")
    assert "TitleLadderRulesSelfTest" not in plugin_proj
    assert not (REPO / "plugin" / "TitleLadderRulesSelfTest.cs").exists()
    # The ban lane: BanRules' cases are the harness's own half of its
    # partial class, compiled here and never shipped in the plugin.
    assert "BanRulesSelfTest.cs" in included
    assert "BanRulesSelfTest" not in plugin_proj
    assert not (REPO / "plugin" / "BanRulesSelfTest.cs").exists()
    # Item 13: the settings model's cases are the harness's own file; the plugin
    # compiles the model and never it. Its I18n stand-in is the board-row-27
    # I18nHarnessStub.cs, asserted below (merge pass 3: one stand-in, not two).
    assert any(p.endswith("plugin/SettingsModel.cs") for p in included)
    for harness_only in ("SettingsModelSelfTest.cs",):
        assert harness_only in included
        assert harness_only.split(".")[0] not in plugin_proj
        assert not (REPO / "plugin" / harness_only).exists()
    # Board row 27: the secure-route cases and the I18n stand-in are the
    # harness's own; the shipped catalogues compile here so the L cases read
    # them, and neither harness file may exist under plugin/.
    assert any(p.endswith("plugin/I18nCatalogues.cs") for p in included)
    for harness_only in ("SecureRouteRulesSelfTest.cs", "I18nHarnessStub.cs"):
        assert harness_only in included, "%s is not compiled into the harness" % harness_only
        assert harness_only.replace(".cs", "") not in plugin_proj
        assert not (REPO / "plugin" / harness_only).exists()
    # Board row 30a: the session report's envelope fixtures, likewise.
    assert "SessionReportRulesSelfTest.cs" in included
    assert "SessionReportRulesSelfTest" not in plugin_proj
    assert not (REPO / "plugin" / "SessionReportRulesSelfTest.cs").exists()


@pytest.mark.parametrize("name", [
    "builds: pages pack as many games as fit and a tall one alone",
    "builds (control): no cap - thirty short games share one page when they fit",
    "builds: chips wrap in pick order and a wide chip takes its own row",
])
def test_the_builds_pages_pack_and_flow_by_the_rules(harness_run, name):
    """Board row 30c: SessionReportRules.PackPages / FlowChips, executed; the
    view measures the blocks and chips and draws where these rules put them."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


@pytest.mark.parametrize("name", [
    "derive: 1v1 first bloods from the first point of each game",
    "derive: 1v1 longest point streak",
    "derive: 1v1 biggest comeback counts games won only",
    "derive: 1v1 seconds in the lead (rounds)",
    "derive: 1v1 lead changes over the set",
    "derive: every game's rounds race ends on its recorded rounds",
    "derive: points won and lost (1v1)",
    "derive: set shortest, longest, average and total time",
    "derive: the final score counts games won",
    "derive: damage per game in game order",
    "derive: 1v1 kills per game are the other fighter's recorded deaths",
    "derive: hit and block rate per game",
    "derive: cards picked count every pick of the player",
    "derive: gold and XP this set are the server's totals",
    "derive: per-game gold and XP in game order",
    "derive (control): without the totals the legacy gold shows and XP is omitted",
    "derive (control): a stream that skips a point is not replayed",
    "derive: 2v2 points lost are the other side's points",
    "derive: a 2v2 series captured before its point streams has no first blood, streak, comeback or lead",
    "derive: an FFA player's games count only the games they played",
    "derive: FFA has no points lost and its games are won by the top score",
])
def test_the_session_report_derives_every_totals_number(harness_run, name):
    """Board row 30d: SessionReportRules.Derive / Replay1v1, executed against
    the envelopes the server tests produced; the model and view only format
    and draw these numbers."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


@pytest.mark.parametrize("name", [
    "race: 1v1, 2v2 and 1v2 play to 5 rounds, FFA to its lobby's recorded target, unknown when none is recorded",
    "race: an FFA game with no recorded target draws no race to a guessed number and is counted unknown",
    "race (control): a recorded target is the axis even above the scores",
    "race: a 1v1 value of rounds*2+points plots its rounds, FFA floors its half points",
    "race: 2v2 and 1v2 streams race as 1v1's (ask 9: the recorder's rounds*2+points pairs)",
    "race: every 1v1 game's rounds line ends on its recorded rounds",
])
def test_the_race_axis_is_the_modes_win_target(harness_run, name):
    """Board row 30e: SessionReportRules.WinTarget / RaceDivisor /
    RoundsSeries, executed - the race panel plots rounds won against the
    rounds the mode is played to."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line

@pytest.mark.parametrize("name", [
    "sides: a 1v1 is two sides of one, 2v2 two teams of two, 1v2 the solo and the duo, FFA one side per player",
    "sides: an FFA of two is not two-sided; 1v1, 2v2 and 1v2 are",
    "sides: the roster-to-side map",
    "sides: a side's stream is its first member's that has one",
    "sides: a 2v2 game's pair of scores names each side's first playing member",
    "sides: a 2v2 replays its point events - first blood, streaks, lead and comeback per side, shared by teammates",
    "sides: 2v2 kills and deaths per player come from the totals",
    "sides: 2v2 wins, points won and lost per side",
    "sides: the winner of a game is the higher side, the unique top scorer in FFA, nobody on a tie",
    "sides: the 2v2 rounds race ends on each side's recorded rounds",
    "sides: a 1v2 solo's kills are the duo's deaths; a duo member's are not derivable",
    "sides: a 1v2 solo's set kills add the recorded and the derived games",
    "rolling: the one-pass window equals the per-sample definition for rates and ratios",
    "rolling: the window follows a decimated stride (five median gaps) and never shrinks below the minimum",
    "rolling: the median gap is the stream's stride; a gap past 1.5 strides is a skipped sample",
    "colour: the eight validated slots are fixed points of the band snap",
    "colour: the old pastel keeps its hue and is pulled into the band (lightness and chroma)",
    "colour: white has no hue to keep - it becomes the band's lightest grey",
    "colour: hex parses with or without '#', short form and alpha, and round-trips",
    "colour: the stat tint has thirteen steps, ink in the middle, lightness falling to both poles",
    "colour: a stat's step is its distance from the average towards the discovered extreme; a small spread stays near ink; one value is ink",
])
def test_the_report_reads_sides_rolls_once_and_snaps_its_colours(harness_run, name):
    """Ask 9 stage C: SessionReportRules.Sides / SideScores / ReplayTwoSided /
    Winner (one data model for every mode), the one-pass Rolling / RollingRatio
    with the stride-following window, and the Unity-free colour maths (SnapTint,
    the stat tint, StatScale) - all executed by the client harness."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


@pytest.mark.parametrize("name", [
    "presence: a fluid lobby's game lists only who played it, best first (Delta joins in game 2)",
    "presence (control): the union roster names two players game 1 does not have",
    "presence: a side's score is its first playing seat's key; a side with no key has none",
    "presence: a two-sided score line needs a key on each side",
])
def test_a_game_names_only_the_players_who_played_it(harness_run, name):
    """Round 2 M1: SessionReportRules.Standings / SideScoreOf / SideScores,
    executed - a fluid FFA lobby's game omits the players who sat it out and
    a missing score key is never read as a score."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


@pytest.mark.parametrize("name", [
    "broadcast: a stream that dies during the report fetch defers success, failure and timeout alike",
    "broadcast (control): a live stream plays the report or the screens; the dev entry plays down; a probe that throws defers",
])
def test_every_door_into_playback_asks_the_stream_then(harness_run, name):
    """Round 2 M3: SessionReportRules.PlaybackMayStart / PlaybackAfterFetch,
    executed with a fake stream that goes down during the report fetch."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


@pytest.mark.parametrize("name", [
    "broadcast: the watched-set lever refuses production and every non-local api",
    "broadcast (control): a local test api is allowed",
])
def test_the_watched_set_lever_runs_only_against_a_local_api(harness_run, name):
    """Round 2 M4: SessionReportRules.DevLeverApiAllowed, executed - the
    TestWatchedSet lever refuses the public host and the LAN production
    addresses, and runs against a local test api only."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


@pytest.mark.parametrize("name", [
    "broadcast: a status answer replaces the target as its granted tuple, mode and roster together",
    "broadcast: a status roster without a mode the broadcaster plays is never adopted under the old mode",
    "broadcast: a 1v1 status answer names exactly two distinct players",
])
def test_the_broadcaster_retargets_only_to_a_granted_tuple(harness_run, name):
    """Round 4 LOW 2: SessionReportRules.StatusTarget, executed - a
    report-status answer (the account's watch grant, the only tuple the
    report read accepts) replaces the broadcaster's target whole or not at
    all; test_session_report.py pins that ApplyStatus changes the target only
    through it."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


@pytest.mark.parametrize("name", [
    "provenance: a 1v2 set with no damage reads 'not recorded for this set' - its same-mode pair carries damage",
    "provenance (control): a metric no set of the mode can carry reads 'not supported for this mode'",
    "provenance: every metric a captured set records is one its mode carries",
    "provenance: a 2v2 set with no scores reads 'not recorded for this set' - its same-mode pair carries scores",
    "provenance: a 1v2 set with no scores reads 'not recorded for this set' - its same-mode pair carries scores",
])
def test_an_empty_chart_names_the_set_or_the_mode(harness_run, name):
    """Round 2 L1: SessionReportRules.ModeCarries / MissingReason, executed
    with a same-mode 1v2 pair (one with its damage stream, one without) and
    every captured fixture's recorded metrics; round 3 L1: the same-mode
    2v2 and 1v2 pairs for the score race (every game's scores emptied)."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


# -- board row 31: the idle showcase's rotation -------------------------------

def test_the_showcase_suite_ran_every_case_and_none_failed(harness_run):
    """Board row 31: ShowcaseRules, executed - the idle showcase walks every
    Compare metric in the tab's own order with one dwell each and leaves the
    rest of its rotation as it was."""
    suites = _suites(harness_run)
    assert "showcase" in suites, "the ShowcaseRules suite did not report"
    run, fail, verdict = suites["showcase"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[showcase\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # 5 cases on the commit that added the suite; the floor is that count
    # (#342). Raise it when cases are added.
    assert run >= 5, "the ShowcaseRules suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    "showcase: every metric is one Compare view, in list order, one dwell each",
    "showcase: Home, the two profiles, 2v2 and FFA keep their places and dwells",
    "showcase: the metric dwell defaults to 15 s and is held to 3-300 s",
    "showcase: one rotation shows all 34 metrics in order and logs each once",
    "showcase (control): with fewer than 2 candidates the metric walk is skipped, as before",
])
def test_the_showcase_walk_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "showcase")
    assert line.startswith("[showcase] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


@pytest.mark.parametrize("name", [
    "broadcast: the page dwell defaults to 12 s and is held to 3-300 s",
    "broadcast: the walk shows every page once, in order, then ends",
    "broadcast: the anchor is the newest in-window game and its viewer played it",
    "broadcast (control): no anchor when nobody of the roster played the newest game",
])
def test_the_broadcaster_pages_through_the_report(harness_run, name):
    """Board row 30g: SessionReportRules.BroadcastPageDwell / BroadcastNextPage
    / NewestAnchor, executed - the broadcaster's dwell per page, its walk over
    every page and the game (and player) the watched set's report is asked
    for."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- v1.41.0 item 22: the standing room-rules strip's line ----------------------

def test_the_room_rules_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "roomrules" in suites, "the RoomRulesStrip suite did not report"
    run, fail, verdict = suites["roomrules"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[roomrules\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The suite ran 12 cases on the commit that added it (#342: a floor far
    # below the real count is a gate that cannot fail).
    assert run >= 12, "the RoomRulesStrip suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    "default rules paint nothing",
    "same cards alone names same cards",
    "a fell-back dealer alone says same cards is off",
    "friendly fire off alone names friendly fire",
    "friendly fire off with same cards names both",
    "friendly fire off with a fell-back dealer names both",
    "every non-default pair has its own line",
    "friendly fire is named exactly when it is off",
    "the cfg key off hides every line",
    "the cfg key on paints every line but None",
    "only the fell-back lines are amber",
    "the same-cards-only chooser says nothing for a friendly-fire-off room (control)",
])
def test_the_room_rules_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "roomrules")
    assert line.startswith("[roomrules] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- v1.41.0 item 23: the custom-music ceiling and fade envelopes ----------------

def test_the_music_levels_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "musiclevels" in suites, "the MusicLevels suite did not report"
    run, fail, verdict = suites["musiclevels"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[musiclevels\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The suite ran 18 cases on the commit that added it, 26 once the
    # measured levels and the volume migration joined, and 43 once round 2's
    # per-clip gains and first-track fade decision joined (#342).
    assert run >= 43, "the MusicLevels suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    "the slider's 100 maps to at most half of the old output",
    "every stored percent is scaled by the same factor",
    "the slider never gets quieter as it rises",
    "the slider clamps outside 0..100",
    "the pre-1.41 slider is louder than half at 100 (control)",
    "the default plays at the soundtrack's level, within 1 dB",
    "the slider's 100 is at most 6.5 dB over the soundtrack",
    "the default sits below the ceiling",
    "the pre-1.41 default sat over 30 dB above the soundtrack (control)",
    "a stored 100 becomes the default once",
    "a stored 100 stays once the migration has run",
    "the migration never changes any other value",
    "a migration that resets every value fails the leave-alone check (control)",
    "the short fade starts at zero gain (60fps)",
    "the short fade reaches full gain at 0.6 s, not before (60fps)",
    "the long fade starts at zero gain (60fps)",
    "the long fade reaches full gain at 2.5 s, not before (60fps)",
    "the short fade starts at zero gain (10fps)",
    "the short fade reaches full gain at 0.6 s, not before (10fps)",
    "the long fade starts at zero gain (10fps)",
    "the long fade reaches full gain at 2.5 s, not before (10fps)",
    "the long fade is perceptual: a quarter gain at half time",
    "at 0.6 s the long fade is still under a tenth of full gain",
    "a one-second hitch counts as a tenth of a second",
    "a zero or negative frame does not advance the fade",
    "the short envelope reaches full gain well before 2.5 s (control)",
    # round 2, M1: the per-clip gains
    "every catalog clip's gain brings it to the one target",
    "the full tracks' post-gain RMS spread is at most 3.0 dB",
    "the previews' post-gain RMS spread is at most 3.0 dB",
    "one global gain leaves the full tracks over 3 dB apart (control)",
    "the default percent plays a custom clip within 1 dB of the calibration point",
    "no clip peaks at or above 0 dBFS at the slider's 100 after its gain",
    "a target 4 dB higher would peak over full scale at 100 (control)",
    "every table clip is found and an unknown clip reads false at gain 1",
    # round 2, M2: the first-track fade decision
    "an audible vanilla menu arms the short fade and names the game's music",
    "later starts after an audible menu stay short",
    "a silent menu arms the long fade exactly once",
    "the mod's own audible menu music arms the short fade",
    "a muted game music volume makes the vanilla menu silent",
    "a start while still in the menu never consumes the decision",
    "the latest menu sample decides",
    "returning to the menu clears a stale decision",
    "the round-1 rule arms long after the default vanilla menu (control)",
])
def test_the_music_levels_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "musiclevels")
    assert line.startswith("[musiclevels] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- report 3 (2026-09-30): the one name sanitiser of the list panels ----------

def test_the_name_glyphs_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "nameglyphs" in suites, "the NameGlyphs suite did not report"
    run, fail, verdict = suites["nameglyphs"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[nameglyphs\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # 16 cases on the commit that added it (#342).
    assert run >= 16, "the NameGlyphs suite shrank to %d cases" % run


@pytest.mark.parametrize("name", [
    "U+13171 (Egyptian hieroglyph, supplementary plane) becomes the fallback",
    "a supplementary-plane emoji (U+1F600) becomes the fallback",
    "a supplementary-plane letter the chain carries is kept whole",
    "a basic-plane glyph the chain lacks (U+25EF) becomes the fallback",
    "accented Latin and Cyrillic the chain carries are kept",
    "a pair cut by a truncation (lone high surrogate) becomes the fallback",
    "a lone low surrogate becomes the fallback",
    "controls and the line separators flatten to a space",
    "a rich-text opener cannot open a tag",
    "the glyph pass alone leaves tag characters to its caller",
    "an ASCII name is returned unchanged",
    "null and empty become empty",
    "a throwing font answer counts as not renderable",
    "the fallback is visible ASCII and not a thin letter",
    "never longer, and every code point left renders",
    "the raw name keeps the unrenderable code points (control)",
])
def test_the_name_glyphs_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "nameglyphs")
    assert line.startswith("[nameglyphs] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


DMGNUM_CASES = ["A%d" % i for i in range(1, 20)]


def test_the_damage_numbers_suite_ran_every_case_and_none_failed(harness_run):
    """Item 21: DamageNumberRules, executed. Every case is one line carrying
    its claim, its mutant (which must red) and its control (green)."""
    suites = _suites(harness_run)
    assert "dmgnumbers" in suites, "the DamageNumberRules suite did not report"
    run, fail, verdict = suites["dmgnumbers"]
    assert (run, fail, verdict) == (19, 0, "PASS"), harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[dmgnumbers\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))


@pytest.mark.parametrize("case_id", DMGNUM_CASES)
def test_the_damage_numbers_guarantees_each_have_a_case(harness_run, case_id):
    hits = [l for l in harness_run.stdout.splitlines()
            if l.startswith("[dmgnumbers] ") and (" " + case_id + " ") in l]
    assert len(hits) == 1, "expected one %s case, found %d" % (case_id, len(hits))
    line = hits[0]
    assert line.startswith("[dmgnumbers] PASS " + case_id + " "), line
    assert "| claim=green mutation=red control=green |" in line, line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# Item 19 (two default avatars by queue kind): design section 5.1's T1-T19,
# each a claim plus a mutation that must red and a control that must stay
# green, all run against plugin/AvatarDefaultRules.cs itself (the harness
# compiles that file, not a copy). T4 is split into T4a/T4b so each half has
# its own mutant. 20 ids x 3 lines + the T13 precondition line = 61; item 19
# fix pass 1 adds one id per Codex build-round-1 finding it executes (H6a-c,
# H8, BRH1, H9, M3, BRM3, BRM4, H3, M8): 31 ids x 3 + 1 = 94. Fix pass 2 adds
# H3async (the asynchronous cache model) and H9c, H9s, M3t (the three missing
# character-data exits): 35 ids x 3 + 1 = 106. Fix pass 3 adds H3remote,
# H3hold, H3owed (the popup's remote arm and its carrier ledger), H9t, H9r,
# M3x (a debt cleared only on a committed read-back) and M8x (the line on
# every exit): 42 ids x 3 + 1 = 127.
_AVATAR_IDS = ["T1", "T2", "T3", "T4a", "T4b", "T5", "T6", "T7", "T8", "T9",
               "T10", "T11", "T12", "T13", "T14", "T15", "T16", "T17", "T18", "T19",
               "H6a", "H6b", "H6c", "H8", "BRH1", "H9", "M3", "BRM3", "BRM4", "H3", "M8",
               "H3async", "H9c", "H9s", "M3t",
               "H3remote", "H3hold", "H3owed", "H9t", "H9r", "M3x", "M8x"]


def test_the_avatar_defaults_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "avatardefaults" in suites, "the AvatarDefaults suite did not report"
    run, fail, verdict = suites["avatardefaults"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[avatardefaults\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # 61 cases on the commit that added it, 94 after item 19 fix pass 1, 106
    # after fix pass 2, 127 after fix pass 3 (#342).
    assert run >= 127, "the AvatarDefaults suite shrank to %d cases" % run


@pytest.mark.parametrize("cid", _AVATAR_IDS)
def test_each_avatar_claim_has_its_mutation_and_its_control(harness_run, cid):
    lines = [l for l in harness_run.stdout.splitlines()
             if l.startswith("[avatardefaults] ") and (" | case=" + cid + " ") in l]
    kinds = sorted("mutation" if " mutation reds |" in l else
                   "control" if " control stays green |" in l else "claim"
                   for l in lines if "precondition" not in l and "gate-less control" not in l)
    assert kinds == ["claim", "control", "mutation"], (cid, lines)
    for l in lines:
        assert l.startswith("[avatardefaults] PASS"), l
        assert " | got=" in l and not l.rstrip().endswith("| got="), (
            "the case printed no measurement: " + l)


# -- ask 5, turn 2: the numbers on the game's own preset grid, the choices under it
# and the main menu's rows (suite avatargrid) ----------------------------------
#
# the ask of 25 Nov: the separate avatar page went; AvatarGridRules.cs gives
# the tile's number and the choice's number by one function, the step of a
# choice, the write gate and the number's plate; MainMenuRowRules.cs finds the
# QUIT row and reads the press lever's grammar. AvatarGridRulesSelfTest.cs
# executes them. Every case prints its measurement, so a wrong number, step or
# row is red by its value.
_GRID_CASES = [
    "number: the eight tiles read 1 to 8, the first slot 1, and the tile's digit is the choice's number",
    "number: no slot (-1) has no number and no digit",
    "step: from none a click steps 1 to 8, then none, then 1 again",
    "step: a slot that is not allowed is never offered: from none 1, 3, 6, then none, then 1",
    "step: a current slot that is no longer allowed steps on from where it stands",
    "step: with no allowed slot the answer is none",
    "gate: a choice is written only in a confirmed menu state with no restoration owed; a room, an unreadable room state or a held home face refuses",
    "digit: above or below, the digit never meets its tile or the ring around it, centred on the tile, at least its font tall, at every tile size",
    "digit: a digit on the tile (look 2's plate) or inside the ring is refused",
    "digit: the digit's font is the choice lines' font, 16 % of the tile, held between 18 and 40",
    "block: at look 2's room the three rows and the line end at least 4 px above the first row, the rows between their least and their nominal height",
    "block: look 2's block (rows at the nominal height) does not fit that room: the overlap seen",
    "block: a large room or no measured room keeps the nominal rows; a tight room never goes under the least",
    "block: the 4 px stay clear: a block that reaches the first row's top, or comes nearer than 4 px, does not fit",
    "block: at look 4's room (92 units) the three rows and the answer line FIT, at least 4 px clear at 1920 x 1080 and at 2560 x 1440",
    "block: look 4's own block (rows 22 units) is 91 of the room's 92 and does not fit: the 1 px seen",
    "block: the block's top stands under the rings, and under the digits by their height when they stand below",
    "red: only the chosen vanilla tile that is not usable is red: none chosen on eight empty presets is no red tile, an unusable choice its own tile, a usable one none",
    "red: the line's tiles are exactly the tiles the ring painter paints red, for every choice",
    "red: no red tile and no answer, no line; an answer goes before the red line",
    "refusal: at none with no preset to take, each preset line refuses with its own reason; with one to take, from a stale slot, or stepping on to none, nothing is refused",
    "refusal: the write gate's refusals carry their reason (room, unreadable, a restoration owed) and agree with WriteAllowed in every state",
    "refusal: an answer stands for its seconds and no longer",
    "menu: the template is QUIT in every order of the rows while the mod's own row and a choice row carry QuitButton too",
    "menu: the anchor is never the template, whatever its name, in both orders",
    "menu: the mod's row and a choice row are never the QUIT row, each in both orders, without any anchor",
    "menu: without QUIT there is no template, the mod's rows carrying QuitButton and the text QUIT",
    "menu: the component decides before the text, and the text fallback never takes a row of the mod's",
    "menu: a QUIT row of another container is not the template",
    "lever: menu: names a main-menu row, everything else a button as before, the nonce dropped",
    # CLIENT-FOLD-4-FIX1 F2 and F10 f: when a clone of a game row is shown; make the mod's row or keep it
    "clone: a whole clone is shown on a later frame, never in the frame it was made in",
    "clone: while an inherited QuitButton or GoBack reads live the clone is not shown, however late",
    "clone: a clone whose making failed at a step is never shown",
    "row: a held row is kept, a standing row of the mod is adopted, and a row is made only when none stands",
    "row: after the host respawn's reset with the row standing, the ticks adopt it and then keep it; none makes a row",
]


def test_the_avatar_grid_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "avatargrid" in suites, "the AvatarGridRules suite did not report"
    assert "avatarpicker" not in suites, "the removed page's suite still reports"
    run, fail, verdict = suites["avatargrid"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[avatargrid\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    assert run == len(_GRID_CASES), (
        "the suite has %d cases, this pin names %d" % (run, len(_GRID_CASES)))


@pytest.mark.parametrize("name", _GRID_CASES)
def test_each_avatar_grid_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "avatargrid")
    assert line.startswith("[avatargrid] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- fold fix 1 (F5): which click handlers act under a surface (suite inputsurface)
#
# InputSurfaceRules.cs decides it for the press, the release and the Submit;
# InputSurfaceRulesSelfTest.cs executes it, every case printing what it saw.
_SURFACE_CASES = [
    "free: without the block every handler acts, whatever stands open, marked or not",
    "blocked: with no surface open a marked handler acts and an unmarked one does not",
    "blocked: under the open surface a handler acts without any mark, on the page only a marked one",
    "blocked: with two surfaces open only the top one's handlers act, a marked one under the lower does not",
    "suspended: under a modal without a backdrop nobody acts, under the top surface or not, marked or not",
    "blocked: a handler under two roots acts when the top one is one of them",
    "order: the one shown last is the top, and when it is gone the one before it is the top again",
    "order: one gone from the middle leaves the top, one shown again moves to the top and stands once, an unknown one changes nothing",
]


def test_the_input_surface_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "inputsurface" in suites, "the InputSurfaceRules suite did not report"
    run, fail, verdict = suites["inputsurface"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    assert run == len(_SURFACE_CASES), "the suite has %d cases, this pin names %d" % (run, len(_SURFACE_CASES))


@pytest.mark.parametrize("name", _SURFACE_CASES)
def test_each_input_surface_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "inputsurface")
    assert line.startswith("[inputsurface] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- fold fix 1 (F7): a one-line text that is too wide (suite textfit) --------

_FIT_CASES = [
    "cut: a text that measures exactly the width is whole",
    "cut: a wider text keeps its beginning and ends in three ASCII dots, at or under the width",
    "cut: the beginning is the longest that fits with the dots",
    "cut: what is measured decides, not the number of characters",
    "cut: never half a surrogate pair",
    "cut: a measure that is not available cuts nothing",
    "cut: no room leaves the dots alone, no text stays empty",
    # shop fix 9 (rules 5 and 16): a text in a box of several lines, fitted once
    "mutant fit-counts-tags: markup counted as characters reds the gradient claim",
    "mutant fit-no-lines: a blind fit that counts no lines reds the short-lines claim",
    "mutant fit-half-tag: a cut through a tag, or a tag left open, reds the whole-markup claim",
    "mutant fit-half-pair: a cut through a surrogate pair reds the pair claim",
    "mutant fit-dots-over: dots added after the fit red the within-the-box claim",
    "mutant fit-twice: a name cut to its budget before it is measured reds the one-fit claim",
    "mutant fit-one-size: an estimate at the label's own size reds the large-style claim",
    "mutant runs-of-units: a colour run for each half of a pair reds the whole-runs claim",
    "fit: a label that cannot be measured is asked once for a text",
    "fit: 52 and 140 visible characters are whole, 53 and 141 are cut, measured or not, and a larger line cuts earlier",
]


def test_the_text_fit_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "textfit" in suites, "the TextFitRules suite did not report"
    run, fail, verdict = suites["textfit"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    assert run == len(_FIT_CASES), "the suite has %d cases, this pin names %d" % (run, len(_FIT_CASES))


@pytest.mark.parametrize("name", _FIT_CASES)
def test_each_text_fit_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "textfit")
    assert line.startswith("[textfit] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- server text: refusals read structurally, the FFA series labels ----------

def test_the_server_text_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "servertext" in suites, "the ServerTextRules suite did not report"
    run, fail, verdict = suites["servertext"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[servertext\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # 60 cases: 41 measured on seat-3 at 85a77442 with the bets cases E1-E4
    # (#342), the round-4 validator (V1-V7) and anchoring (T1-T4) cases, and
    # the round-5 V2u, V2d and V7b.
    assert run >= 60, "the ServerTextRules suite shrank to %d cases" % run


@pytest.mark.parametrize("cid", ["A8 only a 503 whose error is maintenance raises the maintenance state",
                                 "note status: the answer's own status, else the measured one",
                                 # FIX 1B R1: the list state's hand-over of a replaced read's callback
                                 "lists: a press whose read a newer read replaced is called once, at the newest answer, over its rows; a Clear drops it"])
def test_fix1_l3_l4_the_status_cases_ran_and_passed(harness_run, cid):
    """CLIENT-FOLD-6 FIX 1: L4 (ServerTextRules.IsMaintenance) and L3 (BanRules.NoteStatus)."""
    hits = [l for l in harness_run.stdout.splitlines() if (" | case=" + cid) in l]
    assert len(hits) == 1, "expected one %r case, found %d" % (cid, len(hits))
    assert " PASS | " in hits[0], hits[0]


@pytest.mark.parametrize("cid", ["B1n", "B2n", "B3n", "B7n", "V1n", "T1n"])
def test_each_server_text_negative_control_shows_the_old_rule_said_yes(harness_run, cid):
    hits = [l for l in harness_run.stdout.splitlines()
            if l.startswith("[servertext] ") and (" | case=" + cid + " negative control: ") in l]
    assert len(hits) == 1, "expected one %r control, found %d" % (cid, len(hits))
    assert hits[0].startswith("[servertext] PASS"), hits[0]


def test_the_server_text_cases_are_never_shipped():
    included = re.findall(r'<Compile Include="([^"]+)"', HARNESS.read_text(encoding="utf-8"))
    assert "ServerTextRulesSelfTest.cs" in included
    assert not (REPO / "plugin" / "ServerTextRulesSelfTest.cs").exists()
    rules = (REPO / "plugin" / "ServerTextRules.cs").read_text(encoding="utf-8")
    usings = re.findall(r"^using ([\w.]+);", rules, re.M)
    assert usings and all(u == "System" or u.startswith("System.") for u in usings), usings
    for ref in ("NativeUI.", "Plugin.", "ApiClient.", "CompetitiveUI."):
        assert ref not in rules, ref


# The R4 reader: JsonValid runs over the whole body before Members, and no
# template rule is anchored with ^ or $ (which also match before a final LF).
def _member_span(src, sig):
    a = src.index(sig)
    b = src.index("\n        }\n", a)
    return src[a:b]


def test_the_server_text_reader_validates_the_whole_body_before_any_member():
    rules = (REPO / "plugin" / "ServerTextRules.cs").read_text(encoding="utf-8").replace("\r\n", "\n")
    read = _member_span(rules, "internal static Refusal Read(string resp)")
    assert read.count("JsonValid(body)") == 1, read
    assert read.index("if (!JsonValid(body)) return r;") < read.index("Members(body, out top)")
    valid = _member_span(rules, "internal static bool JsonValid(string s)")
    assert "return Ws(s, i) == s.Length;" in valid


def _anchor_problems(tpl):
    out = []
    if 'new StringBuilder("\\\\A")' not in tpl or 'sb.Append("\\\\z")' not in tpl:
        out.append("not anchored with \\A and \\z")
    if "m.Index != 0 || m.Length != d.Length" not in tpl:
        out.append("the whole-detail check is gone")
    if "Append('$')" in tpl or 'StringBuilder("^")' in tpl or "Multiline" in tpl:
        out.append("^, $ or Multiline")
    return out


def test_no_server_text_rule_is_anchored_with_caret_dollar_or_multiline():
    rules = (REPO / "plugin" / "ServerTextRules.cs").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "Multiline" not in rules
    # The only regex in the file is the template matcher (Escape for its
    # literal parts, Match for the whole detail); a new one is reviewed here.
    assert len(re.findall(r"\bRegex\.", rules)) == 2, re.findall(r"\bRegex\.\w+", rules)
    tpl = _member_span(rules, "private static bool RefusalTemplate(")
    assert _anchor_problems(tpl) == [], tpl
    # Controls: the round-3 forms are refused.
    r3 = tpl.replace('"\\\\A"', '"^"').replace('sb.Append("\\\\z")', "sb.Append('$')")
    assert "^, $ or Multiline" in _anchor_problems(r3)
    assert _anchor_problems(tpl.replace("m.Index != 0 || m.Length != d.Length", "false"))


def test_the_harness_template_table_is_every_template_rule_in_the_source():
    rules = (REPO / "plugin" / "ServerTextRules.cs").read_text(encoding="utf-8")
    calls = re.findall(r'if \(status == (\d{3}) && RefusalTemplate\(d, ("(?:[^"\\]|\\.)*"), (true|false), out a\)\)', rules)
    st = (HARNESS.parent / "ServerTextRulesSelfTest.cs").read_text(encoding="utf-8")
    table = re.findall(r'^\s+"(\d{3})\|([NT])\|" \+ ("(?:[^"\\]|\\.)*"),\s*$', st, re.M)
    assert len(calls) == 22, len(calls)
    assert [(s, "T" if t == "true" else "N", l) for s, l, t in calls] == [(s, k, l) for s, k, l in table]


# -- verified reads: the client half (requirements 30-35) --------------------

def test_the_read_gate_suite_ran_every_case_and_none_failed(harness_run):
    """Verified reads: ReadGateRules, executed - the hold, the one OPEN/gated
    signal, the refusal retries and the mode advert."""
    suites = _suites(harness_run)
    assert "readgate" in suites, "the ReadGateRules suite did not report"
    run, fail, verdict = suites["readgate"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[readgate\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # 38 cases on the commit that added the suite; 41 after merged hold 3
    # (latched_before_any_advert: log, off and its control). The floor is
    # that count (#342). Raise it when cases are added.
    assert run >= 41, "the ReadGateRules suite shrank to %d cases" % run


# -- the ban lane (ask 2026-11-13): BanRules, executed ------------------------

def test_the_ban_suite_ran_every_case_and_none_failed(harness_run):
    """The ban lane's pure rules: the countdown and its formatter, the
    parsers, the sign-in refusal, the answer classifiers, the allow-list,
    the lock's ticket and poll schedule, the shown end, the shared
    /mod/check book, the room sweep's stay, free moment and plan, the
    length step and the appeal texts."""
    suites = _suites(harness_run)
    assert "ban" in suites, "the BanRules suite did not report"
    run, fail, verdict = suites["ban"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[ban\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    # The count on the last commit that added cases (#342). Raise it when
    # cases are added.
    assert run >= BAN_SUITE_FLOOR, "the BanRules suite shrank to %d cases" % run


# 288 cases on the commit that raised it last (the suite began at 138), by
# section, controls included: allow 36, free 21, sweep 19, book 17, lock 15,
# format 12, notice 12, end key 10, banme 9, opponent 8, custom 7, end 7, keep 7,
# mint 7, modcheck 7, stay 7, signin 6, signin answer 6, appeal 5, countdown 5,
# defer 5, kind 5, recorded 5, refusal 5, chunk key 4, cr_tgid 4, draft 4,
# fragment 4, offer 4, token 4, bansession 3, chunk 3, logpath 3, owncheck 3,
# retryafter 3, length 2, ruled 2, late 1, lengthtext 1.
# 299 since the one-year cap (client fold 2): cap 11 added.
# 487 since the Bans page (ask 2026-11-24): the sections list, row, height,
# copy, details, name, links, picker, change, contract and catalogue added
# (BanListRulesSelfTest.cs); the chunk and chunk key cases left with the chunk
# reader, whose answers the list cases hold.
# 528 since the Bans page's turn 2: the kept editors, the fields' caps, the
# server's word, the credit on the Banned tab, the banned player's line per
# language, the lock's answer to the deletion address, the latest end, the
# time's edges and the length confirm in the admin's language added; the five
# V2 height cases became the exact numbers.
# 520 since the Bans page's turn 3 (Q2, ruled 2026-11-24T22:01:21Z): 8 cases
# left with the two helpers no product code called. RowHeight: the row's
# height at the two screens (2); the X5 case keeps its wrap half under a new
# name. DeletionLineLines: the banned player's line per language (5) and its
# control (1), with the Settings row's ban line (ruling 23:00:01Z, PART A).
# 521 since the look's part B (ruling 2026-11-25T00:07:48Z): L2's case, the
# picker's row of the longest name with its id. 523: L3's two, the heading's
# count and the list's read line. 524: M9 (CLIENT-FOLD-4-FIX2), a known region
# with no day as the catalogue's whole template.
BAN_SUITE_FLOOR = 525   # FIX 1 L3: + the note status case


@pytest.mark.parametrize("name", [
    # the formatter's boundaries: 0, 59 s, 1 h, 1 day, no end time
    "format: 0 s reads 0m",
    "format: 59 s reads 59s",
    "format: 1 h reads 1h 0m",
    "format: 1 day reads 1d 0h 0m",
    "format: no end time reads end not reported (every ban ends)",
    # the countdown is the answer less the real time held
    "countdown: 60.5 s held takes 60 s off",
    "countdown: a clock behind the answer takes nothing off",
    # each parser with its keys present, null and absent
    "modcheck: keys present",
    "modcheck: keys null",
    "modcheck: banned absent is not banned",
    "banme: keys present",
    "banme: keys null is a permanent ban",
    "banme: keys absent",
    "bansession: keys present",
    "bansession: a null token is no session",
    "bansession: keys absent is no session",
    "end key: modcheck absent",
    "end key: banme null",
    # the Bans page (ask 2026-11-24): V1 today's server, V2 no name and nothing
    # cut, V3 the copy, V4 the refused save and the second click, ADD1's name
    "list: today's server leaves every new key unknown",
    "list: every new key null is unknown",
    "list: every new key present is read",
    "list: a text that looks like a key starts no row and no value",
    "list: seconds_left absent (an older server) is not known",
    "V1 row: today's server gives a whole true row",
    "V1 row: the place and details parts of today's server hold no digit",
    "V1 row: regions null beside an empty region is not recorded",
    "V2 row: a name that is null shows the word and the id",
    "V2 row: a name that is blank shows the word and the id",
    "V2 row: a deleted account whose name is null shows that word and the id",
    # V2's heights as exact numbers worked out by hand (turn 2, T4), and X5's
    # date line of its own
    "V2 height: the canvas at 1280x720",
    "V2 height: the canvas at 2560x1080",
    "V2 height: the column in English",
    "V2 height: the reason of 256 and the details of 2000 are whole",
    "V2 height: the lines of the reason and of the details",
    "row (X5): a long admin's name wraps the date line",
    "V3 copy: one press writes exactly the id, one time",
    "V3 copy: asking for the label writes nothing",
    "V4 details: a second click while one is in flight sends nothing",
    "V4 details: a refused save keeps the text and shows the server's word",
    "V4 details: save, close, open another ban, open the first again: Save sends nothing",
    # the editors kept by the banned id (X2), the fields' caps (X3) and the
    # server's word (X4)
    "editors (X2 a, control): an unchanged editor is not kept",
    "editors (X2 a): a changed editor closed by Escape, then another ban's window, comes back with its text and says so",
    "editors (X2 b): the second button reads Close with nothing typed, Discard changes with text typed",
    "editors (X2 b): the second button drops what was typed",
    "editors (X2 b): with a save in flight the second button reads Close, closes and keeps",
    "editors (X2 c): in flight, Save sends nothing, 59.5 s after the send too",
    "editors (X2 c): no answer 60 s after its own send: it says so, the text stays and Save opens again",
    "editors (X2 c): the answer of the save it gave up on moves nothing",
    "editors (X2 c): each editor counts from its own send (the other's, at 30, still waits at 72)",
    "editors (X2 d): a saved answer is written into the row's entry: details, their time, the name",
    "editors (X2 d): the next opening and the row show what was saved, reload or not",
    "editors (X2 d, control): an answer that is no save, or another ban's, writes nothing",
    "editors (X2 e): when the viewer is no admin any more no kept editor comes back",
    "cap (X3): the two fields' caps",
    "cap (X3): details cut at the cap, all pairs, read over the limit",
    "cap (X3): details cut inside a pair read over the limit",
    "cap (X3): details of line breaks cut at the cap read over the limit",
    "cap (X3): a name cut at the cap, all pairs, reads over the limit",
    "cap (X3): a name cut at the cap after two spaces reads over the limit (not trimmed there)",
    "cap (X3, control): under the cap a name of 64 between spaces is trimmed and may be sent",
    "word (X4): a detail of 300 characters is shown whole",
    "word (X4): a 422 list body of 364 characters shows its first 200 and ...",
    "word (X4): a short list body is shown whole",
    "word (X4): a page body shows its first 200 characters and ...",
    "word: a short body that is no JSON is shown whole",
    "word (X4): the cut never splits a character",
    "name: shown for a deleted account, with or without a kept name",
    "name: not shown for a live account",
    "name: unchanged is not sent",
    "name: refused by the server keeps the text",
    "links: keys null leave their parts out",
    "links: a server without the route",
    # L3 by class (the look of 2026-11-24): what the links window shows when
    # its request fails, each case by name
    "links: not JSON, and another object, are no answer",
    "links: a refusal is the server's word",
    "links: no answer",
    "links: no active ban is the server's word, not a missing route",
    "links (ADD2): days null shows no number, for each family word",
    "links (ADD2): days absent shows no number",
    "links (ADD2): the rows stand in the server's order",
    "links (ADD2): the window counts entries, the list counts accounts",
    "links (ADD2): a region drawn has its credit",
    "links (ADD2): no region drawn, no credit",
    "picker: never a row that is an id alone",
    "picker: the kept name and the details are searched",
    "picker (L2): the row of the longest name keeps its id last, on a line its height holds",
    "credit (X9): the Banned tab shows the credit once a row draws a region",
    "credit (X9): no row draws a region, no credit",
    "list (F7): the heading has no number before a read, the number after one, and none when the newest read failed",
    "list (F7): a list being read again keeps its number; an empty read list says none; a first read that failed says so",
    "sentences (F11): an account's row for every number of days, a last day or none, and every number of other accounts",
    "sentences (F11): a region's row, known or not, with a first day, a last day, both or none",
    "sentences (F11): a row in another language is that language's whole template",
    "sentences (M9): a known region with no day is the catalogue's whole template",
    "list (L3): being read, read, could not be read, each with the time of the list shown",
    "contract: list keys",
    "contract: how",
    "contract: the connection class lan reads local network",
    "contract: the connection class (empty) reads connection type not known",
    "deletion: the line of the banned player's screens",
    "allow (V5): the deletion address of the own id has no reason; every row of the list keeps its own",
    # the length change: the latest end (X7), the time's edges (T5) and the
    # confirm in the admin's language (X8)
    "change: a shorter length counts from the server's now",
    "change (X7): the latest end is the start plus 365 days",
    "change (X7): an end equal to the latest is said as the end",
    "change (X7): a minute past the latest is said as refused, in place of an end",
    "change (X7): the rule answers which of the two it is",
    "change (X7): the longest choice is the latest end itself",
    "time (T5): the row at 0, below 0, 86399, 86400 and a year",
    "time (T5): minutes of 0 or less are the longest: the start plus 365 days, and the confirm says so",
    "time (T5): the end after a change reads the server's times, whatever this PC's clock says",
    "length (X8): in English the confirm's lengths are LengthText's, every entry of the list, days and minutes",
    "catalogue ru (X8): the length confirm's line reads in Russian",
    "catalogue (control): a key no catalogue holds has no row",
    # the allow-list classification
    "allow: /api/v1/mod-version is sent",
    "allow: /api/v1/ban/me is sent",
    "allow: /api/v1/mod/check/{own} is sent",
    "allow: /api/v1/mod/check/{other} is refused",
    "allow: /api/v1/queue/join is refused",
    "allow (control): the own check without a known id is refused",
    "token: never on any other route",
    # BAN-R17's own-state calls, and two that stay refused
    "allow: /api/v1/queues/escape is sent",
    "allow: /api/v1/spectate/leave is sent",
    # LEAVE-FREE-1: the two room exits
    "allow: /api/v1/team/queue/room-exit is sent",
    "allow: /api/v1/ranked/queue/room-exit is sent",
    "allow: /api/v1/queue/decline is refused",
    "allow: /api/v1/tournaments/7/matches/9/forfeit is refused",
    # the lock's fallback signs in again (B1) and shows a whole answer (B4)
    "lock (B1): the fallback signs in at 300 s and every 600 s after, the mint between",
    "lock (B1): two sign-in 409s keep the lock, the 200 unlocks without a restart",
    "lock (B1): the own-status reads ran, failing, all the while",
    "lock (B1): two hours refused: one sign-in per 600 s, never two within 300 s, the lock kept",
    "end (B4): a timed answer then one without the key reads not known, never Permanent",
    "end (B4): the fallback's timed answer then a keyless one",
    # one shared request per id (A5) and what it remembers (A3); a waiter
    # belongs to its request (A1), and an id has one request in flight (A2)
    "book (A5): the sweep, the opponent check and the length step share one request",
    "book (A3): not banned is remembered for 300 s from the ask",
    "book (A3): banned is remembered no longer than its ban_seconds_left",
    "book (A1): a waiter is called only with the answer of the request it joined",
    "book (A2): a second asker at 61 s joins the request that still lives; no second request is sent",
    "book (A2): the longest life of a request, from the read gate's retry rules",
    "book (A2): the slot's expiry is longer than that life",
    "book (A2): after the host's end a new ask sends a new request; no old waiter is called",
    # the sign-in answer's decision (D5), the stay's keeping and the opponent
    # check's gate (A4), what a stay asked (A3) and the ruled memory (A6)
    "signin answer (D5): a 200 that set a session unlocks",
    "keep: a room and no stay on: a stay begins",
    "keep (control): the stay's own room object: the stay is kept, no second begin",
    "opponent (A4): another stay is on at the landing: nothing runs",
    "opponent (A4): an ask made with no stay on never leaves",
    "opponent (A3): a shared request sent before the asking stay began moves nothing",
    "opponent (K1): an answer asked more than FreshSeconds before its landing moves nothing",
    "opponent (K1): a short ban's answer moves the seat only inside its ban_seconds_left",
    "opponent (K1): an opponent who has left the room moves nothing",
    "late (A3): an answer that lands after its stay ended moves nothing in the later stay; that stay acts on its own answer",
    "ruled (A6): a new stay with the account remembered as banned asks when the cache says and acts only on its own answer",
    "ruled (A6): a new stay with the account remembered as not banned asks when the cache says and acts only on its own answer",
    # the stay's notice where no state of it can be free (B6)
    "notice: a team room once this stay saw the game scene plans Never",
    "notice: a team room after a game over this stay saw plans Never",
    "notice: a team room with the game scene loaded now plans Never",
    "notice: a team room before its first game keeps Wait",
    "notice: a stay the poll found without a join plans Never",
    "notice: a stay begun while coming back to a held seat plans Never",
    "notice: a 1v1 room after a game over keeps Wait (its next own pick is free)",
    "notice: a kind not shown keeps Wait",
    "notice: Free and Never pass through",
    "notice: no stay passes through",
    "notice: a room whose cr_tgid shows a game, started or over, plans Never",
    "notice (B6): a team room's banned answer after the game scene shows the notice that the mod will not leave",
    # the stay (A2), the free table (B3-B5) and the plan (A3, A4, A7, C)
    "stay (A2): an answer asked before the stay began is not taken",
    "stay (A2): ended twice is ended once; an ended stay takes no answer",
    "free (row 1): a spectator is free in every state",
    "free (rows 2, 3): an FFA room, a tournament match: never, the own pick too",
    "free (row 4): a 1v1 kind or a casual room, the own opening pick: free",
    "free (row 5): after a game over, a 1v1 kind's own pick is free from 3 s on",
    "free (row 6): after a game over, without the own pick it waits however long",
    "free (row 7, B3): a team 2v2 or 1v2 room's own opening pick of the first game: wait",
    "free (row 7, B3): after a game over, a team room's own pick of every next game: wait",
    "free (row 8): a team 2v2 or 1v2 room with no game yet: free",
    "free (B4): cr_tgid showing a started game is never free for a fighter",
    "free (B4): a seat that came back into a held game waits, its scene not loaded and no game over seen",
    "free (B5): a kind added later falls into Wait",
    "free (B5): a stay the poll found without a join waits",
    "free (B5): a fighter is free only on rows 4, 5 and 8",
    "defer (C1, C2): the round's case: a one-second ban deferred in a game, then failing checks: at most one ask per 300 s",
    "defer (C1): a deferral ends at its answer's landing plus ban_seconds_left; then the ordinary schedule",
    "defer (C1): a deferral of a permanent ban, or from an answer without the key, outlives any number of seconds",
    "defer (C2): a deferred account whose checks fail is asked at most once per 300 s at free moments",
    "defer (C1): a deferral whose ban ended does not put the stay's notice up a second time",
    "sweep (A3): a fresh banned answer of the stay leaves at a free moment",
    "sweep (A4): not free: stay, defer, and show the one notice",
    "sweep (A4): at the first free moment an answer over 30 s old never leaves; it is asked again",
    "sweep (A7): a banned answer that lands 40 s after its ask never leaves; it is asked again",
    "sweep (A7): answers not banned: no leave, no notice, at most one ask per actor per 300 s",
    "sweep (A7): answers failed: no leave, no notice, at most one ask per actor per 300 s",
    "sweep (A7): answers unreadable: no leave, no notice, at most one ask per actor per 300 s",
    "sweep (A7): answers without the banned key: no leave, no notice, at most one ask per actor per 300 s",
    "sweep (A2): an ended stay plans nothing, though its banned answer is fresh",
    # the length step offers what the server can record (C1) and shows what it did (C2)
    "offer (C1): an answer with ban_seconds_left offers every length",
    "offer (C1): an answer without the key offers the longest length only, and says why",
    "recorded (C2): an answer without an end time reads end not reported",
    "recorded (C2): seconds_left is the length recorded",
    # the one-year cap (the rule of 16 Nov): no permanent entry, the longest is a year,
    # custom days 1-365 with a refusal naming the maximum, one constant
    "cap: the length list holds no entry over 365 days and none without a length",
    "cap: the longest choice is 1 year",
    "cap: custom days at 0, 1, 365 and 366",
    "cap: a length over the maximum is never sent",
    "cap: no length or the longest sends what the server reads as one year (new: absent; change: null = start plus a year)",
    # client fold fix 1 (M5): a new ban with the longest choice sends no length
    "fragment: a new ban with the longest choice sends nothing (the server's one year)",
    "fragment: a new ban one minute short of the year sends its minutes",
    "fragment: a length change with the longest choice sends null (the ban's start plus a year)",
    "cap: the custom refusal names the maximum",
    "cap: one constant holds the maximum, and the bounds and the longest choice read it",
    # the appeal draft (D1)
    "draft (D1): an edit made while the send was in flight is kept",
])
def test_the_ban_rules_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "ban")
    assert line.startswith("[ban] PASS"), line
    assert " | got=" in line, "the case printed no measurement: " + line


@pytest.mark.parametrize("name", [
    "prolonged_mint_failure_zero_gated_sends: 120 s without a session, zero gated sends, every OPEN GET sent",
    "prolonged_mint_failure_zero_gated_sends: the same on the fallback",
    "control: a session minted at 60 s sends the gated GETs still waiting and every later one",
    "enforce_to_log_unchanged_process: latched, then 'log' resumes gated sends in the same instance, on the fallback too",
    "enforce_to_log_unchanged_process: latched, then 'off' resumes gated sends in the same instance, on the fallback too",
    "enforce_to_log_unchanged_process: 'unknown' leaves the latch as it was (before 'log')",
    "log: a handler's own 401 session_required (no gate mark) is delivered and latches nothing",
    "503 session_replication_pending: retried after 1, 2, 4 and 8 s, then delivered",
    "503 read_gate_unavailable: retried once after 5 s, then delivered",
    "401 read_credential_required: latches enforce, passes to the session reject, retries once, then delivers",
    # merged hold 3 (Codex client merged round 1 HIGH 2): an unchanged process
    # latched by a refusal before any advert is released by the next periodic
    # read's log or off advert, and the OPEN list arrives; the control keeps it
    "latched_before_any_advert: the next periodic read's 'log' advert clears the latch and brings the OPEN list",
    "latched_before_any_advert: the next periodic read's 'off' advert clears the latch and brings the OPEN list",
    "control: latched_before_any_advert, a periodic answer without the advert fields keeps the latch and no list",
])
def test_the_read_gate_guarantees_each_have_a_case(harness_run, name):
    line = _named_case(harness_run, name, "readgate")
    assert line.startswith("[readgate] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)



@pytest.mark.parametrize("name", [
    "credit: the health-zero frame's own foe record is the kill",
    "credit: two sources - an earlier frame's record does not credit its author (the bystander stays unnamed)",
    "credit: an old-frame record still applying credits nobody (the frame lock alone)",
    "credit: a same-frame record by a teammate or the victim credits nobody and does not fall through",
    "credit: a same-frame record without a source is unattributed: the 1v1 opponent, else nobody",
    "credit: no record at all credits the 1v1 opponent and nobody in a 1v2 or 2v2",
    "credit: a boundary or own-bullet death credits nobody whatever the record",
    "credit: the sole opponent needs exactly two fighters on two teams, the victim among them",
    "applying: a call left open by an exception is healed at the next call in a later frame, and a death that frame credits nobody",
    "applying: a nested call for another view keeps the victim's call applying until its own exit",
    "credit: after a held 2v2 departure an unattributed death credits nobody (the remainder is still a 2v2)",
])
def test_the_kill_credit_is_bound_to_the_lethal_frame(harness_run, name):
    """Ask 9 stage B rounds 1 and 2: KillCreditRules (the credit bound to the
    health-zero event's own damage record - its frame AND its call still
    applying - never a time window; an unattributed normal death to the
    opponent only in the 1v1 shape), executed by the client harness as suite
    killcredit. The witnesses: the two-source negative, the frame lock alone,
    the exception-then-later-hit case; a wrong credit prints the credited name
    in got=."""
    line = _named_case(harness_run, name, "killcredit")
    assert line.startswith("[killcredit] PASS"), line


# -- ask 15: the admin menu's layout rules (suite adminmenu) ------------
#
# AdminMenuRules.cs decides each admin button's width from its translated label,
# how a group's buttons pack into rows, which page and group a launcher sits in,
# who sees it and which colour slot it wears; AdminMenuRulesSelfTest.cs executes
# it over every locale. Every case prints its measurement, so a label that
# outgrows its box in one locale is red by its value (the ask 15
# design note, sections 3, 4 and 7).
_ADMIN_CASES = [
    'width: a Latin glyph is 8.5 px at 13 pt, Cyrillic 9.5, a period or space 4.5, and 11 pt scales by 11/13',
    'width: Refresh floors at 90, Ban Steam ID... is 130, Delete Chat Message... 190; at the 12 pt a verdict is drawn at, Accept is 70, Discard 75, a nine-letter Cyrillic verdict 100',
    'width: verdicts that sit together share the widest width (Accept+Discard 75), a lone short one floors at 70, an empty set floors at 70',
    'pack: 600+8+600+8+600 overruns 1812 so the third starts row 2; 900+8+904 is exactly 1812 and stays; 900+8+905 wraps; an empty set has no rows',
    'pack: the widest packed row is 1208 over 2 rows and fits; a 2000 px button has its own row, is 2000 wide and does not fit',
    'table: 19 launchers with distinct ids and every label ending in ..., plus 6 header launchers and 10 verdicts',
    'table: AMutes looks up to Unmute Player... and an unknown id to null',
    'layout: one row of seven sub-tabs',
    "layout: every launcher stands on exactly one page (a list's rows hold Unmute, End and the roster's records; the Log page is the action log); ! takes something away",
    'layout: every launcher of the menu before this one is in the table',
    'scope: a moderator sees Mute Player, Mute From Message, Unmute Player and Delete Chat Message, nothing else, one page and no row of sub-tabs; an admin sees seven',
    'scope: an admin has the mute list, the alerts and the roster as lists, so no button opens them a second time; what takes something away stands last',
    'scope: a moderator is always on Chat; an admin keeps the page asked for, and a number that is no page is the Overview',
    'layout: a sub-tab carries the number of what waits, none for 0 or unknown, 999+ past 999',
    'colour: a launcher is Launcher, a positive verdict Positive, a negative one Negative, any disabled button Disabled, navigation Nav or NavActive',
    'colour: Accept, Unban, Win T1, Win T2 and Unmute are Positive; Discard, Void Series, Reverse and End alert Negative; Details and an unknown label Launcher',
    'colour: the launchers that take something away are red, the others plain',
    "fit: in every locale and for both roles each page's buttons pack within 1812 px in at most two rows (the Chat page's row per locale printed)",
    "fit: a role's count and its two buttons are within a third of the Server page in every locale",
    'fit: on each page in each locale the widest translated label gets a button at least its text plus padding and at most 400 px (each named with text width -> button width)',
    'fit: the seven sub-tabs stand in one row and each label with its number fits its tab at 14 pt in every locale (text plus padding per locale printed)',
    'fit: in every locale the quarantine and series verdict widths stay at or under 140 px (quarantine/series per locale printed)',
    'i18n: every launcher, header-launcher, verdict and page key has a translation in es, ru, uk and sv (allowed to equal English: es Chat, sv Server)',
    'reads: one opening sends one read of its page whichever paths reach it',
    'reads: a press of Refresh asks again; another page or another opening asks once',
]
def test_the_admin_menu_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "adminmenu" in suites, "the AdminMenuRules suite did not report"
    run, fail, verdict = suites["adminmenu"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[adminmenu\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    assert run == len(_ADMIN_CASES), (
        "the suite has %d cases, this pin names %d" % (run, len(_ADMIN_CASES)))
@pytest.mark.parametrize("name", _ADMIN_CASES)
def test_each_admin_menu_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "adminmenu")
    assert line.startswith("[adminmenu] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- ADMIN-UI-1: the drawings', the reads' and the pages' rules --------
#
# AdminChartRules.cs holds the drawings' arithmetic and the palette (contrast and
# distance by measure), AdminModel.cs parses the overview's, the moderator log's
# and the chat lists' answers by hand (a short, odd or older answer never throws),
# AdminPageRules.cs holds the pages' words and their measures in five languages.
# Every case prints its measurement.
_ADMIN_PAGE_CASES = {
    'admincharts': [
        'scale: the top is the first tick at or above the maximum (0 has a top of 1; 10000 stands at the top of its own scale)',
        'scale: ticks are whole numbers from 0 to the top',
        'scale: every maximum to 20000 has two to five ticks and none of them is under its maximum',
        'scale: the largest whole number has a scale and it ends',
        "scale: a value's share of the plot is between 0 and 1, and a scale of no height gives 0",
        'series: drawn when the axis is there and each series has its length; a missing array, an unequal one or an empty axis is not recorded; a null inside is drawn',
        'series: the largest reading; 0 for all 0 and for no reading at all',
        'stack: a column is the sum of the parts that were read; a column none of which was read has no height, not 0',
        "stack: the parts stand on one another in the series' order; a part of 0 or null has no height and lifts nothing",
        'lines: a null ends a stretch, a lone reading is a stretch of one, a 0 is a reading',
        'lines: the newest reading that was taken',
        'pointer: the column under it; none outside the plot, in a plot of no width or over no columns',
        'columns: each has its slot, the gap shared by both sides',
        'axis: so many labels that two never touch',
        'axis: the last label always, then every k-th before it',
        "words: a twin's lower plot, the upper's start and its height; the gap holds half a word and 2 px",
        'words: no two word boxes of a block meet (2 px apart at least) and each stands in its block, one plot or a twin, every size and reading',
        "palette: every colour's contrast over the panel is at least 3",
        "palette: the seven colours are the ruling's (the violet as T1's W10 has it)",
        "palette: each drawing's colours by index into the seven; the moderator groups red, gold, blue, orange, violet, grey",
        'palette: two colours that touch in a drawing are at least 30 apart in CIELAB and any two of one drawing at least 10, Usual',
        'palette: two colours that touch in a drawing are at least 30 apart in CIELAB and any two of one drawing at least 10, Protan',
        'palette: two colours that touch in a drawing are at least 30 apart in CIELAB and any two of one drawing at least 10, Deutan',
        'palette: the measure tells a pair that is too near (a colour and its neighbour by 0.02)',
        'palette: the contrast measure is 21 between black and white and 1 between a colour and itself',
    ],
    'adminmodel': [
        'overview: every scalar of the contract is read as it stands',
        'overview: every waiting pair is read, count and time',
        'overview: every array is read, a null inside kept a null',
        'overview: the last actions are read',
        'overview: what waits is the sum of the pairs, the oldest the earliest time of one that waits',
        'overview: an answer with no key at all is read, and everything in it is absent (an older server)',
        'overview: a null in any one place leaves the answer read and changes one group alone (scalars, waits or arrays)',
        'overview: a null is not an absent key, and the sum leaves it out',
        "overview: a value of another type than the contract's counts as absent, never as 0",
        'overview: a number past 2^53 (no exact whole there) counts as absent; 2^53 itself is read',
        'overview: names holding quotes, brackets and the words of a key are read whole and change no other key',
        'reader: no text throws out of it, a cut answer at every third character included',
        'reader: a cut text, a list and an answer with words after it are no answer; a byte order mark before it is nothing',
        "log: rows, counts, the next page's key and the player are read; a row that is no row is left out; a count without a word or number is left out",
        "log: the last page's next is no key, and an empty log is read as one",
        'log: an answer without counts has none, not an empty list',
        'time: UTC, an offset followed, a day at its start, and no time for a text that is none',
    ],
    'adminpages': [
        'tiles: online, the four queues added, games today, what waits added, active bans',
        "tiles: the notes are live games, the four queues, today against the mean, the oldest's age and the bans that end",
        'days: the tile of today and every per-day drawing say whose day it is',
        'waits: a sum of five of six says which one it does not hold',
        'tiles: an answer without the keys (and no answer at all) says not recorded yet, never 0 or nothing',
        'no answer: not recorded yet is for an absent key and for a 404 alone; a read on its way, a failed one and none asked say so',
        "waits: the Reviews page's line is the sum, what it leaves out, or why there is none",
        "lists: being read, could not be read, or read: no count and no emptiness before the list's own read answered, and a failed refresh says so",
        'lists: each state in its words',
        'read: after a good read a failed one, a 404 as well, leaves its numbers with their time on every page, never under words that say the server has none',
        "lists: a list whose newest read failed shows no number; the rows of its last good read stand with that read's time",
        'lists: a good read then one under way keeps the number',
        'lists: a failed read then one under way shows no number, and says the read failed and when the rows were read',
        'lists: failed, under way, failed again: no number, and none while the next retry is under way',
        "lists: failed, under way, good: the number shows again with the good read's time",
        'lists: a read whose host is gone is not under way and reads as failed, never as reading',
        'lists: a read past its bound is not under way and shows the rows held as of their read, with no number',
        'lists: after a clear the answer still on the wire changes nothing',
        "lists: an older read's answer is not current, so the fetcher keeps none of it; the newest read's is",
        # FIX 1B R1
        "lists: a press whose read a newer read replaced is called once, at the newest answer, over its rows; a Clear drops it",
        "lists: a list's place is as high as its rows (the next list follows with no band), at most its share of the page, at least its rows or 80 px",
        "tiles: a tile's words for a missing value stand in the value size on at most two lines of the tile, every tile in every language",
        'tiles: a queue that is not measured makes the sum not measured, not a smaller number; a null says not measured',
        'tiles: more, as many, as many at 0, and nothing against an unknown',
        'numbers: a whole past 2^53 is written by its digits, never through a wrapped cast',
        'waits: with nothing waiting it is said in words',
        'ages: minutes to the hour, hours to the second day, then days; a time ahead of the clock is just now; no time has no age',
        'time left: ends now, at least a minute, hours, days',
        'time left: the passed share is within 0 and 1 and unknown without both ends',
        'log: a record is found again by its time and its action, by the label or the stored word',
        "log: a kind's bar has its group's colour, grey for every other word",
        "drawings: a column's words are its numbers, and a reading that was not taken says so",
        "drawings: the disconnects' sentence says in each language that a leave from an FFA game is not in them",
        'drawings: a legend word for every series of the contract',
        "waits: each pair with its number and the oldest's age; the mail reports alone open nothing in the game",
        'waits: absent, null, 0 and a count without a time each say what they are',
        'versions: the current one is marked by a word as well',
        'server: maintenance and lockdown in words, unknown said as unknown',
        'log: only the filters that are set are sent, the search trimmed and cut at 64, the limit within 1 and 100, the time in UTC',
        'log: whom by name, by id where no name is known, by the target where no player stands; why is the reason, else the sentence; the details hold every fact',
        'log: the caption names the records shown and their number, and no number where the answer has none',
        'log: a server without the read, a failed read, a read on its way, none yet and no record each say so; a full table says nothing',
        'overview: how old the answer is, or why there is none',
        'overview: asked again 60 s after it was last asked, never while an answer is awaited, never before the first',
        'fit: in every language each text of this list is within the width the rules give its place',
        'fit: the measure says so of a text that is too wide',
        # M9 (CLIENT-FOLD-4-FIX2): each helper's sentence is one template of the catalogue
        "catalogue (M9): every template of the admin page's helpers has a row in the four catalogues",
        "sentences (M9): the tiles' notes and the waiting lines are the catalogue's whole templates",
        "sentences (M9): a list's caption in each state is the catalogue's whole template",
        "sentences (M9): a chart's column and a record's lines are the catalogue's whole templates",
    ],
}


@pytest.mark.parametrize("suite", sorted(_ADMIN_PAGE_CASES))
def test_the_admin_pages_suites_ran_every_case_and_none_failed(harness_run, suite):
    suites = _suites(harness_run)
    assert suite in suites, "the %s suite did not report" % suite
    run, fail, verdict = suites[suite]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[%s\] (PASS|FAIL) " % suite, harness_run.stdout, re.M))
    assert printed == run == len(_ADMIN_PAGE_CASES[suite]), (suite, printed, run)


@pytest.mark.parametrize("suite,name", [(s, n) for s in sorted(_ADMIN_PAGE_CASES) for n in _ADMIN_PAGE_CASES[s]])
def test_each_admin_pages_case_passes_with_a_measurement(harness_run, suite, name):
    line = _named_case(harness_run, name, suite)
    assert line.startswith("[%s] PASS" % suite), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_admin_pages_rules_compile_into_the_harness_and_their_cases_never_ship():
    included = re.findall(r'<Compile Include="([^"]+)"', HARNESS.read_text(encoding="utf-8"))
    plugin_proj = (REPO / "plugin" / "CompetitiveRounds.csproj").read_text(encoding="utf-8")
    for rules in ("AdminChartRules", "AdminModel", "AdminPageRules", "AdminMenuRules"):
        assert any(p.endswith("plugin/%s.cs" % rules) for p in included), rules
        assert "%sSelfTest.cs" % rules in included
        assert "%sSelfTest" % rules not in plugin_proj
        assert not (REPO / "plugin" / ("%sSelfTest.cs" % rules)).exists()
# -- ADMIN-UI-1 ends

# -- ask 3: what each cosmetic carrier last wrote (suite cosmeticcarrier) ----
#
# CosmeticCarrierLedger.cs records, per carrier, the value its publisher last
# wrote, so a stats refresh republishes a carrier whenever the cache differs
# from it, whichever route wrote it; PickBodyRepaintRules decides when a colour
# change repaints the card-pick body on screen. CosmeticCarrierLedgerSelfTest.cs
# executes both (the ask 3 design note, sections 3 to 5).
_COSMETIC_CARRIER_CASES = [
    'trail: a write from an empty cache, then the refill of the same value, is owed',
    'color: a write from an empty cache, then the refill of the same value, is owed',
    'effect: a write from an empty cache, then the refill of the same value, is owed',
    'nametag: a write from an empty cache, then the refill of the same value, is owed',
    'cursor: a write from an empty cache, then the refill of the same value, is owed',
    'trail: the same value after a full write owes nothing',
    'color: the same value after a full write owes nothing',
    'effect: the same value after a full write owes nothing',
    'nametag: the same value after a full write owes nothing',
    'cursor: the same value after a full write owes nothing',
    'trail: a changed value is owed',
    'color: a changed value is owed',
    'effect: a changed value is owed',
    'nametag: a changed value is owed',
    'cursor: a changed value is owed',
    'trail: nothing written yet is owed, an empty value included',
    'color: nothing written yet is owed, an empty value included',
    'effect: nothing written yet is owed, an empty value included',
    'nametag: nothing written yet is owed, an empty value included',
    'cursor: nothing written yet is owed, an empty value included',
    'trail: a spectator owes nothing, written or not',
    'color: a spectator owes nothing, written or not',
    'effect: a spectator owes nothing, written or not',
    'nametag: a spectator owes nothing, written or not',
    "cursor: a spectator's cursor is local, so it is still owed",
    "an account switch through an empty cache is owed, even when the new account's value equals the old one's",
    'an account switch with no write while empty owes nothing when the values are equal',
    "a clear of the room carriers makes each one owed again, and leaves the cursor's record",
    "the trail's value changes with its price",
    'two different field lists never join to the same value',
    'a missing field reads as the empty string the publisher writes',
    'the old rule (only the refresh records) misses the found sequence, and the ledger does not',
    'a colour change of the picker on screen repaints the pick body, whoever wrote it',
    "another player's colour change does not repaint the pick body",
    'a change with no colour key does not repaint the pick body',
    'a change before the first paint does not repaint: the first paint reads the newest value',
    'a change after the popup closed or moved on does not repaint',
    'no picker on screen repaints nothing',
    "a Show's own coroutine binds its body, and after the first paint a colour change repaints it",
    "a colour change while the Show's coroutine waits repaints nothing: nothing is bound yet",
    'a later Show unbinds the earlier body at once, and the earlier coroutine binds nothing',
    'a Hide unbinds the body, and a later colour change repaints nothing',
    'a coroutine still waiting when the popup is hidden binds nothing',
    "a superseded Show's first paint marks nothing; the current one's does",
    "the bound picker is the current binding's, and none after a Show or a Hide",
    "a bound, painted body does not repaint for another player's colour change",
    'a bound, painted body does not repaint for a change with no colour key',
    'a bound, painted body that is gone does not repaint',
    'a bound body before its first paint does not repaint',
    'a forgotten carrier is owed though the cache equals its old record, and the others keep theirs',
]


def test_the_cosmetic_carrier_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "cosmeticcarrier" in suites, "the CosmeticCarrierLedger suite did not report"
    run, fail, verdict = suites["cosmeticcarrier"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[cosmeticcarrier\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    assert run == len(_COSMETIC_CARRIER_CASES), (
        "the suite has %d cases, this pin names %d" % (run, len(_COSMETIC_CARRIER_CASES)))


@pytest.mark.parametrize("name", _COSMETIC_CARRIER_CASES)
def test_each_cosmetic_carrier_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "cosmeticcarrier")
    assert line.startswith("[cosmeticcarrier] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- UI pass 1: what its rules decide (suite uipass) -------------------------

_UIPASS_CASES = [
    "page: opaque with the main menu behind it and no online room, as before everywhere else",
    "colour: each of the repository's rank colours reads at 4.5 to 1 and is left as it is",
    "colour: pure blue and Discord's dark blue are lifted to 4.5 to 1, no further than they must",
    "colour: black becomes a grey that reads, white stays white",
    "colour: a missing or unreadable one gives the fallback, the fallback goes through the rule too, and without one it is white",
    "colour: three digits, no hash and an alpha are read; the alpha is dropped",
    "colour: over 4096 colours a readable one is never changed, every other is lifted, all read, and no channel overtakes another",
    "colour: the contrast is WCAG's (white on black 21, #767676 on white 4.54)",
    # UI pass 1 (1B, the look's FAINT silver row and shop previews): the rule on a background of its own
    "colour (470): a row's tint lies over the page's lightest dark by its alpha in linear light, the alpha held between 0 and 1",
    "colour (1B): against a lighter background a colour is lifted until it reads there, no further than it must; one that reads there is kept; an unreadable background is the page's",
    "colour (1B): every colour tag of a rich text goes through the rule; a readable one stays as written, the text, the other tags and a named colour are untouched",
    # Bug report 470: the lift brightens by one factor in linear light, and adds white only after the last factor
    "lift (470) P1: every result reads, at least 4.5 to 1 against the background it stands on",
    "lift (470) P2: a colour that reads on its background comes back as written",
    "lift (470) P3: a lifted colour goes no further than it must, under 4.7 to 1 on its background",
    "lift (470) P4: while the factor alone is used, the result is the given colour's linear channels times ONE factor between 1 and the last, each rounded to a byte",
    "lift (470) P5: white is added only where the colour at the last factor does not read, to that colour, and its largest channel is FF",
    "lift (470) P6: a colour whose largest channel is FF takes the white-only lift's result, byte for byte",
    "lift (470) P7: black gives a grey that reads, white stays white, a missing or unreadable colour takes the fallback through the rule, on every background",
    "lift (470) 2c: a near black with unequal channels is brightened along its own proportions, a grey blue",
    "lift (470) P8: the same input gives the same result on a second call and again after both caches are emptied",
    "lift (470) P9: the ladder's 26 colours read on every background, never less saturated than the white-only lift, more saturated on the page for each lifted one",
    "lift (470) P9: the ladder's 26 results on the page are the pinned table",
    # Bug report 470 (the top three rows): a row's tint is laid in linear light, held against the screen
    "tint (470) Q1: over the 1v1 board's ground measured on screen the three podium tints at their full alphas give the bands measured there, within one unit a channel (the look of build 6ec98b7e, 27 Nov)",
    "tint (470) Q2: alpha 0 gives the basis and alpha 1 the tint, an alpha outside 0 to 1 is held, each channel moves from the basis toward the tint and never past it as alpha rises, a tint equal to its basis gives the basis, an unreadable basis is the page's, and TintedBackground is TintedOn of the page",
    "tint (470) Q4: the five row backgrounds at the shipped alphas are the pinned table",
    "tint (470) Q4: the ladder's 26 results on gold, on silver and on bronze at the shipped alphas are the pinned tables",
    "tint (470) Q5: for each of the five tints at its alpha the model over the page is not darker than the band over the 1v1 board's ground",
    "tint (470) Q6: the three podium bands over the 1v1 board's ground at the shipped alphas are the pinned colours the next look measures against",
    # Bug report 470 (the top three rows): the boards' rows carry no outline; every cell colour reads by one table
    "cell (470) R2: every cell colour of the three boards reads at 4.5 to 1 or more on each of the five row backgrounds, against the model and against the band over the 1v1 board's ground, and is as written on the plain row; no cell is left under 4.5 as written",
    # Bug report 470: the surfaces lighter than the page, in one table; the lift's P1 to P9 over every surface's model
    "surface (470) R3: the table's surfaces, in their order, have the pinned models, each tint over the page in linear light, on the lighter side",
    "surface (470) Q5: each surface's model is not darker than the same tint over the page's own dark or over the 1v1 board's ground",
    "surface (470): every surface name the code passes stands in the table once and lies on the page, the ladder dropdown's two rows on the dropdown; the page is Background, an unknown name the page's",
    # CLIENT-FOLD-6 FIX 1 M5: the title ladder's dropdown, its rows and buttons, judged through the rule
    "surface (M5): every fixed text of the title ladder's dropdown, its tier rows, its buttons and the entry's Buy reads at 4.5 to 1 or more on what it stands on after the rule",
    # CLIENT-FOLD-6 FIX 1B R4: the binder's texts, lifted against BinderModel, measured on the case's own surfaces
    "surface (FIX 1B R4): BinderModel is the lightest binder surface, and every binder text lifted against it or against its button laid on it reads at 4.5 to 1 or more on this case's own surface",
    # CLIENT-FOLD-6 FIX 1C C4: the Settings page's row model and the badge strip's model, each on its own measured surfaces
    "surface (FIX 1C C4): the Settings page's lightest surface is its row model and the badge strip's is its model; every text lifted against each reads at 4.5 to 1 or more on every surface laid",
    "surface (470) Q1: the open ladder entry's model is its rung's colour times its row's tint; the lightest (white) rung and the default rung give two models",
    "surface (470) Q4a: a composed line whose grey reads on the page comes back byte for byte on the page and on the shop's plain row; the two greys under 4.5 there stand only on surfaces lighter than the page",
    "surface (470) P1: every result reads, at least 4.5 to 1 against the background it stands on",
    "surface (470) P2: a colour that reads on its background comes back as written",
    "surface (470) P3: a lifted colour goes no further than it must, under 4.7 to 1 on its background",
    "surface (470) P4: while the factor alone is used, the result is the given colour's linear channels times ONE factor between 1 and the last, each rounded to a byte",
    "surface (470) P5: white is added only where the colour at the last factor does not read, to that colour, and its largest channel is FF",
    "surface (470) P6: a colour whose largest channel is FF takes the white-only lift's result, byte for byte",
    "surface (470) P7: black gives a grey that reads, white stays white, a missing or unreadable colour takes the fallback through the rule, on every background",
    "surface (470) P8: the same input gives the same result on a second call and again after both caches are emptied",
    "surface (470) P9: the ladder's 26 colours read on every background, never less saturated than the white-only lift, more saturated on the page for each lifted one",
    "surface (470) P9: the ladder's 26 results on the page are the pinned table",
    "board: the player column takes what its neighbours do not need, the row stays as wide, none grows and an unknown one stays as built",
    "board: with nothing measured every column is as built",
    "name: without a title the whole column, with one all the title leaves, never under 60 percent",
    "name: at the top left it runs up to the title's text less the gap, and never has less than its own box",
    "chat: the box is as high as the whole lines that fit it, and as built where no line is known or none fits",
    "cut: a cell that shows its name and title whole has lost nothing; a cut name, a cut title and a dropped title are lost",
    # UI pass 1 (1B, the look's ROW WITH A BUTTON AT ITS END): the names of a line share its room
    "names (1B): every name keeps what it wants when all fit; else one under an even share keeps its own and the others share the rest evenly, never below nothing",
    "lever: audit:<word> and audit-all[:langs][:nonce] are audits, every other press is not",
    "CUT: one pixel over its box in a mode that hides, by width or wrapped by height, or by the engine's own word; a mode that runs on is not cut, an unknown want neither",
    "OVERLAP: more than two pixels each way, two in one way are none",
    # UI pass 1 (1B, the look's OVERLAP class 1): the audit does not see a text under an opaque box
    "OVERLAP (1B): an opaque box over a text hides what it holds whole and cuts away a side it covers across; a corner, a band through the middle or no box leaves the text as it was",
    "OUTSIDE: by how much a rectangle leaves its window in a way that does not scroll; one pixel is free",
    "DOUBLE: two words or more make a key, spaces and lines alike; one word and bare numbers do not",
    "FAINT: the colours a text is drawn in, the inner one where two stand, and none that colours nothing",
    "MARK (1B): the colours that colour a letter or a digit; a colour of marks alone is not among them",
    "FAINT: a colour over another by its alpha, the contrast by WCAG, the line at 3 to 1",
    "line: the word, the surface, the kind, the path, the first 60 characters on one line, the numbers",
    "record: a ratio is the share of wins in percent, and nothing where nothing was played",
    "record: a number has its thousands separators",
    "font (FIX 1D): with Gravity-Light among the five Gravity assets the base is Gravity-Light by preferred, whichever was found first",
    "font (FIX 1D): without Gravity-Light the base is Gravity-UltraLight by second, not the first found",
    "font (FIX 1D): with neither Gravity-Light nor Gravity-UltraLight the base is the first found, by first found",
    "font (FIX 1D): an empty or missing list gives the first found, by first found, and no first found gives none",
    "font (FIX 1D): the probe line names the pick, its arm and the first found",
    "again (FIX 1D): a provisional pick nothing was built from is replaced by the preferred or the second name found now",
    "again (FIX 1D): a provisional pick something was built from is kept provisional though a better name is found now",
    "again (FIX 1D): the same name found again is kept, built from or not",
    "again (FIX 1D): a second look that finds neither name keeps the provisional pick, whatever it found first",
    "again (FIX 1D): each outcome of the second look has its own probe line",
]


def test_the_ui_pass_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "uipass" in suites, "the UI pass suite did not report"
    run, fail, verdict = suites["uipass"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    assert run == len(_UIPASS_CASES), "the suite has %d cases, this pin names %d" % (run, len(_UIPASS_CASES))


@pytest.mark.parametrize("name", _UIPASS_CASES)
def test_each_ui_pass_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "uipass")
    assert line.startswith("[uipass] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


_TINT = re.compile(r"new Color\(([0-9.]+)f, ([0-9.]+)f, ([0-9.]+)f, ([0-9.]+)f\)")


def _tints_in_order(text):
    return [tuple(float(v) for v in m.groups()) for m in _TINT.finditer(text)]


def test_the_lift_cases_judge_on_the_1v1_board_rows_own_tints():
    """Bug report 470: the lift and tint cases' row backgrounds are TintedBackground of the tints NativeUI paints the
    1v1 board's rows with, row by row: Tints() in the harness holds PodiumRowTint below the podium, PodiumRowTint 1,
    2 and 3, and LbRowTint's selected row, in that order. A tint whose one number differs between NativeUI and the
    harness, or a tint on another row, refuses here; the podium's three alphas stand in NativeUI alone."""
    nu = (REPO / "plugin" / "NativeUI.cs").read_text(encoding="utf-8").replace("\r\n", "\n")
    a = nu.index("private static Color PodiumRowTint(int rank)")
    podium = _tints_in_order(nu[a:nu.index(";", a)])
    b = nu.index("private static Color LbRowTint(int rank, bool selected)")
    selected = _tints_in_order(nu[b:nu.index(";", b)])
    assert len(podium) == 4 and len(selected) == 1, (podium, selected)
    want = [podium[3], podium[0], podium[1], podium[2], selected[0]]
    cases = (REPO / "tools" / "client-rules-harness" / "UiPassRulesSelfTest.cs").read_text(encoding="utf-8").replace("\r\n", "\n")
    c = cases.index("private static float[][] Tints()")
    body = cases[c:cases.index("};", c)]
    got = [tuple(float(v) for v in m.groups()) for m in
           re.finditer(r"new\[\] \{ ([0-9.]+)f, ([0-9.]+)f, ([0-9.]+)f, ([0-9.]+)f \}", body)]
    assert got == want, (got, want)
    assert "ReadableColorRules.TintedBackground(tints[i][0], tints[i][1], tints[i][2], tints[i][3])" in cases, \
        "the harness's row backgrounds are no longer TintedBackground of Tints()"


# -- CLIENT-FOLD-4-FIX1: the overlay's pure decisions (suite overlay) ----------
#
# OverlayRules.cs decides what one Escape closes (F5) and the fix's other pure
# rules; OverlayRulesSelfTest.cs executes them, every case printing what it saw.
_OVERLAY_CASES = [
    "escape: with a Bans window open the window closes alone; with nothing open the page's own branch takes it",
    "escape: a prompt over a Bans window closes before the window, the key capture first of all",
    "escape: one surface per press: a confirm over a window, then the window, then the page",
    "escape: whatever stands open, the press closes one of the open surfaces and never the page",
    # M5 (FIX2): every surface over the page in the one rule
    "escape: each surface over the page, open alone, closes alone",
    "escape: of any two open surfaces the higher one closes first, the session report first and a pinned profile card last",
    "escape: with any set of surfaces open the press closes the topmost of them and never the page",
    "escape: the report form's list picker and its log preview close before the form, then the form, then the page",
    "escape: the admin report viewer steps back one per press: the log, then the question, then the viewer",
    "escape: the binder's card view, then its confirm view, then the page; the player match list closes alone",
    "audit: a text under a surface that holds admin data is written as its length alone; one outside keeps its text",
    "audit: every category writes a text of a marked surface as its length alone, the overlapped text and a pair with one marked place too",
    "audit: either path of a pair counts; a sibling whose name only begins the same does not",
    "flight: a mark refuses a second read while its host stands; a host that reads gone refuses nothing and counts as given up",
    "flight: a mark older than its bound refuses nothing and counts as given up",
    "flight: an older generation's answer changes nothing and releases nothing of its successor",
    "flight: after a clear no read is under way, none counts as given up, and the answer still on the wire is not taken",
    "flight: an admin read's bound is past its request's own time limit, by a margin",
    "tip: the line keeps its text for the same cell and text, and writes it again for a new text, another cell or after a hide",
    "surfaces: after an identity change no picker stands and nothing it captured is left",
    "surfaces: a closer that throws stops none of the others, and its name alone is noted",
    "surfaces: closing the list again with nothing open changes nothing and needs no failure note",
    "authority: an answer under the epoch it was sent under acts",
    "authority: an answer after the epoch moved acts on nothing and writes only its outcome note",
    "authority: a dropped answer with no note to write still acts on nothing",
    "authority: a follow-up goes as the identity current now and only with the flag its route needs",
    "surfaces: a completion opens over its page alone, never after a departure, a newer request or the overlay's close",
    # CLIENT-FOLD-6 FIX 1C: M3's two arms (OverlayRules.ModerationShown) for a ban's success and an unban's refusal
    "moderation (FIX 1C): a ban's success shows the recorded length on its page and, after the page was left or a newer request went out, the title and done alone",
    "moderation (FIX 1C): an unban's refusal opens the popup on its page and, after the page was left or the overlay closed, the title and refused alone, no popup",
]


def test_the_overlay_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "overlay" in suites, "the overlay suite did not report"
    run, fail, verdict = suites["overlay"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[overlay\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, "the suite declared run=%d but printed %d case lines" % (run, printed)
    assert run == len(_OVERLAY_CASES), "the suite has %d cases, this pin names %d" % (run, len(_OVERLAY_CASES))


@pytest.mark.parametrize("name", _OVERLAY_CASES)
def test_each_overlay_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "overlay")
    assert line.startswith("[overlay] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- OVT-LEAVE-1 turn 1: the room-exit leave rule (suite roomexitleave) ---------
#
# RoomExitLeaveRule.cs decides whether a seat leaving an ovt_ room sends the 1v2
# leave and with which cause; RoomExitLeaveRuleSelfTest.cs executes it. The 32
# table cases are every combination of the rule's five inputs, each with its
# expected cell written out in the C# table (OVT-LEAVE-T1 section 3c).
def _roomexit_table_names():
    names = []
    yn = lambda b: "yes" if b else "no"
    for fence in (False, True):
        for flight in (False, True):
            for battle in (False, True):
                for confirmed in (False, True):
                    for transport in (False, True):
                        if not fence:
                            cause, why = "nothing", "no fence"
                        elif flight:
                            cause, why = "nothing", "in flight"
                        elif confirmed:
                            cause, why = ("in_room_exit" if battle else '""'), "confirmed"
                        elif transport:
                            cause, why = "nothing", "transport"
                        else:
                            cause, why = "nothing", "unclassified"
                        names.append("1v2 table: fence=%s in flight=%s battle=%s confirmed=%s transport=%s -> %s (%s)"
                                     % ("set" if fence else "empty", yn(flight), yn(battle), yn(confirmed),
                                        yn(transport), cause, why))
    return names


_ROOMEXIT_CASES = _roomexit_table_names() + [
    "1v2 table: the written table holds each of the 32 combinations of the five inputs once",
    "marks: the confirmed leave is read once at the exit and cleared there",
    "marks: the same room's join clears the confirmed leave; another room's join leaves it to that room's own exit",
    "marks: the battle fact is read at the exit and kept there, for a return into the same room",
    "marks: a join of another room clears the battle fact of the first",
    "marks: an exit reads only its own room's facts",
    "marks: a room outside the marks' prefix is never marked",
    "marks: an exit with no confirmed leave reads none, after a battle too",
    "1v2 flow: game 1 over, the picks of game 2, the player's own exit -> the in-room tag",
    "1v2 flow: the first picks, no battle yet, the player's own exit -> the untagged leave",
    "1v2 flow: a way out with no confirmed leave and no transport cause sends nothing",
    "1v2 flow: the first picks, a way out with no confirmed leave sends nothing",
    "1v2 flow: a transport loss after a battle sends nothing",
    "1v2 flow: a transport loss in the first picks sends nothing",
    "1v2 flow: a confirmed leave with a transport cause also recorded -> the confirmed cell",
    "fence: the reporter after the series completed (its id cleared) sends nothing",
    "fence: a spectator (no series id ever adopted) sends nothing",
    "fence: a leave already answered (its response cleared the id) sends nothing",
    "fence: a leave still in flight (the stall bail's) is not sent twice",
    "shape: the 1v2 table's in-room cell is TransportExit's in-room tag, inside the route's cause bound",
    "shape: a second mode's table drives the same checks, each cell by its way out and phase",
    "log: the line names the cause sent or none, the phase and why, and no id",
    # LEAVE-FREE: the 2v2 table (RoomExitLeaveRule.LeaveTable.Team2v2), its
    # mutant pair, the ranked 1v1 exit, the room-exit calls' answers and the
    # casual DC report's bar.
    "2v2 table: a confirmed exit after a battle -> the room-exit route",
    "2v2 table: a confirmed exit with no battle -> the untagged leave",
    "2v2 table: a transport loss after a battle sends nothing",
    "2v2 table: a transport loss with no battle sends nothing",
    "2v2 table: an empty fence sends nothing, in both phases",
    "2v2 table: a team leave already in flight is not sent twice",
    "2v2 table: a way out with no confirmed leave and no transport cause sends nothing",
    "2v2 shape: the cells are the room-exit route, the untagged leave and nothing for transport",
    "2v2 flow: a battle, then the player's own exit -> the room-exit route, sent once",
    "2v2 flow mutation reds (the battle feed removed: the assembled room's exit sends the untagged leave)",
    "2v2 flow control stays green (the battle fed after the confirmed leave)",
    "2v2 log: the line names the room-exit route, the phase and why, and no id",
    "2v2 M1 a confirmed exit with no battle sends the untagged leave, never the room-exit route",
    "2v2 M1 mutation reds (the no-battle cell routed to the room-exit route)",
    "2v2 M1 control stays green (the same cells written out by hand)",
    "ranked: the leaver's confirmed exit sends the ranked room-exit once, naming the room's own series",
    "ranked: the stayer's own confirmed exit after the other seat left sends it too, with its series id",
    "ranked: an exit with no confirmed leave sends nothing, a transport loss too",
    "ranked: a confirmed leave in a room with no series on its record sends nothing",
    "ranked shape: both confirmed cells are the room-exit route, both transport cells nothing",
    "record: a landing clears the confirmed leave; the same room keeps its series, another room's landing ends it",
    "marks: the 2v2 and ranked marks cover their own rooms alone",
    "record M1: in room A a match stages B; A's confirmed exit names A's series, B's record waits for B",
    "record M1 mutation reds (B's series written over A's record, as the process-wide id was)",
    "record M1 control stays green (B staged after A's confirmed leave)",
    "record M1 mutation reds (the belief cleared by the confirmed cell alone: B's staged belief lost)",
    "record M2: a report ends the ranked binding; a confirmed exit before the next preflight names the room's series",
    "record M2 mutation reds (the report ends the room's record, as it ended the binding)",
    "record M2 control stays green (the next preflight publishes the same series first)",
    "record M3: after a relaunch, a readmission; a confirmed exit after a battle names the admitted series (2v2)",
    "record M3 mutation reds (the readmission writes no record, as it set only the hold pin)",
    "record M3 control stays green (the readmission's record written after the landing)",
    "record M3 1v2: a transport return; a confirmed exit after a battle names the admitted series",
    "record M3 1v2 mutation reds (the transport exit ends the record and the return writes none)",
    "record M3 1v2 control stays green (the transport exit ends the record and the return writes it)",
    "record M4: A's leave in flight, the player joins B; B's confirmed exit sends B's own call",
    "record M4 mutation reds (one marker for every room: A's leave in flight holds B's)",
    "record M4 control stays green (A's answer comes before B's exit)",
    "record: this room's leave in flight holds its exit for at most 45 s; its answer ends the record",
    "record relaunch: a leave in flight, a relaunch, a confirmed exit after a battle sends",
    "record relaunch mutation reds (the stored marker read on the new process clock)",
    "record relaunch control stays green (the old process's marker past the bound before the relaunch)",
    "record landing first: B's landing noted before A's confirmed exit is planned; A's exit names A's series after its battle",
    "record landing first mutation reds (the landing clears the confirmed room, as before)",
    "record landing first control stays green (B's landing and A's exit in the usual order)",
    "record: a leave marks every room naming its series, and its answer ends both",
    "record: a write names its own room's series; a continuation replaces it; another mode's room is not kept",
    "room-exit answer: an old server's 404 is logged, not sent again and shows nothing (2v2 and ranked)",
    "room-exit retry: one send and at most two retries on a network error or a 5xx",
    "room-exit retry: a 4xx is never sent again",
    "room-exit retry: a 2xx ends the sends, and its line names no id",
    "room-exit send: an attempt refused in this process ends the send, with no notice",
    "casual gate: 2 half points and no round sends, and the query carries pts and rounds",
    "casual gate: a full round won with under 2 half points sends",
    "casual gate: below the bar (0 or 1 half point, no round) sends nothing",
    "casual gate: the 4-0 game sends",
]


def test_the_roomexitleave_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "roomexitleave" in suites, "the roomexitleave suite did not report"
    run, fail, verdict = suites["roomexitleave"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[roomexitleave\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, "the suite declared run=%d but printed %d case lines" % (run, printed)
    assert run == len(_ROOMEXIT_CASES), "the suite has %d cases, this pin names %d" % (run, len(_ROOMEXIT_CASES))


@pytest.mark.parametrize("name", _ROOMEXIT_CASES)
def test_each_roomexitleave_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "roomexitleave")
    assert line.startswith("[roomexitleave] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- OVT-LEAVE-1 turn 2: the same rule with the 2v2 table (suite roomexitleave2v2)
#
# RoomExitLeaveTeamSelfTest.cs executes RoomExitLeaveRule.Decide with
# LeaveTable.Team2v2: a confirmed leave before any battle sends the untagged
# leave, a confirmed leave after one the room-exit route (LEAVE-FREE-1's table,
# client fold 7 fix 1), every other combination sends nothing. The expected
# column below is written from that table, not from the C#.
def _roomexit_team_table_names():
    names = []
    yn = lambda b: "yes" if b else "no"
    for fence in (False, True):
        for flight in (False, True):
            for battle in (False, True):
                for confirmed in (False, True):
                    for transport in (False, True):
                        if not fence:
                            cause, why = "nothing", "no fence"
                        elif flight:
                            cause, why = "nothing", "in flight"
                        elif confirmed:
                            cause, why = ("room-exit" if battle else '""'), "confirmed"
                        elif transport:
                            cause, why = "nothing", "transport"
                        else:
                            cause, why = "nothing", "unclassified"
                        names.append("2v2 table: fence=%s in flight=%s battle=%s confirmed=%s transport=%s -> %s (%s)"
                                     % ("set" if fence else "empty", yn(flight), yn(battle), yn(confirmed),
                                        yn(transport), cause, why))
    return names


_ROOMEXIT_TEAM_CASES = _roomexit_team_table_names() + [
    "2v2 table: the written table holds each of the 32 combinations of the five inputs once",
    "2v2 table: only the confirmed leave sends: the untagged leave before any battle, the room-exit route after one",
    "2v2 integrity: with a battle started no combination sends the untagged leave, and only the confirmed leave sends the room-exit route",
    "2v2 clear: the belief clears in both confirmed cells (before and after a battle) and in no transport, unclassified, in-flight or no-fence cell",
    "2v2 marks: a team room's exit consumes its confirmed leave and keeps its battle fact",
    "2v2 marks: a 1v2 room is never marked by the team marks",
    "2v2 marks: a rejoin of the same team room keeps its battle fact",
    "2v2 marks: the team marks cover the team_ prefix and no other mode's",
    "every mode: the confirmed-leave helper reaches the team marks and the 1v2 marks",
    "every mode: the battle-start helper reaches the team marks and the 1v2 marks",
    "every mode: the room-join helper clears the team marks and the 1v2 marks of a room with no confirmed departure",
    "every mode: a confirmed departure not yet planned keeps its team marks and its 1v2 marks through a landing elsewhere, to its own exit",
    "every mode: a team room's facts never reach the 1v2 marks",
    "every mode: the helpers' list holds each mode's marks once",
    "2v2 flow: the first picks, no battle yet, the player's own exit -> the untagged leave",
    "2v2 flow: game 1 over, the picks of game 2, the player's own exit -> the room-exit route (the queue leave reads every leave alike, the room-exit route moves no series)",
    "2v2 flow: a confirmed leave after a battle with a transport cause also recorded -> the room-exit route",
    "2v2 flow: a confirmed leave in the first picks with a transport cause also recorded -> the untagged leave",
    "2v2 flow: a transport loss in the first picks sends nothing",
    "2v2 flow: a transport loss after a battle sends nothing",
    "2v2 flow: a way out with no confirmed leave in the first picks sends nothing (a server cancel, a kick, the game's own button unguarded)",
    "2v2 flow: a way out with no confirmed leave after a battle sends nothing",
    "2v2 flow: a confirmed leave of one team room never reaches the exit of the next",
    "2v2 fence: the reporter after the series completed (its id cleared) sends nothing",
    "2v2 fence: a spectator (no series id ever adopted) sends nothing",
    "2v2 fence: a leave in flight (the stall watchdog's abandon call or the menu's leave) is not sent twice",
    "2v2 shape: the team table sends the untagged leave before a battle, the room-exit route after one, and nothing for transport",
    "2v2 log: the line names the cause sent or none, the phase and why, and no id",
    # OVT-LEAVE-1 turn 2 fix 1: the battle fact survives an exit, an unknown history is a battle
    "every mode: 2v2, a battle, a lost connection's exit (the battle fact still stands after it), the same room joined again, a confirmed leave -> the room-exit route",
    "every mode: 1v2, a battle, a lost connection's exit (the battle fact still stands after it), the same room joined again, a confirmed leave -> the in-room tag",
    "every mode: 2v2, fresh marks (a relaunch), the hold return's join, a confirmed leave -> the room-exit route (an unknown history counts as a battle)",
    "every mode: 1v2, fresh marks (a relaunch), the hold return's join, a confirmed leave -> the in-room tag (an unknown history counts as a battle)",
    "every mode: 2v2, the assembled room's second landing in this process, a confirmed leave -> the room-exit route",
    "every mode: 2v2, one room assembled and another joined, a confirmed leave -> the room-exit route",
    "every mode: control, a fresh assembly's first landing and a confirmed leave before any battle -> the untagged leave in both modes",
    "every mode: 2v2, another room joined from a fresh assembly drops the first room's battle fact",
    "every mode: 2v2, a standing battle fact of the room outlasts the assembly and the first landing of the same room",
    "every mode: 2v2, a second landing of the same room with no battle seen, a confirmed leave -> the room-exit route (after a battle)",
    "every mode: 2v2, a room assembled, then another assembled, then the first joined -> the room-exit route (the fresh case ended)",
    "every mode: 2v2, a room assembled, another room landed first, then the assembled room -> the room-exit route (any landing ends the fresh case)",
    "every mode: the assembly helper reaches the team marks and the 1v2 marks",
    "2v2 held: with LEAVE-FREE-1's table every confirmed cell sends, so no cell reaches the seat-held notice",
    "2v2 held: on a table that sends nothing after a battle, the notice shows in the two confirmed cells after a battle and in no other cell",
    "ffa exit: a readmitted seat leaving before its late entry seeds the game -> the in-room cause",
    "ffa exit: control, a first entry before any game -> the untagged leave",
    "ffa exit: a game started in the room -> the in-room cause, readmitted or not",
    # OVT-LEAVE-1 turn 2 fix 2: the record of landings kept outside the process
    "record: a battle, the game started again, the same room assembled and landed in, a confirmed leave -> the after-battle cell in both modes",
    "record: no battle seen, the game started again, the same room assembled and landed in, a confirmed leave -> the after-battle cell in both modes (the unknown history)",
    "record: control, a room not on the record, assembled and landed in, a confirmed leave before any battle -> the untagged leave in both modes",
    "record: the landing is on the store when the landing's rule returns",
    "record: at most 64 rooms, the oldest pruned at the write",
    "record: with 64 rooms stamped ahead of the clock, the room a landing notes is kept and the oldest other goes",
    "record: nothing older than 24 hours, pruned at each write",
    "record: a file that cannot be parsed counts as empty, is logged once, and the next write is a whole record",
    "record: a line that is not a name, a TAB and whole seconds makes the file unparseable",
    "record: a record that cannot be read counts as empty and is logged once",
    "record: a write that fails is logged once and this process still knows the room",
    "record: a spectator's landing changes no mark (the fresh case and the seat room's battle fact stand) and is never recorded",
    "record: the file's form reads back what it wrote",
    "record: seconds beyond a DateTime's range are refused by the parse, the record counts as empty and is logged once, and the next write is a whole record that reads back",
    "record: a record that cannot be parsed, attached to the static marks, is the record over the store and the next landing writes it",
    "record: a name holding a TAB, CR or LF is left out of the file and logged once, and this process still knows the room",
]


def test_the_roomexitleave2v2_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "roomexitleave2v2" in suites, "the roomexitleave2v2 suite did not report"
    run, fail, verdict = suites["roomexitleave2v2"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[roomexitleave2v2\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, "the suite declared run=%d but printed %d case lines" % (run, printed)
    assert run == len(_ROOMEXIT_TEAM_CASES), "the suite has %d cases, this pin names %d" % (run, len(_ROOMEXIT_TEAM_CASES))


@pytest.mark.parametrize("name", _ROOMEXIT_TEAM_CASES)
def test_each_roomexitleave2v2_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "roomexitleave2v2")
    assert line.startswith("[roomexitleave2v2] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


# -- ask 14: the player report form's rules (suite playerreport) --------
#
# PlayerReportRules.cs decides what a press on Send may send, what each of the
# server's answers closes (so a request the server refused is never sent a
# second time), the request's body, and the rows the form and the admins'
# viewer draw; PlayerReportRulesSelfTest.cs executes it. The closed lists and
# the submit's answer codes are held against the server's own module below, so
# the two sides cannot drift apart unnoticed (the ask 14 design note, sections
# 5, 6 and 14).
_PLAYER_REPORT_CASES = [
    'closed lists and caps',
    'the answer table',
    'every row of the table closes something',
    'each outcome has a line of its own',
    'each server answer finds its row',
    'a refused request is never sent again',
    'what is still to choose, in order',
    "the day's limit closes Send without asking",
    'a report sent without its log says so',
    'a request in flight, then the closed run, come before anything else',
    'after 401 a press stays closed until the next sign-in, then goes out',
    'the player row marks what this run already sent',
    'what the form says while Send is closed',
    'after 413 the advice names the log only when one was attached',
    'whether opening the form may ask for the games',
    'each answer to the games read and the next opening',
    'what the form says about its list',
    'a late 401 to an earlier read keeps the refused sign-in closed (read, then submit)',
    'a late 401 to an earlier read keeps the refused sign-in closed (read, then read)',
    'a late 200 reopens no refused sign-in',
    'the first answer that closes the run keeps its line',
    'a late refusal to an earlier opening closes only the sign-in its own read carried, never the run',
    'a count read before an accepted report does not raise what is left',
    "only the newer read's count reaches the badge",
    'a single-attempt read logs one line for a refusal',
    "the status out of the transport's text",
    'the error code out of a refusal',
    'whether the log was stored',
    "the server's stamp as UTC",
    'the game and player rows in English',
    "another player's text is never markup",
    'the rows in the four locales',
    'the body, with quotes and control characters',
    'the body names no reporter',
    "the log's tail",
    'every control character is escaped',
    'details are cut to what the server keeps',
    "a sign-in's fingerprint",
    'what each admin request signs',
    'the two verdicts',
    'a report id is the 36 characters the server writes',
    'what the viewer says after each answer',
    "which answers end the viewer's requests for the run",
    "the admin list's texts",
    'the open count on the launcher',
    'when the admin tab asks for the open count',
    '32 new keys in four catalogues',   # CLIENT-FOLD-6 FIX 1 L2: + "The report is too large to send."
    'after 200',
    'after 400 bad_length',
    'after 401 session_required',
    'after 403 no_player',
    'after 404 game_not_found',
    'after 404',
    'after 409 already_reported',
    'after 409',
    'after 413 body_too_large',
    'after 422 player_not_in_game',
    'after 422 bad_reason',
    'after 426',
    'after 418',
    'after 429 report_limit',
    'after 429',
    'after 503 player_reports_off',
    'after 503',
    'after 500',
    'after 0',
]


def test_the_player_report_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "playerreport" in suites, "the PlayerReportRules suite did not report"
    run, fail, verdict = suites["playerreport"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[playerreport\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    assert run == len(_PLAYER_REPORT_CASES), (
        "the suite has %d cases, this pin names %d" % (run, len(_PLAYER_REPORT_CASES)))


@pytest.mark.parametrize("name", _PLAYER_REPORT_CASES)
def test_each_player_report_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "playerreport")
    assert line.startswith("[playerreport] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def _player_report_server_rules():
    """The server's rules module, read as text and loaded under a name of its own."""
    import sys
    import types
    api = REPO / "backend" / "api"
    if str(api) not in sys.path:
        sys.path.insert(0, str(api))
    src = (api / "player_report_rules.py").read_text(encoding="utf-8")
    mod = types.ModuleType("player_report_rules_for_the_harness_pin")
    exec(compile(src, "player_report_rules.py", "exec"), mod.__dict__)
    return mod, src


def _got(line):
    return line.split(" | got=", 1)[1].rstrip("\n")


def test_the_client_and_the_server_hold_the_same_closed_lists_and_caps(harness_run):
    """The client refuses nothing by these lists that the server accepts and
    offers nothing the server refuses: one line of the suite, field by field."""
    rules, _ = _player_report_server_rules()
    got = dict(part.split("=", 1) for part in _got(_named_case(harness_run, "closed lists and caps", "playerreport")).split(" "))
    assert got == {
        "reasons": ",".join(rules.REASONS), "needs": rules.REASON_NEEDS_DETAILS,
        "kinds": ",".join(rules.GAME_KINDS), "verdicts": ",".join(rules.VERDICTS),
        "details": str(rules.DETAILS_MAX), "note": str(rules.NOTE_MAX),
        "log": str(rules.LOG_MAX_CHARS), "body": str(rules.BODY_MAX),
        "actions": ",".join((rules.ACTION_LIST, rules.ACTION_LOG, rules.ACTION_CLOSE)), "target": rules.TARGET_LIST,
    }, got


def test_every_answer_the_server_gives_a_submit_has_a_row_that_closes_something(harness_run):
    """Condition C4: each answer code has its row. The codes are read out of the
    server's module (the named refusals a submit can meet, then the 422 codes of
    its body parser, in source order) and must be exactly the first answers the
    suite swept; none of them may leave the answered request open."""
    _, src = _player_report_server_rules()
    viewer = src[src.index("\ndef parse_close("):]
    named = re.findall(r'^([A-Z_]+) = ReportRefusal\((\d+), "([a-z_]+)"\)$', src, re.M)
    assert len(named) == 13, named      # JOIN-1: + ACCOUNT_DELETED, the close's (a viewer answer)
    answers = ["%s/%s" % (status, code) for name, status, code in named if name not in viewer]
    parser = src[src.index("\ndef parse_submit("):]
    parser = parser[:parser.index("\nclass ")]
    for code in re.findall(r'ReportRefusal\(422, "([a-z_]+)"\)', parser):
        if "422/" + code not in answers:
            answers.append("422/" + code)
    assert len(answers) == 18, answers
    rows = [p.split("=", 1) for p in _got(_named_case(harness_run, "each server answer finds its row", "playerreport")).split(";")]
    assert [k for k, _ in rows][:len(answers)] == answers, (answers, rows)
    for key, row in rows[:len(answers)]:
        assert not row.endswith(">Nothing") and not row.startswith("NotSent"), (key, row)
    rest = dict(rows[len(answers):])
    assert list(rest) == ["503/read_replica", "503", "426", "418", "429", "404", "500", "502", "0"], rows
    # The version answer closes the run and has a line of its own; a refusal
    # the table does not name closes the identical request; a failing server
    # or no answer closes nothing, and nothing is sent again without a press.
    assert (rest["503/read_replica"], rest["503"], rest["426"], rest["418"], rest["500"], rest["0"]) == (
        "Unavailable>Run", "Unavailable>Run", "NeedsUpdate>Run", "NotAccepted>Same", "NotSent>Nothing",
        "NotSent>Nothing"), rest
    # The standby's 503 is the route's own answer, not a rule's: the submit
    # refuses to write on a read replica (backend/api/player_reports.py).
    routes_src = (REPO / "backend" / "api" / "player_reports.py").read_text(encoding="utf-8")
    submit = routes_src[routes_src.index("async def submit_player_report("):]
    submit = submit[:submit.index(chr(10) + "@plr_router")]
    assert 'status_code=503, detail={"error": "read_replica"}' in submit, "the submit's standby answer moved"
    said = _got(_named_case(harness_run, "each outcome has a line of its own", "playerreport"))
    assert said.startswith("outcomes=14 lines=14 blank=0 "), said   # CLIENT-FOLD-6 FIX 1 L2: + TooLargeNoLog


def test_the_client_signs_what_the_server_verifies(harness_run):
    """Each admin request is signed over admin:<steam>:<action>:<target> with
    this lane's own action word; the close's target names the report AND the
    verdict. The words and the target form are the server module's own."""
    rules, _ = _player_report_server_rules()
    got = _got(_named_case(harness_run, "what each admin request signs", "playerreport")).split("|")
    assert got == [
        "admin:S_ADM:%s:%s" % (rules.ACTION_LIST, rules.TARGET_LIST),
        "admin:S_ADM:%s:r-1" % rules.ACTION_LOG,
        "admin:S_ADM:%s:%s" % (rules.ACTION_CLOSE, rules.close_target("r-1", "actioned")),
    ], got
    assert len({rules.ACTION_LIST, rules.ACTION_LOG, rules.ACTION_CLOSE}) == 3


def test_the_player_report_rules_are_compiled_into_the_harness_and_their_cases_never_ship():
    csproj = HARNESS.read_text(encoding="utf-8")
    included = re.findall(r'<Compile Include="([^"]+)"', csproj)
    assert any(p.endswith("plugin/PlayerReportRules.cs") for p in included), included
    assert "PlayerReportRulesSelfTest.cs" in included
    assert not any(p.endswith("PlayerReportUI.cs") for p in included), "the form needs Unity and is not a rule file"
    plugin_proj = (REPO / "plugin" / "CompetitiveRounds.csproj").read_text(encoding="utf-8")
    assert "PlayerReportRulesSelfTest" not in plugin_proj
    assert not (REPO / "plugin" / "PlayerReportRulesSelfTest.cs").exists()
    rules = (REPO / "plugin" / "PlayerReportRules.cs").read_text(encoding="utf-8")
    assert "using UnityEngine" not in rules and "UnityEngine." not in rules, "the rules file must build without Unity"


def test_the_body_carries_the_fields_the_server_reads_and_no_other(harness_run):
    """The keys of a built body, as the suite printed them, are the keys the
    server's parser reads, in its order (the log's key only when a log is
    attached), and none of them says who reports: that is the session's."""
    _, src = _player_report_server_rules()
    parser = src[src.index("\ndef parse_submit("):]
    parser = parser[:parser.index("\nclass ")]
    read = re.findall(r'obj\.get\("([a-z_]+)"\)', parser)
    assert read and read[-1] == "log_text" and not [k for k in read if "reporter" in k], read
    got = dict(part.split("=", 1) for part in _got(_named_case(harness_run, "the body names no reporter", "playerreport")).split(" "))
    assert got == {"keys": ",".join(read[:-1]), "with_log": ",".join(read), "names_a_reporter": "False"}, (got, read)


# -- the built mod DLL's bytes (suite dllscan) --------------------------------
#
# BuiltDllScanSelfTest.cs proves its scanner on planted byte arrays, then scans
# the DLL at the build's output path: the standalone variant marker in UTF-16LE
# at any offset, no other variant's marker, no path text (the Windows home
# prefix, and the tree root and home folder read at run time). Where nothing
# was built the last line is a SKIP, never a PASS.
_DLLSCAN_PLANTED = [
    "planted: the marker in UTF-16LE at an odd offset is found there and the bytes are clean",
    "planted: the marker in UTF-16LE at an even offset is found there and the bytes are clean",
    "planted control: the marker in UTF-8 only is not the marker, the scan refuses",
    "planted control: clean bytes with no marker are refused",
    "planted: the Thunderstore marker beside the standalone one is refused, UTF-16LE at an odd offset",
    "planted: the Windows home prefix in UTF-8 is refused",
    "planted: the Windows home prefix in UTF-16LE at an odd offset is refused, in either spelling and any case",
    "planted: the tree root read at run time is refused in UTF-8 and in UTF-16LE",
    "planted: the home folder read at run time is refused in UTF-8 and in UTF-16LE",
]
_DLLSCAN_BUILT = "built DLL: the standalone marker in UTF-16LE, no other variant's marker, no path text"


def _dllscan_built_line(proc):
    hits = [l for l in proc.stdout.splitlines()
            if l.startswith("[dllscan] ") and (" | case=" + _DLLSCAN_BUILT + " |") in l]
    assert len(hits) == 1, "expected one built-DLL line, found %d" % len(hits)
    return hits[0]


def test_the_dll_scan_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "dllscan" in suites, "the BuiltDllScan suite did not report"
    run, fail, verdict = suites["dllscan"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[dllscan\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, (
        "the suite declared run=%d but printed %d case lines" % (run, printed))
    built = _dllscan_built_line(harness_run)
    scanned = 0 if built.startswith("[dllscan] SKIP") else 1
    assert run == len(_DLLSCAN_PLANTED) + scanned, (
        "the suite has %d cases, this pin names %d" % (run, len(_DLLSCAN_PLANTED) + scanned))


@pytest.mark.parametrize("name", _DLLSCAN_PLANTED)
def test_each_planted_dll_scan_case_passes_with_a_measurement(harness_run, name):
    line = _named_case(harness_run, name, "dllscan")
    assert line.startswith("[dllscan] PASS"), line
    assert " | got=" in line and not line.rstrip().endswith("| got="), (
        "the case printed no measurement: " + line)


def test_the_built_dll_line_names_the_hash_it_scanned_or_why_it_scanned_nothing(harness_run):
    line = _dllscan_built_line(harness_run)
    if line.startswith("[dllscan] SKIP"):
        assert line.endswith("got=no file at plugin/bin/Release/netstandard2.1/CompetitiveRounds.dll") or (
            "got=no tree root" in line), line
        return
    assert line.startswith("[dllscan] PASS"), line
    assert re.search(r"\| got=sha256 [0-9a-f]{64} bytes \d+ file ", line), line
    assert "marker utf16le at " in line and "; hits none;" in line, line


def test_the_dll_scan_is_compiled_into_the_harness_and_never_ships():
    included = re.findall(r'<Compile Include="([^"]+)"', HARNESS.read_text(encoding="utf-8"))
    assert "BuiltDllScanSelfTest.cs" in included, included
    plugin_proj = (REPO / "plugin" / "CompetitiveRounds.csproj").read_text(encoding="utf-8")
    assert "BuiltDllScan" not in plugin_proj
    assert not (REPO / "plugin" / "BuiltDllScanSelfTest.cs").exists()
    main = MAIN_CS.read_text(encoding="utf-8")
    assert 'RunSuite("dllscan"' in main and "BuiltDllScan.SelfTest()" in main


# -- BINDER-UI-1: the binder's view, its searches and the trade tray (suite binderview) --
#
# BinderViewRules.cs decides which parts of the binder page stand in the clean
# view and with the options shown, which buttons a card carries, whether a
# click picks or opens, the card search's narrowing, the player search's clock
# and the tray's one-player rule; BinderViewRulesSelfTest.cs executes them.

_BINDER_VIEW_CASES = (
    "clean: Frame goes", "clean: ActionButtons goes", "clean: Badge goes", "clean: Sort goes",
    "clean: Select goes", "clean: ShardSelected goes", "clean: Hints goes",
    "clean: Cards stands", "clean: CardSearch stands", "clean: PlayerSearch stands", "clean: OptionsButton stands",
    "clean: an own card carries no button", "clean: the frame shows no colour",
    "options: an own card carries Discard, Dupes and Trade",
    "box: the tile's width in both views", "box: the tile's height in both views",
    "box: the button row's height in both views", "box: the face's height in both views",
    "clean: a click in Select mode opens the card", "hiding the options ends Select and drops an arm",
    "search: every copy of a kept face stays with it", "search: a copy's own name does not split its face",
    "search: a changed search goes back to page 1",
    "match: a deleted account's id form is left out",
    "clock: an answer still out when the text is cleared is dropped",
    "side: fifteen cards, each drawn on exactly one page", "side: fifteen cards, five pages round",
    # turn 2, T2-1 (B2 of the bar): the confirm view's geometry, 15 a side at both sizes, and its gate
    "confirm 1920x1080: the canvas is 1920 x 1080 units", "confirm 2560x1440: the canvas is 1920 x 1080 units",
    "confirm 1920x1080: fifteen cards a side are laid out", "confirm 2560x1440: fifteen cards a side are laid out",
    "confirm 1920x1080: thirty cards whole, none over another or over a part, all inside the view",
    "confirm 2560x1440: thirty cards whole, none over another or over a part, all inside the view",
    "confirm 1920x1080: no card outside the view", "confirm 2560x1440: no card outside the view",
    "confirm 1920x1080: every card keeps the face's shape", "confirm 2560x1440: every card keeps the face's shape",
    "confirm 1920x1080: the gold line stands under each head, above the cards",
    "confirm: three for fifteen stands whole", "confirm: a canvas with no room for a card is never whole",
    "confirm: a card drawn over another is not whole", "confirm: a card over the view's edge is not whole",
    "confirm: the yes button over a card is not whole",
    "gate: the view open for Send, every card drawn, the same terms: Send acts",
    "gate: no view open: nothing acts (Send from the tray)", "gate: no view open: nothing acts (Accept from the row)",
    "gate: terms that moved under the view do not act", "gate: fifteen a side, the eighth not drawn: no act",
    "accept key: another digest is another key",
    # T2-4: the binder's box fitted to the page
    "fit: a little short shrinks the box to fit", "fit: the shrunk box keeps the card's shape",
    "fit: more than 5 per cent short keeps the full box and the scroll",
    # T2 ADD1 L1: the large card offers only from one's own binder or the reveal
    "offer: one's own binder card outside a trade view offers", "offer: a card from the tray is only viewed",
    "offer: a card from a trade row is only viewed", "offer: a card from a trade row on the Trades sub tab is only viewed",
    "offer: a card from the confirm view is only viewed", "offer: a binder card inside a trade view never offers",
)
_BINDER_VIEW_FLOOR = 150


def test_the_binder_view_suite_ran_every_case_and_none_failed(harness_run):
    suites = _suites(harness_run)
    assert "binderview" in suites, "the BinderViewRules suite did not report"
    run, fail, verdict = suites["binderview"]
    assert fail == 0 and verdict == "PASS", harness_run.stdout[-4000:]
    printed = len(re.findall(r"^\[binderview\] (PASS|FAIL) ", harness_run.stdout, re.M))
    assert printed == run, "the suite declared run=%d but printed %d case lines" % (run, printed)
    assert run >= _BINDER_VIEW_FLOOR, "the suite ran %d cases, fewer than %d" % (run, _BINDER_VIEW_FLOOR)


@pytest.mark.parametrize("name", _BINDER_VIEW_CASES)
def test_each_named_binder_view_case_passes(harness_run, name):
    line = _named_case(harness_run, name, "binderview")
    assert line.startswith("[binderview] PASS"), line


def test_the_binder_view_rules_are_compiled_into_the_harness_and_their_cases_never_ship():
    csproj = HARNESS.read_text(encoding="utf-8")
    included = re.findall(r'<Compile Include="([^"]+)"', csproj)
    assert any(p.endswith("plugin/BinderViewRules.cs") for p in included), included
    assert "BinderViewRulesSelfTest.cs" in included
    plugin_proj = (REPO / "plugin" / "CompetitiveRounds.csproj").read_text(encoding="utf-8")
    assert "BinderViewRulesSelfTest" not in plugin_proj
    assert not (REPO / "plugin" / "BinderViewRulesSelfTest.cs").exists()
    rules = (REPO / "plugin" / "BinderViewRules.cs").read_text(encoding="utf-8")
    assert "using UnityEngine" not in rules and "UnityEngine." not in rules, "the rules file must build without Unity"
    assert "I18n." not in rules, "the rules file must build without the catalogue"
    main = MAIN_CS.read_text(encoding="utf-8")
    assert 'RunSuite("binderview"' in main and "BinderViewRules.SelfTest()" in main


# -- SESSION-STATS-1: the "Your play" page's rules (SessionReportPlayStats.cs) --

@pytest.mark.parametrize("name", [
    "pstats: the part's form word and the players' lanes parse, the asker's first",
    "pstats: a game's offsets and forms are parallel and in order",
    "pstats: counts, aim, reaction, cycles and reloads parse",
    "pstats: a cut game keeps its bar and says it was cut; null lists read as not measured",
    "pstats: a past-retention game and a mode game draw no bar",
    "bar: the set merges only the games that draw a bar",
    "bar: a press beyond the axis is counted at its end, never a line inside it",
    "bar: the range is fixed at -800 to +400 ms whatever the values (R22)",
    "bar: lines sit at their ms on the -800..+400 axis and 0 is the contact",
    "bar: the middle press is the lower middle of all offsets",
    "bar (control): no game with a bar is no bar, never a bar of zero",
    "bar R22 (control): the real bar holds the fixed axis and counts every press beyond it",
    "bar R22 mutant (a): a range read from the report's data reds the fixed-axis claim",
    "bar R22 mutant (b): a value beyond the range dropped without its count reds the count claim",
    "middle: lower middle of an even list, an observed value",
    "aim: the summed histogram's middle bin",
    "bounds: offsets cap at 64 and reaction values at 48",
    "pstats: an unknown state reads as no record",
    "pstats: a part that did not fit reads as omit and adds nothing to the set bar (T10)",
    "pstats (control): a body without the part has version 0 and no game part",
    "pstats B: each lane reads only its own player's parts",
    "pstats B: one player's missing part never blanks the other's (T5 per player)",
    "pstats B: at most 8 parts; an unnamed or repeated part is not read",
    "pstats B (control): a first-form body (one object per game) reads as no part",
    "pstats B mutant: a lane read by place, not by name, reds the own-parts claim (control green)",
    "pages: 24 game rows over the first page and two more",
    "pages (control): a short set is one page; no room on the first moves every row on",
    # T12 client part (RULING-10, RULING-11, RULING-12)
    "aim (ii): the record's mrad reads as degrees with one decimal",
    "mark (a): one shape per state, the lane's and the key's: active one full line, not active the same line broken in its middle",
    "head (iii): a tile's head wraps by words into two rows, none wider than the tile",
    "head (iii): a word wider than a row is split and a third row ends the second with dots, never past the edge",
    "head (iii) (control): a short head is one row, unchanged",
    "stream: the set page is one page when the body carries the part, none without it",
    "stream: the set page stays twice the standard page time, every other page once",
    # QUESTION-8 (B), RULING-14
    "stream scale: at the broadcast's 1920x1080 the set page draws under its own scale, inside the body and the frame",
    "stream scale mutants: a scale the body cannot hold, or the game rows drawn too, is refused; a small window draws at 1",
    # RULING-16 F-A (one top for both aim pictures) and F-G (the shared middle vectors)
    "aim F-A: both players' aim pictures stand on one top: the flatter side's tallest bar is lower by the ratio of the two largest shares",
    "aim F-A mutant: each side drawn against its own top reds the one-top claim (control green)",
    "aim F-A (control): a side with no histogram, or a total of zero, draws nothing",
    "middle F-G: the client's middle gives each shared vector's value",
    "middle F-G mutant: the upper middle reds the shared vectors (control green)",
    # RULING-17 FIX 1 (the lanes come from the games' players)
    "lanes FIX 1: a one-game set with the asker's record unread keeps two lanes; the other lane's numbers are the plain set's; the stream shows the page as F5 builds it",
    "lanes FIX 1: a one-game set with the other player's record unread keeps two lanes; the asker's numbers are the plain set's; the stream shows the page as F5 builds it",
    "lanes FIX 1: a one-game set with both records unread keeps two lanes, neither with a part; the stream shows the page as F5 builds it",
    "lanes FIX 1 mutant (a): lanes from the parts that arrived red the both-unread set (control green)",
    "lanes FIX 1 mutant (b): the stream deciding by its own condition reds the both-unread set (control green)",
    # RULING-17 FIX 2 (a missing measurement is never a zero)
    "cyc FIX 2: the units and magazine lists parse apart, neither cut to the other; a list left out reads as no middle, never 0",
    "cyc FIX 2 mutant: the lists cut to a common length red the apart claim (control green)",
    # RULING-17 FIX 5 (the page shows the sum the shares are over)
    "aim FIX 5: the number beside the aim picture is its bin sum, the sum the shares are over, not the record's volley count",
])
def test_the_your_play_page_rules_each_have_a_case(harness_run, name):
    """SESSION-STATS-1: the part's parse, the timing bar's places and counts,
    the middles, the bounds and the page packing, executed (A3, A4, A6)."""
    line = _named_case(harness_run, name, "sessionreport")
    assert line.startswith("[sessionreport] PASS"), line


def test_the_your_play_rules_compile_into_the_harness_and_ship_no_fixture():
    csproj = HARNESS.read_text(encoding="utf-8")
    included = re.findall(r'<Compile Include="([^"]+)"', csproj)
    assert any(p.endswith("plugin/SessionReportPlayStats.cs") for p in included)
    assert "SessionReportPlayStatsSelfTest.cs" in included
    plugin_proj = (REPO / "plugin" / "CompetitiveRounds.csproj").read_text(encoding="utf-8")
    assert "SessionReportPlayStatsSelfTest" not in plugin_proj
    assert not (REPO / "plugin" / "SessionReportPlayStatsSelfTest.cs").exists()
