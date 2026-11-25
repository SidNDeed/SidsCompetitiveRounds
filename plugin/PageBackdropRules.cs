namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U1): how much of what is behind a page of the mod may be
    /// seen through it. The game blends in linear space: 4 % of a white menu row
    /// behind the page reads as about 22 % brightness, so only an alpha of 1 hides
    /// the menu. Unity-free, executed by the client rules harness (suite
    /// "uipass").</summary>
    internal static class PageBackdropRules
    {
        /// <summary>The F5 page over a game, as it was.</summary>
        internal const float OverAGame = 0.96f;
        /// <summary>A page over the main menu, the avatar page, and the box of every
        /// IMGUI window.</summary>
        internal const float Opaque = 1f;

        /// <summary>The F5 page: opaque while the game's main menu stands behind it
        /// and the player is in no online room. An offline room (a local game, the
        /// sandbox) is told by the menu, which those close: Photon's offline room
        /// lingers at the main menu (lore 122).</summary>
        internal static float PageAlpha(bool inOnlineRoom, bool mainMenuOpen)
        {
            return !inOnlineRoom && mainMenuOpen ? Opaque : OverAGame;
        }
    }
}
