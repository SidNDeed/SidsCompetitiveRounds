"""Item 17 fix pass 1 F1, fix passes 2 and 3 H1: the binding-surface oracle, run.

tools/keybind_surfaces.py enumerates every harvested display string (every
plugin file, the shop snapshot, the catalogue keys, every occurrence of the
vanilla tables), every binding-producer call site and every member that
reads a binding root, and requires a disposition for each
(tools/keybind_surfaces.tsv, the sites manifest, the readers manifest). An
undispositioned string, a new site or a new reader is red; so is a reader
whose content changed, a review whose display role changed, and a row with
no rule and no review. These run it on this tree, pin the dispositions of
the surfaces the round-1 report named, and pin the H1 shape: no file is
exempt, the ready-prompt override is a display reader, every locale
occurrence is its own row, and no row takes a disposition by default. The
oracle's own mutants (fix 1: a new catalogue entry, a new hardcoded hint, a
new producer site, a new reader, a comment-only control; fix 2: a display
reader in a formerly exempt file, one locale occurrence changed beneath an
unchanged path, a default-N row gaining a display role, and the comment-
and whitespace-only controls; fix 3: RefreshAll's Override branch
inverted, a new caller in a file no manifest names, a recorded caller
removed or moved, and the comment-, whitespace- and unfollowed-call
controls) are run by the lane evidence, each on a copied tree.

Fix pass 3 H1: the consumers of a reader are no longer the readers
manifest's word. The oracle derives every caller of every followed member
from source (tools/keybind_surfaces_callers.tsv records each edge with its
reference count, its content digest and its reviewed class), a display
reader's via must equal the display-reachable set the source derives, and a
caller the manifest lacks, a recorded caller the source no longer derives, a
caller whose text changed and a class change are each red. The fix-3 tests
below run the oracle on this tree's own state with one manifest varied.

Fix pass 4 H1: a display consumer is no longer a silent terminal. Every
terminal display sink must reach a declared render root by an attachment
chain (each hop a call, a delegate registration, a table or segment entry
or a string-dispatch key paired with its registration), every chain is a
row of tools/keybind_surfaces_attach.tsv, and a sink with no chain, a chain
the manifest lacks or no longer derives, a root that is missing or entered
differently, an UNRESOLVED hop without a control that names it, a binding
visual table that differs from the derived set and a retired consumer that
is referenced again are each red. The fix-4 tests below run the derivation
on this tree's state with one manifest or the declared roots varied, and
classify each hop kind on a synthetic tree; the detachments themselves (the
keyboard guide's segment removed, the Controls outro's entries removed, a
sink moved or attached anew) are the lane's mutants, each on a copied tree.

Fix pass 5 H1: the attachment traversal is complete - no hop bound. Every
member reached from a sink is expanded once (cycle-safe), every hop, end
and cycle end is a row of the attachment manifest, every sink row carries
the digest of its whole subgraph, and a traversal past its budget is red
(TRUNCATED, naming the path). The fix-4 tests now read the fix-5 rows; the
fix-5 tests pin the six-hop ControlsOutro path round 5 named, the 22 paths
the fix-4 bound printed DEAD, a truncation, a cyclic and a 201-hop
synthetic graph, a manifest without its cycle rows, and the source pin of
each UNRESOLVED end the complete traversal reaches beyond fix pass 4's four
(167 at item 17's fix-5 tip; 1022 at the merged v1.41.0 client tree, the
table regenerated from the fix-5 writer's output there; 1136 at the
merged round 3 tree, with the RJ Stage 2 and readmission ends; 1137 at
the round 3 refit tree, with the autolog fold's LogBundleCore.cs field end;
1141 at the round 3 fold tree, with the net-stall lane's three
using-directive ends and the stall detector's stream-snapshot field;
1142 with the late i18n lane's ServerTextRules.cs using-directive end;
1141 after the music delist took TrKindWord's music_album case out;
1146 with the ban lane's BanRules.cs using-directive end and its three
mail case labels, on that lane's tree; 1145 at the client fold tree,
which holds both: `keybind_surfaces.py attach` there prints
unresolved=1149, the four fix-4 ends and these 1145; 1144 after the music
download path went, which took MusicAssets.cs's unnamed file-scope field
end with it: attach prints unresolved=1148;
on the settings-rows lane's own tree (before the music delist):
1147 at the settings-rows tree, with the five DriveScenario g6-g10
drive-scenario ends of ask item 10's settings-row gesture lane;
1149 with its two Submit-path witnesses g11 and g12;
1154 with the SETTINGS-R3 witnesses g13, g13b, g14, g15 and g16;
1163 with the SETTINGS-R4 witnesses g17-g20b and ClickHandler.OnEnable,
the release-frame enable of R4 M1;
1167 with the SETTINGS-R5 witnesses g21, g21b (Binder Dupes) and g22,
g22b (the admin series button's operation);
1193 with the SETTINGS-R6 witnesses d0-d9, d8b, h4a-h4d and dneg (the display
digest) and sf1-sf10 (the ten same-frame families);
1195 with sfx1 and sfx2 (the W41h fixture controls), and 1228 at that
lane's tip; 1232 at the client fold 2 tree, which holds main's ends and
the settings lane's together: attach there prints unresolved=1236;
1148 with ask 14's player report form: PlayerReportRules.StatusText's three
case labels and three file-scope field ends, on that lane's own tree;
1238 at the client fold 2 tip, which holds all of them: attach there
prints unresolved=1242; 1237 with BINDER-UI-1, whose DevTrade "new" lever
shows one's own binder and so reaches no traced member: attach prints
unresolved=1241); on the stack's own tree (main's traversal, before the
fold's F2 took it off the menu row's Start): 1152 with the session report's
play stats, the wire parser's case labels of ParsePlayStats,
ParseGame[pstats] and Parse[pstats_v]. At the trial join of the two
(claude/b11-trial-1201) the fold's table of 35 stands: the stack's ten play
stats ends are case labels of the same wire parser whose base ends the
fold's traversal no longer reaches; the attach tool on the joined tree
confirms the table or names the ends it must gain.
On the 422 lane's tree (main's traversal, before F2):
1152 with the session report's play stats: the wire parser's case labels
of ParsePlayStats, ParseGame[pstats] and Parse[pstats_v]; 1156 with
ROSTER-OWNER-1: the roster answer's status words in AdminRosterOkText; 1159 with FIX-475: harmony:PickCallInFence.cs:PickCallInFence_CallInPatch.Postfix#1(MapManager.RPCA_CallInNewMapAndMovePlayers), harmony:PickCallInFence.cs:PickCallInFence_DealPatch.Postfix#3(CardChoice.ReplaceCards), harmony:PickCallInFence.cs:PickCallInFence_StartPickPatch.Prefix#3(CardChoice.StartPick); 1173 with FOLD-1211: harmony:AbyssalRoundReset.cs:AbyssalRoundResetPatch.Cleanup(GM_ArmsRace.RPCA_NextRound), harmony:AbyssalRoundReset.cs:AbyssalRoundResetPatch.Postfix#1(GM_ArmsRace.RPCA_NextRound), harmony:PhoenixLifeGuard.cs:PhoenixDiagFinalDeathPatch.Prefix#3(HealthHandler.RPCA_Die), harmony:PhoenixLifeGuard.cs:PhoenixLifeSerialPatch.Cleanup#2(HealthHandler.RPCA_Die_Phoenix), harmony:PhoenixLifeGuard.cs:PhoenixLifeSerialPatch.Prefix#2(HealthHandler.RPCA_Die_Phoenix), harmony:PhoenixLifeGuard.cs:PhoenixOwnerSendPatch.Prefix#1(?), harmony:PoisonSync.cs:PoisonArmPatch.Prefix#5(RayHitPoison.DoHitEffect), harmony:PoisonSync.cs:PoisonDeathFlushPatch.After#6(HealthHandler.RPCA_Die), harmony:PoisonSync.cs:PoisonFirstPointPatch.After#3(MapManager.RPCA_CallInNewMapAndMovePlayers), harmony:PoisonSync.cs:PoisonFirstPointPatch.Cleanup#5(MapManager.RPCA_CallInNewMapAndMovePlayers), harmony:PoisonSync.cs:PoisonHitBracketPatch.Prefix#4(ProjectileHit.Hit), harmony:PoisonSync.cs:PoisonPhoenixBoundaryPatch.After#5(HealthHandler.RPCA_Die_Phoenix), harmony:PoisonSync.cs:PoisonPointBoundaryPatch.After#4(?), harmony:PoisonSync.cs:PoisonVerdictSendPatch.Prefix#2(?), harmony:PoisonSync.cs:PoisonWholeRoomStartPatch.Before#2(GM_ArmsRace.DoStartGame), harmony:PoisonSync.cs:PoisonWholeRoomStartPatch.Cleanup#3(GM_ArmsRace.DoStartGame), harmony:PoisonSync.cs:SawPointEvidencePatch.Before#1(Saw.Update), harmony:RadianceTargetFix.cs:RadianceTargetPatch.Cleanup(LineRangeEffect.Update), harmony:RadianceTargetFix.cs:RadianceTargetPatch.Postfix(LineRangeEffect.Update), harmony:RadianceTargetFix.cs:RadianceTargetPatch.Prefix(LineRangeEffect.Update). The merge of the client fold into the 422
tip holds both sides' rows until the attach tool re-derives the table on
the merged tree.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TOOL = REPO / "tools" / "keybind_surfaces.py"


def _tool():
    spec = importlib.util.spec_from_file_location("keybind_surfaces_f1", TOOL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["keybind_surfaces_f1"] = mod
    spec.loader.exec_module(mod)
    return mod


KS = _tool()


@pytest.fixture(scope="module")
def run():
    problems, summary, state = KS.check(str(REPO))
    return problems, summary, state


def test_f1_every_surface_is_dispositioned_and_every_site_known(run):
    problems, summary, _ = run
    assert problems == [], "\n".join(problems[:40]) + "\n" + summary


NAMED = {
    "Loading your dances - try {0} again in a second.": "P",
    "point + release {0} to dance": "P",
    "point + release {0} to send": "P",
    "the Chat overlay mode control cycles the same state in game; Muted also tells the room you cannot read chat": "N",
}


@pytest.mark.parametrize("text,code", sorted(NAMED.items()))
def test_f1_the_reported_surfaces_have_their_disposition(run, text, code):
    _, _, (t, u, found, disp) = run
    i = KS.kid(text)
    assert i in u, text
    assert disp[i][0] == code, (text, disp[i])


@pytest.mark.parametrize("prefix,code", [
    ("The board below shows every key that does something during competitive play", "F"),
    ("<color=#FFD94D><b>THE KEYS IN PRACTICE</b></color>\n{0} works everywhere", "P"),
    ("<color=#CCCCCC>In this Photon room for <b>{0}s</b>", "P"),
])
def test_f1_the_help_and_hint_bodies_have_their_disposition(run, prefix, code):
    _, _, (t, u, found, disp) = run
    hits = [i for i, (o, text, s) in u.items() if o == "H" and text.startswith(prefix)]
    assert len(hits) == 1, prefix
    assert disp[hits[0]][0] == code


def test_f1_no_retired_fixed_binding_string_is_harvested(run):
    _, _, (t, u, found, disp) = run
    live = {text for o, text, s in u.values() if o == "H"}
    for retired in ("M cycles the same state in game; Muted also tells the room you cannot read chat",
                    "point + release E to dance", "point + release Q to send",
                    "Loading your dances - try E again in a second."):
        assert retired not in live, retired
    assert not any("try space again" in s for s in live)


def test_f1_the_keyboard_board_is_a_known_site(run):
    _, _, (t, u, found, disp) = run
    assert found[("InfoViz.cs", "BuildKeyboard", "Fill")][0] == 54


# -- fix pass 2 H1 ----------------------------------------------------------

def _readers():
    read = getattr(KS, "read_readers", None)
    assert read is not None, "the oracle has no readers manifest"
    rman, probs = read(str(REPO / "tools" / "keybind_surfaces_readers.tsv"))
    assert probs == [], probs
    return rman


def test_h1_no_file_is_exempt_from_the_reader_census():
    assert not hasattr(KS, "NON_DISPLAY"), "a whole-file reader exemption is back"
    st = KS.State(str(REPO))
    files = {fn for fn, _ in st.reads}
    # the two files the round-1 oracle exempted whole are now read member by member
    assert "Keybinds.cs" in files and "KeybindRules.cs" in files, sorted(files)
    assert ("Keybinds.cs", "Override") in st.reads


def test_h1_the_ready_prompt_override_is_a_display_reader():
    rman = _readers()
    count, digest, role, via, note = rman[("Keybinds.cs", "Override")]
    assert role == "display"
    # fix pass 3 H1: RefreshAll decides the prompts too (it was omitted)
    assert via == ["ApplyJoin", "ApplyReady", "RefreshAll"]


def test_h1_every_reader_row_has_a_role_and_a_reason():
    rman = _readers()
    assert rman
    for k, (count, digest, role, via, note) in rman.items():
        assert role in KS.ROLES, k
        assert note.strip(), k
        assert count >= 1, k


_ENTRY = re.compile(r'(?m)^\s*\["(?:[^"\\\n]|\\.)*"\]\s*=\s*new\[\]\s*\{')


def test_h1_every_locale_occurrence_is_its_own_row(run):
    _, _, (t, u, found, disp) = run
    src = (REPO / "plugin" / "GameLocaleCatalogues.cs").read_text(encoding="utf-8")
    entries = len(_ENTRY.findall(src))
    vrows = [text for o, text, s in u.values() if o == "V"]
    assert entries > 0
    assert len(vrows) == entries, (len(vrows), entries)
    # one path in both tables: two rows, never collapsed under the path
    join = [v for v in vrows if ":StringTableDefault/PROMPT_SPACE_TO_JOIN#" in v]
    assert len(join) == 2 and len({KS.kid(v) for v in join}) == 2, join


def test_h1_no_row_takes_a_disposition_by_default(run):
    _, _, (t, u, found, disp) = run
    bare = [i for i, d in disp.items() if not (d[1].startswith("rule:") or d[1].startswith("rev:"))]
    assert bare == [], bare[:10]


# -- fix pass 3 H1: the callers are derived, never the manifest's word -------

OVR = "Keybinds.cs:Override"
CALLERS = REPO / "tools" / "keybind_surfaces_callers.tsv"
READERS = REPO / "tools" / "keybind_surfaces_readers.tsv"


@pytest.fixture(scope="module")
def graph3():
    """This tree's state, its derived caller graph and its callers manifest
    (the round-3 oracle has none of them: every fix-3 test fails there)."""
    for name in ("derive_callers", "read_callers", "display_reach", "caller_digest"):
        assert hasattr(KS, name), "the oracle derives no caller graph (%s)" % name
    st = KS.State(str(REPO))
    cman, probs = KS.read_callers(str(CALLERS))
    assert probs == [], probs
    graph = KS.derive_callers(st, cman)
    return st, cman, graph


def _rows(path):
    return path.read_text(encoding="utf-8").split("\n")


def _check(st, tmp_path, callers=None, readers=None, attach=None):
    kw = {}
    if callers is not None:
        p = tmp_path / "callers.tsv"
        p.write_text("\n".join(callers), encoding="utf-8")
        kw["callers_path"] = str(p)
    if readers is not None:
        p = tmp_path / "readers.tsv"
        p.write_text("\n".join(readers), encoding="utf-8")
        kw["readers_path"] = str(p)
    if attach is not None:
        p = tmp_path / "attach.tsv"
        p.write_text("\n".join(attach), encoding="utf-8")
        kw["attach_path"] = str(p)
    problems, summary, _ = KS.check(str(REPO), verbose=False, state=st, **kw)
    return problems


def test_h1_fix3_every_derived_caller_is_a_reviewed_row(graph3):
    st, cman, graph = graph3
    assert set(graph) == set(cman), (sorted(set(graph) - set(cman))[:5], sorted(set(cman) - set(graph))[:5])
    for (s, c), (refs, digest, cls, note) in cman.items():
        assert cls in KS.CALLER_CLASSES, (s, c, cls)
        assert note.strip(), (s, c)
        assert refs == len(graph[(s, c)]), (s, c)
        assert digest == KS.caller_digest(st.t, c, graph[(s, c)]), (s, c)


def test_h1_fix3_refreshall_is_a_recorded_display_caller_of_the_override(graph3):
    st, cman, graph = graph3
    refs, digest, cls, note = cman[(OVR, "Keybinds.cs:RefreshAll")]
    assert cls == "display" and refs == 1
    reach = KS.display_reach(graph, cman)
    assert sorted(reach[OVR]) == ["Keybinds.cs:ApplyJoin", "Keybinds.cs:ApplyReady", "Keybinds.cs:RefreshAll"]


def test_h1_fix3_a_caller_the_manifest_lacks_is_red(graph3, tmp_path):
    st, cman, graph = graph3
    rows = [r for r in _rows(CALLERS) if not r.startswith(OVR + "\tKeybinds.cs:RefreshAll\t")]
    assert len(rows) == len(_rows(CALLERS)) - 1
    problems = _check(st, tmp_path, callers=rows)
    assert any(p.startswith("NEW caller Keybinds.cs:RefreshAll of " + OVR) for p in problems), problems[:5]


def test_h1_fix3_a_recorded_caller_the_source_does_not_derive_is_red(graph3, tmp_path):
    st, cman, graph = graph3
    rows = _rows(CALLERS)
    rows.insert(1, "\t".join([OVR, "Keybinds.cs:KeyboardSeat", "1", "0" * 16, "display", "not a caller"]))
    problems = _check(st, tmp_path, callers=rows)
    assert any(p.startswith("STALE caller Keybinds.cs:KeyboardSeat of " + OVR) for p in problems), problems[:5]


def test_h1_fix3_a_caller_whose_text_changed_is_red(graph3, tmp_path):
    st, cman, graph = graph3
    rows = []
    for r in _rows(CALLERS):
        f = r.split("\t")
        if r.startswith(OVR + "\tKeybinds.cs:RefreshAll\t"):
            f[3] = "0" * 16
        rows.append("\t".join(f))
    problems = _check(st, tmp_path, callers=rows)
    assert any(p.startswith("CALLER CHANGED Keybinds.cs:RefreshAll of " + OVR) for p in problems), problems[:5]


def test_h1_fix3_the_readers_via_must_equal_the_derived_display_set(graph3, tmp_path):
    st, cman, graph = graph3
    rows = []
    for r in _rows(READERS):
        f = r.split("\t")
        if f[:2] == ["Keybinds.cs", "Override"]:
            f[5] = "ApplyJoin,ApplyReady"   # the round-3 row, RefreshAll omitted
        rows.append("\t".join(f))
    problems = _check(st, tmp_path, readers=rows)
    assert any(p.startswith("VIA DIFFERS display reader " + OVR) for p in problems), problems[:5]


def test_h1_fix3_a_display_role_change_is_red(graph3, tmp_path):
    st, cman, graph = graph3
    # the recorded caller RefreshAll reclassed as non-display: the override's
    # derived display set loses it, so its via differs
    rows = []
    for r in _rows(CALLERS):
        f = r.split("\t")
        if r.startswith(OVR + "\tKeybinds.cs:RefreshAll\t"):
            f[4] = "nondisplay"
        rows.append("\t".join(f))
    problems = _check(st, tmp_path, callers=rows)
    assert any(p.startswith("VIA DIFFERS display reader " + OVR) for p in problems), problems[:5]
    # a non-display reader whose value gains a display caller is red
    rows = []
    for r in _rows(CALLERS):
        f = r.split("\t")
        if r.startswith("KeybindRules.cs:FormatToken\tKeybinds.cs:Init\t"):
            f[4] = "display"
        rows.append("\t".join(f))
    problems = _check(st, tmp_path, callers=rows)
    assert any(p.startswith("reader KeybindRules.cs:FormatToken role rules, but its value reaches the player")
               for p in problems), problems[:5]


# -- fix pass 4 H1: every display sink is attached to a declared render root --

ATTACH = REPO / "tools" / "keybind_surfaces_attach.tsv"
KBD = "InfoViz.cs:BuildKeyboard"
OUTRO = "InfoLibrary.cs:ControlsOutro"
RESET_MENU = "harmony:Keybinds.cs:ResetMenuPatch.Postfix#2(CharacterSelectionInstance.ResetMenu)"
HOP = re.compile(r" \| | \|\| ")


@pytest.fixture(scope="module")
def attach4(graph3):
    """This tree's attachment derivation and its attachment manifest (the
    round-4 oracle has neither: every fix-4 test fails there)."""
    for name in ("derive_attach", "read_attach", "attach_sinks", "attach_problems", "RENDER_ROOTS", "hop_at"):
        assert hasattr(KS, name), "the oracle derives no attachment (%s)" % name
    st, cman, graph = graph3
    rman, _ = KS.read_readers(str(READERS))
    att = KS.derive_attach(st, KS.attach_sinks(st, graph, cman, rman))
    aman, probs = KS.read_attach(str(ATTACH))
    assert probs == [], probs
    return st, cman, att, aman


def test_h1_fix4_every_display_sink_has_a_recorded_chain_to_a_declared_root(attach4):
    # fix pass 5: a sink's chains are every path up its recorded hops; the
    # manifest's hop, end, cycle and sink rows must equal the derivation's
    st, cman, att, aman = attach4
    assert att["missing"] == [] and len(att["roots"]) == len(KS.RENDER_ROOTS), att["missing"]
    sinks = {c for (s, c), row in cman.items() if row[2] == "display"}
    assert sinks <= set(att["sinks"]), sorted(sinks - set(att["sinks"]))
    for s, rec in att["sinks"].items():
        assert rec["attached"], "orphan display sink %s" % s
        assert any(att["ends"][n].startswith(("root:", "unresolved:")) for n in rec["ends"]), s
    rows = KS.attach_rows(st.t, att)
    for kind in ("hop", "end", "cycle", "member", "sink"):
        assert rows[kind] == aman[kind], (kind, sorted(set(rows[kind]) ^ set(aman[kind]))[:3])


def test_h1_fix4_the_keyboard_guide_is_attached_through_the_controls_segment(attach4):
    st, cman, att, aman = attach4
    first = [KS._hop_token(st.t, h, False) for h in att["tr"]["up"][KBD]]
    assert first == ['dispatch[case "keyboard"]{keyboard}>InfoViz.cs:Dispatch'], first
    leg = att["legs"][(KBD, att["tr"]["up"][KBD][0].digest)]
    assert leg == "register:InfoViz.cs:Dispatch{keyboard}"
    regs = [KS._hop_token(st.t, h, False) for h in att["tr"]["up"][leg]]
    assert regs and all(r == "register[[0]/Category.Articles/Article{controls}.Segments=>/[1]]{keyboard}"
                                 ">InfoLibrary.cs:Categories" for r in regs), regs
    assert att["bkeys"] == {"keyboard"} and att["tables"] == {"InfoViz.cs:Dispatch": {"keyboard"}}


def test_h1_fix4_the_controls_outro_is_attached_by_both_controls_entries(attach4):
    st, cman, att, aman = attach4
    firsts = {KS._hop_token(st.t, h, False) for h in att["tr"]["up"][OUTRO]}
    assert firsts == {
        "entry[[0]/Category.Articles/Article{controls}.Body=>]>InfoLibrary.cs:Categories",
        "entry[[0]/Category.Articles/Article{controls}.Segments=>/[2]/Seg.T(#0)]>InfoLibrary.cs:Categories"}, firsts


def test_h1_fix4_a_chain_the_manifest_lacks_is_red(attach4, tmp_path):
    st, cman, att, aman = attach4
    rows = _rows(ATTACH)
    gone = [r for r in rows if r.startswith("hop\t%s\t" % KBD)]
    assert len(gone) == 1
    problems = _check(st, tmp_path, attach=[r for r in rows if r != gone[0]])
    d = gone[0].split("\t")[2]
    assert any(p.startswith("NEW attachment chain hop %s of display sink %s: " % (d, KBD)) for p in problems), problems[:5]


def test_h1_fix4_a_recorded_chain_the_source_does_not_derive_is_red(attach4, tmp_path):
    st, cman, att, aman = attach4
    rows = _rows(ATTACH) + ["\t".join(["hop", KBD, "0" * 16, "NativeUI.cs:BuildPage", "ref>NativeUI.cs:BuildPage"])]
    problems = _check(st, tmp_path, attach=rows)
    assert any(p.startswith("STALE attachment chain hop %s of display sink %s" % ("0" * 16, KBD)) for p in problems), \
        problems[:5]


def test_h1_fix4_a_sink_with_no_chain_to_a_declared_root_is_an_orphan(attach4, monkeypatch):
    # fix pass 5: the complete traversal reaches many roots and UNRESOLVED
    # ends from the guide, so the orphan is made by declaring no root, no
    # entry point and no reference at file scope (every path then ends
    # unreferenced)
    st, cman, att, aman = attach4
    up = KS.up_hops
    monkeypatch.setattr(KS, "RENDER_ROOTS", ())
    monkeypatch.setattr(KS, "entry_point", lambda t, key: None)
    monkeypatch.setattr(KS, "up_hops", lambda t, key: [h for h in up(t, key) if h.kind != "field"])
    cut = KS.derive_attach(st, {KBD})
    assert not cut["sinks"][KBD]["attached"], cut["sinks"][KBD]["roots"]
    assert set(cut["ends"].values()) <= {"unreferenced", "unregistered"}, set(cut["ends"].values())
    empty = {"root": {}, "hop": {}, "end": {}, "cycle": {}, "sink": {}, "unresolved": {}, "line": {}}
    problems = KS.attach_problems(str(REPO), st, cut, empty, {})
    assert any(p.startswith("ORPHAN display sink %s: no attachment chain to a declared render root" % KBD)
               for p in problems), problems[:5]


def test_h1_fix4_a_declared_root_that_is_not_one_member_is_red(attach4, monkeypatch, tmp_path):
    st, cman, att, aman = attach4
    monkeypatch.setattr(KS, "RENDER_ROOTS", KS.RENDER_ROOTS + (("NativeUI.cs", "NoSuchRoot", "a root that is gone"),))
    gone = KS.derive_attach(st, set())
    problems = KS.attach_problems(str(REPO), st, gone, aman, cman)
    assert "ROOT MISSING NativeUI.cs:NoSuchRoot: a declared render root is not one member of the tree" in problems
    rows = []
    for r in _rows(ATTACH):
        f = r.split("\t")
        if r.startswith("root\tCompetitiveUI.cs:DrawUI\t"):
            f[3] = "0" * 16
        rows.append("\t".join(f))
    monkeypatch.undo()
    problems = _check(st, tmp_path, attach=rows)
    assert any(p.startswith("ROOT ENTRY CHANGED CompetitiveUI.cs:DrawUI: entered from ref>Plugin.cs:OnGUI")
               for p in problems), problems[:5]


def test_h1_fix4_every_unresolved_hop_is_dispositioned_with_a_control_that_names_it(attach4):
    st, cman, att, aman = attach4
    # fix pass 5: the complete traversal reaches more UNRESOLVED ends; fix
    # pass 4's four keep their T8 controls (the fix-5 ends: FIX5_ENDS below)
    assert set(att["unresolved"]) == set(aman["unresolved"]) >= {
        RESET_MENU,
        "harmony:Keybinds.cs:OnEnablePatch.Postfix#3(CharacterSelectionInstance.OnEnable)",
        "harmony:Keybinds.cs:StartPickingPatch.Postfix#4(CharacterSelectionInstance.StartPicking)",
        "harmony:Keybinds.cs:ReadyUpPatch.Postfix#5(CharacterSelectionInstance.ReadyUp)"}
    for name in (RESET_MENU, "harmony:Keybinds.cs:OnEnablePatch.Postfix#3(CharacterSelectionInstance.OnEnable)",
                 "harmony:Keybinds.cs:StartPickingPatch.Postfix#4(CharacterSelectionInstance.StartPicking)",
                 "harmony:Keybinds.cs:ReadyUpPatch.Postfix#5(CharacterSelectionInstance.ReadyUp)"):
        assert aman["unresolved"][name][0].startswith(
            "backend/tests/test_client_keybinds.py::test_t8_each_prompt_postfix_has_its_target["), name
    for name, (ctl, note) in aman["unresolved"].items():
        assert KS.control_names(str(REPO), ctl, KS._unresolved_names(name)) is None, (name, ctl)
        assert note.strip(), name


# The sinks whose chains carry the ResetMenuPatch hop, as the check prints them
# (sorted, comma-joined). Fix 5's graph had ApplyJoin's chain only; at the
# merged v1.41.0 client tree the folded lanes' references join the InfoLibrary
# and keyboard sinks' subgraph to it, so the hop is on seven chains.
# CLIENT-FOLD-4-FIX1: Keybinds.cs:ApplyJoin's chain alone, measured by the attach tool after F2 wired the menu row's
# click in its making call: the Info sinks no longer go up through the row's Start to ResetMenu's postfix
RESET_MENU_CHAINS = ",".join(("Keybinds.cs:ApplyJoin",))


def test_h1_fix4_an_unresolved_hop_without_a_naming_control_is_red(attach4, tmp_path):
    st, cman, att, aman = attach4
    rows = [r for r in _rows(ATTACH) if not r.startswith("unresolved\t%s\t" % RESET_MENU)]
    problems = _check(st, tmp_path, attach=rows)
    assert any(p.startswith("UNRESOLVED hop %s (on the chains of %s) has no disposition" % (RESET_MENU, RESET_MENU_CHAINS))
               for p in problems), problems[:5]
    for ctl, why in (("backend/tests/test_client_keybinds_fix2.py::test_m3_the_live_store_has_no_silent_write",
                      "does not name ResetMenuPatch"),
                     ("backend/tests/test_no_such_control.py::test_x", "control file backend/tests/test_no_such_control.py missing")):
        rows = []
        for r in _rows(ATTACH):
            f = r.split("\t")
            if r.startswith("unresolved\t%s\t" % RESET_MENU):
                f[2] = ctl
            rows.append("\t".join(f))
        problems = _check(st, tmp_path, attach=rows)
        assert any(p.startswith("UNRESOLVED hop %s: " % RESET_MENU) and why in p for p in problems), (ctl, problems[:5])


def test_h1_fix4_a_retired_consumer_referenced_again_is_red(attach4, tmp_path):
    st, cman, att, aman = attach4
    assert cman[("NativeUI.Keybinds.cs:KeybindRowFace", "CompetitiveUI.cs:DrawMatchFoundStuckOverlay")][2] == "retired"
    rows = []
    for r in _rows(CALLERS):
        f = r.split("\t")
        if r.startswith("NativeUI.Keybinds.cs:KeybindRowFace\tCompetitiveUI.cs:DrawChatInput\t"):
            f[4] = "retired"
        rows.append("\t".join(f))
    problems = _check(st, tmp_path, callers=rows)
    assert any(p.startswith("RETIRED consumer CompetitiveUI.cs:DrawChatInput of NativeUI.Keybinds.cs:KeybindRowFace "
                            "is referenced again") for p in problems), problems[:5]


def test_h1_fix4_the_binding_visual_table_must_equal_the_derived_set(attach4):
    st, cman, att, aman = attach4
    wrong = dict(att, tables={"InfoViz.cs:Dispatch": {"keyboard", "grow-curve"}})
    problems = KS.attach_problems(str(REPO), st, wrong, aman, cman)
    assert any(p.startswith("BINDING VISUALS DIFFER at InfoViz.cs:Dispatch: the table declares grow-curve,keyboard")
               for p in problems), problems[:5]


SYNTH = """internal static class Lib
{
    internal struct Seg { public string Viz; public static Seg V(string k) => new Seg { Viz = k }; }
    internal sealed class Art { public string Key; public System.Func<string> Body; }
    internal static Art[] Arts => new[] { new Art { Key = "first" }, new Art { Key = "a", Body = () => Sink() } };
    internal static string Sink() { return "x"; }
    internal static object Pick(string key)
    {
        switch (key)
        {
            case "kb": return Sink();
            default: return null;
        }
    }
    internal static void Reg(System.Action<System.Func<string>> on) { on(Sink); }
    internal static void Plain() { var s = Sink(); }
}
"""


def test_h1_fix4_each_hop_kind_is_classified_with_its_context(tmp_path):
    (tmp_path / "plugin").mkdir()
    (tmp_path / "tools").mkdir()
    (tmp_path / "plugin" / "Lib.cs").write_text(SYNTH, encoding="utf-8")
    (tmp_path / "tools" / "i18n_extract.py").write_bytes((REPO / "tools" / "i18n_extract.py").read_bytes())
    t = KS.Tree(str(tmp_path))
    got = {(h.consumer, h.kind, h.ctx, h.key) for h in KS.up_hops(t, "Lib.cs:Sink")}
    assert got == {
        ("Lib.cs:Arts", "entry", "Art{a}.Body=>", None),
        ("Lib.cs:Pick", "dispatch", 'case "kb"', "kb"),
        ("Lib.cs:Reg", "delegate", "on(#0)/&", None),
        ("Lib.cs:Plain", "ref", "", None)}, got


# ---- fix pass 5 (round 5 H1): the complete, cycle-safe attachment traversal ----

# R5H1 (a): the six-hop path the round-4 bound printed DEAD and left unhashed
# (plugin/InfoLibrary.cs:67,186-187; plugin/NativeUI.cs:3458,14734,15030,15061)
PATH5 = ("InfoLibrary.cs:ControlsOutro", "InfoLibrary.cs:Categories", "InfoLibrary.cs:Find",
         "NativeUI.cs:InfoArticleMatches", "NativeUI.cs:ApplyInfoNavFilter", "NativeUI.cs:BuildInfoTab",
         "NativeUI.cs:BuildPage")

# R5H1 (c): every (sink, member) the round-4 oracle printed "#DEAD ... (beyond
# the bound)" (item17-fix4-oracle.log lines 736-845): 22 paths
DEAD4 = [(s, m) for s in ("InfoLibrary.cs:ControlsOutro", "InfoLibrary.cs:Cosmetics", "InfoLibrary.cs:Spectating",
                          "InfoLibrary.cs:StartHere", "InfoLibrary.cs:VanillaBugs")
         for m in ("NativeUI.cs:ApplyInfoNavFilter", "NativeUI.cs:SwitchTab", "NativeUI.cs:Tick")]
DEAD4 += [("Keybinds.cs:OnRoundStart", "GameStateWatcher.cs:Initialize")]
DEAD4 += [("TabStatsOverlay.cs:EnsureLocaleStrings", m) for m in (
    "NativeUI.cs:BuildFfaCardsText", "NativeUI.cs:BuildOvtRecentRowText", "NativeUI.cs:BuildTeamCardsTooltipBody",
    "NativeUI.cs:CardsPlusBuildBody", "NativeUI.cs:TeamColumnHasBuild", "SessionReportView.cs:MeasureBlock")]


def _hop_between(att, aman, lower, upper):
    """The derived hop keys (lower, digest) from lower up to upper that the
    manifest records with the same upper member."""
    return sorted(k for k, (n, h) in att["hops"].items()
                  if n == lower and KS._upper(h) == upper and aman["hop"].get(k, (None,))[0] == upper)


def test_h1_fix5_the_six_hop_controls_outro_path_is_manifested_and_hashed(attach4):
    st, cman, att, aman = attach4
    sink = att["sinks"][PATH5[0]]
    assert sink["attached"], PATH5[0]
    for lower, upper in zip(PATH5, PATH5[1:]):
        keys = _hop_between(att, aman, lower, upper)
        assert keys, "no manifested hop %s > %s" % (lower, upper)
        assert set(keys) <= sink["hops"], (lower, upper)
    assert att["ends"][PATH5[-1]] == "root:" + PATH5[-1]
    assert aman["end"][PATH5[-1]] == "root:" + PATH5[-1]
    rows = KS.attach_rows(st.t, att)
    assert rows["sink"][PATH5[0]] == aman["sink"][PATH5[0]]


def test_h1_fix5_the_traversal_is_complete_and_the_round4_dead_paths_are_manifested(attach4):
    st, cman, att, aman = attach4
    assert att["truncated"] == [], att["truncated"][:3]
    assert not hasattr(KS, "ATTACH_BOUND"), "a hop bound is back"
    assert len(DEAD4) == 22
    for s, m in DEAD4:
        rec = att["sinks"][s]
        assert m in rec["nodes"], (s, m)
        assert m in att["tr"]["up"], "%s is reached from %s and never expanded" % (m, s)
        mine = [k for k in rec["hops"] if k[0] == m]
        assert mine or m in rec["ends"], (s, m)
        assert all(k in aman["hop"] for k in mine), (s, m)


def test_h1_fix5_a_truncated_traversal_is_red_and_names_its_path(attach4):
    st, cman, att, aman = attach4
    small = KS.derive_attach(st, [PATH5[0]], budget=3)
    assert small["truncated"], "a budget of three members truncated nothing"
    empty = {"root": {}, "hop": {}, "end": {}, "cycle": {}, "sink": {}, "unresolved": {}, "line": {}}
    probs = KS.attach_problems(str(REPO), st, small, empty, {})
    trunc = [p for p in probs if p.startswith("TRUNCATED attachment traversal at ")]
    assert len(trunc) == len(small["truncated"]), probs[:3]
    for (n, trail), p in zip(small["truncated"], trunc):
        assert trail.startswith(PATH5[0] + " <- ") and trail.endswith(" <- " + n), trail
        assert ("reached by the path %s and never expanded" % trail) in p, p


CYCLIC = """internal static class Lib
{
    internal static string Sink() { return "x"; }
    internal static string A(int n) { return n > 0 ? B(n - 1) : Sink(); }
    internal static string B(int n) { return A(n); }
    internal static string Root() { return A(3); }
}
"""


def _synthetic(tmp_path, monkeypatch, src, root):
    (tmp_path / "plugin").mkdir()
    (tmp_path / "tools").mkdir()
    (tmp_path / "plugin" / "Lib.cs").write_text(src, encoding="utf-8")
    (tmp_path / "tools" / "i18n_extract.py").write_bytes((REPO / "tools" / "i18n_extract.py").read_bytes())
    monkeypatch.setattr(KS, "RENDER_ROOTS", (("Lib.cs", root, "the synthetic root"),))
    monkeypatch.setattr(KS, "DISPATCHERS", ())

    class St:
        pass
    st = St()
    st.t = KS.Tree(str(tmp_path))
    return st


def test_h1_fix5_a_cyclic_graph_terminates_and_records_its_cycle_end(tmp_path, monkeypatch):
    # R5H1 (d): A and B call each other; the traversal expands each once,
    # ends, and records the hops that close the cycle as cycle rows
    st = _synthetic(tmp_path, monkeypatch, CYCLIC, "Root")
    att = KS.derive_attach(st, ["Lib.cs:Sink"], budget=50)
    assert att["truncated"] == []
    assert att["ends"] == {"Lib.cs:Root": "root:Lib.cs:Root"}, att["ends"]
    cyc = {(n, KS._upper(att["hops"][(n, d)][1])) for (n, d) in att["cycles"]}
    assert cyc == {("Lib.cs:A", "Lib.cs:B"), ("Lib.cs:B", "Lib.cs:A")}, cyc
    assert att["sinks"]["Lib.cs:Sink"]["attached"]
    rows = KS.attach_rows(st.t, att)
    assert set(rows["cycle"]) == set(att["cycles"]) and len(rows["cycle"]) == 2, rows["cycle"]
    lines = KS.attach_lines(st.t, att, {"root": {"Lib.cs:Root": (0, "", "n")}, "unresolved": {}})
    assert sorted(x.split("\t")[1] for x in lines if x.startswith("cycle\t")) == ["Lib.cs:A", "Lib.cs:B"], lines


def test_h1_fix5_a_manifest_without_its_cycle_ends_is_red(attach4, tmp_path):
    st, cman, att, aman = attach4
    assert att["cycles"], "the tree's traversal closes no cycle"
    rows = _rows(ATTACH)
    cut = [r for r in rows if not r.startswith("cycle\t")]
    assert len(rows) - len(cut) == len(att["cycles"])
    problems = _check(st, tmp_path, attach=cut)
    assert sum(1 for p in problems if p.startswith("NEW attachment cycle hop ")) == len(att["cycles"]), problems[:3]


DEEP = 200     # the tree's deepest first-reach path is 32 hops at the fix tip


def test_h1_fix5_no_hop_bound_a_two_hundred_hop_chain_is_recorded_whole(tmp_path, monkeypatch):
    body = ["internal static class Lib", "{", "    internal static string Sink() { return \"x\"; }",
            "    internal static string C1() { return Sink(); }"]
    body += ["    internal static string C%d() { return C%d(); }" % (i, i - 1) for i in range(2, DEEP + 1)]
    body += ["    internal static string Root() { return C%d(); }" % DEEP, "}", ""]
    st = _synthetic(tmp_path, monkeypatch, "\n".join(body), "Root")
    att = KS.derive_attach(st, ["Lib.cs:Sink"])
    assert att["truncated"] == []
    assert att["sinks"]["Lib.cs:Sink"]["attached"]
    assert len(att["hops"]) == DEEP + 1, len(att["hops"])
    assert att["ends"] == {"Lib.cs:Root": "root:Lib.cs:Root"}, att["ends"]


# ---- merged hold 3 (Codex client merged round 1 H1): the normalized
# full-member digest. A hop pins the one statement that holds its reference;
# at plugin/NativeUI.cs ApplyInfoNavFilter, `bool all = q.Length == 0;` made
# unconditionally true short-circuits `bool vis = all || InfoArticleMatches(...)`
# and suppresses the binding-dependent search path while that statement, its
# hop row and (at T) the sink digest stay the same. The fixture below has the
# same shape: Sink <- Matches <- Filter (the guard and the short-circuit) <- Update.

ADJACENT = """internal static class Lib
{
    internal static string Q = "";
    internal static string Sink() { return "x"; }
    internal static bool Matches(string q) { return Sink().Contains(q); }
    internal static void Filter()
    {
        string q = Q.Trim();
        bool all = q.Length == 0;
        int total = 0;
        for (int i = 0; i < 3; i++)
        {
            bool vis = all || Matches(q);
            Show(i, vis);
            if (!vis) continue;
            total++;
        }
    }
    internal static void Show(int i, bool v) { }
    internal static void Update() { Filter(); }
}
"""

# (label, old, new, red?): the two adjacent-guard edits of the hold-3 red
# control (the report's edit, then a reordered early exit), and the negative
# controls (a comment and whitespace edit the normalization removes; an edit in
# Show, a member Filter calls that no path crosses: outside every traversed
# member, the stated bound)
ADJACENT_EDITS = [
    ("guard made unconditionally true", "bool all = q.Length == 0;", "bool all = true;", True),
    ("early exit reordered", "            Show(i, vis);\n            if (!vis) continue;\n",
     "            if (!vis) continue;\n            Show(i, vis);\n", True),
    ("comment and whitespace only", "        int total = 0;\n", "        int   total = 0;  // a count\n", False),
    ("edit outside every traversed member", "internal static void Show(int i, bool v) { }",
     "internal static void Show(int i, bool v) { if (v) return; }", False),
]


def _adjacent_state(tmp_path, monkeypatch, src):
    d = tmp_path / ("t%d" % len(list(tmp_path.iterdir())))
    d.mkdir()
    return _synthetic(d, monkeypatch, src, "Update")


@pytest.mark.parametrize("label,old,new,red", ADJACENT_EDITS, ids=[e[0].replace(" ", "-") for e in ADJACENT_EDITS])
def test_hold3_an_adjacent_control_flow_edit_in_a_traversed_member_is_red(tmp_path, monkeypatch, label, old, new, red):
    st = _adjacent_state(tmp_path, monkeypatch, ADJACENT)
    base = KS.derive_attach(st, ["Lib.cs:Sink"])
    assert base["sinks"]["Lib.cs:Sink"]["attached"] and base["truncated"] == []
    assert {"Lib.cs:Sink", "Lib.cs:Matches", "Lib.cs:Filter", "Lib.cs:Update"} <= set(base["sinks"]["Lib.cs:Sink"]["members"])
    assert "Lib.cs:Show" not in base["sinks"]["Lib.cs:Sink"]["nodes"]
    p = tmp_path / "attach.tsv"
    p.write_text("\n".join(KS.attach_lines(st.t, base, {"root": {"Lib.cs:Update": (0, "", "the synthetic root")},
                                                         "unresolved": {}})), encoding="utf-8")
    aman, probs = KS.read_attach(str(p))
    assert probs == [] and set(aman["member"]) == set(base["sinks"]["Lib.cs:Sink"]["members"]), probs
    # the unedited fixture is GREEN against its own manifest
    assert KS.attach_problems(str(tmp_path), st, base, aman, {}) == []
    assert ADJACENT.count(old) == 1, label
    st2 = _adjacent_state(tmp_path, monkeypatch, ADJACENT.replace(old, new))
    cut = KS.derive_attach(st2, ["Lib.cs:Sink"])
    rows = KS.attach_rows(st2.t, cut)
    problems = KS.attach_problems(str(tmp_path), st2, cut, aman, {})
    if not red:
        assert problems == [], (label, problems)
        return
    # the statement-level pins alone do not see the edit: every hop, end and
    # cycle row is unchanged (the round-1 false green) ...
    for kind in ("hop", "end", "cycle"):
        assert rows[kind] == aman[kind], (label, kind)
    # ... and the member digest turns it RED, naming the member and the sink
    assert any(x.startswith("MEMBER BODY CHANGED Lib.cs:Filter: ") and "display sink(s) Lib.cs:Sink:" in x
               for x in problems), (label, problems)
    assert any(x.startswith("SINK CHANGED display sink Lib.cs:Sink: ") for x in problems), (label, problems)
    assert not any("Lib.cs:Matches" in x or "Lib.cs:Update" in x for x in problems if x.startswith("MEMBER")), problems


def test_hold3_every_traversed_member_of_the_six_hop_path_is_hashed_into_its_sink(attach4):
    st, cman, att, aman = attach4
    sink = att["sinks"][PATH5[0]]
    for n in PATH5:
        assert n in sink["members"], n
        assert aman["member"][n] == sink["members"][n] == KS.member_body_digest(st.t, n), n
    rows = KS.attach_rows(st.t, att)
    assert set(rows["member"]) == {n for rec in att["sinks"].values() for n in rec["members"]}
    assert all(not (n.startswith(("field:", "register:"))) for n in rows["member"])


# Every UNRESOLVED end the complete traversal reaches beyond fix pass 4's
# four Harmony ends: (id, end name, the member it ends at). Its control in
# tools/keybind_surfaces_attach.tsv is test_h1_fix5_each_unresolved_end_is_pinned_in_source[id].
FIX5_ENDS = [
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-l2', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[l2]', 'NativeUI.SettingsDrive.cs:DriveL2'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-l3', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[l3]', 'NativeUI.SettingsDrive.cs:DriveL3'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-l6', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[l6]', 'NativeUI.SettingsDrive.cs:DriveL6'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-t4', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[t4]', 'NativeUI.SettingsDrive.cs:DriveT4'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-t5b', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[t5b]', 'NativeUI.SettingsDrive.cs:DriveT5b'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-t5g', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[t5g]', 'NativeUI.SettingsDrive.cs:DriveT5g'),
    ('dispatch-SettingsDescriptorWriters.g.cs-InvokeReset-SHeavyFont', 'dispatch:SettingsDescriptorWriters.g.cs:InvokeReset[SHeavyFont]', 'NativeUI.cs:SetUiHeavyFont'),
    ('harmony-FfaMode.cs-GMArmsRace_DoStartGame_Ffa_Patch.Prefix-4-GM_ArmsRace.DoStartGame', 'harmony:FfaMode.cs:GMArmsRace_DoStartGame_Ffa_Patch.Prefix#4(GM_ArmsRace.DoStartGame)', 'FfaMode.cs:Prefix#4'),
    ('harmony-FfaMode.cs-GMArmsRace_NextRound_Ffa_Patch.Prefix-3-GM_ArmsRace.RPCA_NextRound', 'harmony:FfaMode.cs:GMArmsRace_NextRound_Ffa_Patch.Prefix#3(GM_ArmsRace.RPCA_NextRound)', 'FfaMode.cs:Prefix#3'),
    ('harmony-FfaMode.cs-GMArmsRace_PlayerDied_Ffa_Patch.Prefix-1-GM_ArmsRace.PlayerDied', 'harmony:FfaMode.cs:GMArmsRace_PlayerDied_Ffa_Patch.Prefix#1(GM_ArmsRace.PlayerDied)', 'FfaMode.cs:Prefix#1'),
    ('harmony-FfaMode.cs-GeneralInput_FfaSpawnGrace_Patch.Postfix-2-GeneralInput.Update', 'harmony:FfaMode.cs:GeneralInput_FfaSpawnGrace_Patch.Postfix#2(GeneralInput.Update)', 'FfaMode.cs:Postfix#2'),
    ('harmony-FfaMode.cs-LineRangeEffect_FfaOwnerExclusion_Patch.Prefix-9-LineRangeEffect.Update', 'harmony:FfaMode.cs:LineRangeEffect_FfaOwnerExclusion_Patch.Prefix#9(LineRangeEffect.Update)', 'FfaMode.cs:Prefix#9'),
    ('harmony-FfaMode.cs-MapManager_GetSpawnPoints_FfaShuffle_Patch.Postfix-1-MapManager.GetSpawnPoints', 'harmony:FfaMode.cs:MapManager_GetSpawnPoints_FfaShuffle_Patch.Postfix#1(MapManager.GetSpawnPoints)', 'FfaMode.cs:Postfix#1'),
    ('harmony-FfaMode.cs-NCH_OnPlayerLeftRoom_Ffa_Patch.Prefix-6-NetworkConnectionHandler.OnPlayerLeftRoom', 'harmony:FfaMode.cs:NCH_OnPlayerLeftRoom_Ffa_Patch.Prefix#6(NetworkConnectionHandler.OnPlayerLeftRoom)', 'FfaMode.cs:Prefix#6'),
    ('harmony-FfaMode.cs-PlayerManager_GetClosestPlayerInTeam_Ffa_Patch.Prefix-8-PlayerManager.GetClosestPlayerInTeam', 'harmony:FfaMode.cs:PlayerManager_GetClosestPlayerInTeam_Ffa_Patch.Prefix#8(PlayerManager.GetClosestPlayerInTeam)', 'FfaMode.cs:Prefix#8'),
    ('harmony-FfaMode.cs-PlayerManager_GetOtherPlayer_Ffa_Patch.Prefix-7-PlayerManager.GetOtherPlayer', 'harmony:FfaMode.cs:PlayerManager_GetOtherPlayer_Ffa_Patch.Prefix#7(PlayerManager.GetOtherPlayer)', 'FfaMode.cs:Prefix#7'),
    ('harmony-FfaMode.cs-PlayerManager_PlayerDied_Ffa_Patch.Prefix-2-PlayerManager.PlayerDied', 'harmony:FfaMode.cs:PlayerManager_PlayerDied_Ffa_Patch.Prefix#2(PlayerManager.PlayerDied)', 'FfaMode.cs:Prefix#2'),
    ('harmony-FfaMode.cs-WeaponHandler_FfaSpawnGrace_Patch.Prefix-10-WeaponHandler.Attack', 'harmony:FfaMode.cs:WeaponHandler_FfaSpawnGrace_Patch.Prefix#10(WeaponHandler.Attack)', 'FfaMode.cs:Prefix#10'),
    ('harmony-GameLocaleInjector.cs-GameLocaleOptionsInitPatch.Finalizer-OptionsData.InitializeLocalization', 'harmony:GameLocaleInjector.cs:GameLocaleOptionsInitPatch.Finalizer(OptionsData.InitializeLocalization)', 'GameLocaleInjector.cs:Finalizer'),
    ('harmony-GameLocaleInjector.cs-GameLocaleOptionsInitPatch.Postfix-OptionsData.InitializeLocalization', 'harmony:GameLocaleInjector.cs:GameLocaleOptionsInitPatch.Postfix(OptionsData.InitializeLocalization)', 'GameLocaleInjector.cs:Postfix'),
    ('harmony-Gate0TriggerWiringProbe.cs-Gate0TriggerWiringProbe.AfterStart', 'harmony:Gate0TriggerWiringProbe.cs:Gate0TriggerWiringProbe.AfterStart(?)', 'Gate0TriggerWiringProbe.cs:AfterStart'),
    ('harmony-HealBarOverlay.cs-HealthHandler_HealOverlayReviveReset_Patch.Postfix-2-HealthHandler.Revive', 'harmony:HealBarOverlay.cs:HealthHandler_HealOverlayReviveReset_Patch.Postfix#2(HealthHandler.Revive)', 'HealBarOverlay.cs:Postfix#2'),
    ('harmony-HitEvidence.cs-HitEvidence_BlockPatch.Finalizer-5-Block.RPCA_DoBlock', 'harmony:HitEvidence.cs:HitEvidence_BlockPatch.Finalizer#5(Block.RPCA_DoBlock)', 'HitEvidence.cs:Finalizer#5'),
    ('harmony-HitEvidence.cs-HitEvidence_BlockPatch.Prefix-3-Block.RPCA_DoBlock', 'harmony:HitEvidence.cs:HitEvidence_BlockPatch.Prefix#3(Block.RPCA_DoBlock)', 'HitEvidence.cs:Prefix#3'),
    ('harmony-HitEvidence.cs-HitEvidence_DamagePatch.Finalizer-2-HealthHandler.RPCA_SendTakeDamage', 'harmony:HitEvidence.cs:HitEvidence_DamagePatch.Finalizer#2(HealthHandler.RPCA_SendTakeDamage)', 'HitEvidence.cs:Finalizer#2'),
    ('harmony-HitEvidence.cs-HitEvidence_DotPatch.Finalizer-4-HealthHandler.DoDamage', 'harmony:HitEvidence.cs:HitEvidence_DotPatch.Finalizer#4(HealthHandler.DoDamage)', 'HitEvidence.cs:Finalizer#4'),
    ('harmony-HitEvidence.cs-HitEvidence_ExecuteRpcPatch.Prefix-1', 'harmony:HitEvidence.cs:HitEvidence_ExecuteRpcPatch.Prefix#1(?)', 'HitEvidence.cs:Prefix#1'),
    ('harmony-HitEvidence.cs-HitEvidence_FfaDoStartGamePatch.Finalizer-11-GM_ArmsRace.DoStartGame', 'harmony:HitEvidence.cs:HitEvidence_FfaDoStartGamePatch.Finalizer#11(GM_ArmsRace.DoStartGame)', 'HitEvidence.cs:Finalizer#11'),
    ('harmony-HitEvidence.cs-HitEvidence_ForcePatch.Finalizer-3-HealthHandler.RPCA_SendTakeForce', 'harmony:HitEvidence.cs:HitEvidence_ForcePatch.Finalizer#3(HealthHandler.RPCA_SendTakeForce)', 'HitEvidence.cs:Finalizer#3'),
    ('harmony-HitEvidence.cs-HitEvidence_ImpactPatch.Finalizer-9-ProjectileHit.RPCA_DoHit', 'harmony:HitEvidence.cs:HitEvidence_ImpactPatch.Finalizer#9(ProjectileHit.RPCA_DoHit)', 'HitEvidence.cs:Finalizer#9'),
    ('harmony-HitEvidence.cs-HitEvidence_ImpactPatch.Prefix-4-ProjectileHit.RPCA_DoHit', 'harmony:HitEvidence.cs:HitEvidence_ImpactPatch.Prefix#4(ProjectileHit.RPCA_DoHit)', 'HitEvidence.cs:Prefix#4'),
    ('harmony-HitEvidence.cs-HitEvidence_SpawnAmmoPatch.Finalizer-6-ProjectileInit.RPCA_Init', 'harmony:HitEvidence.cs:HitEvidence_SpawnAmmoPatch.Finalizer#6(ProjectileInit.RPCA_Init)', 'HitEvidence.cs:Finalizer#6'),
    ('harmony-HitEvidence.cs-HitEvidence_SpawnNoAmmoPatch.Finalizer-7-ProjectileInit.RPCA_Init_noAmmoUse', 'harmony:HitEvidence.cs:HitEvidence_SpawnNoAmmoPatch.Finalizer#7(ProjectileInit.RPCA_Init_noAmmoUse)', 'HitEvidence.cs:Finalizer#7'),
    ('harmony-HitEvidence.cs-HitEvidence_SpawnSeparatePatch.Finalizer-8-ProjectileInit.RPCA_Init_SeparateGun', 'harmony:HitEvidence.cs:HitEvidence_SpawnSeparatePatch.Finalizer#8(ProjectileInit.RPCA_Init_SeparateGun)', 'HitEvidence.cs:Finalizer#8'),
    ('harmony-HitEvidence.cs-HitEvidence_StartGamePatch.Finalizer-10-GM_ArmsRace.StartGame', 'harmony:HitEvidence.cs:HitEvidence_StartGamePatch.Finalizer#10(GM_ArmsRace.StartGame)', 'HitEvidence.cs:Finalizer#10'),
    ('harmony-IdentityClockEvidence.cs-IdentityClock_ExecuteRpcPatch.Prefix-1', 'harmony:IdentityClockEvidence.cs:IdentityClock_ExecuteRpcPatch.Prefix#1(?)', 'IdentityClockEvidence.cs:Prefix#1'),
    ('harmony-IdentityClockEvidence.cs-IdentityClock_MovePlayersPatch.Prefix-3-PlayerManager.MovePlayers', 'harmony:IdentityClockEvidence.cs:IdentityClock_MovePlayersPatch.Prefix#3(PlayerManager.MovePlayers)', 'IdentityClockEvidence.cs:Prefix#3'),
    ('harmony-IdentityClockEvidence.cs-IdentityClock_MovementPatch.Postfix-SyncPlayerMovement.OnPhotonSerializeView', 'harmony:IdentityClockEvidence.cs:IdentityClock_MovementPatch.Postfix(SyncPlayerMovement.OnPhotonSerializeView)', 'IdentityClockEvidence.cs:Postfix'),
    ('harmony-IdentityClockEvidence.cs-IdentityClock_MovementPatch.Prefix-4-SyncPlayerMovement.OnPhotonSerializeView', 'harmony:IdentityClockEvidence.cs:IdentityClock_MovementPatch.Prefix#4(SyncPlayerMovement.OnPhotonSerializeView)', 'IdentityClockEvidence.cs:Prefix#4'),
    ('harmony-IdentityClockEvidence.cs-IdentityClock_PointStartPatch.Prefix-2-MapManager.RPCA_CallInNewMapAndMovePlayers', 'harmony:IdentityClockEvidence.cs:IdentityClock_PointStartPatch.Prefix#2(MapManager.RPCA_CallInNewMapAndMovePlayers)', 'IdentityClockEvidence.cs:Prefix#2'),
    ('harmony-Keybinds.cs-CharacterReadyPatch.Cleanup-3-CharacterSelectionInstance.Update', 'harmony:Keybinds.cs:CharacterReadyPatch.Cleanup#3(CharacterSelectionInstance.Update)', 'Keybinds.cs:Cleanup#3'),
    ('harmony-Keybinds.cs-CharacterReadyPatch.Transpiler-2-CharacterSelectionInstance.Update', 'harmony:Keybinds.cs:CharacterReadyPatch.Transpiler#2(CharacterSelectionInstance.Update)', 'Keybinds.cs:Transpiler#2'),
    ('harmony-Keybinds.cs-KeyboardFactoryPatch.Cleanup-1-PlayerActions.CreateWithKeyboardBindings', 'harmony:Keybinds.cs:KeyboardFactoryPatch.Cleanup#1(PlayerActions.CreateWithKeyboardBindings)', 'Keybinds.cs:Cleanup#1'),
    ('harmony-Keybinds.cs-KeyboardFactoryPatch.Postfix-1-PlayerActions.CreateWithKeyboardBindings', 'harmony:Keybinds.cs:KeyboardFactoryPatch.Postfix#1(PlayerActions.CreateWithKeyboardBindings)', 'Keybinds.cs:Postfix#1'),
    ('harmony-Keybinds.cs-LobbyReadyPatch.Cleanup-2-PlayerAssigner.LateUpdate', 'harmony:Keybinds.cs:LobbyReadyPatch.Cleanup#2(PlayerAssigner.LateUpdate)', 'Keybinds.cs:Cleanup#2'),
    ('harmony-Keybinds.cs-LobbyReadyPatch.Transpiler-1-PlayerAssigner.LateUpdate', 'harmony:Keybinds.cs:LobbyReadyPatch.Transpiler#1(PlayerAssigner.LateUpdate)', 'Keybinds.cs:Transpiler#1'),
    ('harmony-Keybinds.cs-MapArtPatch.Cleanup-4-ArtHandler.Update', 'harmony:Keybinds.cs:MapArtPatch.Cleanup#4(ArtHandler.Update)', 'Keybinds.cs:Cleanup#4'),
    ('harmony-Keybinds.cs-MapArtPatch.Transpiler-3-ArtHandler.Update', 'harmony:Keybinds.cs:MapArtPatch.Transpiler#3(ArtHandler.Update)', 'Keybinds.cs:Transpiler#3'),
    ('harmony-Keybinds.cs-OnEnablePatch.Cleanup-6-CharacterSelectionInstance.OnEnable', 'harmony:Keybinds.cs:OnEnablePatch.Cleanup#6(CharacterSelectionInstance.OnEnable)', 'Keybinds.cs:Cleanup#6'),
    ('harmony-Keybinds.cs-ReadyUpPatch.Cleanup-8-CharacterSelectionInstance.ReadyUp', 'harmony:Keybinds.cs:ReadyUpPatch.Cleanup#8(CharacterSelectionInstance.ReadyUp)', 'Keybinds.cs:Cleanup#8'),
    ('harmony-Keybinds.cs-ResetMenuPatch.Cleanup-5-CharacterSelectionInstance.ResetMenu', 'harmony:Keybinds.cs:ResetMenuPatch.Cleanup#5(CharacterSelectionInstance.ResetMenu)', 'Keybinds.cs:Cleanup#5'),
    ('harmony-Keybinds.cs-StartPickingPatch.Cleanup-7-CharacterSelectionInstance.StartPicking', 'harmony:Keybinds.cs:StartPickingPatch.Cleanup#7(CharacterSelectionInstance.StartPicking)', 'Keybinds.cs:Cleanup#7'),
    ('harmony-MusicEngine.cs-MusicSuppressionPatch.PlayIngamePrefix', 'harmony:MusicEngine.cs:MusicSuppressionPatch.PlayIngamePrefix(?)', 'MusicEngine.cs:PlayIngamePrefix'),
    ('harmony-MusicEngine.cs-MusicSuppressionPatch.PlayMainMenuPrefix', 'harmony:MusicEngine.cs:MusicSuppressionPatch.PlayMainMenuPrefix(?)', 'MusicEngine.cs:PlayMainMenuPrefix'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSerializationObserverPatch.AfterSpectatorMute', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSerializationObserverPatch.AfterSpectatorMute(?)', 'NetworkReplicaDiagnostics.cs:AfterSpectatorMute'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSerializationObserverPatch.Prefix-1', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSerializationObserverPatch.Prefix#1(?)', 'NetworkReplicaDiagnostics.cs:Prefix#1'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSerializationObserverPatch.Transpiler', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSerializationObserverPatch.Transpiler(?)', 'NetworkReplicaDiagnostics.cs:Transpiler'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorActivationPatch.Cleanup-5', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorActivationPatch.Cleanup#5(?)', 'NetworkReplicaDiagnostics.cs:Cleanup#5'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorActivationPatch.Postfix-3', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorActivationPatch.Postfix#3(?)', 'NetworkReplicaDiagnostics.cs:Postfix#3'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorBoundaryPatch.Cleanup-4', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorBoundaryPatch.Cleanup#4(?)', 'NetworkReplicaDiagnostics.cs:Cleanup#4'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorBoundaryPatch.Postfix-2', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorBoundaryPatch.Postfix#2(?)', 'NetworkReplicaDiagnostics.cs:Postfix#2'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorFfaTerminalPatch.Postfix-1', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorFfaTerminalPatch.Postfix#1(?)', 'NetworkReplicaDiagnostics.cs:Postfix#1'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorGmTerminalPatch.Cleanup-2', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorGmTerminalPatch.Cleanup#2(?)', 'NetworkReplicaDiagnostics.cs:Cleanup#2'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorGmTerminalPatch.Prefix-2', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorGmTerminalPatch.Prefix#2(?)', 'NetworkReplicaDiagnostics.cs:Prefix#2'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorRoundEndPatch.Cleanup-6', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorRoundEndPatch.Cleanup#6(?)', 'NetworkReplicaDiagnostics.cs:Cleanup#6'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorRoundEndPatch.Prefix-4', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorRoundEndPatch.Prefix#4(?)', 'NetworkReplicaDiagnostics.cs:Prefix#4'),
    ('harmony-NetworkReplicaDiagnostics.cs-NetworkReplicaSpectatorSnapshotPatch.Postfix-4', 'harmony:NetworkReplicaDiagnostics.cs:NetworkReplicaSpectatorSnapshotPatch.Postfix#4(?)', 'NetworkReplicaDiagnostics.cs:Postfix#4'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_DispatchDepthPatch.Prefix-2', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_DispatchDepthPatch.Prefix#2(?)', 'NetworkSeatTelemetry.cs:Prefix#2'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_LifecycleDiePatch.Finalizer-2-HealthHandler.RPCA_Die', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_LifecycleDiePatch.Finalizer#2(HealthHandler.RPCA_Die)', 'NetworkSeatTelemetry.cs:Finalizer#2'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_LifecycleDiePatch.Postfix-3-HealthHandler.RPCA_Die', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_LifecycleDiePatch.Postfix#3(HealthHandler.RPCA_Die)', 'NetworkSeatTelemetry.cs:Postfix#3'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_LifecyclePhoenixPatch.Finalizer-3-HealthHandler.RPCA_Die_Phoenix', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_LifecyclePhoenixPatch.Finalizer#3(HealthHandler.RPCA_Die_Phoenix)', 'NetworkSeatTelemetry.cs:Finalizer#3'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_LifecyclePhoenixPatch.Postfix-4-HealthHandler.RPCA_Die_Phoenix', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_LifecyclePhoenixPatch.Postfix#4(HealthHandler.RPCA_Die_Phoenix)', 'NetworkSeatTelemetry.cs:Postfix#4'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_LifecycleRevivePatch.Finalizer-4-HealthHandler.Revive', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_LifecycleRevivePatch.Finalizer#4(HealthHandler.Revive)', 'NetworkSeatTelemetry.cs:Finalizer#4'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_LifecycleRevivePatch.Postfix-5-HealthHandler.Revive', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_LifecycleRevivePatch.Postfix#5(HealthHandler.Revive)', 'NetworkSeatTelemetry.cs:Postfix#5'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_MovementCapturePatch.Postfix-6-SyncPlayerMovement.OnPhotonSerializeView', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_MovementCapturePatch.Postfix#6(SyncPlayerMovement.OnPhotonSerializeView)', 'NetworkSeatTelemetry.cs:Postfix#6'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_MovementCapturePatch.Prefix-7-SyncPlayerMovement.OnPhotonSerializeView', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_MovementCapturePatch.Prefix#7(SyncPlayerMovement.OnPhotonSerializeView)', 'NetworkSeatTelemetry.cs:Prefix#7'),
    ('harmony-NetworkSeatTelemetry.cs-NetworkSeat_RaiseEventInternalPatch.Prefix-1', 'harmony:NetworkSeatTelemetry.cs:NetworkSeat_RaiseEventInternalPatch.Prefix#1(?)', 'NetworkSeatTelemetry.cs:Prefix#1'),
    ('harmony-OverlayInputGate.cs-OverlayGate_GeneralInput_Patch.Postfix-GeneralInput.Update', 'harmony:OverlayInputGate.cs:OverlayGate_GeneralInput_Patch.Postfix(GeneralInput.Update)', 'OverlayInputGate.cs:Postfix'),
    ('harmony-PerfPatches.cs-DynamicParticlesPlayBulletHitCap.Prefix-4-DynamicParticles.PlayBulletHit', 'harmony:PerfPatches.cs:DynamicParticlesPlayBulletHitCap.Prefix#4(DynamicParticles.PlayBulletHit)', 'PerfPatches.cs:Prefix#4'),
    ('harmony-PerfPatches.cs-MenuControllerHandlerUpdateBail.Prefix-6-MenuControllerHandler.Update', 'harmony:PerfPatches.cs:MenuControllerHandlerUpdateBail.Prefix#6(MenuControllerHandler.Update)', 'PerfPatches.cs:Prefix#6'),
    ('harmony-PerfPatches.cs-PlayerManagerSetInputActiveNullGuard.Prefix-1-PlayerManager.SetInputActive', 'harmony:PerfPatches.cs:PlayerManagerSetInputActiveNullGuard.Prefix#1(PlayerManager.SetInputActive)', 'PerfPatches.cs:Prefix#1'),
    ('harmony-PerfPatches.cs-ProjectileHitOutOfBoundsCleanup.Prefix-3-ProjectileHit.Update', 'harmony:PerfPatches.cs:ProjectileHitOutOfBoundsCleanup.Prefix#3(ProjectileHit.Update)', 'PerfPatches.cs:Prefix#3'),
    ('harmony-PerfPatches.cs-RayHitBulletSoundDoHitEffectFinalizer.Finalizer-2-RayHitBulletSound.DoHitEffect', 'harmony:PerfPatches.cs:RayHitBulletSoundDoHitEffectFinalizer.Finalizer#2(RayHitBulletSound.DoHitEffect)', 'PerfPatches.cs:Finalizer#2'),
    ('harmony-PerfPatches.cs-ScreenEdgeBounceDoHitFinalizer.Finalizer-3-ScreenEdgeBounce.DoHit', 'harmony:PerfPatches.cs:ScreenEdgeBounceDoHitFinalizer.Finalizer#3(ScreenEdgeBounce.DoHit)', 'PerfPatches.cs:Finalizer#3'),
    ('harmony-PerfPatches.cs-ScreenEdgeBounceUpdateFinalizer.Finalizer-4-ScreenEdgeBounce.Update', 'harmony:PerfPatches.cs:ScreenEdgeBounceUpdateFinalizer.Finalizer#4(ScreenEdgeBounce.Update)', 'PerfPatches.cs:Finalizer#4'),
    ('harmony-PerfPatches.cs-ScreenshakerDisablePatch.PreOnGameFeel-Screenshaker.', 'harmony:PerfPatches.cs:ScreenshakerDisablePatch.PreOnGameFeel(Screenshaker.?)', 'PerfPatches.cs:PreOnGameFeel'),
    ('harmony-PerfPatches.cs-ScreenshakerDisablePatch.PreOnUIGameFeel-Screenshaker.', 'harmony:PerfPatches.cs:ScreenshakerDisablePatch.PreOnUIGameFeel(Screenshaker.?)', 'PerfPatches.cs:PreOnUIGameFeel'),
    ('harmony-PerfPatches.cs-StunPlayerGoNullGuard.Prefix-2-StunPlayer.Go', 'harmony:PerfPatches.cs:StunPlayerGoNullGuard.Prefix#2(StunPlayer.Go)', 'PerfPatches.cs:Prefix#2'),
    ('harmony-Plugin.cs-ArtHandlerAwakePatch.Postfix-20-ArtHandler.Awake', 'harmony:Plugin.cs:ArtHandlerAwakePatch.Postfix#20(ArtHandler.Awake)', 'Plugin.cs:Postfix#20'),
    ('harmony-Plugin.cs-ArtHandlerNextArtPatch.Prefix-26-ArtHandler.NextArt', 'harmony:Plugin.cs:ArtHandlerNextArtPatch.Prefix#26(ArtHandler.NextArt)', 'Plugin.cs:Prefix#26'),
    ('harmony-Plugin.cs-BlockRpcaDoBlockZombieScrubPatch.Prefix-25-Block.RPCA_DoBlock', 'harmony:Plugin.cs:BlockRpcaDoBlockZombieScrubPatch.Prefix#25(Block.RPCA_DoBlock)', 'Plugin.cs:Prefix#25'),
    ('harmony-Plugin.cs-BlockTryBlockCounterPatch.Postfix-16-Block.TryBlock', 'harmony:Plugin.cs:BlockTryBlockCounterPatch.Postfix#16(Block.TryBlock)', 'Plugin.cs:Postfix#16'),
    ('harmony-Plugin.cs-CardChoiceEndPickPatch.Prefix-17-CardChoice.RPCA_DoEndPick', 'harmony:Plugin.cs:CardChoiceEndPickPatch.Prefix#17(CardChoice.RPCA_DoEndPick)', 'Plugin.cs:Prefix#17'),
    ('harmony-Plugin.cs-CardChoiceVisuals_Hide_PopupCarrier_Patch.Postfix-9-CardChoiceVisuals.Hide', 'harmony:Plugin.cs:CardChoiceVisuals_Hide_PopupCarrier_Patch.Postfix#9(CardChoiceVisuals.Hide)', 'Plugin.cs:Postfix#9'),
    ('harmony-Plugin.cs-CardChoiceVisuals_SetSelected_Instinct_Patch.Postfix-11-CardChoiceVisuals.RPCA_SetCurrentSelected', 'harmony:Plugin.cs:CardChoiceVisuals_SetSelected_Instinct_Patch.Postfix#11(CardChoiceVisuals.RPCA_SetCurrentSelected)', 'Plugin.cs:Postfix#11'),
    ('harmony-Plugin.cs-CardChoiceVisuals_Show_Competitive_Patch.Postfix-8-CardChoiceVisuals.Show', 'harmony:Plugin.cs:CardChoiceVisuals_Show_Competitive_Patch.Postfix#8(CardChoiceVisuals.Show)', 'Plugin.cs:Postfix#8'),
    ('harmony-Plugin.cs-CardChoiceVisuals_Show_Competitive_Patch.Prefix-8-CardChoiceVisuals.Show', 'harmony:Plugin.cs:CardChoiceVisuals_Show_Competitive_Patch.Prefix#8(CardChoiceVisuals.Show)', 'Plugin.cs:Prefix#8'),
    ('harmony-Plugin.cs-CharacterSelectionMenu_PlayerJoined_2v2_Patch.Prefix-1-CharacterSelectionMenu.PlayerJoined', 'harmony:Plugin.cs:CharacterSelectionMenu_PlayerJoined_2v2_Patch.Prefix#1(CharacterSelectionMenu.PlayerJoined)', 'Plugin.cs:Prefix#1'),
    ('harmony-Plugin.cs-GMArmsRaceAwakePatch.Postfix-1-GM_ArmsRace.Awake', 'harmony:Plugin.cs:GMArmsRaceAwakePatch.Postfix#1(GM_ArmsRace.Awake)', 'Plugin.cs:Postfix#1'),
    ('harmony-Plugin.cs-GMArmsRaceOnEnable_4Player_Patch.Postfix-2-GM_ArmsRace.OnEnable', 'harmony:Plugin.cs:GMArmsRaceOnEnable_4Player_Patch.Postfix#2(GM_ArmsRace.OnEnable)', 'Plugin.cs:Postfix#2'),
    ('harmony-Plugin.cs-GMArmsRaceStartGameBlockResetPatch.Postfix-18-GM_ArmsRace.StartGame', 'harmony:Plugin.cs:GMArmsRaceStartGameBlockResetPatch.Postfix#18(GM_ArmsRace.StartGame)', 'Plugin.cs:Postfix#18'),
    ('harmony-Plugin.cs-GMArmsRace_DoStartGame_PopupCarrier_Patch.Prefix-9-GM_ArmsRace.DoStartGame', 'harmony:Plugin.cs:GMArmsRace_DoStartGame_PopupCarrier_Patch.Prefix#9(GM_ArmsRace.DoStartGame)', 'Plugin.cs:Prefix#9'),
    ('harmony-Plugin.cs-GMArmsRace_PlayerJoined_Diag_Patch.Prefix-6-GM_ArmsRace.PlayerJoined', 'harmony:Plugin.cs:GMArmsRace_PlayerJoined_Diag_Patch.Prefix#6(GM_ArmsRace.PlayerJoined)', 'Plugin.cs:Prefix#6'),
    ('harmony-Plugin.cs-GMArmsRace_StartGame_Diag_Patch.Prefix-7-GM_ArmsRace.StartGame', 'harmony:Plugin.cs:GMArmsRace_StartGame_Diag_Patch.Prefix#7(GM_ArmsRace.StartGame)', 'Plugin.cs:Prefix#7'),
    ('harmony-Plugin.cs-GameCrownHandler2v2Patch.Prefix-10-GameCrownHandler.LateUpdate', 'harmony:Plugin.cs:GameCrownHandler2v2Patch.Prefix#10(GameCrownHandler.LateUpdate)', 'Plugin.cs:Prefix#10'),
    ('harmony-Plugin.cs-GunApplyPlayerStuffProvenancePatch.Postfix-24-Gun.ApplyPlayerStuff', 'harmony:Plugin.cs:GunApplyPlayerStuffProvenancePatch.Postfix#24(Gun.ApplyPlayerStuff)', 'Plugin.cs:Postfix#24'),
    ('harmony-Plugin.cs-MapManager_GetSpawnPoints_2v2_Patch.Postfix-13-MapManager.GetSpawnPoints', 'harmony:Plugin.cs:MapManager_GetSpawnPoints_2v2_Patch.Postfix#13(MapManager.GetSpawnPoints)', 'Plugin.cs:Postfix#13'),
    ('harmony-Plugin.cs-MapManager_UnloadAfterSeconds_Diag_Patch.Finalizer-1-MapManager.UnloadAfterSeconds', 'harmony:Plugin.cs:MapManager_UnloadAfterSeconds_Diag_Patch.Finalizer#1(MapManager.UnloadAfterSeconds)', 'Plugin.cs:Finalizer#1'),
    ('harmony-Plugin.cs-MapPhysicalColorPatch.GetTransformPath-Map.Start', 'harmony:Plugin.cs:MapPhysicalColorPatch.GetTransformPath(Map.Start)', 'Plugin.cs:GetTransformPath'),
    ('harmony-Plugin.cs-MapPhysicalColorPatch.Postfix-21-Map.Start', 'harmony:Plugin.cs:MapPhysicalColorPatch.Postfix#21(Map.Start)', 'Plugin.cs:Postfix#21'),
    ('harmony-Plugin.cs-ModRoomChurnFreezePatch.Postfix-4-NetworkConnectionHandler.OnJoinedRoom', 'harmony:Plugin.cs:ModRoomChurnFreezePatch.Postfix#4(NetworkConnectionHandler.OnJoinedRoom)', 'Plugin.cs:Postfix#4'),
    ('harmony-Plugin.cs-MultiPickerShowVisualsPatch.Prefix-13-CardChoice.StartPick', 'harmony:Plugin.cs:MultiPickerShowVisualsPatch.Prefix#13(CardChoice.StartPick)', 'Plugin.cs:Prefix#13'),
    ('harmony-Plugin.cs-NetworkConnectionHandler_NetworkRestart_Diag_Patch.Prefix-4-NetworkConnectionHandler.NetworkRestart', 'harmony:Plugin.cs:NetworkConnectionHandler_NetworkRestart_Diag_Patch.Prefix#4(NetworkConnectionHandler.NetworkRestart)', 'Plugin.cs:Prefix#4'),
    ('harmony-Plugin.cs-NetworkConnectionHandler_OnJoinedRoom_RestyleNick_Patch.Postfix-6-NetworkConnectionHandler.OnJoinedRoom', 'harmony:Plugin.cs:NetworkConnectionHandler_OnJoinedRoom_RestyleNick_Patch.Postfix#6(NetworkConnectionHandler.OnJoinedRoom)', 'Plugin.cs:Postfix#6'),
    ('harmony-Plugin.cs-OvtExtraPickPatch.Prefix-14-CardChoice.StartPick', 'harmony:Plugin.cs:OvtExtraPickPatch.Prefix#14(CardChoice.StartPick)', 'Plugin.cs:Prefix#14'),
    ('harmony-Plugin.cs-PlayerAssigner_CreatePlayer_2v2_Patch.Prefix-2-PlayerAssigner.CreatePlayer', 'harmony:Plugin.cs:PlayerAssigner_CreatePlayer_2v2_Patch.Prefix#2(PlayerAssigner.CreatePlayer)', 'Plugin.cs:Prefix#2'),
    ('harmony-Plugin.cs-PlayerManagerResetCharactersBlockResetPatch.Postfix-19-PlayerManager.ResetCharacters', 'harmony:Plugin.cs:PlayerManagerResetCharactersBlockResetPatch.Postfix#19(PlayerManager.ResetCharacters)', 'Plugin.cs:Postfix#19'),
    ('harmony-Plugin.cs-PlayerSkinBank_GetPlayerSkinColors_2v2_Patch.Prefix-12-PlayerSkinBank.GetPlayerSkinColors', 'harmony:Plugin.cs:PlayerSkinBank_GetPlayerSkinColors_2v2_Patch.Prefix#12(PlayerSkinBank.GetPlayerSkinColors)', 'Plugin.cs:Prefix#12'),
    ('harmony-Plugin.cs-PlayerSkinHandlerInitRebakeGuard.Postfix-14-PlayerSkinHandler.Init', 'harmony:Plugin.cs:PlayerSkinHandlerInitRebakeGuard.Postfix#14(PlayerSkinHandler.Init)', 'Plugin.cs:Postfix#14'),
    ('harmony-Plugin.cs-Player_FullReset_CardBaseline_Patch.Postfix-12-.FullReset', 'harmony:Plugin.cs:Player_FullReset_CardBaseline_Patch.Postfix#12(?.FullReset)', 'Plugin.cs:Postfix#12'),
    ('harmony-Plugin.cs-Player_Start_Diag_Patch.Postfix-7-.Start', 'harmony:Plugin.cs:Player_Start_Diag_Patch.Postfix#7(?.Start)', 'Plugin.cs:Postfix#7'),
    ('harmony-Plugin.cs-PopUpHandler_StartPicking_Competitive_Patch.Prefix-11-PopUpHandler.StartPicking', 'harmony:Plugin.cs:PopUpHandler_StartPicking_Competitive_Patch.Prefix#11(PopUpHandler.StartPicking)', 'Plugin.cs:Prefix#11'),
    ('harmony-Plugin.cs-QuickplayChurnAbandonGuardPatch.Prefix-3-NetworkConnectionHandler.PlayOnBestActiveRegion', 'harmony:Plugin.cs:QuickplayChurnAbandonGuardPatch.Prefix#3(NetworkConnectionHandler.PlayOnBestActiveRegion)', 'Plugin.cs:Prefix#3'),
    ('harmony-Plugin.cs-QuickplayChurnFreezePatch.Postfix-3-NetworkConnectionHandler.OnPlayerEnteredRoom', 'harmony:Plugin.cs:QuickplayChurnFreezePatch.Postfix#3(NetworkConnectionHandler.OnPlayerEnteredRoom)', 'Plugin.cs:Postfix#3'),
    ('harmony-PoisonSync.cs-PointEndEvidencePatch.After-2', 'harmony:PoisonSync.cs:PointEndEvidencePatch.After#2(?)', 'PoisonSync.cs:After#2'),
    ('harmony-PoisonSync.cs-PoisonArmPatch.Finalizer-3-RayHitPoison.DoHitEffect', 'harmony:PoisonSync.cs:PoisonArmPatch.Finalizer#3(RayHitPoison.DoHitEffect)', 'PoisonSync.cs:Finalizer#3'),
    ('harmony-PoisonSync.cs-PoisonDotSchedulerPatch.Cleanup-2-DamageOverTime.TakeDamageOverTime', 'harmony:PoisonSync.cs:PoisonDotSchedulerPatch.Cleanup#2(DamageOverTime.TakeDamageOverTime)', 'PoisonSync.cs:Cleanup#2'),
    ('harmony-PoisonSync.cs-PoisonDotSchedulerPatch.Prefix-1-DamageOverTime.TakeDamageOverTime', 'harmony:PoisonSync.cs:PoisonDotSchedulerPatch.Prefix#1(DamageOverTime.TakeDamageOverTime)', 'PoisonSync.cs:Prefix#1'),
    ('harmony-PoisonSync.cs-PoisonHitBracketPatch.Finalizer-2-ProjectileHit.Hit', 'harmony:PoisonSync.cs:PoisonHitBracketPatch.Finalizer#2(ProjectileHit.Hit)', 'PoisonSync.cs:Finalizer#2'),
    ('harmony-PoisonSync.cs-PoisonPhoenixBoundaryPatch.Threw-3-HealthHandler.RPCA_Die_Phoenix', 'harmony:PoisonSync.cs:PoisonPhoenixBoundaryPatch.Threw#3(HealthHandler.RPCA_Die_Phoenix)', 'PoisonSync.cs:Threw#3'),
    ('harmony-PoisonSync.cs-PoisonPointBoundaryPatch.Threw-2', 'harmony:PoisonSync.cs:PoisonPointBoundaryPatch.Threw#2(?)', 'PoisonSync.cs:Threw#2'),
    ('harmony-PoisonSync.cs-PoisonReviveFencePatch.AfterRevive-HealthHandler.Revive', 'harmony:PoisonSync.cs:PoisonReviveFencePatch.AfterRevive(HealthHandler.Revive)', 'PoisonSync.cs:AfterRevive'),
    ('harmony-PoisonSync.cs-PoisonReviveFencePatch.Threw-1-HealthHandler.Revive', 'harmony:PoisonSync.cs:PoisonReviveFencePatch.Threw#1(HealthHandler.Revive)', 'PoisonSync.cs:Threw#1'),
    ('harmony-PoisonSync.cs-SawPointEvidencePatch.After-1-Saw.Update', 'harmony:PoisonSync.cs:SawPointEvidencePatch.After#1(Saw.Update)', 'PoisonSync.cs:After#1'),
    ('harmony-ProximityVictimPatches.cs-DealDamageToPlayerFreshVictimPatch.BeforeGo-1-DealDamageToPlayer.Go', 'harmony:ProximityVictimPatches.cs:DealDamageToPlayerFreshVictimPatch.BeforeGo#1(DealDamageToPlayer.Go)', 'ProximityVictimPatches.cs:BeforeGo#1'),
    ('harmony-ProximityVictimPatches.cs-StunPlayerFreshVictimPatch.BeforeGo-2-StunPlayer.Go', 'harmony:ProximityVictimPatches.cs:StunPlayerFreshVictimPatch.BeforeGo#2(StunPlayer.Go)', 'ProximityVictimPatches.cs:BeforeGo#2'),
    ('harmony-ProximityVictimPatches.cs-TeleportToOpponentFreshVictimPatch.BeforeGo-3-TeleportToOpponent.Go', 'harmony:ProximityVictimPatches.cs:TeleportToOpponentFreshVictimPatch.BeforeGo#3(TeleportToOpponent.Go)', 'ProximityVictimPatches.cs:BeforeGo#3'),
    ('harmony-SeatEvidence.cs-SeatEvidence_RpcSendPatch.Postfix', 'harmony:SeatEvidence.cs:SeatEvidence_RpcSendPatch.Postfix(?)', 'SeatEvidence.cs:Postfix'),
    ('harmony-SpectatorPatches.cs-Spectator_BoundaryObserver_Patch.Postfix-3-MapManager.RPCA_CallInNewMapAndMovePlayers', 'harmony:SpectatorPatches.cs:Spectator_BoundaryObserver_Patch.Postfix#3(MapManager.RPCA_CallInNewMapAndMovePlayers)', 'SpectatorPatches.cs:Postfix#3'),
    ('harmony-SpectatorPatches.cs-Spectator_EntryIsNotMatchFound_Patch.Prefix-23-NetworkConnectionHandler.OnPlayerEnteredRoom', 'harmony:SpectatorPatches.cs:Spectator_EntryIsNotMatchFound_Patch.Prefix#23(NetworkConnectionHandler.OnPlayerEnteredRoom)', 'SpectatorPatches.cs:Prefix#23'),
    ('harmony-SpectatorPatches.cs-Spectator_LeaveIsInvisible_Patch.Prefix-22-NetworkConnectionHandler.OnPlayerLeftRoom', 'harmony:SpectatorPatches.cs:Spectator_LeaveIsInvisible_Patch.Prefix#22(NetworkConnectionHandler.OnPlayerLeftRoom)', 'SpectatorPatches.cs:Prefix#22'),
    ('harmony-SpectatorPatches.cs-Spectator_MapLoadGate_Patch.Prefix-17-MapManager.RPCA_LoadLevel', 'harmony:SpectatorPatches.cs:Spectator_MapLoadGate_Patch.Prefix#17(MapManager.RPCA_LoadLevel)', 'SpectatorPatches.cs:Prefix#17'),
    ('harmony-SpectatorPatches.cs-Spectator_NoMapAuthority_CallInBare_Patch.Prefix-21-MapManager.CallInNewMap', 'harmony:SpectatorPatches.cs:Spectator_NoMapAuthority_CallInBare_Patch.Prefix#21(MapManager.CallInNewMap)', 'SpectatorPatches.cs:Prefix#21'),
    ('harmony-SpectatorPatches.cs-Spectator_NoMapAuthority_CallIn_Patch.Prefix-20-MapManager.CallInNewMapAndMovePlayers', 'harmony:SpectatorPatches.cs:Spectator_NoMapAuthority_CallIn_Patch.Prefix#20(MapManager.CallInNewMapAndMovePlayers)', 'SpectatorPatches.cs:Prefix#20'),
    ('harmony-SpectatorPatches.cs-Spectator_NoMapAuthority_Load_Patch.Prefix-19-MapManager.LoadNextLevel', 'harmony:SpectatorPatches.cs:Spectator_NoMapAuthority_Load_Patch.Prefix#19(MapManager.LoadNextLevel)', 'SpectatorPatches.cs:Prefix#19'),
    ('harmony-SpectatorPatches.cs-Spectator_ObserveNextRound_Patch.Prefix-10-GM_ArmsRace.RPCA_NextRound', 'harmony:SpectatorPatches.cs:Spectator_ObserveNextRound_Patch.Prefix#10(GM_ArmsRace.RPCA_NextRound)', 'SpectatorPatches.cs:Prefix#10'),
    ('harmony-SpectatorPatches.cs-Spectator_RegistrationFirewall_Patch.Prefix-25-PlayerManager.RegisterPlayer', 'harmony:SpectatorPatches.cs:Spectator_RegistrationFirewall_Patch.Prefix#25(PlayerManager.RegisterPlayer)', 'SpectatorPatches.cs:Prefix#25'),
    ('harmony-SpectatorPatches.cs-Spectator_ReplayQuarantine_Patch.Prefix-15-PhotonMapObject.Start', 'harmony:SpectatorPatches.cs:Spectator_ReplayQuarantine_Patch.Prefix#15(PhotonMapObject.Start)', 'SpectatorPatches.cs:Prefix#15'),
    ('harmony-SpectatorPatches.cs-Spectator_ReplayTag_Patch.Postfix-1-PhotonMapObject.Awake', 'harmony:SpectatorPatches.cs:Spectator_ReplayTag_Patch.Postfix#1(PhotonMapObject.Awake)', 'SpectatorPatches.cs:Postfix#1'),
    ('harmony-SpectatorTeardownProbe.cs-PlayerVelocity_TeardownDrive_Patch.Prefix-PlayerVelocity.FixedUpdate', 'harmony:SpectatorTeardownProbe.cs:PlayerVelocity_TeardownDrive_Patch.Prefix(PlayerVelocity.FixedUpdate)', 'SpectatorTeardownProbe.cs:Prefix'),
    ('harmony-StatusIndicatorGuard.cs-CodeAnimStartRestorePatch.Prefix-4-CodeAnimation.Start', 'harmony:StatusIndicatorGuard.cs:CodeAnimStartRestorePatch.Prefix#4(CodeAnimation.Start)', 'StatusIndicatorGuard.cs:Prefix#4'),
    ('harmony-StatusIndicatorGuard.cs-SilenceDisableCapturePatch.Prefix-2-SilenceHandler.OnDisable', 'harmony:StatusIndicatorGuard.cs:SilenceDisableCapturePatch.Prefix#2(SilenceHandler.OnDisable)', 'StatusIndicatorGuard.cs:Prefix#2'),
    ('harmony-StatusIndicatorGuard.cs-SilenceStartPatch.Postfix-2', 'harmony:StatusIndicatorGuard.cs:SilenceStartPatch.Postfix#2(?)', 'StatusIndicatorGuard.cs:Postfix#2'),
    ('harmony-StatusIndicatorGuard.cs-SilenceStartPatch.Prefix-1', 'harmony:StatusIndicatorGuard.cs:SilenceStartPatch.Prefix#1(?)', 'StatusIndicatorGuard.cs:Prefix#1'),
    ('harmony-StatusIndicatorGuard.cs-SilenceStartRewirePatch.Postfix-1-SilenceHandler.Start', 'harmony:StatusIndicatorGuard.cs:SilenceStartRewirePatch.Postfix#1(SilenceHandler.Start)', 'StatusIndicatorGuard.cs:Postfix#1'),
    ('harmony-StatusIndicatorGuard.cs-StunDisableCapturePatch.Prefix-3-StunHandler.OnDisable', 'harmony:StatusIndicatorGuard.cs:StunDisableCapturePatch.Prefix#3(StunHandler.OnDisable)', 'StatusIndicatorGuard.cs:Prefix#3'),
    ('harmony-TeamColorIdentity.cs-GameOverTextTeamColorPatch.AfterDisplay-UIHandler.DisplayScreenText', 'harmony:TeamColorIdentity.cs:GameOverTextTeamColorPatch.AfterDisplay(UIHandler.DisplayScreenText)', 'TeamColorIdentity.cs:AfterDisplay'),
    ('harmony-TeamColorIdentity.cs-GameOverTextTeamColorPatch.Cleanup-6-UIHandler.DisplayScreenText', 'harmony:TeamColorIdentity.cs:GameOverTextTeamColorPatch.Cleanup#6(UIHandler.DisplayScreenText)', 'TeamColorIdentity.cs:Cleanup#6'),
    ('harmony-TeamColorIdentity.cs-JumpDustTeamColorPatch.BeforeJump-PlayerJump.Jump', 'harmony:TeamColorIdentity.cs:JumpDustTeamColorPatch.BeforeJump(PlayerJump.Jump)', 'TeamColorIdentity.cs:BeforeJump'),
    ('harmony-TeamColorIdentity.cs-JumpDustTeamColorPatch.Cleanup-4-PlayerJump.Jump', 'harmony:TeamColorIdentity.cs:JumpDustTeamColorPatch.Cleanup#4(PlayerJump.Jump)', 'TeamColorIdentity.cs:Cleanup#4'),
    ('harmony-TeamColorIdentity.cs-LandDustTeamColorPatch.BeforeTouchGround-CharacterData.TouchGround', 'harmony:TeamColorIdentity.cs:LandDustTeamColorPatch.BeforeTouchGround(CharacterData.TouchGround)', 'TeamColorIdentity.cs:BeforeTouchGround'),
    ('harmony-TeamColorIdentity.cs-LandDustTeamColorPatch.Cleanup-5-CharacterData.TouchGround', 'harmony:TeamColorIdentity.cs:LandDustTeamColorPatch.Cleanup#5(CharacterData.TouchGround)', 'TeamColorIdentity.cs:Cleanup#5'),
    ('harmony-TeamColorIdentity.cs-PlayerNameTeamColorPatch.AfterStart-PlayerName.Start', 'harmony:TeamColorIdentity.cs:PlayerNameTeamColorPatch.AfterStart(PlayerName.Start)', 'TeamColorIdentity.cs:AfterStart'),
    ('harmony-TeamColorIdentity.cs-PlayerNameTeamColorPatch.Cleanup-3-PlayerName.Start', 'harmony:TeamColorIdentity.cs:PlayerNameTeamColorPatch.Cleanup#3(PlayerName.Start)', 'TeamColorIdentity.cs:Cleanup#3'),
    ('harmony-TeamColorIdentity.cs-PointVisualizerTeamColorPatch.AfterDoShowPoints-PointVisualizer.DoShowPoints', 'harmony:TeamColorIdentity.cs:PointVisualizerTeamColorPatch.AfterDoShowPoints(PointVisualizer.DoShowPoints)', 'TeamColorIdentity.cs:AfterDoShowPoints'),
    ('harmony-TeamColorIdentity.cs-PointVisualizerTeamColorPatch.Cleanup-1-PointVisualizer.DoShowPoints', 'harmony:TeamColorIdentity.cs:PointVisualizerTeamColorPatch.Cleanup#1(PointVisualizer.DoShowPoints)', 'TeamColorIdentity.cs:Cleanup#1'),
    ('harmony-TeamColorIdentity.cs-RematchTextTeamColorPatch.AfterDisplayLoop', 'harmony:TeamColorIdentity.cs:RematchTextTeamColorPatch.AfterDisplayLoop(?)', 'TeamColorIdentity.cs:AfterDisplayLoop'),
    ('harmony-TeamColorIdentity.cs-RoundCounterTeamColorPatch.AfterReDraw-RoundCounter.ReDraw', 'harmony:TeamColorIdentity.cs:RoundCounterTeamColorPatch.AfterReDraw(RoundCounter.ReDraw)', 'TeamColorIdentity.cs:AfterReDraw'),
    ('harmony-TeamColorIdentity.cs-RoundCounterTeamColorPatch.Cleanup-2-RoundCounter.ReDraw', 'harmony:TeamColorIdentity.cs:RoundCounterTeamColorPatch.Cleanup#2(RoundCounter.ReDraw)', 'TeamColorIdentity.cs:Cleanup#2'),
    ('harmony-TeamGameLifecycle.cs-TeamGameLifecycle_DoStartGame_Patch.Prefix-1-GM_ArmsRace.DoStartGame', 'harmony:TeamGameLifecycle.cs:TeamGameLifecycle_DoStartGame_Patch.Prefix#1(GM_ArmsRace.DoStartGame)', 'TeamGameLifecycle.cs:Prefix#1'),
    ('harmony-TeamGameLifecycle.cs-TeamGameLifecycle_GameOverTransition_Patch.Prefix-2-GM_ArmsRace.GameOverTransition', 'harmony:TeamGameLifecycle.cs:TeamGameLifecycle_GameOverTransition_Patch.Prefix#2(GM_ArmsRace.GameOverTransition)', 'TeamGameLifecycle.cs:Prefix#2'),
    ('harmony-TeamHoldFence.cs-TeamHold_PointTransitionPatch.Prefix-1-GM_ArmsRace.PointTransition', 'harmony:TeamHoldFence.cs:TeamHold_PointTransitionPatch.Prefix#1(GM_ArmsRace.PointTransition)', 'TeamHoldFence.cs:Prefix#1'),
    ('harmony-TeamHoldFence.cs-TeamHold_RematchFencePatch.Postfix-GM_ArmsRace.DoStartGame', 'harmony:TeamHoldFence.cs:TeamHold_RematchFencePatch.Postfix(GM_ArmsRace.DoStartGame)', 'TeamHoldFence.cs:Postfix'),
    ('harmony-TeamHoldFence.cs-TeamHold_RoundTransitionPatch.Prefix-2-GM_ArmsRace.RoundTransition', 'harmony:TeamHoldFence.cs:TeamHold_RoundTransitionPatch.Prefix#2(GM_ArmsRace.RoundTransition)', 'TeamHoldFence.cs:Prefix#2'),
    ('harmony-TeamHoldPatches.cs-NCH_OnPlayerLeftRoom_Hold_Patch.Prefix-5-NetworkConnectionHandler.OnPlayerLeftRoom', 'harmony:TeamHoldPatches.cs:NCH_OnPlayerLeftRoom_Hold_Patch.Prefix#5(NetworkConnectionHandler.OnPlayerLeftRoom)', 'TeamHoldPatches.cs:Prefix#5'),
    ('harmony-TeamHoldPatches.cs-TeamHold_GameOverPatch.Prefix-4-GM_ArmsRace.GameOverTransition', 'harmony:TeamHoldPatches.cs:TeamHold_GameOverPatch.Prefix#4(GM_ArmsRace.GameOverTransition)', 'TeamHoldPatches.cs:Prefix#4'),
    ('harmony-TeamHoldPatches.cs-TeamHold_GameStartPatch.Prefix-3-GM_ArmsRace.DoStartGame', 'harmony:TeamHoldPatches.cs:TeamHold_GameStartPatch.Prefix#3(GM_ArmsRace.DoStartGame)', 'TeamHoldPatches.cs:Prefix#3'),
    ('harmony-TeamHoldPatches.cs-TeamHold_OfflinePickPatch.Postfix-2-ApplyCardStats.OFFLINE_Pick', 'harmony:TeamHoldPatches.cs:TeamHold_OfflinePickPatch.Postfix#2(ApplyCardStats.OFFLINE_Pick)', 'TeamHoldPatches.cs:Postfix#2'),
    ('harmony-TeamHoldPatches.cs-TeamHold_PhoenixClaimPatch.Prefix-2-HealthHandler.RPCA_Die_Phoenix', 'harmony:TeamHoldPatches.cs:TeamHold_PhoenixClaimPatch.Prefix#2(HealthHandler.RPCA_Die_Phoenix)', 'TeamHoldPatches.cs:Prefix#2'),
    ('harmony-TeamHoldPatches.cs-TeamHold_PickSeamPatch.Finalizer-ApplyCardStats.RPCA_Pick', 'harmony:TeamHoldPatches.cs:TeamHold_PickSeamPatch.Finalizer(ApplyCardStats.RPCA_Pick)', 'TeamHoldPatches.cs:Finalizer'),
    ('harmony-TeamHoldPatches.cs-TeamHold_PickSeamPatch.Postfix-1-ApplyCardStats.RPCA_Pick', 'harmony:TeamHoldPatches.cs:TeamHold_PickSeamPatch.Postfix#1(ApplyCardStats.RPCA_Pick)', 'TeamHoldPatches.cs:Postfix#1'),
    ('harmony-TeamHoldPatches.cs-TeamHold_PickSeamPatch.Prefix-1-ApplyCardStats.RPCA_Pick', 'harmony:TeamHoldPatches.cs:TeamHold_PickSeamPatch.Prefix#1(ApplyCardStats.RPCA_Pick)', 'TeamHoldPatches.cs:Prefix#1'),
    ('harmony-TeamHoldPick.cs-TeamHold_DoPickPatch.Postfix-CardChoice.DoPick', 'harmony:TeamHoldPick.cs:TeamHold_DoPickPatch.Postfix(CardChoice.DoPick)', 'TeamHoldPick.cs:Postfix'),
    ('harmony-TeamHoldPick.cs-TeamHold_DoPickPatch.Prefix-CardChoice.DoPick', 'harmony:TeamHoldPick.cs:TeamHold_DoPickPatch.Prefix(CardChoice.DoPick)', 'TeamHoldPick.cs:Prefix'),
    ('harmony-VanillaCardSequence.cs-CardChoice_DoPick_SameCards_Patch.Prefix-2-CardChoice.DoPick', 'harmony:VanillaCardSequence.cs:CardChoice_DoPick_SameCards_Patch.Prefix#2(CardChoice.DoPick)', 'VanillaCardSequence.cs:Prefix#2'),
    ('harmony-VanillaCardSequence.cs-CardChoice_ReplaceCards_SameCards_Patch.Prefix-3-CardChoice.ReplaceCards', 'harmony:VanillaCardSequence.cs:CardChoice_ReplaceCards_SameCards_Patch.Prefix#3(CardChoice.ReplaceCards)', 'VanillaCardSequence.cs:Prefix#3'),
    ('harmony-VanillaCardSequence.cs-CardChoice_SpawnUniqueCard_SameCards_Patch.Prefix-4-CardChoice.SpawnUniqueCard', 'harmony:VanillaCardSequence.cs:CardChoice_SpawnUniqueCard_SameCards_Patch.Prefix#4(CardChoice.SpawnUniqueCard)', 'VanillaCardSequence.cs:Prefix#4'),
    ('harmony-VanillaCardSequence.cs-GMArmsRace_DoStartGame_SameCards_Patch.Prefix-1-GM_ArmsRace.DoStartGame', 'harmony:VanillaCardSequence.cs:GMArmsRace_DoStartGame_SameCards_Patch.Prefix#1(GM_ArmsRace.DoStartGame)', 'VanillaCardSequence.cs:Prefix#1'),
    ('harmony-VanillaFixes.cs-BulletPoolReleaseGuardPatch.Finalizer-2', 'harmony:VanillaFixes.cs:BulletPoolReleaseGuardPatch.Finalizer#2(?)', 'VanillaFixes.cs:Finalizer#2'),
    ('harmony-VanillaFixes.cs-CardChoiceStaleSpawnedCardsPatch.Postfix-2-CardChoice.ReplaceCards', 'harmony:VanillaFixes.cs:CardChoiceStaleSpawnedCardsPatch.Postfix#2(CardChoice.ReplaceCards)', 'VanillaFixes.cs:Postfix#2'),
    ('harmony-VanillaFixes.cs-CardChoiceStaleSpawnedCardsPatch.Prefix-3-CardChoice.ReplaceCards', 'harmony:VanillaFixes.cs:CardChoiceStaleSpawnedCardsPatch.Prefix#3(CardChoice.ReplaceCards)', 'VanillaFixes.cs:Prefix#3'),
    ('harmony-VanillaFixes.cs-CardPickChatInputGuardPatch.BeforeDoPlayerSelect-CardChoice.DoPlayerSelect', 'harmony:VanillaFixes.cs:CardPickChatInputGuardPatch.BeforeDoPlayerSelect(CardChoice.DoPlayerSelect)', 'VanillaFixes.cs:BeforeDoPlayerSelect'),
    ('harmony-VanillaFixes.cs-CardPickChatInputGuardPatch.Cleanup-31-CardChoice.DoPlayerSelect', 'harmony:VanillaFixes.cs:CardPickChatInputGuardPatch.Cleanup#31(CardChoice.DoPlayerSelect)', 'VanillaFixes.cs:Cleanup#31'),
    ('harmony-VanillaFixes.cs-ChaseCardTextPatch.AfterCardChoiceAwake', 'harmony:VanillaFixes.cs:ChaseCardTextPatch.AfterCardChoiceAwake(?)', 'VanillaFixes.cs:AfterCardChoiceAwake'),
    ('harmony-VanillaFixes.cs-ChaseCardTextPatch.BeforeCardInfoAwake', 'harmony:VanillaFixes.cs:ChaseCardTextPatch.BeforeCardInfoAwake(?)', 'VanillaFixes.cs:BeforeCardInfoAwake'),
    ('harmony-VanillaFixes.cs-DeadPlayerForcePatch.BeforeForceOverTime-HealthHandler.RPCA_SendForceOverTime', 'harmony:VanillaFixes.cs:DeadPlayerForcePatch.BeforeForceOverTime(HealthHandler.RPCA_SendForceOverTime)', 'VanillaFixes.cs:BeforeForceOverTime'),
    ('harmony-VanillaFixes.cs-DeadPlayerForcePatch.Cleanup-10-HealthHandler.RPCA_SendForceOverTime', 'harmony:VanillaFixes.cs:DeadPlayerForcePatch.Cleanup#10(HealthHandler.RPCA_SendForceOverTime)', 'VanillaFixes.cs:Cleanup#10'),
    ('harmony-VanillaFixes.cs-DeadPlayerForcePointPatch.BeforeForceTowardsPoint-HealthHandler.RPCA_SendForceTowardsPointOverTime', 'harmony:VanillaFixes.cs:DeadPlayerForcePointPatch.BeforeForceTowardsPoint(HealthHandler.RPCA_SendForceTowardsPointOverTime)', 'VanillaFixes.cs:BeforeForceTowardsPoint'),
    ('harmony-VanillaFixes.cs-DeadPlayerForcePointPatch.Cleanup-11-HealthHandler.RPCA_SendForceTowardsPointOverTime', 'harmony:VanillaFixes.cs:DeadPlayerForcePointPatch.Cleanup#11(HealthHandler.RPCA_SendForceTowardsPointOverTime)', 'VanillaFixes.cs:Cleanup#11'),
    ('harmony-VanillaFixes.cs-DealtDamageGuardPatch.Cleanup-18-CharacterStatModifiers.DealtDamage', 'harmony:VanillaFixes.cs:DealtDamageGuardPatch.Cleanup#18(CharacterStatModifiers.DealtDamage)', 'VanillaFixes.cs:Cleanup#18'),
    ('harmony-VanillaFixes.cs-DealtDamageGuardPatch.Finalizer-3-CharacterStatModifiers.DealtDamage', 'harmony:VanillaFixes.cs:DealtDamageGuardPatch.Finalizer#3(CharacterStatModifiers.DealtDamage)', 'VanillaFixes.cs:Finalizer#3'),
    ('harmony-VanillaFixes.cs-DemonicPactSprayPatch.AfterResetStats-Gun.ResetStats', 'harmony:VanillaFixes.cs:DemonicPactSprayPatch.AfterResetStats(Gun.ResetStats)', 'VanillaFixes.cs:AfterResetStats'),
    ('harmony-VanillaFixes.cs-DemonicPactSprayPatch.Cleanup-5-Gun.ResetStats', 'harmony:VanillaFixes.cs:DemonicPactSprayPatch.Cleanup#5(Gun.ResetStats)', 'VanillaFixes.cs:Cleanup#5'),
    ('harmony-VanillaFixes.cs-DevConsoleToggleGuardPatch.BeforeToggle', 'harmony:VanillaFixes.cs:DevConsoleToggleGuardPatch.BeforeToggle(?)', 'VanillaFixes.cs:BeforeToggle'),
    ('harmony-VanillaFixes.cs-DrillVisibilityPatch.BeforeDrillDeactivate', 'harmony:VanillaFixes.cs:DrillVisibilityPatch.BeforeDrillDeactivate(?)', 'VanillaFixes.cs:BeforeDrillDeactivate'),
    ('harmony-VanillaFixes.cs-DrillVisibilityPatch.DiagnoseDroppedDrillStop', 'harmony:VanillaFixes.cs:DrillVisibilityPatch.DiagnoseDroppedDrillStop(?)', 'VanillaFixes.cs:DiagnoseDroppedDrillStop'),
    ('harmony-VanillaFixes.cs-EndScreenKillPatch.BeforeTransitionPlayerDied', 'harmony:VanillaFixes.cs:EndScreenKillPatch.BeforeTransitionPlayerDied(?)', 'VanillaFixes.cs:BeforeTransitionPlayerDied'),
    ('harmony-VanillaFixes.cs-EscToggleDiagPatch.Cleanup-33-EscapeMenuHandler.ToggleEsc', 'harmony:VanillaFixes.cs:EscToggleDiagPatch.Cleanup#33(EscapeMenuHandler.ToggleEsc)', 'VanillaFixes.cs:Cleanup#33'),
    ('harmony-VanillaFixes.cs-EscToggleDiagPatch.Postfix-1-EscapeMenuHandler.ToggleEsc', 'harmony:VanillaFixes.cs:EscToggleDiagPatch.Postfix#1(EscapeMenuHandler.ToggleEsc)', 'VanillaFixes.cs:Postfix#1'),
    ('harmony-VanillaFixes.cs-ExplosionPerColliderIsolationPatch.Cleanup-37-Explosion.DoExplosionEffects', 'harmony:VanillaFixes.cs:ExplosionPerColliderIsolationPatch.Cleanup#37(Explosion.DoExplosionEffects)', 'VanillaFixes.cs:Cleanup#37'),
    ('harmony-VanillaFixes.cs-ExplosionPerColliderIsolationPatch.Finalizer-7-Explosion.DoExplosionEffects', 'harmony:VanillaFixes.cs:ExplosionPerColliderIsolationPatch.Finalizer#7(Explosion.DoExplosionEffects)', 'VanillaFixes.cs:Finalizer#7'),
    ('harmony-VanillaFixes.cs-FfaDamageDealtTrackerPatch.AfterDealtDamage-CharacterStatModifiers.DealtDamage', 'harmony:VanillaFixes.cs:FfaDamageDealtTrackerPatch.AfterDealtDamage(CharacterStatModifiers.DealtDamage)', 'VanillaFixes.cs:AfterDealtDamage'),
    ('harmony-VanillaFixes.cs-FfaDamageDealtTrackerPatch.Cleanup-29-CharacterStatModifiers.DealtDamage', 'harmony:VanillaFixes.cs:FfaDamageDealtTrackerPatch.Cleanup#29(CharacterStatModifiers.DealtDamage)', 'VanillaFixes.cs:Cleanup#29'),
    ('harmony-VanillaFixes.cs-GetColorFromTeamEmptyTeamPatch.Prefix-1-PlayerManager.GetColorFromTeam', 'harmony:VanillaFixes.cs:GetColorFromTeamEmptyTeamPatch.Prefix#1(PlayerManager.GetColorFromTeam)', 'VanillaFixes.cs:Prefix#1'),
    ('harmony-VanillaFixes.cs-GetFirstPlayerInTeamEmptyTeamPatch.Prefix-2-PlayerManager.GetFirstPlayerInTeam', 'harmony:VanillaFixes.cs:GetFirstPlayerInTeamEmptyTeamPatch.Prefix#2(PlayerManager.GetFirstPlayerInTeam)', 'VanillaFixes.cs:Prefix#2'),
    ('harmony-VanillaFixes.cs-GrowFpsNormalizePatch.Cleanup-22-TrickShot.Update', 'harmony:VanillaFixes.cs:GrowFpsNormalizePatch.Cleanup#22(TrickShot.Update)', 'VanillaFixes.cs:Cleanup#22'),
    ('harmony-VanillaFixes.cs-GrowFpsNormalizePatch.Transpiler-TrickShot.Update', 'harmony:VanillaFixes.cs:GrowFpsNormalizePatch.Transpiler(TrickShot.Update)', 'VanillaFixes.cs:Transpiler'),
    ('harmony-VanillaFixes.cs-GrowPreJoinSyncPatch.BeforeJoin', 'harmony:VanillaFixes.cs:GrowPreJoinSyncPatch.BeforeJoin(?)', 'VanillaFixes.cs:BeforeJoin'),
    ('harmony-VanillaFixes.cs-HealSoundGuardPatch.Cleanup-19-HealthHandler.Heal', 'harmony:VanillaFixes.cs:HealSoundGuardPatch.Cleanup#19(HealthHandler.Heal)', 'VanillaFixes.cs:Cleanup#19'),
    ('harmony-VanillaFixes.cs-HealSoundGuardPatch.Finalizer-4-HealthHandler.Heal', 'harmony:VanillaFixes.cs:HealSoundGuardPatch.Finalizer#4(HealthHandler.Heal)', 'VanillaFixes.cs:Finalizer#4'),
    ('harmony-VanillaFixes.cs-HostRoomCodeClipboardPatch.AfterSetRoomCode-LoadingScreen.SetRoomCode', 'harmony:VanillaFixes.cs:HostRoomCodeClipboardPatch.AfterSetRoomCode(LoadingScreen.SetRoomCode)', 'VanillaFixes.cs:AfterSetRoomCode'),
    ('harmony-VanillaFixes.cs-HostRoomCodeClipboardPatch.Cleanup-32-LoadingScreen.SetRoomCode', 'harmony:VanillaFixes.cs:HostRoomCodeClipboardPatch.Cleanup#32(LoadingScreen.SetRoomCode)', 'VanillaFixes.cs:Cleanup#32'),
    ('harmony-VanillaFixes.cs-InRangeIndicatorRadiusPatch.AfterStart-1-PlayerInRangeTrigger.Start', 'harmony:VanillaFixes.cs:InRangeIndicatorRadiusPatch.AfterStart#1(PlayerInRangeTrigger.Start)', 'VanillaFixes.cs:AfterStart#1'),
    ('harmony-VanillaFixes.cs-InRangeIndicatorRadiusPatch.Cleanup-4-PlayerInRangeTrigger.Start', 'harmony:VanillaFixes.cs:InRangeIndicatorRadiusPatch.Cleanup#4(PlayerInRangeTrigger.Start)', 'VanillaFixes.cs:Cleanup#4'),
    ('harmony-VanillaFixes.cs-InactiveVisualsHidePatch.BeforeHide-CardChoiceVisuals.Hide', 'harmony:VanillaFixes.cs:InactiveVisualsHidePatch.BeforeHide(CardChoiceVisuals.Hide)', 'VanillaFixes.cs:BeforeHide'),
    ('harmony-VanillaFixes.cs-InactiveVisualsHidePatch.Cleanup-26-CardChoiceVisuals.Hide', 'harmony:VanillaFixes.cs:InactiveVisualsHidePatch.Cleanup#26(CardChoiceVisuals.Hide)', 'VanillaFixes.cs:Cleanup#26'),
    ('harmony-VanillaFixes.cs-LocalPlayerIdPublishPatch.Cleanup-39-PlayerAssigner.CreatePlayer', 'harmony:VanillaFixes.cs:LocalPlayerIdPublishPatch.Cleanup#39(PlayerAssigner.CreatePlayer)', 'VanillaFixes.cs:Cleanup#39'),
    ('harmony-VanillaFixes.cs-LocalPlayerIdPublishPatch.Prefix-6-PlayerAssigner.CreatePlayer', 'harmony:VanillaFixes.cs:LocalPlayerIdPublishPatch.Prefix#6(PlayerAssigner.CreatePlayer)', 'VanillaFixes.cs:Prefix#6'),
    ('harmony-VanillaFixes.cs-OverpowerNonPlayerTargetPatch.Cleanup-36-Explosion_Overpower.HitPlayer', 'harmony:VanillaFixes.cs:OverpowerNonPlayerTargetPatch.Cleanup#36(Explosion_Overpower.HitPlayer)', 'VanillaFixes.cs:Cleanup#36'),
    ('harmony-VanillaFixes.cs-OverpowerNonPlayerTargetPatch.Prefix-4-Explosion_Overpower.HitPlayer', 'harmony:VanillaFixes.cs:OverpowerNonPlayerTargetPatch.Prefix#4(Explosion_Overpower.HitPlayer)', 'VanillaFixes.cs:Prefix#4'),
    ('harmony-VanillaFixes.cs-PhoenixRespawnPatch.BeforeRespawn-DeathEffect.RespawnPlayer', 'harmony:VanillaFixes.cs:PhoenixRespawnPatch.BeforeRespawn(DeathEffect.RespawnPlayer)', 'VanillaFixes.cs:BeforeRespawn'),
    ('harmony-VanillaFixes.cs-PhoenixRespawnPatch.Cleanup-12-DeathEffect.RespawnPlayer', 'harmony:VanillaFixes.cs:PhoenixRespawnPatch.Cleanup#12(DeathEffect.RespawnPlayer)', 'VanillaFixes.cs:Cleanup#12'),
    ('harmony-VanillaFixes.cs-PlayerManagerRevivePlayersWeaponCooldownPatch.AfterRevivePlayers-PlayerManager.RevivePlayers', 'harmony:VanillaFixes.cs:PlayerManagerRevivePlayersWeaponCooldownPatch.AfterRevivePlayers(PlayerManager.RevivePlayers)', 'VanillaFixes.cs:AfterRevivePlayers'),
    ('harmony-VanillaFixes.cs-PlayerManagerRevivePlayersWeaponCooldownPatch.Cleanup-24-PlayerManager.RevivePlayers', 'harmony:VanillaFixes.cs:PlayerManagerRevivePlayersWeaponCooldownPatch.Cleanup#24(PlayerManager.RevivePlayers)', 'VanillaFixes.cs:Cleanup#24'),
    ('harmony-VanillaFixes.cs-PlayerNicknameLabelRefreshPatch.AfterStart-2-PlayerName.Start', 'harmony:VanillaFixes.cs:PlayerNicknameLabelRefreshPatch.AfterStart#2(PlayerName.Start)', 'VanillaFixes.cs:AfterStart#2'),
    ('harmony-VanillaFixes.cs-PlayerNicknameLabelRefreshPatch.Cleanup-35-PlayerName.Start', 'harmony:VanillaFixes.cs:PlayerNicknameLabelRefreshPatch.Cleanup#35(PlayerName.Start)', 'VanillaFixes.cs:Cleanup#35'),
    ('harmony-VanillaFixes.cs-PlayerNicknameRepairPatch.AfterJoin-NetworkConnectionHandler.OnJoinedRoom', 'harmony:VanillaFixes.cs:PlayerNicknameRepairPatch.AfterJoin(NetworkConnectionHandler.OnJoinedRoom)', 'VanillaFixes.cs:AfterJoin'),
    ('harmony-VanillaFixes.cs-PlayerNicknameRepairPatch.Cleanup-34-NetworkConnectionHandler.OnJoinedRoom', 'harmony:VanillaFixes.cs:PlayerNicknameRepairPatch.Cleanup#34(NetworkConnectionHandler.OnJoinedRoom)', 'VanillaFixes.cs:Cleanup#34'),
    ('harmony-VanillaFixes.cs-PoisonEffectRegistrationPatch.DedupeEffectsAfterStart', 'harmony:VanillaFixes.cs:PoisonEffectRegistrationPatch.DedupeEffectsAfterStart(?)', 'VanillaFixes.cs:DedupeEffectsAfterStart'),
    ('harmony-VanillaFixes.cs-PoisonGhostPatch.BeforeDoDamage-1', 'harmony:VanillaFixes.cs:PoisonGhostPatch.BeforeDoDamage#1(?)', 'VanillaFixes.cs:BeforeDoDamage#1'),
    ('harmony-VanillaFixes.cs-RemotePlayerIdOrderPatch.Cleanup-38-.Start', 'harmony:VanillaFixes.cs:RemotePlayerIdOrderPatch.Cleanup#38(?.Start)', 'VanillaFixes.cs:Cleanup#38'),
    ('harmony-VanillaFixes.cs-RemotePlayerIdOrderPatch.Prefix-5-.Start', 'harmony:VanillaFixes.cs:RemotePlayerIdOrderPatch.Prefix#5(?.Start)', 'VanillaFixes.cs:Prefix#5'),
    ('harmony-VanillaFixes.cs-RpcDispatchGuardPatch.Finalizer-1', 'harmony:VanillaFixes.cs:RpcDispatchGuardPatch.Finalizer#1(?)', 'VanillaFixes.cs:Finalizer#1'),
    ('harmony-VanillaFixes.cs-SawDeadTargetPatch.AfterUpdate-1-Saw.Update', 'harmony:VanillaFixes.cs:SawDeadTargetPatch.AfterUpdate#1(Saw.Update)', 'VanillaFixes.cs:AfterUpdate#1'),
    ('harmony-VanillaFixes.cs-SawDeadTargetPatch.Cleanup-2-Saw.Update', 'harmony:VanillaFixes.cs:SawDeadTargetPatch.Cleanup#2(Saw.Update)', 'VanillaFixes.cs:Cleanup#2'),
    ('harmony-VanillaFixes.cs-SawLiveTargetPatch.AfterUpdate-2-Saw.Update', 'harmony:VanillaFixes.cs:SawLiveTargetPatch.AfterUpdate#2(Saw.Update)', 'VanillaFixes.cs:AfterUpdate#2'),
    ('harmony-VanillaFixes.cs-SawLiveTargetPatch.BeforeUpdate-Saw.Update', 'harmony:VanillaFixes.cs:SawLiveTargetPatch.BeforeUpdate(Saw.Update)', 'VanillaFixes.cs:BeforeUpdate'),
    ('harmony-VanillaFixes.cs-SawLiveTargetPatch.Cleanup-3-Saw.Update', 'harmony:VanillaFixes.cs:SawLiveTargetPatch.Cleanup#3(Saw.Update)', 'VanillaFixes.cs:Cleanup#3'),
    ('harmony-VanillaFixes.cs-SonigonPlayGuardPatch.Finalizer-5', 'harmony:VanillaFixes.cs:SonigonPlayGuardPatch.Finalizer#5(?)', 'VanillaFixes.cs:Finalizer#5'),
    ('harmony-VanillaFixes.cs-SonigonVoiceUpdateGuardPatch.Finalizer-6', 'harmony:VanillaFixes.cs:SonigonVoiceUpdateGuardPatch.Finalizer#6(?)', 'VanillaFixes.cs:Finalizer#6'),
    ('harmony-VanillaFixes.cs-StaleProjectileSweepPatch.AfterMovePlayers', 'harmony:VanillaFixes.cs:StaleProjectileSweepPatch.AfterMovePlayers(?)', 'VanillaFixes.cs:AfterMovePlayers'),
    ('harmony-VanillaFixes.cs-StaleProjectileSweepPatch.BeforeMovePlayers', 'harmony:VanillaFixes.cs:StaleProjectileSweepPatch.BeforeMovePlayers(?)', 'VanillaFixes.cs:BeforeMovePlayers'),
    ('harmony-VanillaFixes.cs-WeaponCooldownPhoenixDiagPatch.BeforeRevive-HealthHandler.Revive', 'harmony:VanillaFixes.cs:WeaponCooldownPhoenixDiagPatch.BeforeRevive(HealthHandler.Revive)', 'VanillaFixes.cs:BeforeRevive'),
    ('harmony-VanillaFixes.cs-WeaponCooldownPhoenixDiagPatch.Cleanup-25-HealthHandler.Revive', 'harmony:VanillaFixes.cs:WeaponCooldownPhoenixDiagPatch.Cleanup#25(HealthHandler.Revive)', 'VanillaFixes.cs:Cleanup#25'),
    ('reflection-ApiClient.cs-UnlockAchievement', 'reflection:ApiClient.cs:UnlockAchievement', 'ApiClient.cs:UnlockAchievement'),
    ('reflection-CombatEvidenceCore.cs-Empty', 'reflection:CombatEvidenceCore.cs:Empty', 'CombatEvidenceCore.cs:Empty'),
    ('reflection-CombatEvidenceCore.cs-TargetBounce', 'reflection:CombatEvidenceCore.cs:TargetBounce', 'CombatEvidenceCore.cs:TargetBounce'),
    ('reflection-Plugin.cs-OnJoinedRoom', 'reflection:Plugin.cs:OnJoinedRoom', 'Plugin.cs:OnJoinedRoom'),
    ('reflection-Plugin.cs-OnPlayerEnteredRoom', 'reflection:Plugin.cs:OnPlayerEnteredRoom', 'Plugin.cs:OnPlayerEnteredRoom'),
    ('unity-DamageNumbers.cs-DamageNumberDriver.Update', 'unity:DamageNumbers.cs:DamageNumberDriver.Update', 'DamageNumbers.cs:Update'),
    ('unity-HealBarOverlay.cs-HealBarOverlay.LateUpdate', 'unity:HealBarOverlay.cs:HealBarOverlay.LateUpdate', 'HealBarOverlay.cs:LateUpdate'),
    ('unity-HealBarOverlay.cs-HealBarOverlay.OnEnable', 'unity:HealBarOverlay.cs:HealBarOverlay.OnEnable', 'HealBarOverlay.cs:OnEnable'),
    ('unity-MusicEngine.cs-MusicEngineHost.Awake', 'unity:MusicEngine.cs:MusicEngineHost.Awake', 'MusicEngine.cs:Awake'),
    ('unity-MusicEngine.cs-MusicEngineHost.OnDestroy', 'unity:MusicEngine.cs:MusicEngineHost.OnDestroy', 'MusicEngine.cs:OnDestroy'),
    ('unity-MusicEngine.cs-MusicEngineHost.Update', 'unity:MusicEngine.cs:MusicEngineHost.Update', 'MusicEngine.cs:Update'),
    ('unity-NativeUI.cs-ClickHandler.Update', 'unity:NativeUI.cs:ClickHandler.Update', 'NativeUI.cs:Update'),
    ('unity-NativeUI.cs-FfaRecentGraphDrawer.OnGUI-1', 'unity:NativeUI.cs:FfaRecentGraphDrawer.OnGUI#1', 'NativeUI.cs:OnGUI#1'),
    ('unity-NativeUI.cs-OneVTwoHoverDrawer.OnGUI-2', 'unity:NativeUI.cs:OneVTwoHoverDrawer.OnGUI#2', 'NativeUI.cs:OnGUI#2'),
    ('unity-Plugin.cs-CompetitiveRoundsBehaviour.OnDestroy', 'unity:Plugin.cs:CompetitiveRoundsBehaviour.OnDestroy', 'Plugin.cs:OnDestroy'),
    ('unity-Plugin.cs-CompetitiveRoundsBehaviour.OnGUI', 'unity:Plugin.cs:CompetitiveRoundsBehaviour.OnGUI', 'Plugin.cs:OnGUI'),
    ('unity-Plugin.cs-CompetitiveRoundsBehaviour.Update-2', 'unity:Plugin.cs:CompetitiveRoundsBehaviour.Update#2', 'Plugin.cs:Update#2'),
    ('unity-Plugin.cs-Plugin.Awake-1', 'unity:Plugin.cs:Plugin.Awake#1', 'Plugin.cs:Awake#1'),
    ('unity-Plugin.cs-QueueRoomJoiner.Update-1', 'unity:Plugin.cs:QueueRoomJoiner.Update#1', 'Plugin.cs:Update#1'),
    ('unity-TeamColorIdentity.cs-TeamColorNametagTint.Update', 'unity:TeamColorIdentity.cs:TeamColorNametagTint.Update', 'TeamColorIdentity.cs:Update'),
    ('unity-VanillaFixes.cs-PlayerNicknameLabelRefresher.OnEnable', 'unity:VanillaFixes.cs:PlayerNicknameLabelRefresher.OnEnable', 'VanillaFixes.cs:OnEnable'),
    ('unity-VanillaFixes.cs-PlayerNicknameRepairDriver.Update', 'unity:VanillaFixes.cs:PlayerNicknameRepairDriver.Update', 'VanillaFixes.cs:Update'),
    ('harmony-PickCallInFence.cs-PickCallInFence_CallInPatch.Postfix-1-MapManager.RPCA_CallInNewMapAndMovePlayers', 'harmony:PickCallInFence.cs:PickCallInFence_CallInPatch.Postfix#1(MapManager.RPCA_CallInNewMapAndMovePlayers)', 'PickCallInFence.cs:Postfix#1'),
    ('harmony-PickCallInFence.cs-PickCallInFence_DealPatch.Postfix-3-CardChoice.ReplaceCards', 'harmony:PickCallInFence.cs:PickCallInFence_DealPatch.Postfix#3(CardChoice.ReplaceCards)', 'PickCallInFence.cs:Postfix#3'),
    ('harmony-PickCallInFence.cs-PickCallInFence_StartPickPatch.Prefix-3-CardChoice.StartPick', 'harmony:PickCallInFence.cs:PickCallInFence_StartPickPatch.Prefix#3(CardChoice.StartPick)', 'PickCallInFence.cs:Prefix#3'),
    ('harmony-AbyssalRoundReset.cs-AbyssalRoundResetPatch.Cleanup-GM_ArmsRace.RPCA_NextRound', 'harmony:AbyssalRoundReset.cs:AbyssalRoundResetPatch.Cleanup(GM_ArmsRace.RPCA_NextRound)', 'AbyssalRoundReset.cs:Cleanup'),
    ('harmony-AbyssalRoundReset.cs-AbyssalRoundResetPatch.Postfix-1-GM_ArmsRace.RPCA_NextRound', 'harmony:AbyssalRoundReset.cs:AbyssalRoundResetPatch.Postfix#1(GM_ArmsRace.RPCA_NextRound)', 'AbyssalRoundReset.cs:Postfix#1'),
    ('harmony-PhoenixLifeGuard.cs-PhoenixDiagFinalDeathPatch.Prefix-3-HealthHandler.RPCA_Die', 'harmony:PhoenixLifeGuard.cs:PhoenixDiagFinalDeathPatch.Prefix#3(HealthHandler.RPCA_Die)', 'PhoenixLifeGuard.cs:Prefix#3'),
    ('harmony-PhoenixLifeGuard.cs-PhoenixLifeSerialPatch.Cleanup-2-HealthHandler.RPCA_Die_Phoenix', 'harmony:PhoenixLifeGuard.cs:PhoenixLifeSerialPatch.Cleanup#2(HealthHandler.RPCA_Die_Phoenix)', 'PhoenixLifeGuard.cs:Cleanup#2'),
    ('harmony-PhoenixLifeGuard.cs-PhoenixLifeSerialPatch.Prefix-2-HealthHandler.RPCA_Die_Phoenix', 'harmony:PhoenixLifeGuard.cs:PhoenixLifeSerialPatch.Prefix#2(HealthHandler.RPCA_Die_Phoenix)', 'PhoenixLifeGuard.cs:Prefix#2'),
    ('harmony-PhoenixLifeGuard.cs-PhoenixOwnerSendPatch.Prefix-1', 'harmony:PhoenixLifeGuard.cs:PhoenixOwnerSendPatch.Prefix#1(?)', 'PhoenixLifeGuard.cs:Prefix#1'),
    ('harmony-PoisonSync.cs-PoisonArmPatch.Prefix-5-RayHitPoison.DoHitEffect', 'harmony:PoisonSync.cs:PoisonArmPatch.Prefix#5(RayHitPoison.DoHitEffect)', 'PoisonSync.cs:Prefix#5'),
    ('harmony-PoisonSync.cs-PoisonDeathFlushPatch.After-6-HealthHandler.RPCA_Die', 'harmony:PoisonSync.cs:PoisonDeathFlushPatch.After#6(HealthHandler.RPCA_Die)', 'PoisonSync.cs:After#6'),
    ('harmony-PoisonSync.cs-PoisonFirstPointPatch.After-3-MapManager.RPCA_CallInNewMapAndMovePlayers', 'harmony:PoisonSync.cs:PoisonFirstPointPatch.After#3(MapManager.RPCA_CallInNewMapAndMovePlayers)', 'PoisonSync.cs:After#3'),
    ('harmony-PoisonSync.cs-PoisonFirstPointPatch.Cleanup-5-MapManager.RPCA_CallInNewMapAndMovePlayers', 'harmony:PoisonSync.cs:PoisonFirstPointPatch.Cleanup#5(MapManager.RPCA_CallInNewMapAndMovePlayers)', 'PoisonSync.cs:Cleanup#5'),
    ('harmony-PoisonSync.cs-PoisonHitBracketPatch.Prefix-4-ProjectileHit.Hit', 'harmony:PoisonSync.cs:PoisonHitBracketPatch.Prefix#4(ProjectileHit.Hit)', 'PoisonSync.cs:Prefix#4'),
    ('harmony-PoisonSync.cs-PoisonPhoenixBoundaryPatch.After-5-HealthHandler.RPCA_Die_Phoenix', 'harmony:PoisonSync.cs:PoisonPhoenixBoundaryPatch.After#5(HealthHandler.RPCA_Die_Phoenix)', 'PoisonSync.cs:After#5'),
    ('harmony-PoisonSync.cs-PoisonPointBoundaryPatch.After-4', 'harmony:PoisonSync.cs:PoisonPointBoundaryPatch.After#4(?)', 'PoisonSync.cs:After#4'),
    ('harmony-PoisonSync.cs-PoisonVerdictSendPatch.Prefix-2', 'harmony:PoisonSync.cs:PoisonVerdictSendPatch.Prefix#2(?)', 'PoisonSync.cs:Prefix#2'),
    ('harmony-PoisonSync.cs-PoisonWholeRoomStartPatch.Before-2-GM_ArmsRace.DoStartGame', 'harmony:PoisonSync.cs:PoisonWholeRoomStartPatch.Before#2(GM_ArmsRace.DoStartGame)', 'PoisonSync.cs:Before#2'),
    ('harmony-PoisonSync.cs-PoisonWholeRoomStartPatch.Cleanup-3-GM_ArmsRace.DoStartGame', 'harmony:PoisonSync.cs:PoisonWholeRoomStartPatch.Cleanup#3(GM_ArmsRace.DoStartGame)', 'PoisonSync.cs:Cleanup#3'),
    ('harmony-PoisonSync.cs-SawPointEvidencePatch.Before-1-Saw.Update', 'harmony:PoisonSync.cs:SawPointEvidencePatch.Before#1(Saw.Update)', 'PoisonSync.cs:Before#1'),
    ('harmony-RadianceTargetFix.cs-RadianceTargetPatch.Cleanup-LineRangeEffect.Update', 'harmony:RadianceTargetFix.cs:RadianceTargetPatch.Cleanup(LineRangeEffect.Update)', 'RadianceTargetFix.cs:Cleanup'),
    ('harmony-RadianceTargetFix.cs-RadianceTargetPatch.Postfix-LineRangeEffect.Update', 'harmony:RadianceTargetFix.cs:RadianceTargetPatch.Postfix(LineRangeEffect.Update)', 'RadianceTargetFix.cs:Postfix'),
    ('harmony-RadianceTargetFix.cs-RadianceTargetPatch.Prefix-LineRangeEffect.Update', 'harmony:RadianceTargetFix.cs:RadianceTargetPatch.Prefix(LineRangeEffect.Update)', 'RadianceTargetFix.cs:Prefix'),
    ('unity-UiAudit.cs-Runner.OnDestroy', 'unity:UiAudit.cs:Runner.OnDestroy', 'UiAudit.cs:OnDestroy'),
    ('unity-UiAudit.cs-Runner.Update', 'unity:UiAudit.cs:Runner.Update', 'UiAudit.cs:Update'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf10m', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf10m]', 'NativeUI.SettingsDrive.cs:DriveSf10m'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf10r', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf10r]', 'NativeUI.SettingsDrive.cs:DriveSf10r'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf1m', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf1m]', 'NativeUI.SettingsDrive.cs:DriveSf1m'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf1r', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf1r]', 'NativeUI.SettingsDrive.cs:DriveSf1r'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf2m', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf2m]', 'NativeUI.SettingsDrive.cs:DriveSf2m'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf2r', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf2r]', 'NativeUI.SettingsDrive.cs:DriveSf2r'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf3m', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf3m]', 'NativeUI.SettingsDrive.cs:DriveSf3m'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf3r', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf3r]', 'NativeUI.SettingsDrive.cs:DriveSf3r'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf9m', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf9m]', 'NativeUI.SettingsDrive.cs:DriveSf9m'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf1i', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf1i]', 'NativeUI.SettingsDrive.cs:DriveSf1i'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf2i', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf2i]', 'NativeUI.SettingsDrive.cs:DriveSf2i'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf3i', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf3i]', 'NativeUI.SettingsDrive.cs:DriveSf3i'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf1', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf1]', 'NativeUI.SettingsDrive.cs:DriveSf1'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf2', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf2]', 'NativeUI.SettingsDrive.cs:DriveSf2'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf3', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf3]', 'NativeUI.SettingsDrive.cs:DriveSf3'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf4', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf4]', 'NativeUI.SettingsDrive.cs:DriveSf4'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf5', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf5]', 'NativeUI.SettingsDrive.cs:DriveSf5'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf6', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf6]', 'NativeUI.SettingsDrive.cs:DriveSf6'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf7', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf7]', 'NativeUI.SettingsDrive.cs:DriveSf7'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf8', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf8]', 'NativeUI.SettingsDrive.cs:DriveSf8'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf9', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf9]', 'NativeUI.SettingsDrive.cs:DriveSf9'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sf10', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sf10]', 'NativeUI.SettingsDrive.cs:DriveSf10'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sfx1', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sfx1]', 'NativeUI.SettingsDrive.cs:DriveSfx1'),
    ('dispatch-NativeUI.SettingsDrive.cs-DriveScenario-sfx2', 'dispatch:NativeUI.SettingsDrive.cs:DriveScenario[sfx2]', 'NativeUI.SettingsDrive.cs:DriveSfx2'),
]
PIN5 = "backend/tests/test_keybind_surfaces.py::test_h1_fix5_each_unresolved_end_is_pinned_in_source[%s]"


def test_h1_fix5_the_end_table_is_every_unresolved_end_beyond_the_four(attach4):
    st, cman, att, aman = attach4
    names = [n for i, n, m in FIX5_ENDS]
    # UI pass 1 turn 2: 1244 - 16 ends of the removed picker page and avatar settings rows + 1 (ExclusionReasonTr's
    # case group now opens with SPcPre)
    # client fold 4: 1229 + 11 of BAN-CLIENT-1's 13 new ends + ADMIN-UI-1's 26, measured by the attach tool on the
    # merged tree; of BAN-CLIENT-1's other two, InputSurface.OnEnable is already one of UI pass 1's and the
    # AvatarPresetPicker.cs end is gone with the file UI pass 1 removed
    # CLIENT-FOLD-4-FIX1: 35, measured by the attach tool after F2 wired the menu row's click in its making call:
    # the traversal no longer goes up through the row's Start (keyed with every other Start of Plugin.cs), so the
    # ends beyond that hop left the graph
    # the trial join (claude/b11-trial-1201): the fold's 35 kept; the stack's 1152 counted main's traversal
    # before F2; the attach tool on the joined tree confirms the count (see the module docstring)
    # the merge of the client fold into the 422 tip: the table holds both sides' rows, and the 422 tip's count
    # stands until the attach tool re-derives table and count on the merged tree
    assert len(names) == len(set(names)) == len({i for i, n, m in FIX5_ENDS}) == 1173
    extra = set(att["unresolved"]) - set(names)
    assert len(extra) == 4 and RESET_MENU in extra, sorted(extra)
    assert set(names) <= set(att["unresolved"]), sorted(set(names) - set(att["unresolved"]))
    for n in extra:
        assert not aman["unresolved"][n][0].startswith(PIN5.split("[")[0]), n
    for i, n, m in FIX5_ENDS:
        assert aman["unresolved"][n][0] == PIN5 % i, (n, aman["unresolved"][n][0])


def _plugin_src(fn):
    p = REPO / "plugin" / fn
    assert p.is_file(), "plugin/%s missing" % fn
    return p.read_text(encoding="utf-8")


def _base(mid):
    return mid.split("#", 1)[0]


@pytest.mark.parametrize("eid,name,node", FIX5_ENDS, ids=[r[0] for r in FIX5_ENDS])
def test_h1_fix5_each_unresolved_end_is_pinned_in_source(eid, name, node):
    """The source pin of each UNRESOLVED end, read from plugin/ by itself (no
    oracle): the patch class, message, literal, field or case label the end
    is named for is where the name says, and the member it ends at exists."""
    nfile, nmid = node.split(":", 1)
    assert re.search(r"\b%s\b" % re.escape(_base(nmid)), _plugin_src(nfile)), node
    kind, rest = name.split(":", 1)
    fn, what = rest.split(":", 1)
    src = _plugin_src(fn)
    if kind == "harmony":
        mm = re.fullmatch(r"(\w+)\.([\w#]+)\(([\w.?]+)\)", what)
        assert mm, name
        cls = re.search(r"\bclass\s+%s\b" % re.escape(mm.group(1)), src)
        assert cls, name
        assert re.search(r"\b%s\s*\(" % re.escape(_base(mm.group(2))), src[cls.end():]), name
        near = src[max(0, cls.start() - 600):cls.start()] + src[cls.end():]
        assert re.search(r"\[\s*Harmony", near), name
        target = mm.group(3).split(".")[-1]
        if target != "?":
            assert re.search(r"\b%s\b" % re.escape(target), near), name
    elif kind == "unity":
        mm = re.fullmatch(r"(\w+)\.([\w#]+)", what)
        assert mm, name
        cls = re.search(r"\bclass\s+%s\b" % re.escape(mm.group(1)), src)
        assert cls, name
        assert re.search(r"\bvoid\s+%s\s*\(" % re.escape(_base(mm.group(2))), src[cls.end():]), name
    elif kind == "reflection":
        assert re.search(r"\b%s\s*\(" % re.escape(_base(what)), src), name
        lit = '"%s"' % _base(what)
        assert any(lit in p.read_text(encoding="utf-8") for p in (REPO / "plugin").glob("*.cs")), name
    elif kind == "field":
        if what != "?":
            assert re.search(r"\b%s\b" % re.escape(what), src), name
        assert re.search(r"\b%s\b" % re.escape(_base(nmid)), src), name
    elif kind == "dispatch":
        mm = re.fullmatch(r"([\w#]+)\[(.*)\]", what)
        assert mm, name
        assert re.search(r"\b%s\s*\(" % re.escape(_base(mm.group(1))), src), name
        assert re.search(r'case\s+"%s"\s*:' % re.escape(mm.group(2)), src), name
    else:
        pytest.fail("an end of an unknown kind: %s" % name)
