using System;
using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>
    /// SHOP-REDESIGN-1 (Sid's ask 13 of 4 Nov 2026): the shop's decisions, kept
    /// free of Unity, Photon, BepInEx and I18n. RED FIRST: this commit holds
    /// only the shape the pins in tools/client-rules-harness/ShopRulesSelfTest.cs
    /// (suite "shop") call; every rule answers nothing yet, so the suite runs
    /// red. The next commit writes the rules.
    /// </summary>
    internal static partial class ShopRules
    {
        internal const int CatAll = 0, CatCosmetics = 1, CatNameStyles = 2, CatMaps = 3, CatTitles = 4,
                           CatTrails = 5, CatBody = 6, CatCursor = 7, CatEffects = 8, CatOther = 9, CatDances = 10;
        internal enum Sec { Faces, Nametags, Colors, TitlesFree, TitlesPaid, Trails, Dances, PColors, Cursors, Effects, Others }
        internal const int SectionCount = 11;
        internal const string NewFilter = "\u0001new";
        internal const string HouseArtist = "House";
        internal const float SearchSettleSeconds = 0.25f;
        internal const int CardCap = 400;
        internal const int SearchMax = 40;

        internal sealed class Item
        {
            public long Id;
            public string Sku, Kind, Name, Description, Rarity, PreviewColor, ArtistName;
            public int Price, StockLimit, StockSold;
            public bool Owned;
            public bool VanillaStyled;
            public int NametagRank;
            public object Source;
        }

        internal sealed class Input
        {
            public List<Item> Items;
            public int Category;
            public ICollection<string> Artists;
            public ICollection<string> NewestFaceSkus;
            public string Search;
            public ICollection<string> LadderFolded;
            public int LadderRows;
            public int Balance;
            public string SelectedSku;
            public string Generation;
            public Func<Item, bool> Active;
            public Func<Item, bool> Previewing;
            public Func<Item, bool> ArtReady;
            public Func<Item, string> ShownText;
        }

        internal sealed class Card { public Item It; public string Key; public string State; }

        internal sealed class Section
        {
            public Sec Id;
            public bool Shown;
            public readonly List<Card> Cards = new List<Card>();
        }

        internal sealed class Plan
        {
            public readonly Section[] Sections = new Section[SectionCount];
            public bool TitlesHeader;
            public bool LaddersShown;
            public bool ArtistPickerShown;
            public readonly List<string> ArtistRoster = new List<string>();
            public readonly List<string> ArtistsKept = new List<string>();
            public bool EquipHintShown;
            public int Total;
            public Plan() { for (int i = 0; i < SectionCount; i++) Sections[i] = new Section { Id = (Sec)i }; }
            public Section this[Sec s] { get { return Sections[(int)s]; } }
        }

        internal struct Op { public Sec Section; public int Index; public Card Card; }

        internal sealed class Diff
        {
            public readonly List<Op> Ops = new List<Op>();
            public readonly bool[] Shown = new bool[SectionCount];
            public Plan Applied;
            public int Binds { get { return 0; } }
            public int Releases { get { return 0; } }
        }

        internal static int SectionOfKind(string kind) { return 0; }
        internal static int CategoryOf(Sec s) { return 0; }
        internal static bool Matches(Item it, string q, Func<Item, string> shownText) { return true; }
        internal static string CleanSearch(string s) { return s ?? ""; }
        internal static string ArtistOf(Item it) { return ""; }
        internal static int Compare(Sec s, Item a, Item b) { return 0; }
        internal static string KeyOf(Item it) { return ""; }
        internal static string StateOf(Item it, Input inp) { return ""; }
        internal static Plan Build(Input inp) { return new Plan(); }
        internal static Diff Difference(Plan held, Plan next) { return new Diff { Applied = new Plan() }; }
        internal static int GrowSlots(int[] slots, Diff d) { return 0; }
        internal static string BindingOf(Item it, bool paintedActive) { return ""; }
        internal static bool PressAllowed(bool shown, string binding, string sku) { return true; }

        internal sealed class SettleClock
        {
            internal void Typed(float now) { }
            internal bool Pending { get { return false; } }
            internal bool Due(float now) { return false; }
        }
    }
}
