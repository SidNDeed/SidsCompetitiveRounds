using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Which asset tier a music file belongs to. Independent trees:
    /// music/&lt;revision&gt;/previews/ and music/&lt;revision&gt;/full/, each with its own
    /// installed.json ready marker.</summary>
    internal enum MusicTier { Previews, Full }

    /// <summary>One row of the compiled manifest — the validity authority for
    /// album files already on disk.</summary>
    internal sealed class MusicManifestEntry
    {
        public string Name;
        public MusicTier Tier;
        public long Size;
        public string Sha256;
    }

    /// <summary>
    /// Album files already on disk: a READ-ONLY view of the local cache.
    ///
    /// The custom albums were withdrawn after community feedback; every
    /// purchase refunded in full. The client holds no code that fetches,
    /// unpacks, repairs or deletes album files. What remains is the reader the
    /// broadcast account uses to play albums whose files are ALREADY in its
    /// plugin folder (setting BroadcastCustomMusic):
    ///   music/&lt;ASSET_REVISION&gt;/previews/  + installed.json
    ///   music/&lt;ASSET_REVISION&gt;/full/      + installed.json
    /// A tier is usable only when its marker and its exact file set match the
    /// compiled manifest (ValidateTierTree). A missing or invalid tier is
    /// simply absent: the engine keeps the game's own soundtrack, and nothing
    /// is requested from anywhere. The folder is reached only through Root(),
    /// which answers null unless the broadcast condition (the broadcast
    /// identity with BroadcastCustomMusic on) holds at that moment; it is
    /// resolved on the condition's rising edge and forgotten on its fall.
    /// Nothing under it is written, moved or deleted by the client.
    ///
    /// Threading: Initialize/TierReady/PathFor are MAIN-THREAD only (TierReady
    /// reads Time.realtimeSinceStartup).
    /// </summary>
    internal static class MusicAssets
    {
        /// <summary>The cache folder's name under music/ and the revision the
        /// ready markers must carry. Nothing is fetched by it.</summary>
        internal const string ASSET_REVISION = "ar3";

        private const string MARKER_FILE = "installed.json";
        private const float READY_TTL_SECONDS = 5f;    // TierReady revalidation throttle

        // ── Compiled manifest — every album file (full, previews, covers) ──

        internal static readonly MusicManifestEntry[] Manifest = BuildManifest();

        private static MusicManifestEntry[] BuildManifest()
        {
            // Track rows derive from MusicCatalog so the two compiled tables can
            // never drift.
            var list = new List<MusicManifestEntry>();
            foreach (var album in MusicCatalog.Albums)
            {
                foreach (var tr in album.Tracks)
                {
                    list.Add(new MusicManifestEntry { Name = tr.OggFile, Tier = MusicTier.Full, Size = tr.OggSize, Sha256 = tr.OggSha256 });
                    list.Add(new MusicManifestEntry { Name = tr.PreviewFile, Tier = MusicTier.Previews, Size = tr.PreviewSize, Sha256 = tr.PreviewSha256 });
                }
            }
            // Cover art is per-album but MusicAlbumDef carries no size/hash for
            // it, so its rows are listed here.
            list.Add(new MusicManifestEntry
            {
                Name = "music_album_another_round.png",
                Tier = MusicTier.Previews,
                Size = 132956L,
                Sha256 = "6a6813b96a5fadf60621f912724f53a7fa68fe70c62e33c40cb23f94fda17a9b",
            });
            list.Add(new MusicManifestEntry
            {
                Name = "music_album_clavar_la_bala.png",
                Tier = MusicTier.Previews,
                Size = 110316L,
                Sha256 = "2eedb255ea96b2979094d3b81d2bef0a014ddde9a0d27ece21094b6179fe03c9",
            });
            return list.ToArray();
        }

        // ── Per-tier readiness cache ──

        private sealed class TierRuntime
        {
            public MusicTier Tier;
            public bool ReadyCache;
            public bool ReadyCacheValid;
            public float ReadyCheckedAt;
        }

        private static readonly TierRuntime _previews = new TierRuntime { Tier = MusicTier.Previews };
        private static readonly TierRuntime _full = new TierRuntime { Tier = MusicTier.Full };
        private static TierRuntime St(MusicTier t) => t == MusicTier.Previews ? _previews : _full;

        private static bool _initialized;
        private static string _musicRoot;   // <dllDir>/music; null = not resolved (named only here, in Root, Initialize and ClearRoot)

        /// <summary>THE way to the album folder: the resolved root while the
        /// broadcast condition (MusicEngine.BroadcastPredicate, its only
        /// statement) holds NOW, else null. Every member that reads under the
        /// root takes it from here, so no reader reaches the disk off the
        /// condition, whatever the caller. Cost: one BroadcastPredicate call
        /// (a latched bool, a null check and a config field read on the
        /// broadcast seat) and a field read; no allocation.</summary>
        private static string Root() => MusicEngine.BroadcastPredicate() ? _musicRoot : null;

        private static string TierDirName(MusicTier t) => t == MusicTier.Previews ? "previews" : "full";

        /// <summary>The tier's folder under the root, or null off the
        /// broadcast condition.</summary>
        private static string TierDir(MusicTier t)
        {
            string root = Root();
            return root == null ? null : Path.Combine(root, ASSET_REVISION, TierDirName(t));
        }

        // ── Startup ──

        /// <summary>Called ONLY from MusicEngine.TickBroadcastEdges on the rising
        /// edge of the broadcast predicate (the broadcast identity with
        /// BroadcastCustomMusic on). Resolves the cache folder beside the DLL
        /// (standalone BepInEx and Thunderstore profiles place the plugin dir
        /// differently — never a hardcoded game path). Touches no file. Until
        /// it runs the root is null; and off the predicate Root() answers null
        /// even after it ran, so TierReady/PathFor return false/null without
        /// reading the disk.</summary>
        internal static void Initialize()
        {
            if (_initialized) return;
            _initialized = true;
            try
            {
                string dllDir = Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location);
                _musicRoot = Path.Combine(dllDir, "music");
            }
            catch (Exception ex)
            {
                Plugin.Log?.LogWarning($"[MUSIC] plugin dir resolve failed: {ex.Message} - album files unavailable this session");
                _musicRoot = null;
            }
        }

        /// <summary>Called ONLY from MusicEngine.TickBroadcastEdges on the
        /// predicate's falling edge: forgets the root and every readiness
        /// answer cached from it, so the state after the fall is the state of
        /// a seat where the predicate never held, and the next rising edge
        /// resolves the folder again. Touches no file.</summary>
        internal static void ClearRoot()
        {
            _musicRoot = null;
            _initialized = false;
            _previews.ReadyCache = false; _previews.ReadyCacheValid = false; _previews.ReadyCheckedAt = 0f;
            _full.ReadyCache = false; _full.ReadyCacheValid = false; _full.ReadyCheckedAt = 0f;
        }

        // ── Readiness / lookup ──

        /// <summary>Cheap readiness check (marker content + per-file sizes).
        /// Result cached for READY_TTL_SECONDS so per-frame queries stay off
        /// the disk. Main-thread only.</summary>
        internal static bool TierReady(MusicTier t)
        {
            if (Root() == null) return false;
            var s = St(t);
            float now = Time.realtimeSinceStartup;
            if (s.ReadyCacheValid && now - s.ReadyCheckedAt < READY_TTL_SECONDS) return s.ReadyCache;
            bool ok = ValidateTierTree(t);
            s.ReadyCache = ok;
            s.ReadyCheckedAt = now;
            s.ReadyCacheValid = true;
            return ok;
        }

        /// <summary>Absolute path of a manifest file inside its tier tree, or
        /// null when the name is unknown or its tier is not valid on disk.</summary>
        internal static string PathFor(string fileName)
        {
            if (string.IsNullOrEmpty(fileName) || Root() == null) return null;
            for (int i = 0; i < Manifest.Length; i++)
            {
                var e = Manifest[i];
                if (!string.Equals(e.Name, fileName, StringComparison.Ordinal)) continue;
                if (!TierReady(e.Tier)) return null;
                string dir = TierDir(e.Tier);
                return dir == null ? null : Path.Combine(dir, fileName);
            }
            return null;
        }

        // ── Manifest reader ──

        /// <summary>Marker CONTENT validation, not just presence: revision +
        /// tier + the exact per-file name/size/sha set must equal the COMPILED
        /// manifest, every file must exist with the exact byte length, and the
        /// directory's ACTUAL entries must be exactly those files + the marker
        /// (extras, subdirectories, and reparse points reject). A marker from
        /// a different manifest generation therefore never validates. No
        /// hashing here. Main thread (Root() reads the broadcast predicate).</summary>
        private static bool ValidateTierTree(MusicTier t)
        {
            try
            {
                string dir = TierDir(t);
                if (string.IsNullOrEmpty(dir) || !Directory.Exists(dir)) return false;
                string markerPath = Path.Combine(dir, MARKER_FILE);
                if (!File.Exists(markerPath)) return false;
                if (!TreeEntriesExact(dir, t)) return false;
                string json;
                try { json = File.ReadAllText(markerPath); }
                catch { return false; }
                if (!TryParseMarker(json, out string rev, out string tier, out var files)) return false;
                if (!string.Equals(rev, ASSET_REVISION, StringComparison.Ordinal)) return false;
                if (!string.Equals(tier, TierDirName(t), StringComparison.Ordinal)) return false;
                int expectedCount = 0;
                for (int i = 0; i < Manifest.Length; i++)
                {
                    var e = Manifest[i];
                    if (e.Tier != t) continue;
                    expectedCount++;
                    if (!files.TryGetValue(e.Name, out var m)) return false;
                    if (m.size != e.Size) return false;
                    if (!string.Equals(m.sha, e.Sha256, StringComparison.OrdinalIgnoreCase)) return false;
                    var fi = new FileInfo(Path.Combine(dir, e.Name));
                    if (!fi.Exists || fi.Length != e.Size) return false;
                }
                if (files.Count != expectedCount) return false;   // no extras
                return true;
            }
            catch { return false; }
        }

        /// <summary>The exact-tree gate of marker validation: the directory's
        /// ACTUAL entries must be exactly the tier's expected regular files plus
        /// installed.json — any subdirectory, reparse point (symlink/junction),
        /// or extra file rejects, so a marker never attests a tree it does not
        /// fully describe. Throws propagate to the caller's catch-all (fails
        /// closed).</summary>
        private static bool TreeEntriesExact(string dir, MusicTier t)
        {
            if (Root() == null) return false;
            var allowed = new HashSet<string>(StringComparer.Ordinal);
            for (int i = 0; i < Manifest.Length; i++)
                if (Manifest[i].Tier == t) allowed.Add(Manifest[i].Name);
            allowed.Add(MARKER_FILE);
            int seen = 0;
            foreach (var path in Directory.GetFileSystemEntries(dir))
            {
                var attrs = File.GetAttributes(path);
                if ((attrs & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0) return false;
                if (!allowed.Contains(Path.GetFileName(path))) return false;
                seen++;
            }
            // Names within one directory are unique and each counted entry is a
            // distinct allowed regular file, so count equality = set equality.
            return seen == allowed.Count;
        }

        private static bool TryParseMarker(string json, out string revision, out string tier,
            out Dictionary<string, (long size, string sha)> files)
        {
            revision = null;
            tier = null;
            files = null;
            if (string.IsNullOrEmpty(json)) return false;
            revision = ExtractJsonString(json, "revision");
            tier = ExtractJsonString(json, "tier");
            if (revision == null || tier == null) return false;
            int fi = json.IndexOf("\"files\"", StringComparison.Ordinal);
            if (fi < 0) return false;
            int lb = json.IndexOf('[', fi);
            if (lb < 0) return false;
            // Plain depth counting is safe HERE and only here: every string value
            // is a compiled filename or hex digest — no braces/brackets can occur
            // inside them (#156's carve-out for non-user-authored content). A
            // corrupted marker that confuses the scan just fails validation,
            // which is the correct outcome.
            var dict = new Dictionary<string, (long, string)>(StringComparer.Ordinal);
            int depth = 0, objStart = -1;
            for (int i = lb + 1; i < json.Length; i++)
            {
                char c = json[i];
                if (c == '{')
                {
                    if (depth == 0) objStart = i;
                    depth++;
                }
                else if (c == '}')
                {
                    depth--;
                    if (depth == 0 && objStart >= 0)
                    {
                        string obj = json.Substring(objStart, i - objStart + 1);
                        string name = ExtractJsonString(obj, "name");
                        string sha = ExtractJsonString(obj, "sha256");
                        long size = ExtractJsonLong(obj, "size");
                        if (name == null || sha == null || size < 0) return false;
                        if (dict.ContainsKey(name)) return false;   // duplicate row
                        dict[name] = (size, sha);
                        objStart = -1;
                    }
                }
                else if (c == ']' && depth == 0)
                {
                    break;
                }
            }
            files = dict;
            return true;
        }

        private static string ExtractJsonString(string src, string key)
        {
            int k = src.IndexOf("\"" + key + "\"", StringComparison.Ordinal);
            if (k < 0) return null;
            int colon = src.IndexOf(':', k + key.Length + 2);
            if (colon < 0) return null;
            int q1 = src.IndexOf('"', colon + 1);
            if (q1 < 0) return null;
            int q2 = src.IndexOf('"', q1 + 1);
            if (q2 < 0) return null;
            return src.Substring(q1 + 1, q2 - q1 - 1);
        }

        private static long ExtractJsonLong(string src, string key)
        {
            int k = src.IndexOf("\"" + key + "\"", StringComparison.Ordinal);
            if (k < 0) return -1;
            int colon = src.IndexOf(':', k + key.Length + 2);
            if (colon < 0) return -1;
            int i = colon + 1;
            while (i < src.Length && (src[i] == ' ' || src[i] == '\t')) i++;
            long v = 0;
            bool any = false;
            while (i < src.Length && src[i] >= '0' && src[i] <= '9')
            {
                v = v * 10 + (src[i] - '0');
                any = true;
                i++;
            }
            return any ? v : -1;
        }
    }
}
