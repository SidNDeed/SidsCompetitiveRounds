"""The watchdog of the Quick Match search leaves a player alone whose FFA is about to
start: between the lock and the room the FFA slot is set and no room is joined yet,
as with the slots of a 2v2 and a 1v2."""
import pathlib

import pytest

from _cs_structure import code_of

GSW = pathlib.Path(__file__).resolve().parents[2] / "plugin" / "GameStateWatcher.cs"
SLOTS = "Plugin.Pending2v2Slot >= 0 || Plugin.PendingOvtSlot >= 0 || Plugin.PendingFfaSlot >= 0"
PLACES = {
    "private static void PollRoomlessGameScene()":
        "bool excluded = PhotonNetwork.OfflineMode || !string.IsNullOrEmpty(Plugin.PendingRankedRoom) || " + SLOTS + " ||",
    "private static void TickRequeueMachine()":
        "if (!string.IsNullOrEmpty(Plugin.PendingRankedRoom) || " + SLOTS + ")",
}


@pytest.mark.parametrize("place", sorted(PLACES))
def test_the_watchdog_asks_for_the_ffa_slot(place):
    src = GSW.read_text(encoding="utf-8-sig").replace("\r\n", "\n")

    def holds(text):
        return " ".join(code_of(text, place).split()).count(PLACES[place]) == 1

    assert holds(src)
    assert not holds(src.replace(" || Plugin.PendingFfaSlot >= 0", "")), "the check does not see it"
