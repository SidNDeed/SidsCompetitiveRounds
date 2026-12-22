"""SESSION-BTN-1 (bug report 471) -- a Session button only where the report can open.

GET /api/v1/report is participant-only, per game: a caller who did not play
the set receives the same 404 not_found as a set that does not exist. That
server rule stays. The client therefore offers the Session button on a history
row only when the signed-in player took part in that row's game or series, and
hides it on every other row -- and while the local id is not known.

The lists judged (every caller of NativeUI.OpenSessionReport):
  * FFA recent rows (GET /api/v1/ffa/recent, no participant filter): GATED
    here, on the row's players (a non-absent seat, #227).
  * 2v2 series headers (GET /api/v1/team/all-series-paged, no participant
    filter): GATED here, on the four seats.
  * 1v2 recent rows (GET /api/v1/ovt/recent): already gated on the three
    seats before this item; pinned here so it stays gated.
  * 1v1 history rows: the local player's own history only
    (/players/{LocalSteamId}/matches); gated (CLIENT-FOLD-7 FIX 1, P2-F4) on
    the sitting head's game and end time, which the report's sitting needs.
  * 2v2 and 1v2 also need a recorded game in the row's own match list (P2-F4).
  * SessionReportView.DevDirective: a broadcast-identity test lever, not a
    row button; no node.

The rows are pooled and bound again, so each gate must be the ONE SetActive
of that button at bind time (shown for an own game, hidden for another's).

Each node reads plugin/NativeUI.cs as TEXT through _cs_structure (comments
removed, whitespace squeezed out) and pins text, never a line number. The
mutant that must red each node is written in the item's hand-in.
"""
import re
from pathlib import Path

from _cs_structure import code_of

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "plugin" / "NativeUI.cs"


def _squash(text):
    return re.sub(r"\s+", "", text)


def _block(signature):
    return _squash(code_of(UI, signature))


def test_ffa_recent_row_session_button_shows_only_on_a_game_the_player_played():
    bind = _block("private static void BuildFfaRecentRowText("
                  "ApiClient.FfaRecentMatch match,FfaRecentMatchRow row)")
    assert bind.count("btnSession.SetActive(") == 1, (
        "the FFA row's Session button is set in more than one place per bind")
    assert "if(row.btnSession!=null)row.btnSession.SetActive(FfaSessionOwn(match));" in bind, (
        "the FFA row's Session button is not set from the participation gate")
    own = _block("private static bool FfaSessionOwn(ApiClient.FfaRecentMatch match)")
    assert "if(match==null||string.IsNullOrEmpty(match.match_id)||match.players==null)returnfalse;" in own
    assert "if(p!=null&&!p.absent&&IsOwnSessionPlayer(p.steam_id))returntrue;" in own, (
        "the FFA gate does not require a non-absent seat of the signed-in player")
    assert own.endswith("returnfalse;}"), "the FFA gate does not default to hidden"


def test_2v2_series_header_session_button_shows_only_on_a_series_the_player_sat_in():
    tab = _block("private static void RefreshTeamTab()")
    assert tab.count("hdr.btnSession.SetActive(") == 1, (
        "the 2v2 header's Session button is set in more than one place per bind")
    assert ("boolsessionOwn=!string.IsNullOrEmpty(s.series_id)&&s.matches!=null&&s.matches.Count>0"
            "&&mySlot!=null&&IsOwnSessionPlayer(mySlot.steam_id);") in tab, (
        "the 2v2 header gate does not require a recorded game and a seat of the signed-in player")
    assert "if(hdr.btnSession!=null)hdr.btnSession.SetActive(sessionOwn);" in tab, (
        "the 2v2 header's Session button is not set from the participation gate")


def test_1v2_recent_row_session_button_stays_gated_on_the_three_seats():
    ovt = _block("private static void RefreshOvtRecent()")
    assert "stringmeSteam=MatchTracker.LocalSteamId;" in ovt
    assert ('boolmine=!string.IsNullOrEmpty(meSteam)&&meSteam!="unknown"'
            "&&!string.IsNullOrEmpty(s.series_id)&&s.matches!=null&&s.matches.Count>0"
            "&&(meSteam==s.solo_steam||meSteam==s.duo_a_steam||meSteam==s.duo_b_steam);") in ovt, (
        "the 1v2 row gate no longer requires a recorded game and a seat of the signed-in player")
    assert "ovtRecentSessionKeys[i]=mine?s.series_id:null;" in ovt
    assert ("if(ovtRecentSessionBtns[i]!=null&&ovtRecentSessionBtns[i].activeSelf!=mine)"
            "ovtRecentSessionBtns[i].SetActive(mine);") in ovt, (
        "the 1v2 row's Session button is not set from the participation gate")


def test_1v1_history_rows_show_session_only_for_a_sitting_head_with_its_game_and_end():
    # CLIENT-FOLD-7 FIX 1, P2-F4: the report reads the sitting from the head game's end
    gate = _block("private static bool SittingSessionShown(ApiClient.MatchHistoryEntry e)")
    assert ("returne!=null&&e.sitting_head&&!string.IsNullOrEmpty(e.match_id)"
            "&&!string.IsNullOrEmpty(e.ended_at);") in gate, "the 1v1 gate does not require the head's game and end"
    ui = _squash(UI.read_text(encoding="utf-8"))
    for row, entry in (("rankedRows[ri]", "m"), ("rankedRows[ri]", "first"), ("casualRows[ri]", "casual[i]")):
        assert ui.count('if(SittingSessionShown(%s))SetSessionButton(%s,"sitting",%s.match_id);' % (entry, row, entry)) == 1, entry
    assert ui.count('SetSessionButton(rankedRows[ri],"sitting"') + ui.count('SetSessionButton(casualRows[ri],"sitting"') == 3


def test_the_shared_identity_check_hides_the_button_while_the_local_id_is_unknown():
    who = _block("private static bool IsOwnSessionPlayer(string steamId)")
    assert "stringme=MatchTracker.LocalSteamId;" in who
    assert ('return!string.IsNullOrEmpty(me)&&me!="unknown"'
            "&&!string.IsNullOrEmpty(steamId)&&steamId==me;") in who, (
        "the identity check does not refuse an unknown local id")
