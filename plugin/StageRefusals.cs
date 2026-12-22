using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>What a stager of a pre-join capability says when it is called inside
    /// a room. It must not write there: an in-room write reaches the other players
    /// some time later, so for a while the seats would play by two rules. The tick
    /// asks again every frame, so the refusal is said ONCE per stay in a room, and
    /// once more, with the count, at the first call after the room is left. One
    /// instance per stager. No engine types: the harness runs it.</summary>
    internal sealed class StageRefusals
    {
        private readonly string _tag;
        private readonly string _without;
        private string _room;   // null: the last call was not in a room
        private int _count;

        /// <param name="without">What the seat did not announce, for the reader of a
        /// player's log. Some of it runs in an offline room all the same.</param>
        internal StageRefusals(string tag, string without)
        {
            _tag = tag;
            _without = without;
        }

        /// <summary>A refused call in this room: the line to write, or null. Another
        /// room's name is a new stay, also when no call came in between.</summary>
        internal string InRoom(string room)
        {
            room = room ?? "";
            if (room == _room)
            {
                _count++;
                return null;
            }
            string before = _room == null ? "" : " (Refused " + Times() + " in the room before.)";
            _room = room;
            _count = 1;
            return _tag + " this room was joined before the seat was ready, normally because the start-up "
                + "check for other mods had not ended yet. The other players were not told that this PC has " + _without
                + ". An online room is played without it; the next one has it again." + before;
        }

        /// <summary>A call outside a room: the count of the stay that ended, or null.</summary>
        internal string Left()
        {
            if (_room == null) return null;
            string line = _tag + " that room is left; staging was refused " + Times() + " in it.";
            _room = null;
            _count = 0;
            return line;
        }

        private string Times()
        {
            return _count.ToString(CultureInfo.InvariantCulture) + (_count == 1 ? " time" : " times");
        }
    }
}
