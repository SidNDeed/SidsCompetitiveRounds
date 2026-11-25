namespace CompetitiveRounds
{
    /// <summary>What one Escape closes over the open page.</summary>
    internal enum EscapeTarget { None, Capture, ArtistPicker, Confirm, PlayerSearch, ArtistInput, BanWindow }

    /// <summary>Pure decisions of the F5 overlay, Unity-free (client rules harness,
    /// suite "overlay").</summary>
    internal static class OverlayRules
    {
        /// <summary>The one rule for an Escape while the page is open: the topmost
        /// prompt or window closes alone, one per press, in this order: an armed key
        /// capture, the list picker, a confirm, the player search, a text input, then
        /// a window of the Bans page (its details editor or its links). None when no
        /// such surface stands: the page's own branch takes the press (a pinned
        /// profile card first, then the page). CompetitiveUI.ConsumePromptEscape
        /// asks it.</summary>
        internal static EscapeTarget EscapeCloses(bool capture, bool picker, bool confirm, bool playerSearch,
                                                  bool textInput, bool banWindow)
        {
            if (capture) return EscapeTarget.Capture;
            if (picker) return EscapeTarget.ArtistPicker;
            if (confirm) return EscapeTarget.Confirm;
            if (playerSearch) return EscapeTarget.PlayerSearch;
            if (textInput) return EscapeTarget.ArtistInput;
            if (banWindow) return EscapeTarget.BanWindow;
            return EscapeTarget.None;
        }
    }
}
