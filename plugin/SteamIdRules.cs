namespace CompetitiveRounds
{
    /// <summary>Where the local player's id comes from when the game asks Steam
    /// again (each room join and each match start). Without Unity or Steam, so that
    /// tools/client-rules-harness runs it.</summary>
    internal static class SteamIdRules
    {
        internal enum Source
        {
            /// <summary>Steam's answer is the id.</summary>
            Steam,
            /// <summary>Steam gave no Steam id and one is known: the id and the name stay.</summary>
            Known,
            /// <summary>Neither: Photon's name for the player, or "unknown".</summary>
            Photon,
        }

        /// <param name="known">The id held so far ("", "unknown", a Photon name or a Steam id).</param>
        /// <param name="answer">SteamUser.GetSteamID's number; 0 stands for "it threw" too.</param>
        internal static Source Pick(string known, ulong answer)
        {
            if (IsSteamId(answer.ToString(System.Globalization.CultureInfo.InvariantCulture))) return Source.Steam;
            if (IsSteamId(known)) return Source.Known;
            return answer != 0 ? Source.Steam : Source.Photon;
        }

        /// <summary>17 digits.</summary>
        internal static bool IsSteamId(string id)
        {
            if (id == null || id.Length != 17) return false;
            foreach (char c in id) if (c < '0' || c > '9') return false;
            return true;
        }
    }
}
