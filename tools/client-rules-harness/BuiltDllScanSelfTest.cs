using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>The byte scan of the built mod DLL, run by the client harness as
    /// suite "dllscan". Harness only: it is never compiled into the mod.
    ///
    /// What the built DLL must show, judged on its raw BYTES at any offset, odd
    /// ones too (a text reader that decodes UTF-16 from byte 0 misses every wide
    /// string of an odd-offset heap):
    ///  - the build-variant marker SCR_BUILD_VARIANT=STANDALONE in UTF-16LE (the
    ///    literal heap). The marker exists only to be probed; no class or member
    ///    name is probed, since names live in the UTF-8 heap;
    ///  - no other variant's marker (THUNDERSTORE, G3), in either encoding;
    ///  - no path text, in UTF-8 nor UTF-16LE, ASCII case ignored: the Windows
    ///    home-folder prefix in both spellings, and two texts READ AT RUN TIME and
    ///    written nowhere: the absolute root of the tree this harness runs in
    ///    and the running user's home folder.
    /// The case prints the sha256 of the file it scanned, so a reader can match
    /// it against the hash the build step reports for the DLL it kept: only
    /// then are the bytes scanned the bytes built.
    ///
    /// The scanner is proven first, by the same Scan call, on planted byte
    /// arrays: the marker at an odd and at an even offset, the marker in UTF-8
    /// only (not the marker), clean bytes with no marker (refused), the other
    /// variant's marker, the Windows prefix in each encoding, and the two run-time
    /// texts in each encoding. The filler bytes are all above 0x7F, so no needle
    /// can occur in them by chance.
    ///
    /// No built DLL at the build's output path is a SKIP line, never a PASS:
    /// the harness also runs where nothing was built.</summary>
    internal static class BuiltDllScan
    {
        /// <summary>The build step's output (plugin/CompetitiveRounds.csproj,
        /// -c Release, netstandard2.1), relative to the tree root.</summary>
        internal const string BuiltDllRelative = "plugin/bin/Release/netstandard2.1/CompetitiveRounds.dll";

        internal const string BuiltCase = "built DLL: the standalone marker in UTF-16LE, no other variant's marker, no path text";

        private const string Marker = "SCR_BUILD_VARIANT=STANDALONE";
        private static readonly string[] OtherMarkers = { "SCR_BUILD_VARIANT=THUNDERSTORE", "SCR_BUILD_VARIANT=G3" };

        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        internal sealed class Needle
        {
            internal readonly string Name;
            internal readonly string Text;
            internal Needle(string name, string text) { Name = name; Text = text; }
        }

        internal sealed class ScanResult
        {
            internal int MarkerOffset = -1;
            internal readonly List<string> Hits = new List<string>();
            internal bool Clean { get { return MarkerOffset >= 0 && Hits.Count == 0; } }

            internal string Describe()
            {
                string m = MarkerOffset < 0 ? "marker absent"
                    : "marker utf16le at " + MarkerOffset + (MarkerOffset % 2 == 1 ? " (odd)" : " (even)");
                return m + "; hits " + (Hits.Count == 0 ? "none" : string.Join(", ", Hits.ToArray()));
            }
        }

        private static byte Fold(byte b) { return b >= (byte)'A' && b <= (byte)'Z' ? (byte)(b + 32) : b; }

        internal static int IndexOf(byte[] hay, byte[] needle, bool ignoreAsciiCase)
        {
            if (needle.Length == 0 || needle.Length > hay.Length) return -1;
            for (int i = 0; i <= hay.Length - needle.Length; i++)
            {
                int j = 0;
                if (ignoreAsciiCase)
                    while (j < needle.Length && Fold(hay[i + j]) == Fold(needle[j])) j++;
                else
                    while (j < needle.Length && hay[i + j] == needle[j]) j++;
                if (j == needle.Length) return i;
            }
            return -1;
        }

        /// <summary>The one scan used for the planted arrays and the built DLL.</summary>
        internal static ScanResult Scan(byte[] bytes, IList<Needle> pathNeedles)
        {
            var r = new ScanResult();
            r.MarkerOffset = IndexOf(bytes, Encoding.Unicode.GetBytes(Marker), false);
            foreach (string other in OtherMarkers)
            {
                int u16 = IndexOf(bytes, Encoding.Unicode.GetBytes(other), false);
                int u8 = IndexOf(bytes, Encoding.UTF8.GetBytes(other), false);
                if (u16 >= 0) r.Hits.Add(other + " utf16le@" + u16);
                if (u8 >= 0) r.Hits.Add(other + " utf8@" + u8);
            }
            foreach (Needle n in pathNeedles)
            {
                int u16 = IndexOf(bytes, Encoding.Unicode.GetBytes(n.Text), true);
                int u8 = IndexOf(bytes, Encoding.UTF8.GetBytes(n.Text), true);
                if (u16 >= 0) r.Hits.Add(n.Name + " utf16le@" + u16);
                if (u8 >= 0) r.Hits.Add(n.Name + " utf8@" + u8);
            }
            return r;
        }

        /// <summary>The directory above the harness that holds the mod project,
        /// or null.</summary>
        internal static string FindRoot()
        {
            foreach (string start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
            {
                DirectoryInfo d = string.IsNullOrEmpty(start) ? null : new DirectoryInfo(start);
                while (d != null)
                {
                    if (File.Exists(Path.Combine(d.FullName, "plugin", "CompetitiveRounds.csproj")))
                        return d.FullName.TrimEnd('/', '\\');
                    d = d.Parent;
                }
            }
            return null;
        }

        internal static string Home()
        {
            string h = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (string.IsNullOrEmpty(h)) h = Environment.GetEnvironmentVariable("HOME");
            return string.IsNullOrEmpty(h) ? null : h.TrimEnd('/', '\\');
        }

        private static void AddSpellings(List<Needle> list, string name, string text)
        {
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string t in new[] { text, text.Replace('\\', '/'), text.Replace('/', '\\') })
                if (seen.Add(t)) list.Add(new Needle(name, t));
        }

        /// <summary>The path needles; a run-time text shorter than four
        /// characters (say a home of "/") cannot be probed and is left out, and
        /// the planted case for it then fails.</summary>
        internal static List<Needle> PathNeedles(string root, string home)
        {
            var list = new List<Needle>
            {
                new Needle("windows home prefix", "C:" + "\\" + "Users"),
                new Needle("windows home prefix", "C:" + "/" + "Users"),
            };
            if (root != null && root.Length >= 4) AddSpellings(list, "tree root", root);
            if (home != null && home.Length >= 4) AddSpellings(list, "home folder", home);
            return list;
        }

        private static byte[] Filler(int length)
        {
            var b = new byte[length];
            for (int i = 0; i < length; i++) b[i] = (byte)(0x80 | ((i * 37 + 11) & 0x7F));
            return b;
        }

        private static void Plant(byte[] into, int offset, byte[] what)
        {
            Buffer.BlockCopy(what, 0, into, offset, what.Length);
        }

        private static byte[] Planted(params object[] offsetAndBytes)
        {
            int need = 4096;
            for (int i = 0; i < offsetAndBytes.Length; i += 2)
                need = Math.Max(need, (int)offsetAndBytes[i] + ((byte[])offsetAndBytes[i + 1]).Length + 64);
            byte[] b = Filler(need);
            for (int i = 0; i < offsetAndBytes.Length; i += 2)
                Plant(b, (int)offsetAndBytes[i], (byte[])offsetAndBytes[i + 1]);
            return b;
        }

        private static byte[] U16(string s) { return Encoding.Unicode.GetBytes(s); }
        private static byte[] U8(string s) { return Encoding.UTF8.GetBytes(s); }

        private static bool HitNamed(ScanResult s, string prefix)
        {
            foreach (string h in s.Hits) if (h.StartsWith(prefix, StringComparison.Ordinal)) return true;
            return false;
        }

        private static string FirstText(List<Needle> needles, string name)
        {
            foreach (Needle n in needles) if (n.Name == name) return n.Text;
            return null;
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }

        private static void PlantedPathCase(SelfTestResult r, string caseName, List<Needle> needles, string name)
        {
            string text = FirstText(needles, name);
            if (text == null)
            {
                Check(r, caseName, false, "no " + name + " needle: the run-time text is missing or under four characters");
                return;
            }
            var a = Scan(Planted(1001, U16(Marker), 3001, U8(text)), needles);
            var b = Scan(Planted(1001, U16(Marker), 3001, U16(text)), needles);
            Check(r, caseName,
                !a.Clean && HitNamed(a, name + " utf8@3001") && !b.Clean && HitNamed(b, name + " utf16le@3001"),
                "utf8: " + a.Describe() + " | utf16le: " + b.Describe());
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            string root = FindRoot();
            string home = Home();
            List<Needle> needles = PathNeedles(root, home);

            // 1-2. The marker is found at an odd and at an even offset, and the
            //      bytes around it are clean (the scanner does not answer "found"
            //      to everything).
            var odd = Scan(Planted(1001, U16(Marker)), needles);
            Check(r, "planted: the marker in UTF-16LE at an odd offset is found there and the bytes are clean",
                odd.Clean && odd.MarkerOffset == 1001, odd.Describe());
            var even = Scan(Planted(2000, U16(Marker)), needles);
            Check(r, "planted: the marker in UTF-16LE at an even offset is found there and the bytes are clean",
                even.Clean && even.MarkerOffset == 2000, even.Describe());

            // 3-4. Controls: the marker in UTF-8 only is not the marker; filler
            //      without any marker is refused.
            var u8only = Scan(Planted(1001, U8(Marker)), needles);
            Check(r, "planted control: the marker in UTF-8 only is not the marker, the scan refuses",
                !u8only.Clean && u8only.MarkerOffset < 0 && u8only.Hits.Count == 0, u8only.Describe());
            var none = Scan(Planted(), needles);
            Check(r, "planted control: clean bytes with no marker are refused",
                !none.Clean && none.MarkerOffset < 0 && none.Hits.Count == 0, none.Describe());

            // 5. The other variant's marker beside the standalone one, odd offset.
            var ts = Scan(Planted(1001, U16(Marker), 1501, U16(OtherMarkers[0])), needles);
            Check(r, "planted: the Thunderstore marker beside the standalone one is refused, UTF-16LE at an odd offset",
                !ts.Clean && ts.MarkerOffset == 1001 && HitNamed(ts, OtherMarkers[0] + " utf16le@1501"), ts.Describe());

            // 6-7. The Windows home prefix, each encoding, either spelling, any case.
            var w8 = Scan(Planted(1001, U16(Marker), 3001, U8("C:" + "\\" + "Users" + "\\" + "someone")), needles);
            Check(r, "planted: the Windows home prefix in UTF-8 is refused",
                !w8.Clean && HitNamed(w8, "windows home prefix utf8@3001"), w8.Describe());
            var w16 = Scan(Planted(1001, U16(Marker), 3001, U16("c:" + "/" + "users" + "/" + "someone")), needles);
            Check(r, "planted: the Windows home prefix in UTF-16LE at an odd offset is refused, in either spelling and any case",
                !w16.Clean && HitNamed(w16, "windows home prefix utf16le@3001"), w16.Describe());

            // 8-9. The two run-time texts, each encoding.
            PlantedPathCase(r, "planted: the tree root read at run time is refused in UTF-8 and in UTF-16LE", needles, "tree root");
            PlantedPathCase(r, "planted: the home folder read at run time is refused in UTF-8 and in UTF-16LE", needles, "home folder");

            // 10. The built DLL itself.
            if (root == null)
            {
                r.Report.Append("SKIP | case=").Append(BuiltCase)
                        .Append(" | got=no tree root: no plugin/CompetitiveRounds.csproj above the harness\n");
                return r;
            }
            string path = Path.Combine(root, BuiltDllRelative);
            if (!File.Exists(path))
            {
                r.Report.Append("SKIP | case=").Append(BuiltCase)
                        .Append(" | got=no file at ").Append(BuiltDllRelative).Append('\n');
                return r;
            }
            byte[] dll = File.ReadAllBytes(path);
            string sha;
            using (var h = SHA256.Create()) sha = BitConverter.ToString(h.ComputeHash(dll)).Replace("-", "").ToLowerInvariant();
            var built = Scan(dll, needles);
            int rootN = 0, homeN = 0;
            foreach (Needle n in needles) { if (n.Name == "tree root") rootN++; if (n.Name == "home folder") homeN++; }
            Check(r, BuiltCase, built.Clean,
                "sha256 " + sha + " bytes " + dll.Length + " file " + BuiltDllRelative + "; " + built.Describe()
                + "; probed: windows home prefix 2 spellings, tree root " + rootN + " spellings, home folder "
                + homeN + " spellings, other markers " + OtherMarkers.Length);
            return r;
        }
    }
}
