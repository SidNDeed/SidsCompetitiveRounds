using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>Ask 5 (2026-11-08): the
    /// pure rules of the avatar-preset picker, executed by the client rules
    /// harness as suite "avatarpicker". The picker shows the eight character-
    /// creator face slots labelled 1-8 and lets the player nominate item 19's
    /// two defaults (the modded one and the vanilla one); it never changes the
    /// worn face. A tile's state, what a click on it does, and the geometry of
    /// a composed face live here, Unity-free; the UI (AvatarPresetPicker.cs)
    /// only reads the game and draws what these say.</summary>
    internal enum PickerRing { None, Gold, Blue, Both, Red }

    /// <summary>What a click on a tile's button does. Every Set/Clear reaches
    /// item 19's own setters (AvatarDefaults.SetModded / SetVanilla) and
    /// nothing else; Refused writes nothing.</summary>
    internal enum PickerAction { Refused, SetModded, ClearModded, SetVanilla, ClearVanilla }

    internal struct PickerTile
    {
        internal int Slot;
        internal string Label;          // "1".."8": players count presets from one
        internal bool Empty;            // the slot is absent or never authored (all-zero): no live button
        internal bool Dirty;            // authored, with an item an unmodded player cannot see
        internal bool IsModded;         // this slot is the modded choice
        internal bool IsVanilla;        // this slot is the vanilla choice
        internal PickerRing Ring;
        internal bool ModdedEnabled;
        internal bool VanillaEnabled;
    }

    internal static partial class AvatarPickerRules
    {
        /// <summary>The ask's "1-8": eight tiles always, whatever the live
        /// portrait count says (a slot past playerFaces renders empty).</summary>
        internal const int Tiles = 8;
        internal const int Columns = 4;
        /// <summary>World units across a tile when no live portrait calibrates
        /// it: vanilla's default eyes and mouth fit comfortably inside.</summary>
        internal const float FallbackSpan = 2.4f;

        /// <summary>The state of one tile from what the game says about the slot
        /// (present, authored, vanilla-clean) and the two current choices.
        /// Rings: the choices first (both, then gold, then blue), then red for a
        /// dirty slot nobody chose, so a stale choice stays visible as a choice
        /// and item 19's own toasts explain it. The vanilla button is live only
        /// on a clean, authored slot; the modded button on any authored slot.</summary>
        internal static PickerTile Tile(int slot, bool present, bool authored, bool clean, int moddedChoice, int vanillaChoice)
        {
            var t = new PickerTile();
            t.Slot = slot;
            t.Label = (slot + 1).ToString(CultureInfo.InvariantCulture);
            t.Empty = !present || !authored;
            t.Dirty = !t.Empty && !clean;
            t.IsModded = slot >= 0 && slot == moddedChoice;
            t.IsVanilla = slot >= 0 && slot == vanillaChoice;
            if (t.IsModded && t.IsVanilla) t.Ring = PickerRing.Both;
            else if (t.IsModded) t.Ring = PickerRing.Gold;
            else if (t.IsVanilla) t.Ring = PickerRing.Blue;
            else if (t.Dirty) t.Ring = PickerRing.Red;
            else t.Ring = PickerRing.None;
            t.ModdedEnabled = !t.Empty;
            t.VanillaEnabled = !t.Empty && clean;
            return t;
        }

        /// <summary>The Modded button: a fresh slot becomes the choice, the
        /// current choice is cleared (the button is a toggle), an empty slot is
        /// refused.</summary>
        internal static PickerAction ModdedClick(PickerTile t)
        {
            if (t.Empty) return PickerAction.Refused;
            return t.IsModded ? PickerAction.ClearModded : PickerAction.SetModded;
        }

        /// <summary>The Vanilla button: only a clean, authored slot can become
        /// the vanilla choice (the server-side rule item 19 enforces in
        /// SetVanilla as the second lock); the current choice is cleared.</summary>
        internal static PickerAction VanillaClick(PickerTile t)
        {
            if (t.Empty || t.Dirty) return PickerAction.Refused;
            return t.IsVanilla ? PickerAction.ClearVanilla : PickerAction.SetVanilla;
        }

        /// <summary>Tile pixels per world unit. A live main-menu portrait draws
        /// its sprites at scaleM portrait-units per world unit inside a BG of
        /// bgWidth portrait-units, so a tile of tileWidth pixels showing the same
        /// span is scaleM * tileWidth / bgWidth. Without a live portrait, the
        /// fallback.</summary>
        internal static float Calibration(float scaleM, float bgWidth, float tileWidth, float fallback)
        {
            if (scaleM > 0f && bgWidth > 0f && tileWidth > 0f) return scaleM * tileWidth / bgWidth;
            return fallback;
        }

        internal static float FallbackK(float tileWidth)
        {
            return tileWidth > 0f ? tileWidth / FallbackSpan : 0f;
        }

        /// <summary>Vanilla's SpawnItem, in UI terms: a part is drawn at
        /// item.scale * k of its world size and at (item.offset + faceOffset) * k
        /// from the face centre; a sprite whose pivot is not its centre is
        /// shifted so the pivot, not the rect centre, lands on that point (a
        /// SpriteRenderer places its pivot at the transform; an Image fills its
        /// rect).</summary>
        internal static void PartRect(float spriteW, float spriteH, float pivotFracX, float pivotFracY,
                                      float itemScale, float itemOffX, float itemOffY, float faceOffX, float faceOffY, float k,
                                      out float w, out float h, out float x, out float y)
        {
            w = spriteW * itemScale * k;
            h = spriteH * itemScale * k;
            x = (itemOffX + faceOffX) * k + (0.5f - pivotFracX) * w;
            y = (itemOffY + faceOffY) * k + (0.5f - pivotFracY) * h;
        }

        /// <summary>The write gate (Codex r1 H1). Item 19's three setters each
        /// evaluate edge E8, and E8 applies a face in an online room (the room's
        /// nominee) or while the player's own face is held in Home for a
        /// restoration; so the picker runs a setter only in a confirmed menu
        /// state with no restoration owed, read live at the click. Fail closed:
        /// an unreadable room state refuses.</summary>
        internal static bool WriteAllowed(bool inRoom, bool roomUnreadable, int heldHome)
        {
            return !inRoom && !roomUnreadable && heldHome < 0;
        }

        internal static int Row(int slot) { return slot / Columns; }
        internal static int Column(int slot) { return slot % Columns; }

        // ---- fold fix 1: the main menu's rows ------------------------------------

        /// <summary>The two rows the mod adds to the main menu, by the names their
        /// clones are given.</summary>
        internal const string ModRowName = "CompetitiveRoundsButton";
        internal const string AvatarRowName = "AvatarPresetsButton";

        internal static bool IsModRow(string name)
        {
            return name == ModRowName || name == AvatarRowName;
        }

        /// <summary>F1: which of the rows is the game's QUIT row, or -1. A row the
        /// mod made is never it: neither the anchor (by identity) nor a row by one
        /// of the mod's names. Those rows are clones of QUIT, and Object.Destroy
        /// takes a component off at the frame's end, so in the frame it is made
        /// such a row still carries QuitButton. The component decides first (ROUNDS
        /// localises the label); the literal text only when no row of the game
        /// carries it.</summary>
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

        /// <summary>F2: the distance between two neighbouring rows, from the rows'
        /// own positions in sibling order (top to bottom): the middle one of the
        /// gaps that are gaps at all. A clone the layout has not placed yet stands
        /// on its template and gives none; 0 when nothing could be measured.</summary>
        internal static float RowPitch(float[] ys)
        {
            if (ys == null || ys.Length < 2) return 0f;
            var gaps = new float[ys.Length - 1];
            int n = 0;
            for (int i = 0; i + 1 < ys.Length; i++)
            {
                float gap = ys[i] - ys[i + 1];
                if (gap > 0.5f) gaps[n++] = gap;
            }
            if (n == 0) return 0f;
            System.Array.Sort(gaps, 0, n);
            return gaps[(n - 1) / 2];
        }

        /// <summary>F2: what the list's top padding changes by now. The list is
        /// centred in its container (a centred layout group starts at padding.top +
        /// half of what is left over), so one row more moves the first row up by
        /// half a pitch and one pitch of top padding moves it down by the same half.
        /// While the avatar row stands the padding is added once per container
        /// (alreadyAdded is what this container has from us); when the row goes
        /// away exactly that is taken back. A list that is not centred moves by
        /// another amount and is left alone.</summary>
        internal static int PaddingStep(bool rowStands, float pitch, bool centred, int alreadyAdded)
        {
            if (!rowStands) return -alreadyAdded;
            if (alreadyAdded != 0 || !centred || !(pitch > 0f)) return 0;
            return (int)System.Math.Floor(pitch + 0.5f);
        }

        // ---- fold fix 1 (F4): the broadcast seat's press lever ---------------------

        internal const string MenuPress = "menu:";

        /// <summary>The lever's grammar: "ObjectName[:nonce]" names a button of the
        /// open picker or overlay, "menu:ObjectName[:nonce]" a main-menu row. True
        /// for the second; the name comes without the nonce.</summary>
        internal static bool PressesMenuRow(string want, out string name)
        {
            string rest = want ?? "";
            bool menu = rest.StartsWith(MenuPress, System.StringComparison.Ordinal);
            if (menu) rest = rest.Substring(MenuPress.Length);
            int colon = rest.IndexOf(':');
            name = (colon >= 0 ? rest.Substring(0, colon) : rest).Trim();
            return menu;
        }

        // UI pass 1 (1B, the look's broadcast-identity lever): the press lever's word for the picker's sample faces.
        internal const string SamplesWord = "avatar:samples:";

        // UI pass 1 (1B, the look's broadcast-identity lever): "avatar:samples:1[:nonce]" asks for the sample faces, any other word after the prefix ("0") for the account's own presets; true when the press is this lever.
        internal static bool SamplesAsked(string want, out bool on)
        {
            on = false;
            string rest = want ?? "";
            if (!rest.StartsWith(SamplesWord, System.StringComparison.Ordinal)) return false;
            rest = rest.Substring(SamplesWord.Length);
            int colon = rest.IndexOf(':');
            on = (colon >= 0 ? rest.Substring(0, colon) : rest).Trim() == "1";
            return true;
        }

        // UI pass 1 (1B, the look's broadcast-identity lever): the samples draw on id 0 and the next eight of each of the loader's three lists (the picker also stops at a list's length).
        internal const int SampleSpan = Tiles + 1;

        // UI pass 1 (1B, the look's broadcast-identity lever): sample k's places in the usable eye, mouth and detail ids (each list ascending): k + 1 in mixed radix over the three counts, the mouth and the detail turned by the eye's digit. Different k give different faces and none is all zero; with SampleSpan ids in every list sample k takes index k + 1 of each, so any two samples differ in every part. False past the lists' room.
        internal static bool SampleSlot(int k, int eyes, int mouths, int details, out int eye, out int mouth, out int detail)
        {
            eye = mouth = detail = 0;
            if (k < 0 || eyes <= 0 || mouths <= 0 || details <= 0) return false;
            long c = (long)k + 1;
            if (c >= (long)eyes * mouths * details) return false;
            int a = (int)(c % eyes), b = (int)(c / eyes % mouths), g = (int)(c / ((long)eyes * mouths) % details);
            eye = a;
            mouth = (a + b) % mouths;
            detail = (a + g) % details;
            return true;
        }

        // UI pass 1 (1B, the look's broadcast-identity lever): a tile that shows a sample is shown, never chosen: its rings stay the account's choices and both of its buttons are dead.
        internal static PickerTile SampleTile(PickerTile t)
        {
            t.ModdedEnabled = false;
            t.VanillaEnabled = false;
            return t;
        }
    }

    /// <summary>What the game says about one main-menu row (AvatarPresetPicker.cs
    /// gathers it, AvatarPickerRules.QuitRow decides).</summary>
    internal struct MenuRow
    {
        internal string Name;
        internal bool IsAnchor;        // the row the avatar row is placed under, by identity
        internal bool SameParent;      // stands in the anchor's container (always, where there is no anchor)
        internal bool HasQuitButton;
        internal string Text;          // read only when no component decided
    }
}
