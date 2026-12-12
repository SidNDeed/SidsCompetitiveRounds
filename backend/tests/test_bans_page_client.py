"""The Bans page's call sites (ask 2026-11-24, lane BAN-CLIENT-1).

What the page shows, sends and reads is BanRules' (plugin/BanListRules.cs),
which tools/client-rules-harness executes (suite `ban`). This file reads the
plugin source where those rules meet Unity:

  - the row draws every text of RowText, whole (no cut on any of them), with
    the height the rule computes; the date with the admin is a line of its
    own; its buttons are the rule's RowButtons, in that order, and each is
    wired to its own action (no width is asserted here: the harness holds
    the column the buttons leave);
  - a Copy press reaches the clipboard through CopyMark.Press alone;
  - a details save is sent only for what BeginSave answered, once, its answer
    is taken only by the save in flight, what was saved goes into the row's
    entry, and the list is read again only after the server confirmed it;
    the editors are kept by the banned id (BanRules.DetailsEditors);
  - the two windows are terms of both gates the page stands behind, are
    drawn and backed once inside one guard, close their scroll views in a
    finally, and measure their titles, notes and status line;
  - the Banned tab draws the region credit; the banned player's line is
    measured on the ban page (the Settings row has none: its page is never
    open on a locked account);
  - the picker searches the details, and the consent text gained one sentence
    below its long key;
  - every text the Banned tab makes is made where the game's font draws a
    hyphen (L1 of the look): at BanRules.InkPt or more, or it is a button
    whose label has no hyphen in any language;
  - a ban's row in the picker wraps and is drawn whole, its layout lines
    before its text (L2: FOLD-FIX-1's order);
  - the Banned tab says which read its list is (being read, read at a time,
    could not be read) and counts only a list that was read; its Refresh
    reads the list again, never while a read is under way; a failed unban
    is said (L3).

Every check has a control: the same check on a copy with one change, which
must make that check's own line appear. Where one check walks a list (the
row's parts, its buttons, its lines), the controls take one item of it: the
date line and the id (parts), every button, the date line (lines).
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from _cs_structure import code_of

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugin"
FILES = ("NativeUI.cs", "BanAdminUI.cs", "BanListRules.cs", "CompetitiveUI.cs", "ApiClient.cs", "I18nCatalogues.cs",
         "InfoLibrary.cs", "BanUI.cs")

BUILD = "private static GameObject BuildAdminBanRow(Transform parent, int idx)"
FILL = "private static void FillAdminBanRow(GameObject row, ApiClient.BannedUserEntry e)"
LINE = "private static void SetBanRowLine(GameObject row, string name, string text, string measured, int pt)"
COPY = "private static void CopyBannedId(string steamId)"


def _src():
    return {f: (PLUGIN / f).read_text(encoding="utf-8") for f in FILES}


def _flat(text: str) -> str:
    return re.sub(r"\s+", "", text)


@lru_cache(maxsize=256)
def _flat_code(text: str, sig: str = None) -> str:
    """code_of, flattened, kept per (text, signature): a control changes one
    file's text, so every other file's reading is the same as the tree's."""
    return _flat(code_of(text, sig))


def _body(src: dict, name: str, sig: str) -> str:
    return _flat_code(src[name], sig)


def _control(src: dict, name: str, old: str, new: str) -> dict:
    """The copy: `old` must stand exactly once (line ends as LF)."""
    text = src[name].replace("\r\n", "\n")
    assert text.count(old) == 1, old
    src[name] = text.replace(old, new)
    return src


def _row_problems(src: dict) -> list:
    out = []
    build, fill, line = _body(src, "NativeUI.cs", BUILD), _body(src, "NativeUI.cs", FILL), _body(src, "NativeUI.cs", LINE)
    if "vart=BanRules.RowText(b,BannedRowTimeLeft(e),AdminWhole,AdminDate);" not in fill:
        out.append("the row's texts are not RowText's, whole")
    for part in ("t.Name", "t.Word", "t.Left", "t.Id", "t.Meta", "t.Reason", "t.Details", "t.Place"):
        if part not in fill:
            out.append("the row does not draw " + part)
    if "Trunc(" in fill or "AdminDisplay(" in fill or "Trunc(" in line:
        out.append("the row cuts a text")
    if "UIFactory.SetTextRaw(c,text);" not in line or "BanRules.TextHeight(measured,pt,BanRules.RowColumn())" not in line:
        out.append("a line is not raw, or its height is not the rule's")
    if "privatestaticstringAdminWhole" in _flat(src["NativeUI.cs"]) or "AdminDisplay(value,1<<20)" not in _flat(src["NativeUI.cs"]):
        out.append("AdminWhole cuts")
    labels = re.findall(r'CreateButton\(\$"AB[A-Z]+\{idx\}",row\.transform,"([^"]+)"', build.replace("Timeleft", "Time left"))
    want = re.search(r"RowButtons = \{([^}]*)\}", code_of(src["BanListRules.cs"])).group(1)
    if labels != re.findall(r'"([^"]+)"', want):
        out.append("the row's buttons are not the rule's")
    # X5: the date with the admin is a wrapped line of its own (ABM), and the
    # id line holds the id and Copy alone
    for name in ("ABT", "ABM", "ABR", "ABDT", "ABP"):
        if 'BanRowLine(col.transform,"' + name + '"' not in build or 'SetBanRowLine(row,"' + name + '",' not in fill:
            out.append(name + " is not built and filled")
    if "idLine.transform" in build.split('CreateButton($"ABCP{idx}",idLine.transform', 1)[-1]:
        out.append("the id line holds more than the id and Copy")
    for button, call in (("copyBtn", "CopyBannedId(e.steam_id)"), ("detailsBtn", "BanAdminUI.OpenDetails(e.rec)"),
                         ("linksBtn", "BanAdminUI.OpenLinks(e.rec)"), ("lengthBtn", "StartBanLengthChange(e)"),
                         ("unbanBtn", "ConfirmUnban(e.steam_id,e.display_name)")):
        if not re.search(r"WireButton\(" + button + r"\.gameObject,[^;]*,\(\)=>" + re.escape(call) + r"\);", fill):
            out.append(button + " is not wired to " + call)
    return out


def test_the_row_draws_every_text_whole_and_wires_its_buttons():
    assert _row_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("NativeUI.cs", "BanRules.RowText(b, BannedRowTimeLeft(e), AdminWhole, AdminDate)",
     "BanRules.RowText(b, BannedRowTimeLeft(e), s => AdminDisplay(s, 120), AdminDate)", "the row's texts are not RowText's, whole"),
    ("NativeUI.cs", 'SetBanRowLine(row, "ABM", t.Meta, t.Meta, BanRules.RowTextPt);', 'SetBanRowLine(row, "ABM", "", "", BanRules.RowTextPt);',
     "the row does not draw t.Meta"),
    ("NativeUI.cs", 'SetBanRowText(row, "ABC/ABI/ABID", t.Id);', 'SetBanRowText(row, "ABC/ABI/ABID", "");', "the row does not draw t.Id"),
    ("NativeUI.cs", 'SetBanRowText(row, "ABC/ABI/ABID", t.Id);', 'SetBanRowText(row, "ABC/ABI/ABID", t.Id); Trunc(t.Id, 20);',
     "the row cuts a text"),
    ("NativeUI.cs", "(float)BanRules.TextHeight(measured, pt, BanRules.RowColumn())", "16f", "a line is not raw, or its height is not the rule's"),
    ("NativeUI.cs", "AdminDisplay(value, 1 << 20)", "AdminDisplay(value, 60)", "AdminWhole cuts"),
    ("BanListRules.cs", '"Details", "Time left", "Links", "Unban" }', '"Details", "Unban" }', "the row's buttons are not the rule's"),
    ("NativeUI.cs", 'BanRowLine(col.transform, "ABM", BanRules.RowTextPt, C_LABEL);', "", "ABM is not built and filled"),
    ("NativeUI.cs", 'BanRowLine(col.transform, "ABM", BanRules.RowTextPt, C_LABEL);',
     'UIFactory.CreateText("ABM2", idLine.transform, "", BanRules.RowTextPt, C_LABEL, UIFactory.AlignMidLeft, sizeDelta: Vector2.zero);\n'
     '            BanRowLine(col.transform, "ABM", BanRules.RowTextPt, C_LABEL);', "the id line holds more than the id and Copy"),
    ("NativeUI.cs", "() => CopyBannedId(e.steam_id)", "() => { }", "copyBtn is not wired to CopyBannedId(e.steam_id)"),
    ("NativeUI.cs", "() => BanAdminUI.OpenDetails(e.rec)", "() => { }", "detailsBtn is not wired to BanAdminUI.OpenDetails(e.rec)"),
    ("NativeUI.cs", "() => BanAdminUI.OpenLinks(e.rec)", "() => { }", "linksBtn is not wired to BanAdminUI.OpenLinks(e.rec)"),
    ("NativeUI.cs", "() => StartBanLengthChange(e)", "() => { }", "lengthBtn is not wired to StartBanLengthChange(e)"),
    ("NativeUI.cs", "() => ConfirmUnban(e.steam_id, e.display_name)", "() => { }", "unbanBtn is not wired to ConfirmUnban(e.steam_id,e.display_name)"),
])
def test_control_the_row(name, old, new, want):
    assert want in _row_problems(_control(_src(), name, old, new))


def _copy_problems(src: dict) -> list:
    out = []
    copy = _body(src, "NativeUI.cs", COPY)
    if copy.count("banCopy.Press(steamId,Time.realtimeSinceStartup,s=>GUIUtility.systemCopyBuffer=s)") != 1:
        out.append("V3: the row's Copy does not write through CopyMark once")
    if copy.count("systemCopyBuffer") != 1:
        out.append("V3: the row's Copy writes the clipboard another time")
    ui = _flat(code_of(src["BanAdminUI.cs"]))
    if ui.count("systemCopyBuffer") != 1 or "_copy.Press(l.SteamId,now,s=>GUIUtility.systemCopyBuffer=s);" not in ui:
        out.append("V3: the links window's Copy does not write through CopyMark once")
    if 'GUI.Button(newRect(idW,y,120,24),_copy.Label(l.SteamId,now),_buttonStyle)&&ClickGuard.Claim("cr_banlinks_copy_"+l.SteamId)' not in ui:
        out.append("V3: the links window's Copy is not one claim per click")
    return out


def test_v3_copy_writes_the_clipboard_once_per_click():
    assert _copy_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("NativeUI.cs", "banCopy.Press(steamId, Time.realtimeSinceStartup, s => GUIUtility.systemCopyBuffer = s)",
     "banCopy.Press(steamId, Time.realtimeSinceStartup, s => { GUIUtility.systemCopyBuffer = s; })",
     "V3: the row's Copy does not write through CopyMark once"),
    ("NativeUI.cs", "Plugin.Instance.StartCoroutine(RepaintAfterCopy());", "Plugin.Instance.StartCoroutine(RepaintAfterCopy()); GUIUtility.systemCopyBuffer = steamId;",
     "V3: the row's Copy writes the clipboard another time"),
    ("BanAdminUI.cs", "_copy.Press(l.SteamId, now, s => GUIUtility.systemCopyBuffer = s);", "GUIUtility.systemCopyBuffer = l.SteamId;",
     "V3: the links window's Copy does not write through CopyMark once"),
    ("BanAdminUI.cs", '\n                        && ClickGuard.Claim("cr_banlinks_copy_" + l.SteamId))', ")", "V3: the links window's Copy is not one claim per click"),
])
def test_control_the_copy(name, old, new, want):
    assert want in _copy_problems(_control(_src(), name, old, new))


def _save_problems(src: dict) -> list:
    out = []
    save = _body(src, "BanAdminUI.cs", "private static void Save()")
    order = ["BanRules.DetailsSavesave=edit.BeginSave(Time.realtimeSinceStartup);", "if(save==null)return;",
             "ApiClient.SaveBanDetails(sid,edit.SteamId,save,(ok,resp)=>", "if(!edit.Takes(save))return;",
             "boolsaved=edit.Answer(ok,resp,save);", "if(!saved||!ApiClient.IsAdmin)return;", "BanRules.ApplySaved(entry,save,a);",
             "ApiClient.FollowUp(AuthorityNeed.Admin,nowId=>ApiClient.FetchBannedUsers(nowId));"]   # FIX2 H2
    at = [save.find(x) for x in order]
    if min(at) < 0 or at != sorted(at):
        out.append("V4: a save is not BeginSave, then one request, then its own answer, then the entry, then the list")
    ui = _flat(code_of(src["BanAdminUI.cs"]))
    if len(re.findall(r"\bSaveBanDetails\(", ui)) != 1:
        out.append("V4: a save is sent from another place")
    if "GUI.enabled=free&&closed==null;if(GUI.Button(newRect(x,by,140,28),I18n.Tr(\"Save\")" not in ui:
        out.append("V4: Save is open while one is in flight or a text is over its limit")
    # X2: one ban has one editor; a close keeps a changed or sent one, and the
    # second button is the one close that drops typed text
    opened = _body(src, "BanAdminUI.cs", "internal static void OpenDetails(BanRules.BanEntry b)")
    if "_edit=_editors.Open(b,Time.realtimeSinceStartup);" not in opened or "newBanRules.DetailsEdit(" in ui:
        out.append("V4: an editor is made beside the kept one, so a second save can be sent")
    if "_editors.Park(_edit);" not in _body(src, "BanAdminUI.cs", "private static void Close()"):
        out.append("X2: a close drops what was typed")
    editor = _body(src, "BanAdminUI.cs", "private static void DrawEditor()")
    if "stringsecond=e.CancelWord();" not in editor or "{_editors.Discard(e);_edit=null;}" not in editor:
        out.append("X2: the second button does not say what it drops, or drops it another way")
    if not editor.startswith("{BanRules.DetailsEdite=_edit;e.GiveUp(Time.realtimeSinceStartup);"):
        out.append("X2: a save without an answer never opens Save again")
    if "if(row!=null&&row.rec!=null&&!ReferenceEquals(row.rec,entry)&&row.steam_id==edit.SteamId)BanRules.ApplySaved(row.rec,save,a);" not in save:
        out.append("X2: the list's current entry does not get what was saved")
    # X3: the caps are the rule's
    if ui.count("BanRules.FieldCap(BanRules.NameMax)") != 1 or ui.count("BanRules.FieldCap(BanRules.DetailsMax)") != 1 or "Max*2" in ui:
        out.append("X3: a field's cap is not the rule's")
    api = _body(src, "ApiClient.cs", "internal static void SaveBanDetails(string adminSteamId, string targetSteamId, BanRules.DetailsSave save,")
    if "PostRequest(baseUrl+BanRules.PathDetails,BanRules.DetailsBody(adminSteamId,targetSteamId,save,sig),UnderSameAuthority(done))" not in api:   # FIX2 H2
        out.append("the save is not BanRules.DetailsBody on the contract's route")
    if '$"admin:{adminSteamId}:{BanRules.ActionDetails}:{targetSteamId}"' not in api:
        out.append("the save is signed another way")
    links = _body(src, "ApiClient.cs", "internal static void FetchBanLinks(string adminSteamId, string targetSteamId, Action<bool, string> done)")
    if '$"admin:{adminSteamId}:{BanRules.ActionLinks}:{targetSteamId}"' not in links or "baseUrl+BanRules.PathLinks" not in links:
        out.append("the links are asked for another way")
    if "if(e.NameShown)" not in editor or "e.Name=GUI.TextField(" not in editor:
        out.append("ADD1: the name field is not behind the rule")
    return out


def test_v4_a_save_is_sent_once_and_the_list_is_read_after_it():
    assert _save_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("BanAdminUI.cs", "if (save == null) return;", "", "V4: a save is not BeginSave, then one request, then its own answer, then the entry, then the list"),
    ("BanAdminUI.cs", "if (!edit.Takes(save)) return;", "", "V4: a save is not BeginSave, then one request, then its own answer, then the entry, then the list"),
    ("BanAdminUI.cs", "if (!saved || !ApiClient.IsAdmin) return;", "", "V4: a save is not BeginSave, then one request, then its own answer, then the entry, then the list"),
    ("BanAdminUI.cs", "internal static bool AnyOpen", "static void Twice() { ApiClient.SaveBanDetails(null, null, null, null); }\n        internal static bool AnyOpen",
     "V4: a save is sent from another place"),
    ("BanAdminUI.cs", "GUI.enabled = free && closed == null;", "GUI.enabled = closed == null;", "V4: Save is open while one is in flight or a text is over its limit"),
    ("BanAdminUI.cs", "_edit = _editors.Open(b, Time.realtimeSinceStartup);", "_edit = new BanRules.DetailsEdit(b);",
     "V4: an editor is made beside the kept one, so a second save can be sent"),
    ("BanAdminUI.cs", "            _editors.Park(_edit);\n", "", "X2: a close drops what was typed"),
    ("BanAdminUI.cs", "_editors.Discard(e);", "_editors.Park(e);", "X2: the second button does not say what it drops, or drops it another way"),
    ("BanAdminUI.cs", "            e.GiveUp(Time.realtimeSinceStartup);\n", "", "X2: a save without an answer never opens Save again"),
    ("BanAdminUI.cs", "                            BanRules.ApplySaved(row.rec, save, a);\n", "                            { }\n",
     "X2: the list's current entry does not get what was saved"),
    ("BanAdminUI.cs", "BanRules.FieldCap(BanRules.DetailsMax)", "BanRules.DetailsMax * 2", "X3: a field's cap is not the rule's"),
    ("ApiClient.cs", "PostRequest(baseUrl + BanRules.PathDetails,", "PostRequest(baseUrl + BanRules.PathLinks,",
     "the save is not BanRules.DetailsBody on the contract's route"),
    ("ApiClient.cs", "{BanRules.ActionDetails}", "{BanRules.ActionLinks}", "the save is signed another way"),
    ("ApiClient.cs", "string url = baseUrl + BanRules.PathLinks", "string url = baseUrl + BanRules.PathDetails", "the links are asked for another way"),
    ("BanAdminUI.cs", "if (e.NameShown)", "if (true)", "ADD1: the name field is not behind the rule"),
])
def test_control_the_save(name, old, new, want):
    assert want in _save_problems(_control(_src(), name, old, new))


GUARDED = "try{BanAdminUI.Draw();BanAdminUI.UseUpPointerBehind();}catch(Exceptionex){BanAdminUI.Failed(ex);}"


def _window_problems(src: dict) -> list:
    out = []
    cu = _flat(code_of(src["CompetitiveUI.cs"]))
    if "||BanAdminUI.AnyOpen||PlayerReportUI.AnyOpen;" not in cu.split("BackdroplessModalOpen=>", 1)[1].split(";", 1)[0] + ";":
        out.append("the windows are no term of BackdroplessModalOpen")
    if "PageImguiHidden=>PopupCoversPage||NativeUI.PickerOpen||BanAdminUI.AnyOpen||" not in cu:
        out.append("the page's IMGUI stays up under the windows")
    # X1: one guard around both calls, and nothing of them outside it
    if cu.count(GUARDED) != 1 or cu.count("BanAdminUI.Draw();") != 1 or cu.count("BanAdminUI.UseUpPointerBehind();") != 1:
        out.append("the windows are not drawn and backed once, inside the guard")
    ui = _flat(code_of(src["BanAdminUI.cs"]))
    if ui.count("GUI.BeginScrollView(") != 2 or ui.count("finally{GUI.EndScrollView();}") != 2 or ui.count("GUI.EndScrollView();") != 2:
        out.append("X1: a scroll view's end is not in a finally")
    failed = _body(src, "BanAdminUI.cs", "internal static void Failed(Exception ex)")
    if not failed.startswith("{try{Close();}") or "GUI.enabled=true;if(_failLogged)return;_failLogged=true;Plugin.Log.LogWarning(" not in failed:
        out.append("X1: a throw does not close the windows and write one line a session")
    if "internalstaticboolAnyOpen{get{return_edit!=null||_linksOpen;}}" not in ui:
        out.append("AnyOpen is not both windows")
    # X2 (e): the role is read first, whether a window is open or not
    draw = _body(src, "BanAdminUI.cs", "internal static void Draw()")
    drop = _body(src, "BanAdminUI.cs", "private static void Drop()")
    if not draw.startswith("{if(!ApiClient.IsAdmin){if(AnyOpen||_ban!=null||_editors.Kept>0)Drop();return;}if(!AnyOpen)return;if(!NativeUI.IsOpen){Close();return;}") \
            or "_editors.Clear();_ban=null;_linksOpen=false;_links=null;" not in drop:
        out.append("a window or a kept editor outlives the page or the admin")
    if ui.count("stringcredit=BanRules.RegionCreditLine(a);if(credit.Length>0)y=put(y,credit,_creditStyle);") != 1:
        out.append("ADD2: the region credit is not drawn under the regions")
    # X4 and X5: the status line, the titles and the notes are measured
    editor = _body(src, "BanAdminUI.cs", "private static void DrawEditor()")
    links = _body(src, "BanAdminUI.cs", "private static void DrawLinks()")
    if "floatlineH=Height(_plainStyle,line,w);" not in editor or "GUI.Label(newRect(x,cy,w,lineH),line,_plainStyle);" not in editor:
        out.append("X4: the status line is not drawn at its measured height")
    if "fontSize=18,fontStyle=FontStyle.Bold,richText=false,wordWrap=true" not in ui:
        out.append("X5: the windows' titles do not wrap")
    if "GUI.Label(newRect(x,y,w,titleH),title,_titleStyle);" not in editor or "GUI.Label(newRect(x,cy,w,noteH),note,_noteStyle);" not in editor \
            or "GUI.Label(newRect(x,y,w,titleH),title,_titleStyle);" not in links or "GUI.Label(newRect(x,y+titleH+2f,w,noteH),note,_noteStyle);" not in links:
        out.append("X5: a window's title or note is not drawn at its measured height")
    if "richText=true" in ui:
        out.append("a window draws other people's text as markup")
    nu = _flat(code_of(src["NativeUI.cs"]))
    if "multiSelect:false,searchBans:true);" not in nu or "stringdisp=pickerSearchBans?BanPickerSearch(key):" not in nu:
        out.append("the picker does not search the details")
    # X9: the credit on the Banned sub-tab
    refresh = _body(src, "NativeUI.cs", "private static void RefreshBannedTab()")
    if "stringcredit=BanRules.ListCreditLine(recs);" not in refresh or "creditGO.SetActive(credit.Length>0);" not in refresh \
            or 'txtAdminBansCredit=UIFactory.CreateText("ABCredit",panel.transform,"",' not in _body(src, "NativeUI.cs", "private static GameObject BuildBannedTab(Transform parent)"):
        out.append("X9: the Banned tab does not draw the region credit")
    # X6: the banned player's line is measured on the ban page
    page = _body(src, "BanUI.cs", "internal static void DrawPage()")
    if "floatdeletionH=Mathf.Max(24f,_pLabel.CalcHeight(newGUIContent(deletion),w-124f));" not in page \
            or "GUI.Label(newRect(x,bottomRow+4,w-124,deletionH),deletion,_pLabel);" not in page:
        out.append("X6: the ban page's line is not drawn at its measured height")
    if 'I18n.Tr("Whileanaccountisbanneditsdatacannotbedeleted;deletionopensagainwhenthebanhasended.")' not in cu:
        out.append("the consent text lacks its sentence")
    # T1: the long key's last sentence stands once, as the end of its literal
    if cu.count('ChooseDeclinetorunthemodfullyoffline.");') != 1:
        out.append("the consent text's long key moved")
    return out


def test_the_windows_stand_behind_both_gates():
    assert _window_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("CompetitiveUI.cs", "            || BanAdminUI.AnyOpen\n", "", "the windows are no term of BackdroplessModalOpen"),
    ("CompetitiveUI.cs", "NativeUI.PickerOpen || BanAdminUI.AnyOpen || PlayerReportUI.AnyOpen;", "NativeUI.PickerOpen || PlayerReportUI.AnyOpen;",
     "the page's IMGUI stays up under the windows"),
    ("CompetitiveUI.cs", "try { BanAdminUI.Draw(); BanAdminUI.UseUpPointerBehind(); }\n            catch (Exception ex) { BanAdminUI.Failed(ex); }",
     "BanAdminUI.Draw();\n            BanAdminUI.UseUpPointerBehind();", "the windows are not drawn and backed once, inside the guard"),
    ("CompetitiveUI.cs", "try { BanAdminUI.Draw(); BanAdminUI.UseUpPointerBehind(); }", "try { BanAdminUI.Draw(); }",
     "the windows are not drawn and backed once, inside the guard"),
    ("BanAdminUI.cs", "try { LinksBody(iw, true); }\n                finally { GUI.EndScrollView(); }", "LinksBody(iw, true);\n                GUI.EndScrollView();",
     "X1: a scroll view's end is not in a finally"),
    ("BanAdminUI.cs", "if (_failLogged) return;", "", "X1: a throw does not close the windows and write one line a session"),
    ("BanAdminUI.cs", "return _edit != null || _linksOpen;", "return _edit != null;", "AnyOpen is not both windows"),
    ("BanAdminUI.cs", "if (AnyOpen || _ban != null || _editors.Kept > 0) Drop();", "if (AnyOpen) Drop();",
     "a window or a kept editor outlives the page or the admin"),
    ("BanAdminUI.cs", "if (credit.Length > 0) y = put(y, credit, _creditStyle);", "", "ADD2: the region credit is not drawn under the regions"),
    ("BanAdminUI.cs", "GUI.Label(new Rect(x, cy, w, lineH), line, _plainStyle);", "GUI.Label(new Rect(x, cy, w, 60), line, _plainStyle);",
     "X4: the status line is not drawn at its measured height"),
    ("BanAdminUI.cs", "fontSize = 18, fontStyle = FontStyle.Bold, richText = false, wordWrap = true",
     "fontSize = 18, fontStyle = FontStyle.Bold, richText = false, wordWrap = false", "X5: the windows' titles do not wrap"),
    ("BanAdminUI.cs", "GUI.Label(new Rect(x, y + titleH + 2f, w, noteH), note, _noteStyle);", "GUI.Label(new Rect(x, y + 30, w, 36), note, _noteStyle);",
     "X5: a window's title or note is not drawn at its measured height"),
    ("BanAdminUI.cs", "_buttonStyle = new GUIStyle(GUI.skin.button) { fontSize = 13 };", "_buttonStyle = new GUIStyle(GUI.skin.button) { fontSize = 13, richText = true };",
     "a window draws other people's text as markup"),
    ("NativeUI.cs", "multiSelect: false, searchBans: true);", "multiSelect: false);", "the picker does not search the details"),
    ("NativeUI.cs", "string disp = pickerSearchBans ? BanPickerSearch(key) :", "string disp = pickerSearchBans ? BanPickerLabel(key) :",
     "the picker does not search the details"),
    ("NativeUI.cs", "creditGO.SetActive(credit.Length > 0);", "creditGO.SetActive(false);", "X9: the Banned tab does not draw the region credit"),
    ("BanUI.cs", "GUI.Label(new Rect(x, bottomRow + 4, w - 124, deletionH), deletion, _pLabel);",
     "GUI.Label(new Rect(x, bottomRow + 4, w - 124, 24), deletion, _pLabel);", "X6: the ban page's line is not drawn at its measured height"),
    ("CompetitiveUI.cs", 'I18n.Tr("While an account is banned its data cannot be deleted; deletion opens again when the ban has ended.")', 'I18n.Tr("x")',
     "the consent text lacks its sentence"),
    ("CompetitiveUI.cs", "Choose Decline to run the mod fully offline.\");", "Choose Decline to run the mod offline.\");",
     "the consent text's long key moved"),
])
def test_control_the_windows(name, old, new, want):
    assert want in _window_problems(_control(_src(), name, old, new))


SENTENCE = ("A ban cuts live access immediately: a banned player sees the ban message, may write to the admins and still gets "
            "the mod's own updates, and nothing else of the mod's online features works for them. Other players' clients leave "
            "a room with a banned player, with a notice. A banned player's data can be deleted only when the ban has ended.")


def test_the_info_library_says_what_a_ban_is_at_this_tip():
    """C6 and X10: the sentence names what a banned client still has (the ban
    message, mail to the admins, the mod's own updates), in the article and in
    each bundled catalogue's key."""
    src = _src()
    assert src["InfoLibrary.cs"].count(SENTENCE) == 1
    assert src["I18nCatalogues.cs"].count(SENTENCE) == 4
    assert "may write to the admins, and nothing else" not in src["InfoLibrary.cs"] + src["I18nCatalogues.cs"]
    assert "sessions revoked, queues blocked, ranked refused" not in src["InfoLibrary.cs"] + src["I18nCatalogues.cs"]


# L1 (look 2026-11-24): the tab's credit, made at 12 pt, drew "DB IP.com". By
# class: every text the Banned tab makes is made at BanRules.InkPt or more, the
# size where the game's SDF font was seen to draw a hyphen, and a button made
# under it has no hyphen in its label, in English or in any catalogue. The
# picker's ban rows (names, reasons, ids) are made at InkPt or more too.
TAB = "private static GameObject BuildBannedTab(Transform parent)"
PICKER = "private static void RebuildPickerList()"
FLOOR_PT = 12.0   # UIFactory.CreateText raises any size under it to it
_STR = r'"(?:[^"\\]|\\.)*"'


@lru_cache(maxsize=64)
def _code(text: str, sig: str = None) -> str:
    """code_of, kept per (text, signature), as _flat_code."""
    return code_of(text, sig)


def _ints(src: dict) -> dict:
    return dict(re.findall(r"internal const int (\w+) = (\w+);", _code(src["BanListRules.cs"])))


def _pt(expr: str, ints: dict):
    """The size a text is drawn at: a literal or a BanRules constant, never
    under CreateText's floor; None for an expression this check cannot read."""
    expr = expr.strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)f?", expr)
    if m:
        return max(float(m.group(1)), FLOOR_PT)
    m = re.fullmatch(r"BanRules\.(\w+)", expr)
    name, hops = (m.group(1) if m else None), 0
    while name in ints and hops < 8:
        name, hops = ints[name], hops + 1
    return max(float(name), FLOOR_PT) if name and name.isdigit() else None


def _hyphened(src: dict, label: str) -> list:
    """The label and each catalogue's row for it, those that carry a hyphen."""
    rows = re.findall(r'\["' + re.escape(label) + r'"\]\s*=\s*"((?:[^"\\]|\\.)*)"', src["I18nCatalogues.cs"])
    return [t for t in [label] + rows if "-" in t]


def _ink_problems(src: dict) -> list:
    out = []
    ints = _ints(src)
    ink = _pt("BanRules.InkPt", ints)
    if ink is None or ink < 14:
        return ["InkPt is under 14, the size the hyphen was seen to draw at"]
    read = {"text": 0, "line": 0, "button": 0}

    def under(what, expr):
        pt = _pt(expr, ints)
        if pt is None or pt < ink:
            out.append("%s is made at %s pt, under InkPt (%g)" % (what, expr.strip() if pt is None else "%g" % pt, ink))

    for sig in (TAB, BUILD):
        body = _code(src["NativeUI.cs"], sig)
        for m in re.finditer(r'UIFactory\.CreateText\(\s*"(\w+)"\s*,[^,]+,\s*(?:' + _STR + r'|[^,]+?)\s*,\s*([^,]+?)\s*,', body):
            read["text"] += 1
            under(m.group(1), m.group(2))
        for m in re.finditer(r'BanRowLine\(\s*col\.transform\s*,\s*"(\w+)"\s*,\s*([^,]+?)\s*,', body):
            read["line"] += 1
            under(m.group(1), m.group(2))
        for m in re.finditer(r'UIFactory\.CreateButton\(\s*\$?"(\w+?)(?:\{idx\})?"\s*,[^,]+,\s*(' + _STR + r')\s*,\s*([^,]+?)\s*,([^;]*);', body):
            read["button"] += 1
            pt = _pt(m.group(3), ints)
            if pt is not None and pt >= ink:
                continue
            labels = [m.group(2)[1:-1]] + re.findall(r'I18n\.Tr\(\s*"((?:[^"\\]|\\.)*)"\s*\)', m.group(4))
            for label in dict.fromkeys(labels):
                for t in _hyphened(src, label):
                    out.append('%s (%s pt) carries a hyphen: "%s"' % (m.group(1), "%g" % pt if pt else m.group(3).strip(), t))
    if read["text"] < 3 or read["line"] < 5 or read["button"] < 6:
        out.append("the check read too few of the tab's texts: %r" % read)
    m = re.search(r'CreateButton\(\s*\$"Pk\{i\}"\s*,[^,]+,\s*' + _STR + r'\s*,\s*([^,]+?)\s*,', _code(src["NativeUI.cs"], PICKER))
    if not m or (_pt(m.group(1), ints) or 0) < ink:
        out.append("the picker's row is made under InkPt")
    return out


def test_l1_every_text_of_the_banned_tab_is_made_where_a_hyphen_draws():
    assert _ink_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("NativeUI.cs", '"ABCredit", panel.transform, "", BanRules.InkPt,', '"ABCredit", panel.transform, "", 12f,',
     "ABCredit is made at 12 pt, under InkPt (14)"),
    ("BanListRules.cs", "internal const int RowTextPt = InkPt;", "internal const int RowTextPt = 13;",
     "ABR is made at 13 pt, under InkPt (14)"),
    ("BanListRules.cs", "internal const int InkPt = 14;", "internal const int InkPt = 12;",
     "InkPt is under 14, the size the hyphen was seen to draw at"),
    ("I18nCatalogues.cs", '["Copied"] = "Kopierat",', '["Copied"] = "Kopi-erat",', 'ABCP (12 pt) carries a hyphen: "Kopi-erat"'),
    ("NativeUI.cs", 'CreateButton($"Pk{i}", pickerListContent.transform, "", 15f,',
     'CreateButton($"Pk{i}", pickerListContent.transform, "", 12f,', "the picker's row is made under InkPt"),
])
def test_control_the_ink(name, old, new, want):
    assert want in _ink_problems(_control(_src(), name, old, new))


# L2 (look 2026-11-24; Q1's answer: cut): the picker's ban rows were one line
# cut with three dots, the merge 4684e901 having taken FOLD-FIX-1's fitted row
# over the lane's wrapped one. The wrapped row returns in FOLD-FIX-1's order:
# the layout lines first (the height measured from the text the row draws, the
# wrap, the alignment, the pads), then the text, whole. The measure is taken at
# the width the text draws in. The harness holds the row of the longest name
# with its id ("picker (L2): ...").
def _picker_row_problems(src: dict) -> list:
    out = []
    loop = _flat(_code(src["NativeUI.cs"], PICKER)).split("for(inti=0;i<shown.Count;i++)", 1)[-1]
    at = {k: loop.find(v) for k, v in (
        ("height", "floatrowH=pickerSearchBans?(float)BanRules.PickerRowHeight(disp):26f;"),
        ("le", "UIFactory.AddLE(b,prefW:PICKER_ROW_W,minH:pickerSearchBans?rowH:-1f,prefH:rowH,flexW:0,flexH:0);"),
        ("wrap", "if(pickerSearchBans)UIFactory.SetWordWrap(rowTxt,true);elseUIFactory.FitOneLine(rowTxt);"),
        ("pads", "rowTxtRT.offsetMax=newVector2(-PICKER_ROW_PAD,0f);"),
        ("whole", "if(pickerSearchBans){UIFactory.SetTextRaw(rowTxt,composed(disp));continue;}"),
        ("cut", "TextFitRules.CutAtEnd("))}
    if at["height"] < 0 or at["le"] < 0:
        out.append("a ban's row is not as high as the text it draws")
    if at["wrap"] < 0:
        out.append("a ban's row does not wrap")
    if at["whole"] < 0 or at["cut"] < at["whole"]:
        out.append("a ban's row does not draw its text whole")
    if loop.find("UIFactory.SetTextRaw(rowTxt,") < max(at["height"], at["le"], at["wrap"], at["pads"]):
        out.append("a row's text is set before its layout lines")
    m = re.search(r"PICKER_ROW_W = (\d+)f, PICKER_ROW_PAD = (\d+)f;", src["NativeUI.cs"])
    w = re.search(r"internal const int PickerRowWidth = (\d+);", src["BanListRules.cs"])
    d = re.search(r"TextHeight\(label, PickerPt, PickerRowWidth - (\d+)\)", src["BanListRules.cs"])
    if not (m and w and d) or int(m.group(1)) - 2 * int(m.group(2)) != int(w.group(1)) - int(d.group(1)):
        out.append("a ban's row is measured at another width than its text draws in")
    return out


def test_l2_a_bans_picker_row_wraps_whole_in_fold_fix_ones_order():
    assert _picker_row_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("NativeUI.cs", "if (pickerSearchBans) { UIFactory.SetTextRaw(rowTxt, composed(disp)); continue; }", "",
     "a ban's row does not draw its text whole"),
    ("NativeUI.cs", "var rowTxt = UIFactory.GetButtonText(b);", "var rowTxt = UIFactory.GetButtonText(b); UIFactory.SetTextRaw(rowTxt, disp);",
     "a row's text is set before its layout lines"),
    ("NativeUI.cs", "(float)BanRules.PickerRowHeight(disp)", "(float)BanRules.PickerRowHeight(key)", "a ban's row is not as high as the text it draws"),
    ("NativeUI.cs", "if (pickerSearchBans) UIFactory.SetWordWrap(rowTxt, true);\n                    else UIFactory.FitOneLine(rowTxt);",
     "UIFactory.FitOneLine(rowTxt);", "a ban's row does not wrap"),
    ("NativeUI.cs", "PICKER_ROW_W = 560f, PICKER_ROW_PAD = 10f;", "PICKER_ROW_W = 560f, PICKER_ROW_PAD = 14f;",
     "a ban's row is measured at another width than its text draws in"),
])
def test_control_the_picker_row(name, old, new, want):
    assert want in _picker_row_problems(_control(_src(), name, old, new))


# L3 (look 2026-11-24, the integrator's addition): the Banned tab said nothing
# when its list could not be read, nor how old the list shown was, and had no
# control to read it again. The read's state is ApiClient's, written only by
# FetchBannedUsers and its answer. The heading counts only a list that was read;
# the line under it says the list is being read, when the list shown was read,
# or that the last read failed. One control reads the list again: for an admin
# with an id, never while a read is under way. By class, a failed unban is
# said, as a failed ban and a failed length change are; the links window and
# the details save say theirs (the harness's links and details cases).
FETCH = "public static void FetchBannedUsers(string adminSteamId)"   # FIX 1C C2: the read takes no callback
AGAIN = "public static void ReadBannedUsersAgain(string adminSteamId)"
REFRESH_TAB = "private static void RefreshBannedTab()"
READ_AGAIN = "private static void ReadBannedListAgain()"
UNBAN = "private static void ConfirmUnban(string targetSteamId, string displayName)"
DROP = "internal static void DropAuthorityData()"
# F4 (CLIENT-FOLD-4-FIX1): the read under way is the in-flight mark's; the read's state is written by the
# read and by the authority drop (F1), nowhere else.
_STATE_WRITE = r"BannedUsersMark\.(?:Begin|End|Clear)\(|BannedUsersRead(?:At|Failed)="


def _read_problems(src: dict) -> list:
    out = []
    api = src["ApiClient.cs"]
    fetch = _body(src, "ApiClient.cs", FETCH)
    if "if(string.IsNullOrEmpty(adminSteamId)){BannedUsersReadFailed=true;" not in fetch:
        out.append("a read that cannot be sent is not marked")
    sent = fetch.find("intgen=BannedUsersMark.Begin(FlightHost.OfPlugin(),FlightHost.Now);")
    start = fetch.find("Plugin.Instance.StartCoroutine(GetRequest(url,")
    if sent < 0 or start < sent:
        out.append("a read is not counted when it is sent")
    if "UnderSameAuthority((ok,body)=>{if(!BannedUsersMark.End(gen))return;" not in fetch:
        out.append("an answer does not end its read first")
    if "if(!ok){BannedUsersReadFailed=true;" not in fetch:
        out.append("a failed read is not marked")
    if "catch(Exceptionex){BannedUsersReadFailed=true;" not in fetch:
        out.append("a body that is not the list is not marked")
    if "CachedBannedUsers=read;BannedUsersReadAt=DateTime.UtcNow;BannedUsersReadFailed=false;" not in fetch:
        out.append("a good read does not set the list, its time and its state")
    drop = _body(src, "ApiClient.cs", DROP)
    if "BannedUsersMark.Clear();BannedUsersReadAt=null;BannedUsersReadFailed=false;" not in drop:
        out.append("the authority drop does not end the read")
    if (len(re.findall(_STATE_WRITE, _flat_code(api)))
            != len(re.findall(_STATE_WRITE, fetch)) + len(re.findall(_STATE_WRITE, drop))):
        out.append("the read's state is written outside FetchBannedUsers")
    if _body(src, "ApiClient.cs", AGAIN) != "{if(BannedUsersBusy)return;FetchBannedUsers(adminSteamId);}":
        out.append("the Refresh reads while a read is under way")
    tab = _body(src, "NativeUI.cs", REFRESH_TAB)
    if ("boolread=ApiClient.BannedUsersReadAt.HasValue;boolbusy=ApiClient.BannedUsersBusy;"
            "boolfailed=ApiClient.BannedUsersReadFailed||ApiClient.BannedUsersGaveUp;"
            "stringwhen=read?ReadClock(ApiClient.BannedUsersReadAt.Value):\"\";") not in tab:
        out.append("a read given up is not said as failed")
    if "UIFactory.SetTextRaw(txtAdminBansHdr,BanRules.BansHead(read,failed,busy,bans.Count,when));" not in tab:
        out.append("the heading counts a list that was not read")
    if "UIFactory.SetText(txtAdminBansRead,BanRules.ListReadText(busy,failed,when));" not in tab:
        out.append("the line under the heading does not say the list's read")
    built = _body(src, "NativeUI.cs", TAB)
    if ('UIFactory.CreateButton("ABRefresh",bansHdrRow.transform,"Refresh",' not in built
            or ",ReadBannedListAgain,sizeDelta:AdminLauncherSize(\"Refresh\"));" not in built):
        out.append("no control reads the list again")
    if 'txtAdminBansRead=UIFactory.CreateText("ABRead",panel.transform,' not in built:
        out.append("the tab has no line for the list's read")
    if _body(src, "NativeUI.cs", READ_AGAIN) != (
            "{varsid=MatchTracker.LocalSteamId;if(string.IsNullOrEmpty(sid)||!ApiClient.IsAdmin)return;"
            "ApiClient.ReadBannedUsersAgain(sid);}"):
        out.append("the Refresh is not the admin's, or does not read through ReadBannedUsersAgain")
    # CLIENT-FOLD-6 FIX 1 M3: the refusal opener takes the completion's ticket first
    if 'elseShowModerationRefusal(mtk,I18n.Tr("Unban"),resp);' not in _body(src, "NativeUI.cs", UNBAN):
        out.append("a failed unban is not said")
    return out


def test_l3_the_banned_tab_says_which_read_its_list_is_and_reads_it_again():
    assert _read_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("ApiClient.cs", 'BannedUsersReadFailed = true;\n                    NativeUI.MarkDirty();\n                    Plugin.Log.LogWarning("[ADMIN] bans fetch "',
     'NativeUI.MarkDirty();\n                    Plugin.Log.LogWarning("[ADMIN] bans fetch "', "a failed read is not marked"),
    ("ApiClient.cs", "BannedUsersReadAt = DateTime.UtcNow;", "", "a good read does not set the list, its time and its state"),
    ("ApiClient.cs", "            if (BannedUsersBusy) return;\n            FetchBannedUsers(adminSteamId);",
     "            FetchBannedUsers(adminSteamId);", "the Refresh reads while a read is under way"),
    ("ApiClient.cs", "            if (BannedUsersBusy) return;\n            FetchBannedUsers(adminSteamId);",
     "            if (BannedUsersBusy) return;\n            BannedUsersReadFailed = false;\n            FetchBannedUsers(adminSteamId);",
     "the read's state is written outside FetchBannedUsers"),
    ("ApiClient.cs", "                if (!BannedUsersMark.End(gen)) return;", "", "an answer does not end its read first"),
    ("ApiClient.cs", "            int gen = BannedUsersMark.Begin(FlightHost.OfPlugin(), FlightHost.Now);\n", "            int gen = 0;\n",
     "a read is not counted when it is sent"),
    ("ApiClient.cs", "            BannedUsersMark.Clear();\n", "", "the authority drop does not end the read"),
    ("NativeUI.cs", "BanRules.BansHead(read, failed, busy, bans.Count, when)", "BanRules.BansHead(true, failed, busy, bans.Count, when)",
     "the heading counts a list that was not read"),
    ("NativeUI.cs", "ApiClient.BannedUsersReadFailed || ApiClient.BannedUsersGaveUp;", "ApiClient.BannedUsersReadFailed;",
     "a read given up is not said as failed"),
    ("NativeUI.cs", "BanRules.ListReadText(busy, failed, when)", "BanRules.ListReadText(false, false, when)",
     "the line under the heading does not say the list's read"),
    ("NativeUI.cs", "ReadBannedListAgain, sizeDelta:", "() => { }, sizeDelta:", "no control reads the list again"),
    ("NativeUI.cs", 'else ShowModerationRefusal(mtk, I18n.Tr("Unban"), resp);', "", "a failed unban is not said"),
])
def test_control_the_read(name, old, new, want):
    assert want in _read_problems(_control(_src(), name, old, new))


# L5 (look 2026-11-24, LOW): the ban page's label "Message" was drawn in a
# 20-high box and the message box began 20 below it, over the label's foot.
# The label is as high as it measures (never under the Subject label's 22)
# and the message box starts under it. Since L8 the case takes every label
# of the window (the census below).
BAN_PAGE = "internal static void DrawPage()"
_MESSAGE_STEPS = ('stringmsgLabel=I18n.Tr("Message");',
                  "floatmsgH=Mathf.Max(22f,_pLabel.CalcHeight(newGUIContent(msgLabel),200f));",
                  "GUI.Label(newRect(x,cy,200,msgH),msgLabel,_pLabel);",
                  "cy+=Mathf.Max(msgH,bodyCountH)+4f;",
                  "_bodyScroll=GUI.BeginScrollView(newRect(x,cy,w,areaH),")


def _message_label_problems(src: dict) -> list:
    page = _body(src, "BanUI.cs", BAN_PAGE)
    at = [page.find(s) for s in _MESSAGE_STEPS]
    if min(at) < 0 or at != sorted(at):
        return ["the Message label is not drawn at its measured height above the message box"]
    return []


def test_l5_the_message_label_stands_clear_of_the_message_box():
    src = _src()
    assert _message_label_problems(src) + _window_label_problems(src) == []


@pytest.mark.parametrize("name, old, new", [
    ("BanUI.cs", "GUI.Label(new Rect(x, cy, 200, msgH), msgLabel, _pLabel);", "GUI.Label(new Rect(x, cy, 200, 20), msgLabel, _pLabel);"),
    ("BanUI.cs", "cy += Mathf.Max(msgH, bodyCountH) + 4f;", "cy += 20;"),
    ("BanUI.cs", "float msgH = Mathf.Max(22f, _pLabel.CalcHeight(new GUIContent(msgLabel), 200f));", "float msgH = 20f;"),
])
def test_control_the_message_label(name, old, new):
    assert "the Message label is not drawn at its measured height above the message box" in _message_label_problems(
        _control(_src(), name, old, new))

# L8 (look 2026-11-25, LOW, by class: the rule L5 gave the label "Message"):
# the thread heading "Your messages to the admins" was drawn in a 20-high box
# that cut the foot of its "g". L5's case takes every label of the ban page's
# window (DrawPage, and DrawThread, which it calls). Each is drawn through
# PageLabel, which draws it as high as LabelHeight measures it and returns
# that height; or at a height measured in the same body from the label's own
# style, text and width; or, for a thread message's body, at its item's
# measured height less the measured lines above it. No other method of
# BanUI.cs draws a label, but the band's.
LABEL_HEIGHT = "private static float LabelHeight(GUIStyle style, string text, float width, float floor)"
PAGE_LABEL = "private static float PageLabel(float x, float y, float width, float floor, string text, GUIStyle style)"
DRAW_THREAD = "private static void DrawThread(Rect area)"
DRAW_BAND = "internal static void DrawBand()"
_MEASURED_HELPERS = {
    LABEL_HEIGHT: '{returnMathf.Max(floor,style.CalcHeight(newGUIContent(text??""),width));}',
    PAGE_LABEL: '{floathgt=LabelHeight(style,text,width,floor);GUI.Label(newRect(x,y,width,hgt),text??"",style);returnhgt;}',
}
# A message's body: its item's height, measured from the sender line, the
# subject and the body that are drawn, less the lines drawn above it.
_THREAD_BODY = ("hh-(sy-yy)-8f", 'it.Body??""', "_pReason")
_THREAD_ITEM_STEPS = ("floathh=LabelHeight(_pSmall,SenderLine(it),iw,18f);",
                      "if(!string.IsNullOrEmpty(it.Subject))hh+=_pSubject.CalcHeight(newGUIContent(it.Subject),iw);",
                      'hh+=_pReason.CalcHeight(newGUIContent(it.Body??""),iw)+10f;',
                      "floatsenderH=PageLabel(0,yy,iw,18f,SenderLine(it),_pSmall);",
                      "floatsy=yy+senderH;",
                      "floatsh=_pSubject.CalcHeight(newGUIContent(it.Subject),iw);",
                      "sy+=sh;",
                      'GUI.Label(newRect(0,sy,iw,hh-(sy-yy)-8f),it.Body??"",_pReason);')
_OUTSIDE = "a label of BanUI.cs is drawn outside the window's census and the band"


def _args(flat: str, at: int) -> tuple:
    """The top-level arguments of the call whose '(' stands at `at` (strings
    and nested calls kept whole), and the index after its ')'."""
    out, cur, depth, quote, i = [], "", 0, None, at + 1
    while i < len(flat):
        c = flat[i]
        if quote:
            cur += c
            if c == "\\" and i + 1 < len(flat):
                cur += flat[i + 1]
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote, cur = c, cur + c
        elif c in "([{":
            depth, cur = depth + 1, cur + c
        elif c in ")]}":
            if depth == 0:
                out.append(cur)
                return out, i + 1
            depth, cur = depth - 1, cur + c
        elif c == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    return out, i


def _num(s: str) -> str:
    """A number's float suffix off: 22f reads as 22."""
    return re.sub(r"(\d)f\b", r"\1", s)


def _in_order(body: str, steps: tuple) -> bool:
    at = [body.find(s) for s in steps]
    return min(at) >= 0 and at == sorted(at)


def _window_label_problems(src: dict) -> list:
    out = []
    for sig, want in _MEASURED_HELPERS.items():
        if _body(src, "BanUI.cs", sig) != want:
            out.append("PageLabel does not draw a label at its style's measure")
    drawn = sum(_body(src, "BanUI.cs", sig).count("GUI.Label(") for sig in (BAN_PAGE, DRAW_THREAD, PAGE_LABEL, DRAW_BAND))
    if _flat_code(src["BanUI.cs"]).count("GUI.Label(") != drawn:
        out.append(_OUTSIDE)
    for sig in (BAN_PAGE, DRAW_THREAD):
        body = _body(src, "BanUI.cs", sig)
        for m in re.finditer(r"GUI\.Label\(", body):
            args, _ = _args(body, m.end() - 1)
            rect = _args(args[0], len("newRect"))[0] if args and args[0].startswith("newRect(") else []
            if len(args) != 3 or len(rect) != 4:
                out.append("a label of the ban page's window is not read: " + ",".join(args)[:80])
                continue
            text, style, width, height = _num(args[1]), args[2], _num(rect[2]), rect[3]
            measure = re.escape(style + ".CalcHeight(newGUIContent(" + text + ")," + width + ")")
            forms = (measure, r"Mathf\.Max\([\d.]+," + measure + r"\)",
                     re.escape("LabelHeight(" + style + "," + text + "," + width + ",") + r"[\d.]+\)")
            rhs = re.findall(r"(?:^|[;{}])(?:float)?" + re.escape(height) + r"=([^;]*);", body) \
                if re.fullmatch(r"[A-Za-z_]\w*", height) else []
            measured = bool(rhs) and all(any(re.fullmatch(f, _num(v)) for f in forms) for v in rhs)
            thread_body = (height, args[1], style) == _THREAD_BODY and _in_order(body, _THREAD_ITEM_STEPS)
            if not (measured or thread_body):
                out.append("the label %s of the ban page's window is not as high as its style measures it" % args[1])
    return out


@pytest.mark.parametrize("old, new, want", [
    # the heading back in its 20-high box (the look's L8)
    ('cy += PageLabel(x, cy, w, 20f, I18n.Tr("Your messages to the admins"), _pLabel) + 2f;',
     'GUI.Label(new Rect(x, cy, w, 20), I18n.Tr("Your messages to the admins"), _pLabel);\n                cy += 22;',
     "the label I18n.Tr(\"Yourmessagestotheadmins\") of the ban page's window is not as high as its style measures it"),
    # PageLabel at its floor alone: every label drawn through it
    ('return Mathf.Max(floor, style.CalcHeight(new GUIContent(text ?? ""), width));', "return floor;",
     "PageLabel does not draw a label at its style's measure"),
    # a height measured in another style than the label's
    ("float msgH = Mathf.Max(22f, _pLabel.CalcHeight(new GUIContent(msgLabel), 200f));",
     "float msgH = Mathf.Max(22f, _pSmall.CalcHeight(new GUIContent(msgLabel), 200f));",
     "the label msgLabel of the ban page's window is not as high as its style measures it"),
    # the sender line back in its 18-high box
    ("float senderH = PageLabel(0, yy, iw, 18f, SenderLine(it), _pSmall);",
     "float senderH = 18f;\n                    GUI.Label(new Rect(0, yy, iw, 18), SenderLine(it), _pSmall);",
     "the label SenderLine(it) of the ban page's window is not as high as its style measures it"),
    # an item measured from an 18-high sender line: its body loses what the line grew
    ("float hh = LabelHeight(_pSmall, SenderLine(it), iw, 18f);", "float hh = 18f;",
     'the label it.Body??"" of the ban page\'s window is not as high as its style measures it'),
    # a label drawn by a method of its own
    ("        private static string SenderLine(BanRules.AppealItem it)\n",
     "        private static void Note(string t) { GUI.Label(new Rect(0, 0, 200, 20), t, _pSmall); }\n\n"
     "        private static string SenderLine(BanRules.AppealItem it)\n", _OUTSIDE),
])
def test_control_the_window_labels(old, new, want):
    assert want in _window_label_problems(_control(_src(), "BanUI.cs", old, new))


# L7 (look 2026-11-24, LOW, judged: built): the lane's dates carried no year
# ("Banned 11/20"); a ban may run a year, and one with no end can be older.
# The lane draws its dates through three members: AdminDate (the row, the
# picker, the details' time, the regions and the links), the length confirm's
# end, and the list's read time (L3). Each draws its day through AdminDay,
# which leaves the year off only for a date of this year.
ADMIN_DATE = "internal static string AdminDate(string iso)"
ADMIN_DAY = "private static string AdminDay(DateTime d)"
LENGTH_CHANGE = "private static void StartBanLengthChange(ApiClient.BannedUserEntry e)"
READ_CLOCK = "private static string ReadClock(DateTime utc)"


def _year_problems(src: dict) -> list:
    out = []
    if _body(src, "NativeUI.cs", ADMIN_DAY) != "{returnd.Year==DateTime.Now.Year?DateFmt.Short(d):DateFmt.Full(d);}":
        out.append("a date of another year is drawn without its year")
    date = _body(src, "NativeUI.cs", ADMIN_DATE)
    length = _body(src, "NativeUI.cs", LENGTH_CHANGE)
    clock = _body(src, "NativeUI.cs", READ_CLOCK)
    if (date.count("?AdminDay(d):") != 1 or date.count("?AdminDay(d.ToLocalTime()):") != 1
            or 'returnAdminDay(l)+""+l.ToString("HH:mm",' not in length
            or ':AdminDay(t)+""+hm;' not in clock
            or any("DateFmt." in b for b in (date, length, clock))):
        out.append("a date of the lane is drawn without AdminDay")
    return out


def test_l7_a_date_of_the_lane_takes_its_year_when_not_this_years():
    assert _year_problems(_src()) == []


@pytest.mark.parametrize("name, old, new, want", [
    ("NativeUI.cs", "return d.Year == DateTime.Now.Year ? DateFmt.Short(d) : DateFmt.Full(d);", "return DateFmt.Short(d);",
     "a date of another year is drawn without its year"),
    ("NativeUI.cs", '? AdminDay(d.ToLocalTime()) : "";', '? DateFmt.Short(d.ToLocalTime()) : "";',
     "a date of the lane is drawn without AdminDay"),
    ("NativeUI.cs", 'return AdminDay(l) + " " + l.ToString(', 'return DateFmt.Short(l) + " " + l.ToString(',
     "a date of the lane is drawn without AdminDay"),
    ("NativeUI.cs", ': AdminDay(t) + " " + hm;', ': DateFmt.Short(t) + " " + hm;', "a date of the lane is drawn without AdminDay"),
])
def test_control_the_year(name, old, new, want):
    assert want in _year_problems(_control(_src(), name, old, new))
