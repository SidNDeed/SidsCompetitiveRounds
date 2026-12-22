"""ROSTER-OWNER-1's owner controls on the admin Server page (CLIENT-FOLD-7, the
integrator's ruling Q1 of 5 Dec 2026).

The client fold moved the admin roster from a picker in NativeUI.cs to rows on
the admin Server page (plugin/NativeUI.Admin.cs) and gave the moderation helpers
a page ticket. ROSTER-OWNER-1's client half had put the owner's add and remove
inside the old picker. The fold ports them onto the page:
  * an add button in the roster's head row, shown only while the roster answer
    said this caller is the owner (ApiClient.AdminViewerIsOwner, which
    AdminRosterRules.ParseViewerIsOwner reads);
  * a Remove on each roster row, shown only to the owner and never on the
    owner's own row;
  * each change asks first (a confirm whose Yes alone sends), its answer goes
    through the ticket helpers (Ticketed, ShowModerationResult), and after a
    success the page reads its lists again (AdminServerChanged).
The server checks the owner again on both routes (403 owner_only) and keeps
the owner's own row (409 owner_row_kept).

Each node reads plugin/NativeUI.Admin.cs as TEXT through _cs_structure
(comments removed, whitespace squeezed out) and pins text, never a line
number. The mutant that reds each node, alone, is in the fold's record
(ai-collab/client-fold-7-1205/FOLD-RECORD-7.md).
"""
import re
from pathlib import Path

from _cs_structure import code_of

ROOT = Path(__file__).resolve().parents[2]
ADM = ROOT / "plugin" / "NativeUI.Admin.cs"


def _squash(text):
    return re.sub(r"\s+", "", text)


def _block(signature):
    return _squash(code_of(ADM, signature))


FILL = "private static void FillAdminServer()"
REMOVABLE = "private static bool AdminRosterRemovable(string steamId)"
ADD_FLOW = "private static void StartAdminRosterAddFlow()"
REMOVE_FLOW = "private static void ConfirmAdminRosterRemove(string sid, string targetSteamId, string displayName)"


def test_the_add_button_is_shown_only_while_the_roster_answer_says_owner():
    fill = _block(FILL)
    assert fill.count("adminRosterAdd.SetActive(") == 1, "one SetActive of the add button per fill"
    assert "adminRosterAdd.SetActive(ApiClient.AdminViewerIsOwner);" in fill
    flow = _block(ADD_FLOW)
    assert "if(string.IsNullOrEmpty(sid)||!ApiClient.AdminViewerIsOwner)return;" in flow
    src = _squash(code_of(ADM))
    assert src.count('UIFactory.CreateButton("AAdminAdd",') == 1
    made = src.index('UIFactory.CreateButton("AAdminAdd",')
    assert src.index("adminRosterAdd.SetActive(false);", made) > made, "the add button is made hidden"


def test_the_remove_action_is_absent_for_a_viewer_who_is_not_the_owner():
    body = _block(REMOVABLE)
    assert "stringme=MatchTracker.LocalSteamId;returnApiClient.AdminViewerIsOwner&&" in body, body
    fill = _block(FILL)
    assert fill.count("adminRosterRemove[i].SetActive(") == 1, "one SetActive of a row's Remove per fill"
    assert "boolremovable=AdminRosterRemovable(steamId);adminRosterRemove[i].SetActive(removable);" in fill


def test_the_remove_action_is_absent_on_the_owners_own_row():
    body = _block(REMOVABLE)
    assert "&&!string.IsNullOrEmpty(steamId)&&steamId!=me;" in body, body
    remove = _block(REMOVE_FLOW)
    assert "if(string.IsNullOrEmpty(sid)||!AdminRosterRemovable(targetSteamId))return;" in remove


def test_the_confirm_comes_before_the_remove_call():
    remove = _block(REMOVE_FLOW)
    assert remove.count("ApiClient.AdminRosterRemove(") == 1
    assert "CompetitiveUI.OpenConfirm(I18n.TrF(" in remove
    assert remove.index("CompetitiveUI.OpenConfirm(") < remove.index("()=>ApiClient.AdminRosterRemove(sid,targetSteamId,")
    add = _block(ADD_FLOW)
    assert add.count("ApiClient.AdminRosterAdd(") == 1
    assert add.index("CompetitiveUI.OpenConfirm(") < add.index("()=>ApiClient.AdminRosterAdd(sid,target,")


def test_each_answer_goes_through_the_ticket_helpers():
    add = _block(ADD_FLOW)
    assert "ApiClient.AdminRosterAdd(sid,target,Ticketed((mtk,ok,resp)=>" in add
    assert 'ShowModerationResult(mtk,ok,I18n.Tr("Addanadmin"),AdminRosterOkText(resp,target),resp);' in add
    remove = _block(REMOVE_FLOW)
    assert "ApiClient.AdminRosterRemove(sid,targetSteamId,Ticketed((mtk,ok,resp)=>" in remove
    assert 'ShowModerationResult(mtk,ok,I18n.Tr("Removeanadmin"),AdminRosterOkText(resp,targetSteamId),resp);' in remove


def test_the_page_reads_its_lists_again_after_a_success():
    for sig, call in ((ADD_FLOW, "AdminRosterOkText(resp,target),resp);"),
                      (REMOVE_FLOW, "AdminRosterOkText(resp,targetSteamId),resp);")):
        body = _block(sig)
        assert body.count(call + "if(ok)AdminServerChanged();") == 1, sig
