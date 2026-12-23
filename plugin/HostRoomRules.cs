namespace CompetitiveRounds
{
    /// <summary>
    /// The game's own flag "connected to the master server" (NetworkConnectionHandler.
    /// isConnectedToMaster) on which every one of its ways into a room waits. Photon's offline
    /// mode raises it without any connection: when it begins, and when its room is left. The
    /// next wait is then over at once, and the room is asked for before a connection stands.
    /// Free of Unity and Photon; ConnectFlag reads the three facts.
    /// </summary>
    internal static class ConnectFlagRules
    {
        /// <summary>Whether a raised flag is true: exactly what PhotonNetwork.CreateRoom asks
        /// for before it sends anything.</summary>
        internal static bool Holds(bool offline, bool onMasterServer, bool ready)
        {
            return !offline && onMasterServer && ready;
        }
    }

    /// <summary>
    /// The code of a private room this player hosts, from the moment the game shows it until
    /// the room is entered. The game shows the code without looking at whether the room came
    /// about, so nobody is told of it before that.
    /// </summary>
    internal sealed class HostCodeWait
    {
        internal const float BoundSeconds = 20f;

        private float _since;

        /// <summary>The code that waits for its room, null for none.</summary>
        internal string Code { get; private set; }

        internal void Shown(string code, float now)
        {
            Code = string.IsNullOrEmpty(code) ? null : code;
            _since = now;
        }

        /// <summary>A room was entered: true when it is the one of this code. Either way the
        /// wait is over.</summary>
        internal bool Entered(string room, bool offline)
        {
            bool hit = Code != null && !offline && room == Code;
            Code = null;
            return hit;
        }

        /// <summary>True once, when no room has come within BoundSeconds. A player who is
        /// `leaving` (back to the menu, or to a match) ends the wait, and it is never over.</summary>
        internal bool Over(float now, bool leaving)
        {
            if (leaving) Code = null;
            if (Code == null || now - _since < BoundSeconds) return false;
            Code = null;
            return true;
        }

        /// <summary>The room was refused: true when a code waited and the player is not
        /// `leaving`. Either way the wait is over.</summary>
        internal bool Drop(bool leaving)
        {
            bool tell = Code != null && !leaving;
            Code = null;
            return tell;
        }
    }
}
