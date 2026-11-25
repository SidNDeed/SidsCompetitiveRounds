namespace CompetitiveRounds
{
    /// <summary>The main menu's rows as the mod reads them, Unity-free (client
    /// rules harness, suite "avatargrid"): which row is the game's QUIT row (the
    /// template the mod's own row and the avatar choices are cloned from), the mod
    /// row's name, and the broadcast seat's press lever grammar.
    /// MainMenuRows.cs gathers the facts from the game.</summary>
    internal static class MainMenuRowRules
    {
        /// <summary>The row the mod adds to the main menu, by the name its clone is
        /// given (MainMenuInjector).</summary>
        internal const string ModRowName = "CompetitiveRoundsButton";

        /// <summary>The prefix of the clones the avatar choices are made of (they
        /// stand on the game's preset page, never among the main page's rows, and are
        /// never a template).</summary>
        internal const string ChoiceRowPrefix = "CR_AvatarChoice";

        internal static bool IsModRow(string name)
        {
            return name == ModRowName || (name != null && name.StartsWith(ChoiceRowPrefix, System.StringComparison.Ordinal));
        }

        /// <summary>Which of the rows is the game's QUIT row, or -1. A row the mod
        /// made is never it: neither the anchor (by identity) nor a row by one of
        /// the mod's names. Those rows are clones of QUIT, and Object.Destroy takes a
        /// component off at the frame's end, so in the frame it is made such a row
        /// still carries QuitButton. The component decides first (ROUNDS localises
        /// the label); the literal text only when no row of the game carries it.</summary>
        internal static int QuitRow(MenuRow[] rows)
        {
            if (rows == null) return -1;
            for (int i = 0; i < rows.Length; i++)
                if (GameRow(rows[i]) && rows[i].HasQuitButton) return i;
            for (int i = 0; i < rows.Length; i++)
                if (GameRow(rows[i]) && (rows[i].Text ?? "").Trim().ToUpperInvariant() == "QUIT") return i;
            return -1;
        }

        private static bool GameRow(MenuRow row)
        {
            return row.SameParent && !row.IsAnchor && !IsModRow(row.Name);
        }

        // ---- the broadcast seat's press lever ---------------------------------------

        internal const string MenuPress = "menu:";

        /// <summary>The lever's grammar: "ObjectName[:nonce]" names a button of the
        /// open overlay, "menu:ObjectName[:nonce]" a main-menu row. True for the
        /// second; the name comes without the nonce.</summary>
        internal static bool PressesMenuRow(string want, out string name)
        {
            string rest = want ?? "";
            bool menu = rest.StartsWith(MenuPress, System.StringComparison.Ordinal);
            if (menu) rest = rest.Substring(MenuPress.Length);
            int colon = rest.IndexOf(':');
            name = (colon >= 0 ? rest.Substring(0, colon) : rest).Trim();
            return menu;
        }

        /// <summary>The lever that opens the game's own preset page: the row of the
        /// main page whose click opens the page the preset grid stands on is pressed
        /// as a click on it would be. "avatar:page[:nonce]".</summary>
        internal const string PresetPageWord = "avatar:page";

        internal static bool OpensPresetPage(string want)
        {
            string rest = want ?? "";
            if (!rest.StartsWith(PresetPageWord, System.StringComparison.Ordinal)) return false;
            rest = rest.Substring(PresetPageWord.Length);
            return rest.Length == 0 || rest[0] == ':';
        }
    }

    /// <summary>What the game says about one main-menu row (MainMenuRows.cs
    /// gathers it, MainMenuRowRules.QuitRow decides).</summary>
    internal struct MenuRow
    {
        internal string Name;
        internal bool IsAnchor;        // a row excluded by identity
        internal bool SameParent;      // stands in the anchor's container (always, where there is no anchor)
        internal bool HasQuitButton;
        internal string Text;          // read only when no component decided
    }
}
