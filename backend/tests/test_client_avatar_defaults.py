"""Item 19 (two default avatars by queue kind): design section 5.2's source
claims S1-S26, each pinned to the code term it names, and the i18n catalogue
obligation of section 2.10 (gate part 3).

Same family as test_client_r3_claims.py. Every claim is a function over the
plugin's C# sources that raises AssertionError when the claim is false. Each
claim runs three ways: against the tree (must pass), against an in-memory
MUTATION of the tree (must red), and against an in-memory negative CONTROL
edit (must stay green) - so a claim that cannot fail, or that fails on any
edit at all, is caught here rather than trusted (#391, #342). Every scope is a
brace-balanced span (#432), never the whole file, unless the claim is a
census across files.

Adaptations to this lane, recorded in ai-collab/v1410/ITEM19-BUILD-NOTES.md:
- S15: item 17's Keybinds registry is not on this lane, so item 19 has no swap
  reader; the claim is "no key read at all in either new file, and the
  behaviour's Update keeps exactly its one shipped GetKeyDown".
- S10: the one PublishLocal call sits in Apply, the design's "apply".
- S11/S19/S23: the decision half is split from the reading half
  (AvatarDefaultRules.cs is pure), so the read-side terms are checked in
  ReadFacing / ReadLoader and the comparison terms in the pure methods.
- S21 reads the local decompile (gitignored); set SCR_DECOMPILED_DIR to it.
"""
import hashlib
import io
import json
import os
import re
from pathlib import Path

import pytest

from _cs_structure import CsParseError, mask_code, method_spans, strip_comments_only
from _dotnet_opt_in import require_dotnet_opt_in

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PLUGIN = Path(REPO) / "plugin"

AD = "AvatarDefaults.cs"
AR = "AvatarDefaultRules.cs"
PL = "Plugin.cs"
NU = "NativeUI.cs"
PR = "PortraitRender.cs"
CAT = "I18nCatalogues.cs"
NEW_FILES = (AD, AR)

_CACHE = {}


def _tree():
    if not _CACHE:
        for p in sorted(PLUGIN.glob("*.cs")):
            with io.open(str(p), encoding="utf-8") as fh:
                _CACHE[p.name] = fh.read()
    return dict(_CACHE)


# -- span helpers ---------------------------------------------------------

_MASK = {}
_STRIP = {}


def _memo(cache, fn, text):
    """Memoise only the tree's own file texts (identity, not equality):
    mutated copies and spans are computed fresh and never retained."""
    if not any(text is t for t in _CACHE.values()):
        return fn(text)
    k = id(text)
    if k not in cache:
        cache[k] = fn(text)
    return cache[k]


def _masked(text):
    return _memo(_MASK, mask_code, text)


def _one(text, sig, base=0):
    """The single block after `sig` - method_spans' walk over a memoised
    mask (the plugin's big files are masked once per distinct text, not once
    per lookup; the claims run each file through ~80 lookups)."""
    masked = _masked(text)
    spans, search = [], 0
    while True:
        start = masked.find(sig, search)
        if start == -1:
            break
        ob = masked.find("{", start + len(sig))
        if ob == -1:
            raise CsParseError("no block opens after %r" % sig)
        depth, end = 0, None
        for i in range(ob, len(masked)):
            if masked[i] == "{":
                depth += 1
            elif masked[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end is None:
            raise CsParseError("unbalanced braces after %r" % sig)
        spans.append((ob, end))
        search = end
    assert len(spans) == 1, "%d blocks match %r" % (len(spans), sig)
    a, b = spans[0]
    return base + a, base + b


def _span(text, sig, within=None):
    """(start, end) of the block after `sig`, optionally inside the block
    after `within` (a class), as offsets into `text`."""
    if within is None:
        return _one(text, sig)
    a, b = _one(text, within)
    return _one(text[a:b], sig, base=a)


def _body(text, sig, within=None):
    a, b = _span(text, sig, within)
    return _code(text[a:b])


def _code(text):
    return _memo(_STRIP, strip_comments_only, text)


def _count(src, files, term):
    return sum(_code(src[f]).count(term) for f in files)


# -- edit helpers (mutations and controls) ---------------------------------

def _replace(src, fname, old, new):
    s = dict(src)
    t = s[fname]
    assert t.count(old) == 1, "edit anchor %r occurs %d times in %s" % (old, t.count(old), fname)
    s[fname] = t.replace(old, new, 1)
    assert s[fname] != t
    return s


def _insert_after_open(src, fname, sig, text, within=None):
    """Insert `text` right after the opening brace of the block after `sig`."""
    s = dict(src)
    t = s[fname]
    a, _ = _span(t, sig, within)
    s[fname] = t[:a + 1] + "\n" + text + "\n" + t[a + 1:]
    return s


def _check(claim, mutation, control):
    """The three-way run. A parse failure never counts as the mutation's red."""
    src = _tree()
    claim(src)
    m = mutation(src)
    assert m != src, "the mutation changed nothing"
    try:
        claim(m)
    except CsParseError as e:
        raise AssertionError("the mutation broke parsing instead of the claim: %s" % e)
    except AssertionError:
        pass
    else:
        raise AssertionError("the mutation STAYED GREEN")
    c = control(src)
    assert c != src, "the control changed nothing"
    claim(c)


# -- the rows the claims scope on -------------------------------------------

EVAL = "AvatarDefaults.Evaluate("
BEH = "public class CompetitiveRoundsBehaviour : MonoBehaviour"
CB = {
    "joined": "public void OnJoinedRoom()",
    "entered": "public void OnPlayerEnteredRoom(Photon.Realtime.Player p)",
    "props": "public void OnPlayerPropertiesUpdate(Photon.Realtime.Player target, ExitGames.Client.Photon.Hashtable changedProps)",
    "left": "public void OnLeftRoom()",
    "disconnected": "public void OnDisconnected(Photon.Realtime.DisconnectCause cause)",
    "playerleft": "public void OnPlayerLeftRoom(Photon.Realtime.Player p)",
    "roomprops": "public void OnRoomPropertiesUpdate(ExitGames.Client.Photon.Hashtable propertiesThatChanged)",
}
CALL = {
    "joined": 'AvatarDefaults.Evaluate("E2-joined");',
    "entered": 'AvatarDefaults.Evaluate("E3-entered");',
    "props": 'AvatarDefaults.Evaluate("E4-props");',
    "left": 'AvatarDefaults.Evaluate("E6-left");',
    "disconnected": 'AvatarDefaults.Evaluate("E7-disconnect");',
    "playerleft": 'AvatarDefaults.Evaluate("E11-left");',
    "roomprops": 'AvatarDefaults.Evaluate("E12-roomprops");',
}


def _drop(src, fname, stmt):
    return _replace(src, fname, stmt, "")


# S1 ------------------------------------------------------------------------

def _s1(src):
    t = src[AD]
    body = _body(t, "private static void Prefix()", "class AvatarCreatePlayerPatch")
    assert body.count(EVAL) == 1
    assert "return false" not in body and "bool Prefix" not in _code(t)
    m = re.search(r"\[HarmonyPatch\(typeof\(PlayerAssigner\), \"CreatePlayer\"\)\]\s*"
                  r"\[HarmonyPriority\(Priority\.VeryHigh\)\]\s*internal static class AvatarCreatePlayerPatch\b",
                  _code(t))
    assert m, "the CreatePlayer prefix lost its VeryHigh priority"


def test_s1_the_spawn_prefix_evaluates_first_and_never_skips_the_original():
    _check(_s1,
           lambda s: _drop(s, AD, 'AvatarDefaults.Evaluate("E5-spawn");'),
           lambda s: _insert_after_open(s, AD, "private static void Prefix()", "            // unrelated note",
                                        "class AvatarCreatePlayerPatch"))


def test_s1_a_return_false_path_reds():
    m = _replace(_tree(), AD, 'AvatarDefaults.Evaluate("E5-spawn");', 'AvatarDefaults.Evaluate("E5-spawn"); return false;')
    with pytest.raises(AssertionError):
        _s1(m)


# S2 ------------------------------------------------------------------------

CP_ATTR = '[HarmonyPatch(typeof(PlayerAssigner), "CreatePlayer")]'


def _s2(src):
    n = sum(_code(t).count(CP_ATTR) for t in src.values())
    assert n == 4, "CreatePlayer patch census is %d, expected 4 (#352)" % n


def test_s2_the_create_player_patch_census_is_four():
    _check(_s2,
           lambda s: _replace(s, AD, "internal static class AvatarCreatePlayerPatch",
                              "internal static class AvatarCreatePlayerPatch2 { }\n    " + CP_ATTR
                              + "\n    internal static class AvatarCreatePlayerPatch"),
           lambda s: _replace(s, AD, "internal static class AvatarCreatePlayerPatch",
                              "internal static class AvatarSpawnPatch"))


# S3 / S4 / S5 ---------------------------------------------------------------

def _s3(src):
    t = src[AD]
    assert '[HarmonyPatch(typeof(CharacterCreatorHandler), "LoadFaces")]' in _code(t)
    assert _body(t, "private static void Postfix()", "class AvatarLoadFacesPatch").count(EVAL) == 1


def _cut_class(src, fname, attr, cls):
    t = src[fname]
    i = t.index(attr)
    a, b = _span(t, "internal static class " + cls)
    s = dict(src)
    s[fname] = t[:i] + t[b:]
    return s


def test_s3_the_load_faces_postfix_evaluates():
    _check(_s3,
           lambda s: _cut_class(s, AD, '[HarmonyPatch(typeof(CharacterCreatorHandler), "LoadFaces")]', "AvatarLoadFacesPatch"),
           lambda s: _replace(s, AD, "/// whose process was killed mid-room restores its own face here.",
                              "/// whose process was killed restores its own face here."))


def _s4(src):
    body = _body(src[AD], "private static void Postfix()", "class AvatarLoadFacesPatch")
    logs = re.findall(r'Plugin\.Log\.LogInfo\("\[AVATAR\] ', body)
    assert len(logs) == 1, "the launch postfix must log one positive line (#83)"


def test_s4_the_load_faces_postfix_logs_a_positive_line():
    _check(_s4,
           lambda s: _replace(s, AD, 'Plugin.Log.LogInfo("[AVATAR] LoadFaces postfix attached; launch evaluation (home "',
                              'string unused = ("[AVATAR] LoadFaces postfix attached; launch evaluation (home "'),
           lambda s: _replace(s, AD, "LoadFaces postfix attached; launch evaluation", "LoadFaces postfix ran; launch evaluation"))


def _s5(src):
    t = src[AD]
    assert '[HarmonyPatch(typeof(CharacterCreatorHandler), "SelectFace")]' in _code(t)
    assert _body(t, "private static void Postfix(int faceID)", "class AvatarSelectFacePatch").count(EVAL) == 1


def test_s5_the_select_face_postfix_evaluates():
    _check(_s5,
           lambda s: _cut_class(s, AD, '[HarmonyPatch(typeof(CharacterCreatorHandler), "SelectFace")]', "AvatarSelectFacePatch"),
           lambda s: _replace(s, AD, "/// of selectedFaceID; only faceID 0 is this seat's own selection",
                              "/// of selectedFaceID; faceID 0 alone is this seat's own selection"))


# S6 / S7 / S24 --------------------------------------------------------------

def _evaluates(src, edge):
    body = _body(src[PL], CB[edge])
    assert body.count(EVAL) == 1, "%s calls the evaluator %d times" % (edge, body.count(EVAL))
    return body


def _s6(src):
    for edge in ("left", "disconnected"):
        body = _evaluates(src, edge)
        before = body[:body.index(EVAL)]
        assert "InRoom" not in before, "%s: the evaluator call sits behind an InRoom test" % edge


def _wrap_in_inroom(src, edge):
    return _replace(src, PL, CALL[edge], "if (PhotonNetwork.InRoom) " + CALL[edge])


def test_s6_the_leave_edges_are_not_behind_an_in_room_test():
    _check(_s6, lambda s: _wrap_in_inroom(s, "left"), lambda s: _wrap_in_inroom(s, "joined"))


def test_s6_the_disconnect_edge_is_not_behind_an_in_room_test():
    _check(_s6, lambda s: _wrap_in_inroom(s, "disconnected"), lambda s: _wrap_in_inroom(s, "joined"))


@pytest.mark.parametrize("edge,other", [("joined", "entered"), ("entered", "joined"), ("props", "joined"),
                                        ("playerleft", "roomprops"), ("roomprops", "playerleft")])
def test_s7_s24_each_room_edge_evaluates_and_reds_only_its_own_row(edge, other):
    _check(lambda s: _evaluates(s, edge),
           lambda s: _drop(s, PL, CALL[edge]),
           lambda s: _drop(s, PL, CALL[other]))


# S8 ------------------------------------------------------------------------

# Ask 5, turn 2 (the ask of 25 Nov): the three settings rows left the
# settings menu; the three choices under the game's own preset grid call the
# same writers, each from its own case of AvatarGridControls.Step, and each
# writer is still edge E8.
GC = "AvatarGridControls.cs"
STEP = "internal static bool Step(AvatarChoice kind)"
ROWS = {"auto": ("case AvatarChoice.Auto:", "AvatarDefaults.SetAuto(", "internal static void SetAuto(bool on)", 'Evaluate("E8-auto");'),
        "mod": ("case AvatarChoice.Modded:", "AvatarDefaults.SetModded(", "internal static void SetModded(int slot)", 'Evaluate("E8-modded");'),
        "van": ("case AvatarChoice.Vanilla:", "AvatarDefaults.SetVanilla(", "internal static void SetVanilla(int slot)", 'Evaluate("E8-vanilla");')}


def _s8(src, row):
    case, setter, sig, _ = ROWS[row]
    step = _body(src[GC], STEP)
    assert step.count(case) == 1, "the %s choice has %d cases" % (row, step.count(case))
    i = step.index(case)
    j = step.index("break;", i)
    assert step[i:j].count(setter) == 1, "the %s choice does not call its writer" % row
    assert sum(_code(t).count(setter) for t in src.values()) == 1, "the %s writer has another caller" % row
    assert _body(src[AD], sig, "internal static class AvatarDefaults").count("Evaluate(") == 1


@pytest.mark.parametrize("row,other", [("auto", "mod"), ("mod", "van"), ("van", "auto")])
def test_s8_each_choice_under_the_grid_is_edge_e8(row, other):
    _check(lambda s: _s8(s, row),
           lambda s: _drop(s, AD, ROWS[row][3]),
           lambda s: _drop(s, AD, ROWS[other][3]))


# S9 / S10 / S13 / S25 (the apply) -------------------------------------------

APPLY = "private static int Apply(int slot, string tag)"   # fix pass 3 (H9, M3): returns the read-back
ADC = "internal static class AvatarDefaults"


def _s9(src):
    body = _body(src[AD], APPLY, ADC)
    assert body.count("hit.ClickButton();") == 1 and body.count("cch.SelectFace(0, face, slot);") == 1
    for f in NEW_FILES:
        assert 'PlayerPrefs.SetInt("SelectedFace' not in _code(src[f])


def test_s9_the_apply_goes_through_click_button():
    _check(_s9,
           lambda s: _replace(s, AD, "hit.ClickButton();", "hit.myFace.ToString();"),
           lambda s: _replace(s, AD, "/// ClickButton passes that id to SelectFace)", "/// the portrait passes that id to SelectFace)"))


def test_s9_no_selected_face_prefs_write():
    m = _insert_after_open(_tree(), AD, APPLY, '            PlayerPrefs.SetInt("SelectedFace0", slot);', ADC)
    with pytest.raises(AssertionError):
        _s9(m)


def _s10(src):
    assert _body(src[AD], APPLY, ADC).count("FacePublisher.PublishLocal();") == 1


def test_s10_the_apply_publishes_the_carrier_once():
    _check(_s10,
           lambda s: _drop(s, AD, "FacePublisher.PublishLocal();"),
           lambda s: _drop(s, AD, "CharacterCreatorPortrait hit = null;"))


def _s13(src, part):
    body = _body(src[AD], APPLY, ADC)
    term = {"send": "FaceResync.TrySendLocalFace(", "equip": "EquipFace("}[part]
    assert body.count(term) == 1, "%s occurs %d times in the apply" % (term, body.count(term))


@pytest.mark.parametrize("part,other", [("send", "equip"), ("equip", "send")])
def test_s13_the_apply_informs_the_others_and_equips_the_local_body(part, other):
    stmt = {"send": 'FaceResync.TrySendLocalFace("AVATAR");', "equip": "if (eq != null) eq.EquipFace(face);"}
    _check(lambda s: _s13(s, part), lambda s: _drop(s, AD, stmt[part]), lambda s: _drop(s, AD, stmt[other]))


def _s25(src, part):
    t = src[AD]
    if part == "resolver":
        assert _code(t).count("playerId == -1") == 1
        assert _body(t, "internal static List<CharacterCreatorPortrait> MenuPortraits()", ADC).count("playerId == -1") == 1
        assert _code(t).count("ClickButton(") == 1
        assert _body(t, APPLY, ADC).count("ClickButton(") == 1
    else:
        body = _body(t, "private static void Postfix(int faceID)", "class AvatarSelectFacePatch")
        assert re.search(r"if \(faceID != 0\) return;", body), "the own-selection filter is gone"


@pytest.mark.parametrize("part,other", [("resolver", "filter"), ("filter", "resolver")])
def test_s25_the_apply_cannot_address_another_local_players_grid(part, other):
    cut = {"resolver": lambda s: _drop(s, AD, ".Where(x => x.playerId == -1)"),
           "filter": lambda s: _drop(s, AD, "if (faceID != 0) return;")}
    _check(lambda s: _s25(s, part), cut[part], cut[other])


# S11 / S12 / S14 (the carrier and the send) --------------------------------

def _s11(src):
    for f in NEW_FILES:
        c = _code(src[f])
        assert "SetCustomProperties" not in c, f
        assert '"cr_face"' not in c, f
    assert _count(src, NEW_FILES, "PROP_FACE") == 1
    read = _body(src[AD], "private static AvatarFacingIn ReadFacing()", ADC)
    assert "FaceKey = FacePublisher.PROP_FACE" in read, "PROP_FACE is not the read-side key name"
    cms = _body(src[AR], "internal virtual bool CarriesModSignature(IList<string> keys, string faceKey)")
    assert "k == faceKey" in cms, "the per-actor test no longer skips the carrier key"


def test_s11_item_19_writes_no_carrier_key():
    _check(_s11,
           lambda s: _insert_after_open(s, AD, APPLY,
                                        "            PhotonNetwork.LocalPlayer.SetCustomProperties(new ExitGames.Client.Photon.Hashtable { { FacePublisher.PROP_FACE, null } });", ADC),
           lambda s: _insert_after_open(s, AD, "internal static void Tick()", "            FacePublisher.PublishLocal();", ADC))


def _s12(src):
    n = sum(len(re.findall(r"\bFacePublisher\.PublishLocal\s*\(", _code(t))) for t in src.values())
    assert n == 4, "FacePublisher.PublishLocal has %d call sites, expected 4" % n


def test_s12_publish_local_has_four_call_sites():
    _check(_s12,
           lambda s: _insert_after_open(s, AD, "internal static void Tick()", "            FacePublisher.PublishLocal();", ADC),
           lambda s: _insert_after_open(s, AD, "internal static void Tick()", "            TrailCosmetic.PublishLocalProps();", ADC))


def _s14(src):
    body = _body(src[PL], "internal static bool TrySendLocalFace(string tag)", "internal static class FaceResync")
    assert body.count("RpcTarget.Others") == 1 and "RpcTarget.All" not in body


def test_s14_the_face_resend_targets_the_others():
    _check(_s14,
           lambda s: _replace(s, PL, 'lp.data.view.RPC("RPCA_SetFace", RpcTarget.Others,', 'lp.data.view.RPC("RPCA_SetFace", RpcTarget.All,'),
           lambda s: _insert_after_open(s, PL, CB["joined"], "            var unrelatedTarget = RpcTarget.All;"))


# S15 (adapted: no swap reader on this lane) ---------------------------------

def _s15(src):
    for f in NEW_FILES:
        c = _code(src[f])
        assert "KeyCode." not in c and "Input.GetKeyDown(" not in c and "Keybinds" not in c, f
    upd = _body(src[PL], "private void Update()", BEH)
    assert upd.count("Input.GetKeyDown(") == 1, "the behaviour's Update reads %d keys" % upd.count("Input.GetKeyDown(")


def test_s15_item_19_binds_no_key():
    _check(_s15,
           lambda s: _replace(s, PL, "try { AvatarDefaults.Tick(); } catch { }",
                              "try { AvatarDefaults.Tick(); } catch { }\n            if (Input.GetKeyDown(KeyCode.F6)) { }"),
           lambda s: _replace(s, AD, "// The four ring sprites", "// (no KeyCode.F6 here) The four ring sprites"))


# S16 / S23 (the facing) ------------------------------------------------------

FACING = "internal virtual AvatarFacing FacingOf(AvatarFacingIn f)"
READF = "private static AvatarFacingIn ReadFacing()"


def _s16(src):
    assert _body(src[AR], FACING).count("EveryOtherFighterIsModded(") == 1
    for f in NEW_FILES:
        assert "OpponentHasMod" not in _code(src[f]), f


def test_s16_the_every_quantifier_and_not_the_any():
    _check(_s16,
           lambda s: _replace(s, AR, "return EveryOtherFighterIsModded(others, f.FaceKey)", "return OpponentHasMod(others, f.FaceKey)"),
           lambda s: _replace(s, AR, "var others = f.OtherFighterKeys;", "var otherKeys = f.OtherFighterKeys; var others = otherKeys;"))


ALLOWED_FACING_TERMS = {"PhotonNetwork.InRoom", "PhotonNetwork.OfflineMode", "RoomActors.LocalIsSpectator",
                        "PhotonNetwork.CurrentRoom", "CompetitiveRoomDetect.IsModIssuedRoom",
                        "RoomActors.ActiveFighters", "FacePublisher.PROP_FACE"}


def _s23(src):
    for f in NEW_FILES:
        c = _code(src[f])
        assert "InVanillaQuickmatch" not in c and "m_searchingType" not in c, f
    read = _body(src[AD], READF, ADC)
    named = set(re.findall(r"\b[A-Z]\w*\.[A-Z]\w*", read))
    assert named <= ALLOWED_FACING_TERMS, "the facing reads a per-seat term: %s" % sorted(named - ALLOWED_FACING_TERMS)
    assert "CompetitiveRoomDetect.IsModIssuedRoom" in named and "RoomActors.ActiveFighters" in named


def test_s23_no_per_seat_term_decides_a_facing():
    _check(_s23,
           lambda s: _replace(s, AD, "f.LocalIsSpectator = RoomActors.LocalIsSpectator;",
                              "f.LocalIsSpectator = RoomActors.LocalIsSpectator || Plugin.InVanillaQuickmatch();"),
           lambda s: _replace(s, AD, "// The four ring sprites", "// (InVanillaQuickmatch is never read) The four ring sprites"))


# S17 (the ring tick runs with the overlay closed) ---------------------------

TICK = "try { AvatarDefaults.Tick(); } catch { }"


def _s17(src):
    n = sum(_code(t).count("AvatarDefaults.Tick()") for t in src.values())
    assert n == 1
    assert _body(src[PL], "private void Update()", BEH).count("AvatarDefaults.Tick()") == 1


def test_s17_the_ring_repaint_runs_with_the_overlay_closed():
    def mutate(s):
        # after the guard, not after the opening brace: there it would still
        # run with the page closed and could not red (design S17)
        s = _drop(s, PL, TICK)
        t = s[NU]
        a, b = _span(t, "public static void Tick()")
        seg = t[a:b]
        guard = "if(!isOpen||!pageBuilt)return;"
        assert seg.count(guard) == 1
        s = dict(s)
        s[NU] = t[:a] + seg.replace(guard, guard + " " + TICK) + t[b:]
        return s

    def control(s):
        s = _drop(s, PL, TICK)
        return _insert_after_open(s, PL, "private void Update()", "            " + TICK, BEH)
    _check(_s17, mutate, control)


# S18 (one Follow helper) ------------------------------------------------------

FOLLOW = "else f = AvatarDefaults.FaceForFollow();"
BARE = "else if (cch.selectedPlayerFaces != null && cch.selectedPlayerFaces.Length > 0) f = cch.selectedPlayerFaces[0];"


def _s18(src):
    for sig in ("private static string LiveInputsKey()", "private static Inputs Capture(int preset)"):
        body = _body(src[PR], sig)
        assert body.count("AvatarDefaults.FaceForFollow()") == 1, sig
        assert "selectedPlayerFaces[0]" not in body, sig


def test_s18_portrait_render_resolves_follow_through_one_helper():
    def mutate(s):
        t = s[PR]
        a, b = _span(t, "private static Inputs Capture(int preset)")
        seg = t[a:b]
        assert seg.count(FOLLOW) == 1
        s = dict(s)
        s[PR] = t[:a] + seg.replace(FOLLOW, BARE) + t[b:]
        return s
    _check(_s18, mutate,
           lambda s: _insert_after_open(s, PR, "private static PlayerFace PickFace(int preset, StringBuilder rep)",
                                        "            var unrelated = CharacterCreatorHandler.instance.selectedPlayerFaces[0];"))


# S19 (vanilla-clean is base-loader resolvability) ---------------------------

CLEAN = "internal virtual bool VanillaClean(AvatarFaceIds fc, AvatarLoaderView l)"
LOADER = "private static AvatarLoaderView ReadLoader()"


def _s19(src):
    for f in NEW_FILES:
        assert "CUSTOM_ID_BASE" not in _code(src[f]), f
    r = _body(src[AD], LOADER, ADC)
    for term in ("CharacterCreatorItemLoader.instance", "L.eyes", "L.mouths", "L.accessories"):
        assert term in r, term
    c = _body(src[AR], CLEAN)
    for term in ("l.Eyes", "l.Mouths", "l.Accessories", "ResolvesOnABaseSeat("):
        assert term in c, term


def test_s19_vanilla_clean_is_resolvability_not_a_threshold():
    _check(_s19,
           lambda s: _replace(s, AR, "if (l == null) return false;",
                              "if (l == null || fc.Eye >= CharacterCreatorItemLoader.CUSTOM_ID_BASE) return false;"),
           lambda s: _replace(s, AD, "var L = CharacterCreatorItemLoader.instance;",
                              "var L = CharacterCreatorItemLoader.instance; var unusedLoaderName = L;"))


# S20 (no latch, no stored shown-face) ---------------------------------------

def _class_fields(text):
    """{type name: [field statements]} for every class/struct in `text`,
    read at the type's own brace depth (nested bodies skipped)."""
    masked = mask_code(text)
    out = {}
    for m in re.finditer(r"\b(class|struct)\s+(\w+)", masked):
        name = m.group(2)
        ob = masked.find("{", m.end())
        if ob == -1:
            continue
        depth, buf, stmts, i = 0, [], [], ob
        while i < len(masked):
            ch = masked[i]
            if ch == "{":
                depth += 1
                if depth == 2:
                    header = "".join(buf).strip()
                    # an auto-property is state too; a method, a nested type or
                    # an initializer body is not a field
                    if "(" not in header and not re.search(r"\b(class|struct|enum)\b", header) and "=" not in header:
                        stmts.append(header + " {property}")
                    buf = []
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
                if depth == 1:
                    buf = []
            elif depth == 1:
                buf.append(ch)
                if ch == ";":
                    st = " ".join("".join(buf).split())
                    buf = []
                    # an expression-bodied member or a method declaration is not
                    # a field; no `continue` here, which would skip the `i += 1`
                    # below and re-read this ';' as a statement of its own
                    p, e = st.find("("), st.find("=")
                    is_member = "=>" in st or (p != -1 and (e == -1 or p < e))
                    if not is_member:
                        stmts.append(st)
            i += 1
        out.setdefault(name, []).extend(stmts)
    return out


CARRIERS = {"AvatarFaceIds", "AvatarLoaderView", "AvatarSetting", "AvatarLivenessIn",
            "AvatarFacingIn", "AvatarEvalIn", "AvatarDecision"}

# Fix pass 3 (H3, the remote arm; design section 14): the card-pick popup's
# carrier ledger is the one stateful type in the rules file. It holds, per
# REMOTE actor, carrier values RECEIVED for the open popup, bound to one room
# object, in memory only: never this seat's own face, never persisted, never
# static. One instance, owned by Plugin.cs's PopupCarriers. Fix pass 4 (H3, the
# pick binding): per actor the value held is bound to one pick (Pick, Value,
# Clear), and the ledger keeps the games this seat saw start in the room and
# the pick of the popup it shows.
LEDGER_FIELDS = ["private readonly AvatarRules rules;",
                 "private readonly Dictionary<int, Entry> entries = new Dictionary<int, Entry>();",
                 "private object room;", "private int game;", "private int shown = -1;", "private string shownPick;",
                 "private string note;"]
ENTRY_FIELDS = ["internal string Pick;", "internal string Value;", "internal bool Clear;",
                "internal double DeferredSince = -1;"]
PCARRIERS = "internal static class PopupCarriers"
# Fix pass 4 (H9, M3): the depth of item 19's own select and the E9 postfixes
# it deferred, raised and restored around that one select (S36 pins where).
# Bug 434: the ring painter's grid cache (the portrait list it last read), the
# time of its next permitted rescan, and the count of scan-cost lines printed.
# None of the three holds a face, a pick or a decision.
AD_STATE = ["private static Sprite ringGold, ringBlue, ringBoth, ringRed;", "private static bool ringsBuilt;",
            "private static int ownedApplyDepth;", "private static int deferredSelectEdges;",
            "private static List<CharacterCreatorPortrait> tickGrid;", "private static long tickGridRescanAt;",
            "private static int scanCostLines;"]


def _s20(src):
    fd = _class_fields(src[AD])
    state = [st for st in fd["AvatarDefaults"] if " const " not in " " + st]
    assert state == AD_STATE, state
    for patch in ("AvatarLoadFacesPatch", "AvatarSelectFacePatch", "AvatarCreatePlayerPatch"):
        assert fd[patch] == [], (patch, fd[patch])
    fr = _class_fields(src[AR])
    assert fr["AvatarRules"] == [], fr["AvatarRules"]
    assert set(fr) == CARRIERS | {"AvatarRules", "PopupCarrierLedger", "Entry"}, sorted(fr)
    for name in CARRIERS:
        for st in fr[name]:
            assert "static" not in st.split(), (name, st)
    led = [st for st in fr["PopupCarrierLedger"] if " const " not in " " + st]
    assert led == LEDGER_FIELDS, led
    assert fr["Entry"] == ENTRY_FIELDS, fr["Entry"]
    a, b = _span(src[PL], PCARRIERS)
    pc = _class_fields(PCARRIERS + " " + src[PL][a:b])
    assert pc["PopupCarriers"] == ["private static readonly PopupCarrierLedger Ledger = new PopupCarrierLedger(new AvatarRules());"], \
        pc["PopupCarriers"]
    assert sum(_code(t).count("new PopupCarrierLedger(") for t in src.values()) == 1, "a second carrier ledger"
    # the only persisted item-19 state: four config entries, one of them Home
    for f in NEW_FILES:
        c = _code(src[f])
        assert "PlayerPrefs." not in c and "Config.Bind(" not in c, f
    binds = re.findall(r"\b(Avatar\w+) = Config\.Bind\(", _code(src[PL]))
    assert sorted(binds) == ["AvatarAutoSwitch", "AvatarHomeSlot", "AvatarModdedPreset", "AvatarVanillaPreset"], binds


def test_s20_there_is_no_latch_and_no_stored_shown_face():
    _check(_s20,
           lambda s: _replace(s, AD, "private static bool ringsBuilt;", "private static bool ringsBuilt;\n        private static bool _switchedThisRoom;"),
           lambda s: _insert_after_open(s, AD, "internal static void Tick()", "            bool _switchedThisRoom = false;", ADC))


def test_s20_a_static_in_the_rules_reds():
    m = _insert_after_open(_tree(), AR, "internal class AvatarRules", "        private static int lastApplied;")
    with pytest.raises(AssertionError):
        _s20(m)


def test_s20_a_shown_face_in_the_carrier_ledger_reds():
    # fix pass 3 (H3): the ledger keeps received values only; a field that
    # remembers what the popup showed is a latch
    _check(_s20,
           lambda s: _replace(s, AR, "private string note;", "private string note;\n        private string lastShownFace;"),
           lambda s: _replace(s, AR, "private string note;                     // what the last call decided, for the log",
                              "private string note;                     // the last call's decision, for the log"))


# S21 (the decompiled spans the design rests on) -----------------------------

DECOMPILED = [
    ("CharacterCreatorItemLoader.cs", 22, 36, "421b9423b583c87cb5fe42f91647ace6dde7ebe9f8da65bd5aaa2c4ab43acd1f"),
    ("CharacterCreatorItemEquipper.cs", 64, 94, "77b32efbc742d6f9285d248190b4e2905cedb992b2da86362bacd59d1cdeb301"),
    ("CardChoiceVisuals.cs", 123, 127, "63b6b158bcea239608f1b0edbcd2f48f644e0973f3857485d3e1e6da88add0df"),
    # Item 19 fix pass 1 (M11): the PlayerFace persistence proof the design's
    # round-1 M11 closure rests on (twelve keys per slot): LoadFace and SaveFace.
    ("PlayerFace.cs", 23, 37, "9b494c26368d35d5beae100248148a6c2fcb34946d8ed851f0310b5e5a80a1b4"),
    ("PlayerFace.cs", 39, 54, "4bb696a16552c987474f14ea76d31ddb7ad6a2ac928225f033021b6d65987d69"),
]


def _decompiled_dir():
    d = os.environ.get("SCR_DECOMPILED_DIR") or os.path.join(REPO, "logs-snapshot", "decompiled", "full")
    return d if os.path.isdir(d) else None


def _span_hash(lines, a, b):
    return hashlib.sha256(b"\n".join(lines[a - 1:b])).hexdigest()


@pytest.mark.parametrize("fname,a,b,want", DECOMPILED, ids=["%s:%d-%d" % (f, a, b) for f, a, b, _ in DECOMPILED])
def test_s21_the_decompiled_spans_are_what_the_design_records(fname, a, b, want):
    d = _decompiled_dir()
    if d is None:
        pytest.skip("the decompile is local-only; set SCR_DECOMPILED_DIR")
    with open(os.path.join(d, fname), "rb") as fh:
        lines = fh.read().split(b"\n")
    assert _span_hash(lines, a, b) == want
    # mutation: one line inside the span changes the hash
    inside = list(lines)
    inside[a] = inside[a] + b" "
    assert _span_hash(inside, a, b) != want
    # control: the neighbouring line just outside it does not
    outside = list(lines)
    outside[b] = outside[b] + b" "
    assert _span_hash(outside, a, b) == want


# S22 (the durable capture) ---------------------------------------------------

E13_WRITE = "bool written = line != null && Line(tag, line);"


def _s22(src):
    """Fix pass 1 (M8): one classification line in the evaluator, built by
    the pure formatter the harness replays (case M8), for every applied
    change AND every classification on a room edge. Fix pass 3 (M8): it is
    composed and WRITTEN before any fallible step (the missing-data return,
    the announcement, the debt writes, the apply), so no exit and no
    exception can suppress it; a missing-data exit carries MissingDataNote's
    tail naming what could not be read."""
    body = _body(src[AD], "internal static void Evaluate(string tag)", ADC)
    comp = [m.start() for m in re.finditer(r"\brules\.ClassificationLine\(", body)]
    assert len(comp) == 1, "the evaluator composes %d classification lines" % len(comp)
    stmt = body[comp[0]:body.index(";", comp[0])]
    assert "rules.ClassificationLine(tag, d, OtherFighterCount(f)" in stmt, stmt
    assert "rules.MissingDataNote(d, " in stmt, "the missing-data tail is not part of the line: %s" % stmt
    # fix pass 2 (M8): BOTH arms of the guard, read from the production
    # statement itself, immediately before the composition
    head = body.rfind("line = ", 0, comp[0])
    guard = body.rfind("if (", 0, head)
    assert body[guard:head].strip() == "if (d.Apply >= 0 || rules.LogsClassification(tag))", \
        "the classification line's guard is %r" % body[guard:head].strip()
    # fix pass 3 (M8): written once, before every fallible step
    assert body.count(E13_WRITE) == 1, "the line is not written exactly once before the work"
    w = body.index(E13_WRITE)
    assert w > comp[0]
    for later in ("if (d.NothingToRead) return;", "Announce(UnusableMessage(d.Unusable))", "WriteHome(",
                  "Apply(d.Apply, tag)", "if (d.Apply < 0) return;"):
        assert later in body and body.index(later) > w, "%s runs before the line is written" % later
    # the one other info write: an E13 line the budget held back, recorded
    # when its apply commits
    infos = [m.start() for m in re.finditer(r"Plugin\.Log\.LogInfo\(", body)]
    assert len(infos) == 1, "an info line other than the held-back E13 line"
    assert body[:infos[0]].rstrip().endswith("if (!written)"), "the second write is not the held-back line"
    assert infos[0] > body.index("if (after != d.Apply) return;"), "a held-back line is written before its commit"
    # the budget holds back E13's lines only; every room edge writes every line
    ln = _body(src[AD], "private static bool Line(string tag, string text)", ADC)
    assert 'tag.StartsWith("E13-", StringComparison.Ordinal)' in ln, ln
    assert ln.count("Plugin.Log.LogInfo(text);") == 1 and "return true;" in ln, ln
    fmt = _body(src[AR], "internal virtual string ClassificationLine(")
    for term in ('" (facing "', '", nominee "', '", other fighters "', "d.Facing", "d.Nominee", "otherFighters"):
        assert term in fmt, term
    edges = _body(src[AR], "internal virtual bool LogsClassification(string tag)")
    for e in ('"E2-"', '"E3-"', '"E6-"', '"E7-"', '"E11-"'):
        assert e in edges, e
    for e in ('"E5-"', '"E4-"', '"E9-"'):
        assert e not in edges, e


def test_s22_the_evaluator_logs_each_applied_change():
    _check(_s22,
           lambda s: _replace(s, AD, "if (d.Apply >= 0 || rules.LogsClassification(tag))", "if (d.Apply >= 0)"),
           lambda s: _replace(s, AR, '" kept slot "', '" held slot "'))


def test_s22_the_applied_arm_of_the_guard_reds():
    # fix pass 2 (M8): the round 2 controls stayed green with this arm removed
    _check(_s22,
           lambda s: _replace(s, AD, "if (d.Apply >= 0 || rules.LogsClassification(tag))", "if (rules.LogsClassification(tag))"),
           lambda s: _replace(s, AR, '" applied slot "', '" applied preset slot "'))


def test_s22_the_line_names_the_other_fighter_count():
    _check(_s22,
           lambda s: _replace(s, AR, '+ ", other fighters " + otherFighters', '+ ""'),
           lambda s: _replace(s, AR, '+ ", issued room " +', '+ ", issued " +'))


def test_s22_a_line_written_after_the_missing_data_return_reds():
    # fix pass 3 (M8): round 3 wrote nothing on a missing-data room edge
    _check(_s22,
           lambda s: _replace(s, AD, E13_WRITE + "\n                if (d.NothingToRead) return;",
                              "if (d.NothingToRead) return;\n                " + E13_WRITE),
           lambda s: _replace(s, AD, "The durable capture (S22; fix pass 3, M8): written FIRST",
                              "The durable capture (S22; fix pass 3, M8): written first"))


def test_s22_a_line_written_only_after_the_apply_reds():
    # fix pass 3 (M8): round 3 logged the line after Apply, so an exception
    # out of the apply suppressed it
    _check(_s22,
           lambda s: _replace(s, AD, E13_WRITE, "bool written = false;"),
           lambda s: _replace(s, AD, "if (!written) Plugin.Log.LogInfo(line);                // an E13 line",
                              "if (!written) Plugin.Log.LogInfo(line);                // a held-back E13 line"))


# S27 (fix pass 1, H3): one publish-or-clear helper behind all four callers --

FP = "internal static class FacePublisher"
PUB = "public static FaceCarrierAction PublishLocal(out string published, bool forPick = false)"   # the body behind both overloads (fix pass 3: forPick tags the Show-time publish)


def _s27(src):
    body = _body(src[PL], PUB, FP)
    assert not re.search(r"\breturn\s*;", mask_code(body)), "PublishLocal still has a bare return"
    assert body.count("new AvatarRules().CarrierAction(") == 1
    a, b = _one(body, "if (action == FaceCarrierAction.Clear)")
    clear = body[a:b]
    for term in ("[PROP_FACE] = null;", "SetCustomProperties(clear)", "return action;"):
        assert term in clear, term
    assert body.count("SetCustomProperties(") == 2, "a third carrier write"
    car = _body(src[AR], "internal virtual FaceCarrierAction CarrierAction(")
    assert re.search(r"if \(!facesListed \|\| !face0\.Present \|\| face0\.AllZero\) return FaceCarrierAction\.Clear;", car), car


def test_s27_a_definitive_decline_clears_the_carrier():
    _check(_s27,
           lambda s: _drop(s, PL, "PhotonNetwork.LocalPlayer.SetCustomProperties(clear);"),
           lambda s: _replace(s, PL, "cleared the face carrier (", "removed the face carrier ("))


def test_s27_the_round_1_decline_shape_reds():
    _check(_s27,
           lambda s: _replace(s, AR, "face0.AllZero) return FaceCarrierAction.Clear;", "face0.AllZero) return FaceCarrierAction.Keep;"),
           lambda s: _replace(s, AR, "if (spectator || !handlerReady || !localPlayerReady) return FaceCarrierAction.Keep;",
                              "if (!handlerReady || !localPlayerReady || spectator) return FaceCarrierAction.Keep;"))


# S28 (fix pass 1, BR-M1): every Harmony body is one exception boundary ------

HOOKS = {"E1": ("AvatarLoadFacesPatch", "private static void Postfix()"),
         "E9": ("AvatarSelectFacePatch", "private static void Postfix(int faceID)"),
         "E5": ("AvatarCreatePlayerPatch", "private static void Prefix()")}


def _match_brace(masked, ob):
    depth = 0
    for i in range(ob, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    raise CsParseError("unbalanced braces")


def _s28(src, hook):
    cls, sig = HOOKS[hook]
    body = _body(src[AD], sig, "class " + cls)
    inner = body.strip()[1:-1]
    m = mask_code(inner)
    i = len(m) - len(m.lstrip())
    assert m[i:i + 3] == "try", "%s: the body is not one exception boundary" % hook
    e = _match_brace(m, m.index("{", i))
    c = re.match(r"\s*catch\s*\(\s*Exception\s+\w+\s*\)\s*\{", m[e:])
    assert c, "%s: no catch (Exception) right after the try" % hook
    cs = e + c.end() - 1
    ce = _match_brace(m, cs)
    assert m[ce:].strip() == "", "%s: a statement outside the boundary" % hook
    catch_code = inner[cs:ce]
    assert "AvatarDefaults.Warn(" in catch_code and "Plugin.Log." not in catch_code, catch_code
    warn = _body(src[AD], "internal static void Warn(string msg)", ADC)
    assert "Plugin.Log?.LogWarning(msg)" in warn and re.search(r"catch\s*\{\s*\}", warn), warn


@pytest.mark.parametrize("hook,other", [("E1", "E9"), ("E9", "E5"), ("E5", "E1")])
def test_s28_each_hook_body_is_one_exception_boundary(hook, other):
    cls, sig = HOOKS[hook]
    _check(lambda s: _s28(s, hook),
           lambda s: _insert_after_open(s, AD, sig, "            AvatarDefaults.Tick();", "class " + cls),
           lambda s: _replace(s, AD, "[AVATAR] %s" % {"E1": "E1-launch hook failed: ", "E9": "E9-select hook failed: ",
                                                       "E5": "E5-spawn hook failed: "}[other],
                              "[AVATAR] %s" % {"E1": "E1-launch hook threw: ", "E9": "E9-select hook threw: ",
                                               "E5": "E5-spawn hook threw: "}[other]))


def test_s28_a_catch_that_logs_through_the_bare_logger_reds():
    m = _replace(_tree(), AD, 'AvatarDefaults.Warn("[AVATAR] E5-spawn hook failed: " + ex.Message);',
                 "Plugin.Log.LogWarning(ex.Message);")
    with pytest.raises(AssertionError):
        _s28(m, "E5")


# S29 (fix pass 1, BR-H1 and BR-M4): capability first, provenance never decides

def _s29(src):
    body = _body(src[AR], FACING)
    assert "ModIssuedRoom" not in mask_code(body), "the room's provenance decides a facing"
    room = body.index("if (!f.InRoom || f.OfflineMode) return AvatarFacing.Undecided;")
    unread = body.index("if (f.Unreadable) return AvatarFacing.Vanilla;")
    assert room < unread, "unreadability is consulted before an online room is established"
    assert "others.Count == 0) return AvatarFacing.Undecided;" in body
    census = _body(src[AR], "internal virtual AvatarFacing Census(AvatarLivenessIn l, AvatarFacingIn f)")
    assert census.index("if (!f.InRoom && !f.Unreadable) return FacingOf(f);") < census.index("if (Live(l))"), \
        "a confirmed exit no longer outranks liveness (H9)"


def test_s29_provenance_never_decides_the_facing():
    _check(_s29,
           lambda s: _replace(s, AR, "            var others = f.OtherFighterKeys;",
                              "            if (f.ModIssuedRoom) return AvatarFacing.Modded;\n            var others = f.OtherFighterKeys;"),
           lambda s: _replace(s, AR, "/// <summary>Term (2), capability first", "/// <summary>Term (2), the capability first"))


def test_s29_unreadability_after_the_room_and_the_exit_before_liveness():
    _check(_s29,
           lambda s: _replace(s, AR, "            if (!f.InRoom || f.OfflineMode) return AvatarFacing.Undecided;\n            if (f.Unreadable) return AvatarFacing.Vanilla;",
                              "            if (f.Unreadable) return AvatarFacing.Vanilla;\n            if (!f.InRoom || f.OfflineMode) return AvatarFacing.Undecided;"),
           lambda s: _replace(s, AR, "            if (f.LocalIsSpectator) return AvatarFacing.Undecided;\n            if (!f.RoomExists) return AvatarFacing.Undecided;",
                              "            if (!f.RoomExists) return AvatarFacing.Undecided;\n            if (f.LocalIsSpectator) return AvatarFacing.Undecided;"))


def test_s29_the_liveness_first_census_reds():
    m = _replace(_tree(), AR, "            if (!f.InRoom && !f.Unreadable) return FacingOf(f);\n            if (Live(l)) return AvatarFacing.Locked;",
                 "            if (Live(l)) return AvatarFacing.Locked;\n            if (!f.InRoom && !f.Unreadable) return FacingOf(f);")
    with pytest.raises(AssertionError):
        _s29(m)


# S30 (fix pass 1, M11 and L1): the exact assignment the nametag citation names

NT = "NametagStyler.cs"


def _s30(src):
    lines = src[NT].split("\n")
    assert lines[403].strip() == "string styled = Wrap(_baseName, skus);", "line 404: %r" % lines[403]
    assert lines[404].strip() == "", "line 405: %r" % lines[404]
    assert lines[407].strip() == "PhotonNetwork.LocalPlayer.NickName = styled;", "line 408: %r" % lines[407]


def test_s30_the_broadcast_assignment_is_at_the_cited_line():
    _check(_s30,
           lambda s: _replace(s, NT, "                string styled = Wrap(_baseName, skus);",
                              "\n                string styled = Wrap(_baseName, skus);"),
           lambda s: _replace(s, NT, "// keep fresh if Steam persona changed", "// keep it fresh if the Steam persona changed"))


# S31 (fix pass 1, M11): the refusal citation, by meaning not by line count --

TWO_V_TWO = "class PlayerAssigner_CreatePlayer_2v2_Patch"
REFUSAL = "if (__instance.hasCreatedLocalPlayer) return false;"
TEAM_EXIT = "if (slot < 0) return true;"


def _s31(src):
    t = src[PL]
    a, b = _span(t, TWO_V_TWO)
    seg = _code(t[a:b])
    assert seg.count(REFUSAL) == 1, "the already-spawned refusal occurs %d times" % seg.count(REFUSAL)
    assert seg.count(TEAM_EXIT) == 1
    between = seg[seg.index(TEAM_EXIT) + len(TEAM_EXIT):seg.index(REFUSAL)]
    assert between.strip() == "", "the refusal is no longer the statement after the team-mode exit"


def test_s31_the_already_spawned_refusal_is_where_the_design_cites_it():
    _check(_s31,
           lambda s: _replace(s, PL, REFUSAL + "     // already done", "// already done"),
           lambda s: _replace(s, PL, REFUSAL + "     // already done", REFUSAL + "     // done already"))


# S32 (fix pass 1, L1): the dual ring, the hybrid ring, the recovery text -----

RING = "private static Sprite RingSprite(string name, Color outer, Color inner)"
ENSURE = "private static void EnsureRings()"
UNUSABLE = "private static string UnusableMessage(AvatarUnusable u)"


def _s32(src, part):
    t = src[AD]
    if part == "ring":
        assert "px[y * size + x] = edge < 3 ? outer : edge < 6 ? inner : clear;" in _body(t, RING, ADC)
    elif part == "hybrid":
        body = _body(t, ENSURE, ADC)
        for stmt in ('ringGold = RingSprite("CR_AvRingGold", gold, gold);', 'ringBlue = RingSprite("CR_AvRingBlue", blue, blue);',
                     'ringBoth = RingSprite("CR_AvRingBoth", gold, blue);', 'ringRed = RingSprite("CR_AvRingRed", red, red);'):
            assert stmt in body, stmt
        assert "(isM && isV) ? ringBoth" in _body(t, "private static void PaintRings()", ADC)
    else:
        assert 'return first + "\\n" + RecoveryInstruction();' in _body(t, UNUSABLE, ADC)


@pytest.mark.parametrize("part,old,new,sig", [
    ("ring", "edge < 6 ? inner : clear", "edge < 6 ? outer : clear", RING),
    ("hybrid", 'RingSprite("CR_AvRingBoth", gold, blue)', 'RingSprite("CR_AvRingBoth", gold, gold)', ENSURE),
    ("recovery", 'return first + "\\n" + RecoveryInstruction();', "return first;", UNUSABLE),
])
def test_s32_each_low_closure_has_its_own_pair(part, old, new, sig):
    _check(lambda s: _s32(s, part),
           lambda s: _replace(s, AD, old, new),
           lambda s: _insert_after_open(s, AD, sig, "            // an unrelated note", ADC))


# S26 (one announcer) ---------------------------------------------------------

ANN = "private static void Announce(string msg)"


def _s26(src):
    assert _count(src, NEW_FILES, "CompetitiveUI.ShowNotification(") == 1
    assert _count(src, NEW_FILES, "CompetitiveUI.IsShowing(") == 1
    body = _body(src[AD], ANN, ADC)
    assert body.count("CompetitiveUI.ShowNotification(") == 1 and body.count("CompetitiveUI.IsShowing(") == 1


def test_s26_one_announcer():
    _check(_s26,
           lambda s: _replace(s, AD, "if (d.Apply < 0) return;", "if (d.Apply < 0) return;\n                CompetitiveUI.ShowNotification(\"x\", Color.white, 5f);"),
           lambda s: _replace(s, AD, "if (d.Apply < 0) return;", "if (d.Apply < 0) return;\n                Announce(RecoveryInstruction());"))


# The gate: the swap rule exists in the pure half and has no plugin caller ---

def test_the_swap_rule_has_no_caller_until_item_17_lands():
    src = _tree()
    for t in (src[AD], src[PL], src[NU]):
        c = _code(t)
        assert "SwapPermitted(" not in c and "SwapTarget(" not in c


# S33 (fix pass 2, H3): no pass rereads the cache it has just published to ----
#
# PUN updates the local player's cached properties only on the server's echo
# (learning #428), so a method that publishes the carrier and then reads
# cr_face from the cache in the same pass reads the PREVIOUS face. The sweep
# covers every method that calls FacePublisher.PublishLocal (the four sites
# S12 counts) and counts each cache read after the publish, with no
# exemption since fix pass 3 (the remote arm is no longer a cache read, see
# below), and the rule itself must answer a local picker without calling the
# remote arm.

POPUP = "static void Postfix(CardChoiceVisuals __instance, int pickerID)"
_METHOD_HEAD = re.compile(r"^(?:\[[^\]]*\]\s*)*(?:(?:public|private|internal|protected|static|override|virtual|async|unsafe)\s+)+"
                          r"[\w<>\[\],.?]+(?:\s*<[^>]*>)?\s+\w+\s*\(.*\)$", re.S)
_CACHE_READS = ("ReadCarrier(", "TryReadAndApply(", "CustomProperties[PROP_FACE]", 'CustomProperties["cr_face"]',
                "CustomProperties[FacePublisher.PROP_FACE]")


def _enclosing_method(masked, i):
    """(open, close) of the innermost METHOD block around offset i: walk out
    brace by brace, and take the first block whose head (the text back to the
    previous ; { or }) is a member declaration with modifiers and a parameter
    list - so if/foreach/try blocks and lambdas are walked past."""
    depth, j = 0, i
    while j > 0:
        j -= 1
        ch = masked[j]
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth:
                depth -= 1
                continue
            k = max(masked.rfind(";", 0, j), masked.rfind("{", 0, j), masked.rfind("}", 0, j))
            if _METHOD_HEAD.match(masked[k + 1:j].strip()):
                d2 = 0
                for e in range(j, len(masked)):
                    if masked[e] == "{":
                        d2 += 1
                    elif masked[e] == "}":
                        d2 -= 1
                        if d2 == 0:
                            return j, e + 1
                return None
    return None


# Fix pass 3 (H3, the remote arm): the same defect from the other side. This
# seat's cached copy of a REMOTE picker's carrier is the last update it
# received, which can be an earlier pick's face, so no code reads a carrier
# value out of a player's cached properties at all: the popup's remote arm is
# the carrier ledger (PopupCarriers.ForShow), fed by values as they ARRIVE
# (OnPlayerPropertiesUpdate's changed table). The plugin-wide sweep of carrier
# cache reads counts 3 terms at bdc30732 (ReadCarrier's definition, its cache
# read, and its one caller, the popup's remote arm) and 0 here.
_CARRIER_CACHE_READ = re.compile(
    r'CustomProperties\s*\[\s*(?:FacePublisher\.)?PROP_FACE\s*\]|CustomProperties\s*\[\s*"cr_face"\s*\]'
    r'|TryGetValue\(\s*(?:FacePublisher\.)?PROP_FACE\b|TryGetValue\(\s*"cr_face"|\bReadCarrier\(|\bTryReadAndApply\(')


def _carrier_cache_reads(src):
    out = []
    for fname, text in sorted(src.items()):
        code = _code(text)
        for r in _CARRIER_CACHE_READ.finditer(code):
            out.append("%s:%d %s" % (fname, code[:r.start()].count("\n") + 1, r.group(0)))
    return out


def _s33(src):
    sites, rereads = 0, []
    for fname, text in sorted(src.items()):
        masked = _masked(text)
        for m in re.finditer(r"\bFacePublisher\.PublishLocal\s*\(", masked):
            sites += 1
            span = _enclosing_method(masked, m.start())
            assert span is not None, "%s: no enclosing method for the publish at %d" % (fname, m.start())
            a, b = span
            code = _code(text[a:b])
            at = code.find("FacePublisher.PublishLocal", 0)
            for term in _CACHE_READS:
                for r in re.finditer(re.escape(term), code):
                    if r.start() < at:
                        continue
                    line = text[:a + r.start()].count("\n") + 1
                    rereads.append("%s:%d %s after the publish (the cache still holds the previous face)" % (fname, line, term))
    assert sites == 4, "%d PublishLocal sites swept, expected 4" % sites
    assert not rereads, "reread-after-publish: %d site(s): %s" % (len(rereads), "; ".join(rereads))
    stale = _carrier_cache_reads(src)
    assert not stale, "carrier cache reads (a remote copy can be an earlier pick's face): %d: %s" % (len(stale), "; ".join(stale))
    body = _body(src[PL], POPUP, "class CardChoiceVisuals_Show_Competitive_Patch")
    m = re.search(r"FacePublisher\.PublishLocal\(out (\w+), forPick: true\)", body)
    assert m, "the popup does not take the value it publishes, bound to the pick"
    assert re.search(r"\.PopupFace\(picker\.IsLocal, \w+, %s,\s*\(\) => \{ string v = PopupCarriers\.ForShow\(pickerActor\);"
                     % m.group(1), body), "the popup's remote arm is not the carrier ledger"
    for term in _CACHE_READS:
        assert term not in body, "the popup reads the carrier cache: %s" % term
    rule = _body(src[AR], "internal virtual string PopupFace(")
    local = rule.index("if (pickerIsLocal) return published == FaceCarrierAction.Publish ? publishedValue : null;")
    assert rule.find("remoteForThisPick()") > local, "the rule calls the reader before answering a local picker"
    # the ledger's arrival feed: the property callback hands the CHANGED value
    upd = _body(src[PL], "public void OnPlayerPropertiesUpdate(Photon.Realtime.Player target")
    assert upd.count("PopupCarriers.Arrived(target, changedProps);") == 1, "the ledger is not fed on arrival"
    return sites, len(rereads)


def test_s33_no_pass_rereads_the_carrier_it_published():
    _check(_s33,
           lambda s: _replace(s, PL, "() => { string v = PopupCarriers.ForShow(pickerActor); remoteShown = true; return v; });",
                              "() => pv.Owner.CustomProperties[FacePublisher.PROP_FACE] as string);"),
           lambda s: _replace(s, PL, '"the value this pass published"', '"the value published this pass"'))


def test_s33_a_local_arm_that_calls_the_reader_reds():
    _check(_s33,
           lambda s: _replace(s, AR, "if (pickerIsLocal) return published == FaceCarrierAction.Publish ? publishedValue : null;",
                              "if (pickerIsLocal && remoteForThisPick != null) return remoteForThisPick();\n"
                              "            if (pickerIsLocal) return published == FaceCarrierAction.Publish ? publishedValue : null;"),
           lambda s: _replace(s, AR, "return remoteForThisPick != null ? remoteForThisPick() : null;",
                              "return remoteForThisPick == null ? null : remoteForThisPick();"))


def test_s33_a_carrier_cache_read_anywhere_reds():
    # fix pass 3 (H3): the sweep is plugin-wide, not the popup's alone
    _check(_s33,
           lambda s: _replace(s, PL, "string v = Ledger.Show(Room(), actor, pick, Now());",
                              "string v = Ledger.Show(Room(), actor, pick, Now()) ?? (PhotonNetwork.CurrentRoom.GetPlayer(actor)"
                              ".CustomProperties[FacePublisher.PROP_FACE] as string);"),
           lambda s: _replace(s, PL, '"on arrival"', '"when it arrived"'))


# S36 (fix pass 4, H3): the pick binding, wired --------------------------------
#
# The picker binds its card-pick publish to the identity of the popup it shows
# (PopupCarriers.PickNow: the games this seat saw start in the room, counted by
# a DoStartGame prefix, and the rounds completed); a remote seat's popup
# derives the same identity, and the ledger applies a face or takes a clear
# only through AvatarRules.BoundToPopup. The consumer sweep: ONE read of a
# carrier value in the whole plugin (PopupCarriers.Arrived, the property
# callback's changed table) and THREE binding checks (the ledger's Show,
# Arrived and Tick), which are every path from a received value to an apply.

LEDGER = "internal sealed class PopupCarrierLedger"
_CARRIER_VALUE = re.compile(r'\[\s*(?:FacePublisher\.)?PROP_FACE\s*\]|\[\s*"cr_face"\s*\]')


def _carrier_value_reads(src):
    """Every carrier key subscript in code that is not an assignment target."""
    out = []
    for fname, text in sorted(src.items()):
        code = _code(text)
        for r in _CARRIER_VALUE.finditer(code):
            rest = code[r.end():r.end() + 4].lstrip()
            if rest.startswith("=") and not rest.startswith("=="):
                continue
            out.append("%s:%d" % (fname, code[:r.start()].count("\n") + 1))
    return out


def _s36(src):
    reads = _carrier_value_reads(src)
    assert len(reads) == 1, "carrier value reads %d, expected 1 (PopupCarriers.Arrived): %s" % (len(reads), reads)
    arr = _body(src[PL], "internal static void Arrived(Photon.Realtime.Player target", PCARRIERS)
    assert ("string v = Ledger.Arrived(Room(), target.ActorNumber, changed[FacePublisher.PROP_FACE] as string, PickNow(), Now());"
            in arr), "the one read does not reach the ledger with this seat's pick identity"
    show = _body(src[PL], "internal static string ForShow(int actor)", PCARRIERS)
    assert "string pick = PickNow();" in show and "Ledger.Show(Room(), actor, pick, Now())" in show, \
        "the popup's remote arm does not hand the ledger the pick it shows"
    a, b = _span(src[AR], LEDGER)
    ledger = _code(src[AR][a:b])
    checks = ledger.count("rules.BoundToPopup(")
    assert checks == 3, "binding checks in the ledger: %d, expected 3 (Show, Arrived, Tick)" % checks
    for sig in ("internal string Show(object currentRoom, int actor, string popupPick, double now)",
                "internal string Arrived(object currentRoom, int actor, string value, string currentPick, double now)",
                "internal string Tick(object currentRoom, double now)"):
        assert _body(src[AR], sig, LEDGER).count("rules.BoundToPopup(") == 1, sig
    assert ledger.count("rules.PickBinding(") == 1, "the ledger reads a value's binding more than once"
    outside = sum(_code(t).count("BoundToPopup(") for f, t in src.items() if f != AR)
    assert outside == 0, "a binding check outside the ledger: %d" % outside
    # the picker's own publish at its popup is bound to that popup's pick
    pub = _body(src[PL], "public static FaceCarrierAction PublishLocal(out string published, bool forPick = false)",
                "internal static class FacePublisher")
    assert pub.count("string pick = forPick ? PopupCarriers.PickNow() : null;") == 1, "the card-pick publish takes no pick"
    assert pub.count("PopupCarrierLedger.BoundFace(serialized, pick)") == 1, "the published face is not bound to the pick"
    assert pub.count("PopupCarrierLedger.BoundClear(pick)") == 1, "the published clear is not bound to the pick"
    # the game half of the identity: a DoStartGame prefix
    t = src[PL]
    pa, pb = _span(t, "internal static class GMArmsRace_DoStartGame_PopupCarrier_Patch")
    assert '[HarmonyPatch(typeof(GM_ArmsRace), "DoStartGame")]' in t[max(0, pa - 300):pa], \
        "the game counter is not a DoStartGame patch"
    pre = _code(t[pa:pb])
    assert "private static void Prefix()" in pre and pre.count("PopupCarriers.GameStarted();") == 1, \
        "no game is counted at DoStartGame"
    return len(reads), checks


def test_s36_the_carrier_is_bound_to_the_pick_and_read_once():
    _check(_s36,
           lambda s: _replace(s, AR, "if (actor == shown && rules.BoundToPopup(pick, shownPick))",
                              "if (actor == shown && pick != null)"),
           lambda s: _replace(s, PL, '"[POPUP] carrier ledger game start failed: "',
                              '"[POPUP] the carrier ledger game start failed: "'))


def test_s36_an_unbound_card_pick_publish_reds():
    _check(_s36,
           lambda s: _replace(s, PL, "if (pick != null) serialized = PopupCarrierLedger.BoundFace(serialized, pick);", ""),
           lambda s: _replace(s, PL, "if (pick != null) serialized = PopupCarrierLedger.BoundFace(serialized, pick);",
                              "if (null != pick) serialized = PopupCarrierLedger.BoundFace(serialized, pick);"))


def test_s36_a_popup_that_hands_over_no_pick_reds():
    _check(_s36,
           lambda s: _replace(s, PL, "string v = Ledger.Show(Room(), actor, pick, Now());",
                              "string v = Ledger.Show(Room(), actor, null, Now());"),
           lambda s: _replace(s, PL, "published bound to this pick, {when})", "published, bound to this pick, {when})"))


def test_s36_a_second_carrier_value_read_reds():
    _check(_s36,
           lambda s: _replace(s, PL, "            if (v != null) ApplyNow(target.ActorNumber, v, \"on arrival\");",
                              "            if (v != null) ApplyNow(target.ActorNumber, v, \"on arrival\");\n"
                              "            else v = target.CustomProperties[FacePublisher.PROP_FACE] as string;"),
           lambda s: _replace(s, PL, '"on arrival"', '"when it arrived"'))


# S36 (fix pass 4, H9 and M3): the depth guard ---------------------------------
#
# Harmony runs the SelectFace postfix (E9) whenever SelectFace returns
# normally, also when the selection did not move. Inside item 19's own apply
# the postfix defers (AvatarRules.DefersSelectEdge over the depth Apply holds
# around its one select), so Apply's read-back alone decides and a LATER edge
# retries; no synchronous re-entry of the evaluator.

SELECT_PATCH = "internal static class AvatarSelectFacePatch"
GUARD = "if (new AvatarRules().DefersSelectEdge(AvatarDefaults.OwnedApplyDepth)) { AvatarDefaults.SelectEdgeDeferred(); return; }"


def _s36_guard(src):
    post = _body(src[AD], "private static void Postfix(int faceID)", SELECT_PATCH)
    g, e = post.find(GUARD), post.find('AvatarDefaults.Evaluate("E9-select");')
    assert g != -1 and e != -1 and g < e, "the E9 postfix does not defer inside the owned apply before it evaluates"
    assert post.count("AvatarDefaults.Evaluate(") == 1, "the E9 postfix evaluates more than once"
    ap = _body(src[AD], "private static int Apply(int slot, string tag)", ADC)
    assert ap.count("ownedApplyDepth++;") == 1 and ap.count("finally { ownedApplyDepth--; }") == 1, \
        "the depth is not held once around the select"
    inc, dec = ap.find("ownedApplyDepth++;"), ap.find("finally { ownedApplyDepth--; }")
    sel = [ap.find("hit.ClickButton();"), ap.find("cch.SelectFace(0, face, slot);")]
    assert all(inc < s < dec for s in sel), "a select outside the held depth"
    assert ap.find("int now = ReadLive(CharacterCreatorHandler.instance);") > dec, "the read-back does not follow the select"
    whole = _code(src[AD])
    assert whole.count("ownedApplyDepth++") == 1 and whole.count("ownedApplyDepth--") == 1 \
        and "ownedApplyDepth =" not in whole, "the depth is written outside Apply's select"
    return True


def test_s36_the_e9_postfix_defers_inside_the_owned_apply():
    _check(_s36_guard,
           lambda s: _replace(s, AD, GUARD, ""),
           lambda s: _replace(s, AD, "if (faceID != 0) return;", "if (faceID != 0) { return; }"))


def test_s36_a_select_outside_the_held_depth_reds():
    _check(_s36_guard,
           lambda s: _replace(s, AD, "ownedApplyDepth++;", ""),
           lambda s: _replace(s, AD, 'fault = "the select threw " + ex.GetType().Name', 'fault = "the select threw: " + ex.GetType().Name'))


# S35 (fix pass 2, H6 M8 BR-M4 L1 H9 M3): the production probe ----------------
#
# tools/item19-controls/prodprobe compiles THIS tree's plugin/AvatarDefaults.cs
# and plugin/AvatarDefaultRules.cs, unedited, against stand-ins for the game,
# and drives the real evaluator; each id is one behaviour read at the sink a
# player would see. item19_controls.py mutates the production expressions
# (each liveness assignment, both log-guard arms, the staged room read, the
# sprite and announcement sinks, the deferred restoration) and requires this
# test to go red on each and stay green on a neighbouring twin.

PRODPROBE = Path(REPO) / "tools" / "item19-controls" / "prodprobe"
# FIX 1 N2: the plugin files the production probe compiles (its csproj names the same set)
PROBE_PLUGIN_SET = (AD, AR, "AvatarGridRules.cs")
_TYPE_DECL = re.compile(r"^[ \t]*(?:(?:public|internal|private|protected|static|sealed|abstract|partial|readonly)\s+)*"
                        r"(?:class|struct|enum|interface)\s+(\w+)", re.M)


_TOP_TYPES = {}


def _top_types(text):
    """The types a file declares at namespace level (brace depth 0 or 1), kept per text."""
    got = _TOP_TYPES.get(text)
    if got is None:
        m = mask_code(text) if "class" in text or "enum" in text or "struct" in text else ""
        got, depth, last = set(), 0, 0
        for mo in _TYPE_DECL.finditer(m):
            seg = m[last:mo.start()]
            depth += seg.count("{") - seg.count("}")
            last = mo.start()
            if depth <= 1:
                got.add(mo.group(1))
        _TOP_TYPES[text] = got
    return got


def _probe_src(src):
    s = dict(src)
    for k, f in (("@stubs", "Stubs.cs"), ("@csproj", "item19-prodprobe.csproj")):
        with io.open(str(PRODPROBE / f), encoding="utf-8") as fh:
            s[k] = fh.read()
    return s


# FIX 1B R5c: an identifier of the code that is not a member's name: not after a dot (a member access), and not
# before an opening parenthesis (a method's call or declaration) unless after `new` (a construction). FIX 1C C5: a
# type named through the plugin's one namespace (`CompetitiveRounds.T`, `global::CompetitiveRounds.T`) is read too:
# the identifier after that prefix is a top-level plugin type, whatever follows it
_IDENT = re.compile(r"(?<![\w@.])(?:global::)?CompetitiveRounds\.([A-Za-z_]\w*)"
                    r"|\bnew\s+(?:(?:global::)?CompetitiveRounds\.)?([A-Za-z_]\w*)|(?<![\w@.])([A-Za-z_]\w*)\b(?!\s*\()")


def probe_set_closes(src):
    """The probe builds only if every plugin type its plugin files name is in the set or
    stood in for by Stubs.cs, and its csproj compiles exactly that set (N2: AvatarDefaults
    came to name AvatarGridRules and AvatarGridControls; neither was in the set)."""
    items = re.findall(r'<Compile Include="([^"]+)"', src["@csproj"])
    pset = [f for f in items if f not in ("Stubs.cs", "ProdProbe.cs")]
    plugin_types = set()
    for f, t in src.items():
        if f.endswith(".cs") and not f.startswith("@"):
            plugin_types.update(_top_types(t))
    have = set(_TYPE_DECL.findall(mask_code(src["@stubs"])))
    for f in pset:
        have.update(_TYPE_DECL.findall(src[f]))
    named = set()
    for f in pset:
        # FIX 1B R5c: ONE rule for every form a type's name takes (a field or parameter type, a cast, `is`,
        # `typeof`, a static access, a construction, a generic argument, an array): every identifier of the code,
        # strings and comments blanked (mask_code), that is a plugin type's name; a member's name is not read
        # (_IDENT), and a type named through the plugin's namespace, plain or global::, is read (FIX 1C C5)
        named.update(a or b or c for a, b, c in _IDENT.findall(mask_code(src[f])))
    missing = sorted((named & plugin_types) - have)
    assert not missing, "the probe's set names plugin types it neither compiles nor stubs: %s" % missing


def test_n2_the_production_probe_compiles_every_plugin_type_its_files_name():
    items = re.findall(r'<Compile Include="([^"]+)"', _probe_src({})["@csproj"])
    assert sorted(items) == sorted(("Stubs.cs", "ProdProbe.cs") + PROBE_PLUGIN_SET), items   # the fixture copies this set
    _check(lambda s: probe_set_closes(_probe_src(s) if "@stubs" not in s else s),
           lambda s: _replace(_probe_src(s), "@csproj", '    <Compile Include="AvatarGridRules.cs" />\n', ""),
           lambda s: _replace(_probe_src(s), "@stubs", "        internal static int Painted;", "        internal static int Painted;   // control"))


def test_n2_r5c_every_form_of_a_type_name_is_read_and_a_string_or_comment_is_not():
    """FIX 1B R5c: a plugin type the probe neither compiles nor stubs, planted in a probe file in each form, is red;
    the same name in a string or a comment stays green."""
    base = _probe_src(_tree())
    probe_set_closes(base)
    have = set(_TYPE_DECL.findall(mask_code(base["@stubs"])))
    for f in PROBE_PLUGIN_SET:
        have.update(_TYPE_DECL.findall(base[f]))
    outside = sorted(t for f, x in base.items() if f.endswith(".cs") and not f.startswith("@") for t in _top_types(x)
                     if t not in have)
    assert len(outside) >= 2, "fewer than two plugin types stand outside the probe's set to plant"
    # FIX 1C C5: two plugin types, each in every form, the namespace-prefixed ones among them
    for ty in outside[:2]:
        forms = {"field type": "static %s f;" % ty, "parameter type": "static void M(%s p) { }" % ty,
                 "cast": "static object M(object o) { return (%s)o; }" % ty, "is": "static bool M(object o) { return o is %s; }" % ty,
                 "typeof": "static object M() { return typeof(%s); }" % ty, "static access": "static object M() { return %s.X; }" % ty,
                 "construction": "static object M() { return new %s(); }" % ty,
                 "generic argument": "static object M() { return new System.Collections.Generic.List<%s>(); }" % ty,
                 "array": "static %s[] f;" % ty,
                 "namespace field type": "static CompetitiveRounds.%s f;" % ty,
                 "namespace construction": "static object M() { return new CompetitiveRounds.%s(); }" % ty,
                 "global namespace field type": "static global::CompetitiveRounds.%s f;" % ty,
                 "global namespace construction": "static object M() { return new global::CompetitiveRounds.%s(); }" % ty,
                 "namespace static access": "static object M() { return CompetitiveRounds.%s.X; }" % ty}
        for form, member in forms.items():
            planted = dict(base)
            planted[AD] = base[AD] + "\ninternal static class ZzPlant { %s }\n" % member
            try:
                probe_set_closes(planted)
            except AssertionError as e:
                assert ty in str(e), (form, str(e))
            else:
                raise AssertionError("the %s form of %s was not read" % (form, ty))
    for form, member in {"string": "static string S = \"%s\";" % ty, "comment": "// %s\n" % ty}.items():
        ctl = dict(base)
        ctl[AD] = base[AD] + "\ninternal static class ZzPlant { %s }\n" % member
        probe_set_closes(ctl)
    _check(lambda s: probe_set_closes(_probe_src(s) if "@stubs" not in s else s),
           lambda s: _replace(_probe_src(s), "@stubs", "    internal static class AvatarGridControls\n", "    internal static class AvatarGridControlsGone\n"),
           lambda s: _replace(_probe_src(s), "@stubs", "            Painted++;", "            Painted += 1;"))
PRODPROBE_IDS = ("H6a", "H6b", "H6c", "H9c", "H9s", "M3t", "BRM4", "M8apply", "M8room", "L1sprite", "L1announce",
                 # fix pass 3 (Codex BUILD round 3): a debt cleared only on a committed
                 # read-back (H9t, H9r, M3x), the line on every exit (M8e2, M8e3,
                 # M8def, M8exc), the popup's remote arm (H3remote)
                 "H9t", "H9r", "M3x", "M8e2", "M8e3", "M8def", "M8exc", "H3remote",
                 # fix pass 4 (Codex BUILD round 4): the fix pass 3 non-commit
                 # forms as named negatives (H9rmask, M3xmask; H9r and M3x now
                 # run the E9 postfix), a persistent no-op select (H9loop), the
                 # postfix deferred then retried (H9defer), the pick binding
                 # (H3late, H3after, H3before)
                 "H9rmask", "M3xmask", "H9loop", "H9defer", "H3late", "H3after", "H3before",
                 # bug 444: the apply writes the slot's preset when the portrait
                 # for it has not started (an all-zero default myFace): the
                 # night's 1v2 sequence (B444night), a started grid keeps the
                 # portrait route (B444live), an unauthored nominee is refused
                 # (B444unauth)
                 "B444night", "B444live", "B444unauth")


def _dotnet():
    import shutil
    found = shutil.which("dotnet")
    if found:
        return found
    candidate = Path(os.path.expanduser("~")) / ".dotnet" / "dotnet.exe"
    return str(candidate) if candidate.exists() else None


@pytest.fixture(scope="module")
def prodprobe(tmp_path_factory):
    import shutil
    import subprocess
    require_dotnet_opt_in()
    dotnet = _dotnet()
    if dotnet is None:
        pytest.skip("dotnet CLI not on this machine")
    d = tmp_path_factory.mktemp("prodprobe")
    for f in ("Stubs.cs", "ProdProbe.cs", "item19-prodprobe.csproj"):
        shutil.copyfile(str(PRODPROBE / f), str(d / f))
    # FIX 1 N2: AvatarDefaults names AvatarGridRules (copied, the real file) and
    # AvatarGridControls.Paint (a stand-in in Stubs.cs: the controls need the reflection UI)
    for f in PROBE_PLUGIN_SET:
        shutil.copyfile(str(PLUGIN / f), str(d / f))
    b = subprocess.run([dotnet, "build", str(d / "item19-prodprobe.csproj"), "-c", "Release", "-nologo", "-v", "q"],
                       capture_output=True, text=True, timeout=600)
    assert b.returncode == 0, "the production probe did not build:\n" + b.stdout[-4000:] + b.stderr[-2000:]
    dll = d / "bin" / "Release" / "net10.0" / "item19-prodprobe.dll"
    r = subprocess.run([dotnet, str(dll)], capture_output=True, text=True, timeout=300)
    lines = {}
    for line in r.stdout.splitlines():
        m = re.match(r"PROBE (\S+) (PASS|FAIL) \| (.*)$", line)
        if m:
            lines[m.group(1)] = (m.group(2), m.group(3))
    return lines, r.stdout


def test_s35_the_production_probe_reports_every_id(prodprobe):
    lines, out = prodprobe
    assert sorted(lines) == sorted(PRODPROBE_IDS), "probe ids %s\n%s" % (sorted(lines), out[-3000:])


@pytest.mark.parametrize("pid", PRODPROBE_IDS)
def test_s35_the_production_evaluator_holds(prodprobe, pid):
    lines, out = prodprobe
    assert pid in lines, "the probe did not report %s\n%s" % (pid, out[-3000:])
    verdict, detail = lines[pid]
    assert verdict == "PASS", "%s: %s" % (pid, detail)


# i18n gate part 3 (design 2.10): item 19's keys plus the reused "Preset {0}"
# carry es/ru/uk/sv drafts. Ask 5, turn 2: the 18 keys of the settings rows
# (labels, help bodies, reasons, option labels) and of the grid's legend left
# with them, no code draws them; the three choices' words under the game's own
# grid joined. 25 - 18 + 3 = 10. ADD 2 (L3, L4): the red line's one key of
# that turn (never released) gave way to two red-line keys, one per reason a
# red tile's preset is not used, and four answers to a press that changes
# nothing. 10 - 1 + 6 = 15 -------------------------------------------------------

ITEM19_LITERALS = [
    "Avatar auto-switch: <color=#88FF88>ON</color>",
    "Avatar auto-switch: <color=#FF9966>OFF</color>",
    "Modded avatar, <color=#FFD94D>gold ring</color>: {0}",
    "Vanilla avatar, <color=#7FD4FF>blue ring</color>: {0}",
    "<color=#FF6B6B>Red ring</color> on preset {0}: it has items an unmodded player cannot see, so it is not used as your vanilla avatar",
    "<color=#FF6B6B>Red ring</color> on preset {0}: it has never been customised, so it is not used as your vanilla avatar",
    "Change this in the menu, outside a game room",
    "Your own avatar is being put back first: try again in a moment",
    "No preset has been customised yet: build one in the character menu first",
    "No preset an unmodded player can see yet: build one from base-game items only",
    "Switched to your vanilla avatar for this room.",
    "Switched back to your modded avatar.",
    "Your vanilla avatar preset has items an unmodded player cannot see, so your avatar was not switched.",
    "That preset has never been customised, so your avatar was not switched.",
    "To make a preset an unmodded opponent can see: open the character menu, choose an empty preset, and build the face from base-game eyes, mouths and details only.",
]
REUSED = "Preset {0}"
_ENTRY = re.compile(r'\[("(?:[^"\\]|\\.)*")\]\s*=\s*("(?:[^"\\]|\\.)*")')


def _catalogues(text):
    out = {}
    for loc in ("ES", "RU", "UK", "SV"):
        a, b = _one(text, "private static readonly Dictionary<string, string> %s = new Dictionary<string, string>" % loc)
        d = {}
        for m in _ENTRY.finditer(text[a:b]):
            d[json.loads(m.group(1))] = json.loads(m.group(2))
        out[loc] = d
    return out


def _part3(src, keys):
    cats = _catalogues(src[CAT])
    for loc, d in cats.items():
        for k in keys:
            assert d.get(k), "%s has no %s draft for %r" % (CAT, loc, k[:60])


def test_i18n_every_item_19_literal_is_a_harvested_source_key():
    with io.open(os.path.join(REPO, "tools", "i18n_source.json"), encoding="utf-8") as fh:
        strings = set(json.load(fh)["strings"])
    missing = [k for k in ITEM19_LITERALS + [REUSED] if k not in strings]
    assert not missing, missing
    assert len(set(ITEM19_LITERALS)) == 15


def test_i18n_part_3_every_key_carries_four_drafts():
    keys = ITEM19_LITERALS + [REUSED]

    def strip_drafts(s, key):
        t = s[CAT]
        lit = re.escape(json.dumps(key, ensure_ascii=True).replace("\\u2014", "\\u2014"))
        t2, n = re.subn(r"\n[ \t]*\[" + lit + r"\][^\n]*", "", t)
        assert n == 4, (key, n)
        s = dict(s)
        s[CAT] = t2
        return s
    # control key: one item 19 does not consume
    _check(lambda s: _part3(s, keys),
           lambda s: strip_drafts(s, REUSED),
           lambda s: strip_drafts(s, "A player joined the match"))
