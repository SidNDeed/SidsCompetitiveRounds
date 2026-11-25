using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>Ask 5 as Sid worded it on 25 Nov: the presets are numbered 1 to 8
    /// where the game shows them (its own preset grid on the main menu), and item
    /// 19's two defaults and its auto-switch are chosen there, directly under that
    /// grid. The pure rules of that, Unity-free, executed by the client rules
    /// harness as suite "avatargrid"; AvatarGridControls.cs reads the game and
    /// draws what these say.</summary>
    internal enum AvatarChoice { Auto, Modded, Vanilla }

    internal static class AvatarGridRules
    {
        /// <summary>The number a player reads for a slot: presets count from one.
        /// The ONE rule for it: the digit on a tile and the number in a choice's
        /// words (AvatarDefaults.PresetLabel) both come from here, so they can never
        /// differ. A slot below 0 has no number (0).</summary>
        internal static int PresetNumber(int slot)
        {
            return slot < 0 ? 0 : slot + 1;
        }

        /// <summary>The digit drawn on a tile, raw (an identity string, never a
        /// translation key); empty for a slot that has no number.</summary>
        internal static string TileDigit(int slot)
        {
            int n = PresetNumber(slot);
            return n > 0 ? n.ToString(CultureInfo.InvariantCulture) : "";
        }

        /// <summary>What a click on a preset choice selects next: the next allowed
        /// slot after the current one in slot order, and after the last allowed slot
        /// none (-1); from none, the first allowed slot. A current slot that is no
        /// longer allowed (a preset that gained a modded item) steps on from where it
        /// stands. With no allowed slot at all the answer is none.</summary>
        internal static int NextChoice(int current, bool[] allowed)
        {
            if (allowed == null) return -1;
            int from = current < 0 ? 0 : current + 1;
            for (int i = from; i < allowed.Length; i++)
                if (allowed[i]) return i;
            return -1;
        }

        /// <summary>The write gate (moved here from the removed separate page; the
        /// same rule). Item 19's three setters each evaluate edge E8, and E8 applies
        /// a face in an online room (the room's nominee) or while the player's own
        /// face is held in Home for a restoration; so a choice is written only in a
        /// confirmed menu state with no restoration owed, read live at the click.
        /// Fail closed: an unreadable room state refuses.</summary>
        internal static bool WriteAllowed(bool inRoom, bool roomUnreadable, int heldHome)
        {
            return !inRoom && !roomUnreadable && heldHome < 0;
        }

        /// <summary>The tile's number plate: the digit's colour and the plate's.
        /// The plate is opaque, so the contrast is the digit's against the plate
        /// alone, whatever the tile shows behind it.</summary>
        internal const string DigitColor = "#FFFFFF";
        internal const string PlateColor = "#101218";

        /// <summary>The contrast the number reads at (ReadableColorRules' WCAG 2
        /// formula); the harness holds it at the rule's minimum or above.</summary>
        internal static double DigitContrast()
        {
            return ReadableColorRules.Contrast(DigitColor, PlateColor);
        }

        /// <summary>The plate's side and the digit's size from the tile's own
        /// height (in the tile's units), so the number keeps its share of the tile at
        /// every screen size the canvas scales to: the plate is 30 % of the tile's
        /// height, the digit 80 % of the plate. The plate stands in the tile's upper
        /// left corner, inset by 4 % of the tile, off the middle where the face is.
        /// A tile that cannot be measured gets the fallback side.</summary>
        internal const float PlateShare = 0.30f;
        internal const float DigitShare = 0.80f;
        internal const float InsetShare = 0.04f;
        internal const float FallbackPlate = 30f;

        internal static void Plate(float tileHeight, out float side, out float fontSize, out float inset)
        {
            side = tileHeight > 0f ? tileHeight * PlateShare : FallbackPlate;
            fontSize = side * DigitShare;
            inset = tileHeight > 0f ? tileHeight * InsetShare : 2f;
        }

        /// <summary>True when the plate (its side, at its inset from the corner)
        /// stays inside the tile and off the tile's middle: its far edges stand short
        /// of the centre on both axes.</summary>
        internal static bool PlateOffMiddle(float tileWidth, float tileHeight, float side, float inset)
        {
            if (!(tileWidth > 0f) || !(tileHeight > 0f)) return false;
            return inset >= 0f && inset + side < tileWidth / 2f && inset + side < tileHeight / 2f;
        }
    }
}
