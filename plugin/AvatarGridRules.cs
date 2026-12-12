using System;
using System.Collections.Generic;
using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>Ask 5 as the ask of 25 Nov worded it: the presets are numbered 1 to 8
    /// where the game shows them (its own preset grid on the main menu), and item
    /// 19's two defaults and its auto-switch are chosen there, directly under that
    /// grid. The pure rules of that, Unity-free, executed by the client rules
    /// harness as suite "avatargrid"; AvatarGridControls.cs reads the game and
    /// draws what these say.</summary>
    internal enum AvatarChoice { Auto, Modded, Vanilla }

    /// <summary>Why a press on a choice changed nothing. Each one is answered in
    /// plain words in the line under the choices (AvatarGridControls.AnswerText).</summary>
    internal enum AvatarRefusal { None, InRoom, RoomUnreadable, RestorationOwed, NoModdedPreset, NoVanillaPreset }

    /// <summary>What the line under the three choices shows.</summary>
    internal enum AvatarFourthLine { None, Answer, Red }

    /// <summary>A rectangle with y upward (a RectTransform's own space, or the screen's).</summary>
    internal struct AvatarBox
    {
        internal float XMin, YMin, XMax, YMax;

        internal AvatarBox(float xMin, float yMin, float xMax, float yMax)
        {
            XMin = xMin; YMin = yMin; XMax = xMax; YMax = yMax;
        }

        internal float Width { get { return XMax - XMin; } }
        internal float Height { get { return YMax - YMin; } }

        public override string ToString()
        {
            return "[" + F(XMin) + "," + F(YMin) + "," + F(XMax) + "," + F(YMax) + "]";
        }

        private static string F(float v) { return v.ToString("0.#", CultureInfo.InvariantCulture); }
    }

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

        /// <summary>The digit drawn for a tile, raw (an identity string, never a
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

        // ---- the answer to a press that changes nothing ----------------------------------

        /// <summary>Why a press on a choice would change nothing, or None when it
        /// changes the choice. The write gate's refusals come first (the gate is
        /// WriteAllowed); then a preset choice that stands at none with no preset it
        /// may take, where a click would leave it at none. A current slot that is no
        /// longer allowed is not a refusal: the click moves it on.</summary>
        internal static AvatarRefusal Refusal(AvatarChoice kind, bool inRoom, bool roomUnreadable, int heldHome, int current, bool[] allowed)
        {
            if (!WriteAllowed(inRoom, roomUnreadable, heldHome))
                return roomUnreadable ? AvatarRefusal.RoomUnreadable : inRoom ? AvatarRefusal.InRoom : AvatarRefusal.RestorationOwed;
            if (kind == AvatarChoice.Auto) return AvatarRefusal.None;
            if (NextChoice(current, allowed) != current) return AvatarRefusal.None;
            return kind == AvatarChoice.Modded ? AvatarRefusal.NoModdedPreset : AvatarRefusal.NoVanillaPreset;
        }

        /// <summary>How long an answer stands in the line, in unscaled seconds.</summary>
        internal const float AnswerSeconds = 5f;

        internal static bool AnswerLive(float now, float until)
        {
            return now < until;
        }

        // ---- the red ring: one truth for the tile and the words ----------------------------

        /// <summary>A tile carries the red ring when it IS the chosen vanilla preset
        /// and that preset is not usable for the vanilla facing (never authored, or
        /// holding an item an unmodded player cannot see). AvatarDefaults' ring
        /// painter paints by this, and the line under the choices names the tiles
        /// this answers true for (RedTiles), so the words and the rings agree.
        /// A slot outside the usable list is not usable.</summary>
        internal static bool IsRed(int slot, int vanillaSlot, bool[] vanillaUsable)
        {
            if (slot < 0 || slot != vanillaSlot) return false;
            return vanillaUsable == null || slot >= vanillaUsable.Length || !vanillaUsable[slot];
        }

        internal static List<int> RedTiles(int tileCount, int vanillaSlot, bool[] vanillaUsable)
        {
            var red = new List<int>();
            for (int i = 0; i < tileCount; i++)
                if (IsRed(i, vanillaSlot, vanillaUsable)) red.Add(i);
            return red;
        }

        /// <summary>The line under the choices: an answer while one is live, else the
        /// red tiles' words when a tile carries the red ring, else nothing.</summary>
        internal static AvatarFourthLine FourthLine(bool answerLive, int redCount)
        {
            if (answerLive) return AvatarFourthLine.Answer;
            return redCount > 0 ? AvatarFourthLine.Red : AvatarFourthLine.None;
        }

        // ---- the digit outside its tile --------------------------------------------------

        /// <summary>The digit is white and bold, in the game's font, with no plate,
        /// centred directly above its tile, outside it: nothing of the mod's is drawn
        /// over a face (a face's items reach the tile's corners). The ring painter's
        /// ring stands RingOut units outside the tile, so the digit stands DigitGap
        /// further out. Its size is the choice lines' (LineFont): never smaller than
        /// their letters. Where the place above is taken the digit stands directly
        /// below its tile instead, and the choices move down by its height.</summary>
        internal const string DigitColor = "#FFFFFF";
        internal const float RingOut = 4f;
        internal const float DigitGap = 2f;

        /// <summary>The choice lines' font, and the digit's: 16 % of the tile's
        /// height, held between 18 and 40.</summary>
        internal const float LineShare = 0.16f, LineMin = 18f, LineMax = 40f, LineFallback = 24f;

        internal static float LineFont(float tileHeight)
        {
            float f = tileHeight > 0f ? tileHeight * LineShare : LineFallback;
            return f < LineMin ? LineMin : f > LineMax ? LineMax : f;
        }

        internal static float DigitHeight(float font)
        {
            return (float)Math.Ceiling(font * 1.25f);
        }

        internal static AvatarBox Outset(AvatarBox b, float d)
        {
            return new AvatarBox(b.XMin - d, b.YMin - d, b.XMax + d, b.YMax + d);
        }

        /// <summary>The digit's box for a tile's box: the tile's width, DigitHeight
        /// tall, above (or below) the ring with DigitGap between.</summary>
        internal static AvatarBox DigitBox(AvatarBox tile, float font, bool above)
        {
            float h = DigitHeight(font);
            if (above)
            {
                float y0 = tile.YMax + RingOut + DigitGap;
                return new AvatarBox(tile.XMin, y0, tile.XMax, y0 + h);
            }
            float y1 = tile.YMin - RingOut - DigitGap;
            return new AvatarBox(tile.XMin, y1 - h, tile.XMax, y1);
        }

        internal static bool Intersects(AvatarBox a, AvatarBox b)
        {
            return a.XMin < b.XMax && b.XMin < a.XMax && a.YMin < b.YMax && b.YMin < a.YMax;
        }

        /// <summary>The digit stands clear of its tile and of the ring around it.</summary>
        internal static bool DigitClear(AvatarBox tile, AvatarBox digit)
        {
            return !Intersects(Outset(tile, RingOut), digit);
        }

        // ---- the block under the grid ------------------------------------------------------

        /// <summary>The block: three choice rows and the line under them, in a column
        /// with RowSpacing between, its top BlockGap under the lowest of the grid's
        /// rect, the rings and (when they stand below) the digits. It ends at least
        /// ClearPixels screen pixels above the page's first row. The rows take the
        /// height the room allows, between RowMinShare and RowShare of the font; the
        /// line's font is LineFontShare of it. The line's height is held whether it
        /// shows or not, so nothing moves when it comes and goes.
        /// The rows' least height is 1.1 of the font. Look 4 measured a room of 92 units at
        /// 1920 x 1080 with the font at its floor of 18. At the earlier least of 1.2 (22 units)
        /// the block took 91 units and stood 1 px from the first row. At 1.1 the room gives the
        /// rows 21 units and the block ends 4 px clear. The rows draw the game's upper-case
        /// menu text, whose letters stand within about 0.7 of the font, so a row of 1.1 of the
        /// font still holds them whole. The font and the line under the rows keep their sizes.</summary>
        internal const float BlockGap = 6f, RowSpacing = 2f, ClearPixels = 4f;
        internal const float RowShare = 1.6f, RowMinShare = 1.1f, LineFontShare = 0.8f, LineHeightShare = 1.3f;

        internal static float RowHeightNominal(float font) { return (float)Math.Ceiling(font * RowShare); }

        internal static float RowHeightMin(float font) { return (float)Math.Ceiling(font * RowMinShare); }

        internal static float FourthFont(float font) { return (float)Math.Round(font * LineFontShare); }

        internal static float FourthHeight(float font) { return (float)Math.Ceiling(FourthFont(font) * LineHeightShare); }

        internal static float BlockHeight(float rowHeight, float font)
        {
            return 3f * rowHeight + 3f * RowSpacing + FourthHeight(font);
        }

        /// <summary>The block's top in the space the grid is measured in (y up).</summary>
        internal static float BlockTop(float gridBottom, float tileBottom, float font, bool digitsBelow)
        {
            float lowest = tileBottom - RingOut - (digitsBelow ? DigitGap + DigitHeight(font) : 0f);
            return Math.Min(gridBottom, lowest) - BlockGap;
        }

        /// <summary>The rows' height for the room between the block's top and the first
        /// row's top (clear: ClearPixels in the same units). A room that was not
        /// measured (no row under the grid) keeps the nominal height.</summary>
        internal static float RowHeightFor(float room, float font, float clear)
        {
            float hi = RowHeightNominal(font), lo = RowHeightMin(font);
            if (!(room > 0f)) return hi;
            float h = (float)Math.Floor((room - clear - 3f * RowSpacing - FourthHeight(font)) / 3f);
            return h < lo ? lo : h > hi ? hi : h;
        }

        internal static bool BlockFits(float room, float font, float rowHeight, float clear)
        {
            return !(room > 0f) || BlockHeight(rowHeight, font) + clear <= room;
        }
    }
}
