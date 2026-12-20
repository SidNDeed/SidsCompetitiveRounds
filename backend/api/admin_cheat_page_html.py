"""The cheat detection admin page, served at GET /admin/cheats.

The page is a static shell: inline HTML, CSS and script, no outside resource
of any kind. The document asks its own origin for nothing but the JSON
endpoints: its two icon links are empty data: addresses, so that no browser
asks for an icon file. It holds no detection data. Every number it shows comes
from the JSON endpoints under /api/v1/admin/cheat-page/, each of which answers
only a request proven to have come over https and then requires the header
X-Cheat-Page-Token. The route that serves this string requires no token: it
sends CHEAT_PAGE_HEADERS with it, or a redirect to the configured https
address when the edge says the request came in over plain http
(admin_cheat_page.cheat_page_html).

Session token: the bot's /cheatpage link carries it in the URL fragment
(``#t=<token>``). The script copies it into sessionStorage (per tab, never sent
by the browser on its own), removes the fragment from the address bar, and
puts it on every API call as X-Cheat-Page-Token. With no token, or on any 401,
the page shows LOGIN_TEXT and makes no further call; a 401 on any request
clears the view to that sentence. Before its first request the script tests
location.protocol: at an address that is not https it keeps no token, sends
no request and shows one sentence (HTTPS_TEXT in the script). On a 400 whose
detail is cheat_page_https it shows the same sentence in place of everything
else and makes no further call.

Every value from the server is placed with textContent (or a text node); the
script never assigns markup built from data and registers handlers only with
addEventListener.

The served string, CHEAT_PAGE_HTML, holds no demo of any kind: no made-up
data, no demo branch, no fixture decoder, no badge. Importing this module
builds no demo data either. demo_page_html(), which no route calls, returns
the served page with one block of demo-only script put in front of the page's
own code: it embeds demo_data(), answers the page's fetch calls from it, gives
the page a stand-in session, and shows a DEMO badge. Opened with ``#demo`` that
document renders the made-up month and asks the network for nothing; the
picture tools and the tests use it. demo_data() is made up, in the shapes of the
page API: players
"Player A" to "Player N", invented ids, invented check ids ("rdemo01" ...) and
invented numbers. Where the API carries a check's condition, the demo writes
"[made-up level]" in place of any level.
"""

# Aliased: the route fingerprint tool folds every import line that binds a name a route reaches into that
# route's row, so a plain `json` here would move every row. Keep each module-level name unique to this module.
import json as _cp_html_json

API_BASE = "/api/v1/admin/cheat-page"
TOKEN_HEADER = "X-Cheat-Page-Token"
LOGIN_TEXT = "Open this page from Discord with /cheatpage."

# The /translate form (main.py, i18n_portal_page), tightened: nothing may be
# loaded from anywhere, the inline script and style are the only code, an image
# may only be inline (the head's two empty data: icons, so that no browser asks
# this origin for an icon file), and the only connection is back to this origin.
# The document's meta copy holds the same directives except frame-ancestors,
# which a meta policy cannot carry.
CHEAT_PAGE_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

CHEAT_PAGE_HEADERS = {
    "Content-Security-Policy": CHEAT_PAGE_CSP,
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}

# ── Demo data ───────────────────────────────────────────────────────────────
#
# Times are written relative to the moment the page opens: "@s-600" becomes the
# ISO time 600 seconds ago and "@day-3" the UTC date three days ago (the script
# resolves both before it renders), so the demo never looks stale.
#
# The demo has the shape of a real month: one check posts to the admin channel,
# 37 are recorded only, 14 are context notes and none is held back; seven checks
# fire (two common, two middle, three rare); one player's client reports a
# plugin outside the allowed list in most of their games. Most findings name the
# player they are about, some say only whose record raised them, some neither.
# Every name, id and number in it is made up.

CHEATS = [
    ("extra_cards", "Extra cards", "More cards than the game handed out."),
    ("card_draw", "Card draw RNG", "Card offers that are luckier than the game's dice allow."),
    ("auto_block", "Auto-block", "Blocks that come faster or more often than a hand can press."),
    ("aimbot", "Aimbot", "Aim that lands on the other player faster or more exactly than a hand can."),
    ("game_speed", "Game speed or timing changes", "A game clock that runs at a different speed."),
    ("extra_shots", "Extra shots", "More bullets than the player's cards allow."),
    ("instant_reload", "Instant reload", "Reloads shorter than the player's cards allow."),
    ("modified_client", "A modified client or mod", "A game or mod file that is not the released one."),
    ("vpn_shared", "VPNs or shared connections", "Accounts that hide or share where they connect from."),
    ("other", "Other checks", "Checks that do not belong to one cheat."),
]

LANES = ["seat", "card", "combat", "identity_clock"]

LEVEL = "[made-up level]"
DEMO_REV = "demo0rules0rev04"
_PLAYERS = "ABCDEFGHIJKLMN"
_PLUGIN_PLAYER = "C"
_PLUGIN_NAME = "demo.plugin.quickhands"
_GAMES = 670

# The checks that fire: (rule_id, cheat, label, lane, grade, about, state, games, sentence, line, measures).
# state: what the stored finding says about whom it concerns: "named" or "unknown", as the live server sends
# (it never sends "source"; the page still handles that word).
# measures: (name, words, unit, low, high).
_FIRING = [
    ("rdemo01", "auto_block", "Blocks too fast", "combat", "recorded", "subject", "named", 160,
     "Measures the time between an incoming shot and the player's block.", "raised for review",
     [("fast", "blocks faster than a hand", "count", 6, 19), ("med", "median block time", "ms", 70, 110)]),
    ("rdemo02", "modified_client", "The client record", "seat", "recorded", "subject", "named", 80,
     "Lists the plugins a player's game reported that are not on the allowed list.",
     "plugin outside the allowed list: {plug_names}",
     [("plug_names", "plugins outside the allowed list", None, _PLUGIN_NAME, _PLUGIN_NAME)]),
    ("rdemo03", "card_draw", "Rare cards too often", "card", "recorded", "subject", "named", 70,
     "Compares how often rare cards were offered with how often the game offers them.", "raised for review",
     [("rare", "rare cards in the offers", "percent", 21, 38), ("offers", "cards offered", "count", 18, 40)]),
    ("rdemo04", "game_speed", "Game clock runs fast", "identity_clock", "recorded", None, "unknown", 55,
     "Compares how fast the game clock ran with real time during the game.", "raised for review",
     [("ratio", "game clock against real time", "ratio", 1.12, 1.31)]),
    ("rdemo05", "modified_client", "The client record", "seat", "posts", "subject", "named", 1,
     "Compares the mod file's fingerprint with the released file's fingerprint.",
     "mod fingerprint differs from release {ver}", [("ver", "release compared with", None, "1.0.0", "1.0.0")]),
    ("rdemo06", "aimbot", "Snap turns before hits", "combat", "recorded", None, "unknown", 2,
     "Looks at how sharply the aim turned in the moment before a hit.", "raised for review",
     [("snaps", "sharp turns before a hit", "count", 3, 8)]),
    ("rdemo07", "extra_shots", "More bullets than the cards allow", "combat", "recorded", "opponent", "named", 4,
     "Counts the bullets the other player fired per shot and compares them with what their cards allow.",
     "{bullets} bullets per shot, cards allow {allowed}",
     [("bullets", "bullets per shot", "count", 5, 7), ("allowed", "allowed by the cards", "count", 3, 4)]),
]

# The checks that stay quiet in the demo month: (cheat, label, grade). 31 recorded, 14 context notes.
_QUIET = [
    ("extra_cards", "More picks than rounds lost", "recorded"), ("extra_cards", "Picks after the pick window", "recorded"),
    ("extra_cards", "One card picked twice in a round", "recorded"),
    ("card_draw", "Offer order repeats", "recorded"), ("card_draw", "More rerolls than allowed", "recorded"),
    ("card_draw", "Rare cards on the first pick", "recorded"),
    ("auto_block", "Block rate against own history", "recorded"), ("auto_block", "Blocks with no input", "recorded"),
    ("auto_block", "Blocks during a reload", "recorded"),
    ("aimbot", "Hit rate against own history", "recorded"), ("aimbot", "Reaction to sight", "recorded"),
    ("aimbot", "Hits through cover", "recorded"), ("aimbot", "Aim steadier than a hand", "recorded"),
    ("game_speed", "Game clock runs slow", "recorded"), ("game_speed", "Frame times too even", "recorded"),
    ("game_speed", "Round timer drift", "recorded"),
    ("extra_shots", "Shots faster than the fire rate", "recorded"), ("extra_shots", "More ammo than the cards hold", "recorded"),
    ("instant_reload", "Reload shorter than the cards allow", "recorded"), ("instant_reload", "Reload while firing", "recorded"),
    ("modified_client", "Game file differs from the release", "recorded"),
    ("modified_client", "Plugin list changed during the game", "recorded"),
    ("vpn_shared", "Two accounts, one connection", "recorded"), ("vpn_shared", "Connection region jumps", "recorded"),
    ("vpn_shared", "Known relay address", "recorded"),
    ("other", "Evidence missing for a whole game", "recorded"), ("other", "The two records disagree", "recorded"),
    ("other", "Client clock behind the server", "recorded"), ("other", "Record sent late", "recorded"),
    ("other", "Record cut short", "recorded"), ("other", "Round count mismatch", "recorded"),
    ("extra_cards", "Card not in the offer", "context"), ("extra_cards", "Pick timing", "context"),
    ("card_draw", "Offer seed", "context"), ("auto_block", "Block streak", "context"),
    ("auto_block", "Gap between inputs", "context"), ("aimbot", "Aim smoothing", "context"),
    ("aimbot", "Target switches", "context"), ("game_speed", "Clock samples", "context"),
    ("extra_shots", "Fire rate samples", "context"), ("instant_reload", "Reload samples", "context"),
    ("modified_client", "Plugin names sent in clear", "context"), ("vpn_shared", "Connection samples", "context"),
    ("other", "Record size", "context"), ("other", "Mod version", "context"),
]
_FIRED = {c[0]: c[7] for c in _FIRING}
# The optional `title` (ORDER-3 K8): a check's own sentence, placeholders as an ellipsis. Two of these checks
# share the label "The client record", as live checks do; the other demo checks carry no title.
_TITLES = {
    "rdemo02": "The client reported a plugin that is not on the allowed list: \u2026",
    "rdemo05": "The mod file's fingerprint differs from the released file's fingerprint for release \u2026",
    "rdemo07": "The other player fired \u2026 bullets in one shot while the cards they held allow at most \u2026 "
               "bullets per shot, in at least one round of the game",
}
_CP_HTML_HELD = 0  # as the live server today: no check is held back, so the held line does not show
_NOTES = ["Note: 2 picks inside one second (Pick timing).", "Note: 41 clock samples (Clock samples).",
          "Note: a block streak of 9 (Block streak)."]


def _lcg(seed):
    state = [seed & 0x7FFFFFFF]

    def nxt(n):
        state[0] = (state[0] * 1103515245 + 12345) & 0x7FFFFFFF
        return state[0] % n

    return nxt


def _demo_value(lo, hi, nxt):
    if isinstance(lo, str):
        return lo
    if isinstance(lo, float):
        return round(lo + (hi - lo) * nxt(1000) / 1000.0, 2)
    return lo + nxt(hi - lo + 1)


def _cp_html_uuid(n):
    return "00000000-0000-4000-8000-%012d" % n


def _role(f, sid):
    for q in f["players"]:
        if q["steam_id"] == sid:
            return q["role"]
    return None


def _in_game(f, sid):
    return any(q["steam_id"] == sid for q in f["players"])


def _build_demo():
    nxt = _lcg(20261219)
    players = [{"steam_id": "demo-player-" + c.lower(), "name": "Player " + c} for c in _PLAYERS]
    pc = players[_PLAYERS.index(_PLUGIN_PLAYER)]
    others = [p for p in players if p is not pc]
    cheat_name = {k: n for k, n, _w in CHEATS}

    # Games over 30 days, newest first; the plugin player is in every eighth game and no other.
    span = 30 * 86400 - 7200
    games = []
    for i in range(_GAMES):
        a = pc if i % 8 == 0 else others[nxt(len(others))]
        b = others[nxt(len(others))]
        while b is a:
            b = others[nxt(len(others))]
        s = 1800 + (i * span) // _GAMES + nxt(600)
        won = nxt(2)
        games.append({"match_id": _cp_html_uuid(500 + i), "code": "demo%08d" % (500 + i), "ended_at": "@s-%d" % s,
                      "mode": "ranked_1v1", "series_id": _cp_html_uuid(9000 + i // 2),
                      "rounds": [3, nxt(3)] if won else [nxt(3), 3], "players": [a, b], "s": s})

    raw = []
    for (rid, cheat, label, lane, grade, about, state, count, sentence, line, measures) in _FIRING:
        pool = [g for g in games if pc in g["players"]] if rid == "rdemo02" else games
        chosen = set()
        while len(chosen) < count:
            chosen.add(nxt(len(pool)))
        for gi in sorted(chosen):
            g = pool[gi]
            rec = pc if rid == "rdemo02" else g["players"][nxt(2)]
            other = g["players"][1] if rec is g["players"][0] else g["players"][0]
            roles = {}
            if state == "named":
                roles[(rec if about == "subject" else other)["steam_id"]] = "marked"
                if about == "opponent":
                    roles[rec["steam_id"]] = "witness"
            elif state == "source":
                roles[rec["steam_id"]] = "source"
            plist = [{"steam_id": p["steam_id"], "name": p["name"], "side": "p%d" % (j + 1),
                      "marked": (roles.get(p["steam_id"]) == "marked") if state == "named" else None,
                      "role": roles.get(p["steam_id"])} for j, p in enumerate(g["players"])]
            row, values = [], {}
            for name, words, unit, lo, hi in measures:
                v = _demo_value(lo, hi, nxt)
                values[name] = ("%g" % round(v * 100, 1) + " percent") if unit == "ratio" else str(v)
                row.append({"name": name, "label": words, "value": v, "unit": unit, "compare_to": None})
            rendered = line
            for name, val in values.items():
                rendered = rendered.replace("{" + name + "}", val)
            # The record's player (CONTRACT v3, `recorded_by`): only findings whose stored items say whose
            # record raised them carry it. An "opponent" check's items carry the key `witness`, which the
            # page never shows among the numbers.
            recorded_by = []
            if rid in ("rdemo02", "rdemo03", "rdemo07"):
                side = "p%d" % (g["players"].index(rec) + 1)
                recorded_by = [{"steam_id": rec["steam_id"], "name": rec["name"], "side": side}]
            if rid == "rdemo07":
                row.append({"name": "witness", "label": "witness", "value": int(side[1]) - 1, "unit": None,
                            "compare_to": None})
            at_s = g["s"] - 300 - nxt(200)
            plugin = None
            sent = sentence
            if rid == "rdemo02":
                plugin = {"names": [_PLUGIN_NAME], "shown": [_PLUGIN_NAME], "source": "finding",
                          "by_player": [{"steam_id": pc["steam_id"], "names": [_PLUGIN_NAME],
                                         "shown": [_PLUGIN_NAME]}]}
                sent = "%s's client had a plugin loaded that is not part of the mod: %s." % (pc["name"], _PLUGIN_NAME)
            raw.append((at_s, g, {
                "found_at": "@s-%d" % at_s, "changed_at": "@s-%d" % at_s,
                "scope": "game", "lane": lane, "rules_rev": DEMO_REV,
                "check": dict({"rule_id": rid, "label": label, "effect": "flag", "cheat": cheat,
                               "cheat_name": cheat_name[cheat], "known": True, "grade": grade, "about": about},
                              **({"title": _TITLES[rid]} if rid in _TITLES else {})),
                "about_state": state, "sentence": sent, "rendered": rendered, "numbers": [row],
                "notes": [_NOTES[nxt(len(_NOTES))]] if nxt(6) == 0 else [], "truncated": False,
                "game": {k2: g[k2] for k2 in ("match_id", "code", "ended_at", "mode", "series_id")},
                "players": plist, "plugin": plugin, "recorded_by": recorded_by,
                "flag": ({"id": _cp_html_uuid(70000 + len(raw)), "created_at": "@s-%d" % (at_s - 60), "reviewed_at": None,
                          "reason": "review"} if grade == "posts" else None)}))
    raw.sort(key=lambda t: t[0])  # newest first
    findings, f_s, f_game = [], {}, {}
    for n, (at_s, g, f) in enumerate(raw):
        f = dict(f, id=20000 - n)
        findings.append(f)
        f_s[f["id"]] = at_s
        f_game[f["id"]] = g

    # Overview: exactly 30 UTC days, NEWEST FIRST, counted from the games and findings above.
    days = []
    for d in range(30):
        ended = sum(1 for g in games if g["s"] // 86400 == d)
        found = [f for f in findings if f_s[f["id"]] // 86400 == d]
        jd = {"seat": ended - nxt(2), "card": ended - nxt(2), "combat": ended - nxt(3),
              "identity_clock": ended - nxt(2)}
        # judged_any: games judged in at least one lane (made up: one more than the busiest lane, at most ended).
        days.append({"day": "@day-%d" % d, "games_ended": ended, "judged": jd,
                     "judged_any": max(0, min(ended, max(jd.values()) + 1)),
                     "findings": len(found), "flags_posted": sum(1 for f in found if f["flag"])})
    coverage = {}
    for win, cut in (("7", 7 * 86400), ("30", 30 * 86400)):
        base = sum(1 for g in games if g["s"] < cut)
        lanes = {}
        for lane in LANES:
            one = base - 1 - nxt(4)
            both = one - 2 - nxt(6)
            lanes[lane] = {"one": one, "both": both, "judged": one - nxt(2)}
        coverage[win] = {"games": base, "lanes": lanes,
                         "judged_any": min(base, max(v["judged"] for v in lanes.values()) + 1)}
    n_recorded = sum(1 for c in _FIRING if c[4] == "recorded") + sum(1 for c in _QUIET if c[2] == "recorded")
    n_context = sum(1 for c in _QUIET if c[2] == "context")
    n_posts = sum(1 for c in _FIRING if c[4] == "posts")
    plug_f = [f for f in findings if f["plugin"]]
    plug_games = len({f["game"]["match_id"] for f in plug_f})
    overview = {
        "generated_at": "@s-1",
        "judging": {
            "on": True,
            "summary": "Judging is ON: rule set %s is loaded and all four workers run." % DEMO_REV,
            "rules": {"state": "loaded", "rev": DEMO_REV, "reason": None, "checks": n_posts + n_recorded + n_context,
                      "flags": n_posts + n_recorded, "notes": n_context, "posting": n_posts,
                      "first_finding_at": "@s-%d" % max(f_s.values())},
            "workers": {lane: {"worker": True, "accept": True} for lane in LANES},
            "on_since": "@s-%d" % (86400 * 31),
            "on_since_words": "Since the server last started with this rule set loaded.",
            "held_checks": _CP_HTML_HELD,
            "held_words": ("%d more checks are held back and do not run yet." % _CP_HTML_HELD) if _CP_HTML_HELD else None,
            "last_pass_at": "@s-240",
            "last_pass_by_lane": {lane: "@s-%d" % (240 + 30 * i) for i, lane in enumerate(LANES)},
            "pass_every_minutes": 10},
        "modes": [{"mode": "ranked_1v1", "judged": True, "words": "Judged: every ranked 1v1 game."},
                  {"mode": "casual_1v1", "judged": False, "words": "Recorded, not judged."},
                  {"mode": "ranked_2v2", "judged": False, "words": "Not judged yet."},
                  {"mode": "ffa", "judged": False, "words": "Not judged yet."},
                  {"mode": "1v2", "judged": False, "words": "Not judged yet."}],
        "days": days,
        "coverage": coverage,
        "checks": {"posts": n_posts, "recorded": n_recorded, "context": n_context, "held": _CP_HTML_HELD},
        "plugins": [{"steam_id": pc["steam_id"], "name": pc["name"], "names": [_PLUGIN_NAME], "shown": [_PLUGIN_NAME],
                     "games": plug_games, "first_at": plug_f[-1]["found_at"], "last_at": plug_f[0]["found_at"]}],
        "history": {"findings": 12, "rule_sets": 1,
                    "words": "12 findings from 1 earlier rule set are kept, not shown here."},
    }

    # Cheat list: always the ten entries, in order, "other" last.
    judged_lane = {lane: sum(d["judged"][lane] for d in days) for lane in LANES}
    lane_of = {"extra_cards": "card", "card_draw": "card", "auto_block": "combat", "aimbot": "combat",
               "game_speed": "identity_clock", "extra_shots": "combat", "instant_reload": "combat",
               "modified_client": "seat", "vpn_shared": "identity_clock", "other": "seat"}
    rows_by_cheat = {k: [] for k, _n, _w in CHEATS}
    for (rid, cheat, label, lane, grade, about, state, count, sentence, line, measures) in _FIRING:
        mine = [f for f in findings if f["check"]["rule_id"] == rid]
        daily = [0] * 30
        for f in mine:
            daily[29 - min(29, f_s[f["id"]] // 86400)] += 1
        marked = {q["steam_id"] for f in mine for q in f["players"] if q["role"] == "marked"}
        rows_by_cheat[cheat].append({
            "rule_id": rid, "label": label, "lane": lane, "scope": "game", "effect": "flag",
            "posts": grade == "posts", "post_since": "@s-%d" % (86400 * 31) if grade == "posts" else None,
            "grade": grade, "about": about, "sentence": sentence, "line": line,
            "condition": " and ".join("%s %s %s" % (m[1], "<" if i % 2 else ">", LEVEL) for i, m in enumerate(measures[:2])),
            "measures": [{"name": m[0], "words": m[1], "unit": m[2]} for m in measures],
            "games_judged": judged_lane[lane], "games_judged_this_rule_set": judged_lane[lane],
            "times_fired": len(mine), "games_fired": len({f["game"]["match_id"] for f in mine}),
            "rate_pct": round(100.0 * len(mine) / judged_lane[lane], 2),
            "players_in_games": len({q["steam_id"] for f in mine for q in f["players"]}),
            "players_marked": len(marked) if state == "named" else None,
            "last_fired": mine[0]["found_at"], "little_data": False, "counted": True, "counted_words": None,
            "daily": daily})
        if rid in _TITLES:
            rows_by_cheat[cheat][-1]["title"] = _TITLES[rid]
    for n, (cheat, label, grade) in enumerate(_QUIET):
        note = grade == "context"
        lane = lane_of[cheat]
        rows_by_cheat[cheat].append({
            "rule_id": "rdemo%02d" % (len(_FIRING) + 1 + n), "label": label, "lane": lane, "scope": "game",
            "effect": "note" if note else "flag", "posts": False, "post_since": None, "grade": grade, "about": None,
            "sentence": "Made-up check: looks at " + label[0].lower() + label[1:] + ".", "line": "raised for review",
            "condition": label.lower() + " > " + LEVEL,
            "measures": [{"name": "value", "words": label.lower(), "unit": "count"}],
            "games_judged": None if note else judged_lane[lane],
            "games_judged_this_rule_set": None if note else judged_lane[lane],
            "times_fired": None if note else 0, "games_fired": None if note else 0,
            "rate_pct": None if note else 0.0, "players_in_games": None if note else 0, "players_marked": None,
            "last_fired": None, "little_data": False, "counted": not note,
            "counted_words": "A note is kept only as text inside another check's finding, so it has no count of its own."
            if note else None,
            "daily": None if note else [0] * 30})
    cheat_rows = []
    for order_no, (key, name, words) in enumerate(CHEATS, 1):
        rows = rows_by_cheat[key]
        cheat_rows.append({"key": key, "name": name, "order": order_no, "words": words,
                           "games_fired": sum(r["games_fired"] or 0 for r in rows),
                           "findings": sum(r["times_fired"] or 0 for r in rows), "checks": rows})
    cheats = {"generated_at": "@s-1", "days": 30, "rules_rev": DEMO_REV, "rules_state": "loaded",
              "games_judged": judged_lane, "games_ended": len(games), "cheats": cheat_rows, "retired": []}

    # One game each (the games with a finding): a column per player, and the findings that name no player.
    by_game = {}
    for f in findings:
        by_game.setdefault(f["game"]["match_id"], []).append(f)
    game_views = {}
    for g in games:
        here = by_game.get(g["match_id"])
        if not here:
            continue
        cols = []
        for j, p in enumerate(g["players"]):
            lanes = {}
            for lane in LANES:
                rec = nxt(12) != 0
                lanes[lane] = {"record": rec, "received_at": ("@s-%d" % (g["s"] - 20)) if rec else None,
                               "mod_version": "1.0.0" if rec else None, "conflict": rec and nxt(25) == 0}
            cols.append({"player": {"steam_id": p["steam_id"], "name": p["name"], "side": "p%d" % (j + 1)},
                         "findings": [f["id"] for f in here if _role(f, p["steam_id"]) == "marked"],
                         "witnessed": [f["id"] for f in here if _role(f, p["steam_id"]) == "witness"],
                         "lanes": lanes})
        game_views[g["match_id"]] = {
            "generated_at": "@s-1",
            "game": {k2: g[k2] for k2 in ("match_id", "code", "ended_at", "mode", "series_id", "rounds")},
            "columns": cols, "both": [f["id"] for f in here if f["about_state"] != "named"],
            "judged": {lane: {"rev": DEMO_REV, "finalized_at": "@s-%d" % (g["s"] - 60),
                              "processed_at": "@s-%d" % (g["s"] - 400)} for lane in LANES},
            "flags": [f["flag"] for f in here if f["flag"]],
        }

    # Players ranked, and one player each. Three counts of games apart: a finding about the player,
    # a finding raised from the player's record that does not say whom it is about, a finding that
    # names nobody.
    ranked, player_views = [], {}
    for p in players:
        sid = p["steam_id"]
        named = [f for f in findings if _role(f, sid) == "marked"]
        source = [f for f in findings if _role(f, sid) == "source"]
        unnamed = [f for f in findings if _in_game(f, sid) and f["about_state"] != "named" and _role(f, sid) != "source"]
        g_named = len({f["game"]["match_id"] for f in named})
        g_source = len({f["game"]["match_id"] for f in source})
        g_unnamed = len({f["game"]["match_id"] for f in unnamed})
        played = sum(1 for g in games if p in g["players"])
        by_count, by_rows = {}, []
        # As the live answer counts them (_counts_for, build_players): the findings and games of a cheat are
        # those of all three classes, never of the named class alone.
        counted = list({f["id"]: f for f in named + source + unnamed}.values())
        for key, name, _w in CHEATS:
            fs = [f for f in named if f["check"]["cheat"] == key]
            fa = [f for f in counted if f["check"]["cheat"] == key]
            gs = len({f["game"]["match_id"] for f in fa})
            # The three counts of the live answer, each game once under its strongest class.
            gn = {f["game"]["match_id"] for f in fs}
            gso = {f["game"]["match_id"] for f in source if f["check"]["cheat"] == key} - gn
            gun = {f["game"]["match_id"] for f in unnamed if f["check"]["cheat"] == key} - gn - gso
            by_rows.append({"key": key, "name": name, "findings": len(fa), "games": gs, "games_named": len(gn),
                            "games_source": len(gso), "games_unnamed": len(gun)})
            if gs:
                by_count[key] = gs
        # The ranking counts the flags of the findings it counts; the player view lists every flag posted on a
        # game this player took part in (PLAYER_FLAGS_SQL), whomever it is about.
        flags = [{"id": f["flag"]["id"], "match_id": f["game"]["match_id"], "reason": f["flag"]["reason"],
                  "created_at": f["flag"]["created_at"], "reviewed_at": f["flag"]["reviewed_at"]}
                 for f in findings if f["flag"] and _in_game(f, sid)]
        n_flags = len({f["flag"]["id"] for f in counted if f["flag"]})
        # The optional `by_check`: games with a finding about this player, per check, the rarest check
        # (fewest findings in the window) first, at most four.
        by_rule = {}
        for f in named:
            by_rule.setdefault(f["check"]["rule_id"], (f["check"], set()))[1].add(f["game"]["match_id"])
        by_check = [{"rule_id": rid, "label": k["label"], "grade": k["grade"], "games": len(gs)}
                    for rid, (k, gs) in sorted(by_rule.items(), key=lambda kv: (_FIRED[kv[0]], kv[0]))][:4]
        if g_named or g_source or g_unnamed:
            ranked.append({"steam_id": sid, "name": p["name"], "games_played": played, "games_named": g_named,
                           "games_source": g_source, "games_unnamed": g_unnamed, "findings": len(counted),
                           "flags": n_flags, "by_cheat": by_count, "by_check": by_check})
        mine = sorted(named + source + unnamed, key=lambda f: (f["plugin"] is None, -f["id"]))
        plugins = []
        pf = [f for f in named if f["plugin"]]
        if pf:
            plugins.append({"names": [_PLUGIN_NAME], "shown": [_PLUGIN_NAME], "sentence": pf[0]["sentence"],
                            "games": len({f["game"]["match_id"] for f in pf}),
                            "first_day": "@day-%d" % (f_s[pf[-1]["id"]] // 86400),
                            "last_day": "@day-%d" % (f_s[pf[0]["id"]] // 86400),
                            "finding_ids": [f["id"] for f in pf]})
        judged = played - nxt(2)
        player_views[sid] = {"generated_at": "@s-1", "days": 90, "player": {"steam_id": sid, "name": p["name"]},
                             "games_played": played,
                             "games_judged": {"seat": judged, "card": judged - nxt(2), "combat": judged - nxt(3),
                                              "identity_clock": judged},
                             "games_judged_any": judged,
                             "games_named": g_named, "games_source": g_source, "games_unnamed": g_unnamed,
                             "by_cheat": by_rows, "findings": [f["id"] for f in mine[:100]],
                             "findings_capped": len(mine) > 100, "flags": flags, "plugins": plugins}
    ranked.sort(key=lambda r: (-r["games_named"], -r["games_source"], -r["games_unnamed"], r["name"]))
    return {"overview": overview, "cheats": cheats, "findings": findings, "games": game_views,
            "players": {"generated_at": "@s-1", "days": 30, "limit": 50, "players": ranked, "scan_capped": False},
            "player": player_views}


_CP_HTML_DEMO_CACHE = []


def demo_data():
    """The made-up month, built on the first call (never at import; no route calls it)."""
    if not _CP_HTML_DEMO_CACHE:
        _CP_HTML_DEMO_CACHE.append(_build_demo())
    return _CP_HTML_DEMO_CACHE[0]


def _compact(data):
    """The demo data with every repeated value of 24 characters or more (as JSON) written once.

    A repeated value becomes the string "@r:<n>", n its place in "refs"; the script (resolveDemo) puts
    each one back before it renders. The demo month holds hundreds of findings that repeat their check,
    game and players, so this keeps the page small.
    """
    def key(v):
        return _cp_html_json.dumps(v, sort_keys=True, separators=(",", ":"))

    counts = {}

    def count(v):
        if isinstance(v, (dict, list, str)):
            k = key(v)
            if len(k) >= 24:
                counts[k] = counts.get(k, 0) + 1
            if isinstance(v, dict):
                for c in v.values():
                    count(c)
            elif isinstance(v, list):
                for c in v:
                    count(c)

    count(data)
    refs, index = [], {}

    def rep(v):
        if not isinstance(v, (dict, list, str)):
            return v
        k = key(v)
        if counts.get(k, 0) >= 2:
            if k not in index:
                body = inner(v)
                index[k] = len(refs)
                refs.append(body)
            return "@r:%d" % index[k]
        return inner(v)

    def inner(v):
        if isinstance(v, dict):
            return {kk: rep(vv) for kk, vv in v.items()}
        if isinstance(v, list):
            return [rep(x) for x in v]
        return v

    return {"refs": refs, "data": inner(data)}


def _demo_json():
    # "</" may not appear inside an inline script; "<\/" is the same string to JSON.
    return _cp_html_json.dumps(_compact(demo_data()), separators=(",", ":"), sort_keys=True).replace("</", "<\\/")


_PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<link rel="icon" href="data:,">
<link rel="apple-touch-icon" href="data:,">
<title>Cheat detection - SCR admin</title>
<style>
:root{--bg:#111318;--panel:#181b22;--panel2:#1e222b;--line:#2b303c;--text:#e4e7ee;--muted:#959db0;
--accent:#7fb0ff;--flag:#ff7a7a;--flagbg:#3b1d21;--note:#aab3c5;--ok:#63d394;--okbg:#173225;
--warn:#f0c35a;--warnbg:#3a2f14}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--text);
font:14px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1560px;margin:0 auto;padding:0 20px}
header.top{background:var(--panel);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
.brand{display:flex;align-items:baseline;gap:12px;padding-top:12px;flex-wrap:wrap}
h1{font-size:20px;margin:0;font-weight:650;letter-spacing:.2px}
h2{font-size:18px;margin:22px 0 8px;font-weight:650}
h3{font-size:15px;margin:0 0 6px;font-weight:650}
.strip{display:flex;flex-wrap:wrap;gap:4px 18px;align-items:center;padding:10px 0 8px;font-size:14px}
.pill{display:inline-block;border-radius:999px;padding:2px 12px;font-weight:750;font-size:13px;letter-spacing:.4px}
.pill.on{background:var(--okbg);color:var(--ok);border:1px solid #2c6a49}
.pill.off{background:var(--flagbg);color:var(--flag);border:1px solid #6d2c33}
.pill.unk{background:var(--panel2);color:var(--muted);border:1px solid var(--line)}
.tabs{display:flex;gap:2px;overflow-x:auto}
.tab{background:none;border:none;border-bottom:3px solid transparent;color:var(--muted);font:inherit;font-size:15px;
padding:8px 14px;cursor:pointer;white-space:nowrap}
.tab:hover{color:var(--text)}
.tab[aria-selected="true"]{color:var(--text);border-bottom-color:var(--accent);font-weight:650}
main{padding:8px 20px 60px;max-width:1560px;margin:0 auto;outline:none}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:3px}
button,select,input{font:inherit;color:var(--text)}
.btn{background:var(--panel2);border:1px solid var(--line);border-radius:5px;padding:5px 12px;cursor:pointer}
.btn:hover{border-color:#47506a}
.btn[disabled]{opacity:.6;cursor:default}
.link{background:none;border:none;padding:0;color:var(--accent);cursor:pointer;text-align:left;text-decoration:underline;
text-decoration-color:#3c5a8a;text-underline-offset:3px}
.link:hover{text-decoration-color:var(--accent)}
select,input[type=text]{background:var(--panel2);border:1px solid var(--line);border-radius:5px;padding:5px 8px}
label.f{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--muted)}
label.chk{display:flex;align-items:center;gap:6px;font-size:14px;color:var(--text);align-self:flex-end;padding-bottom:6px}
.filters{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end;background:var(--panel);border:1px solid var(--line);
border-radius:8px;padding:12px;margin:10px 0 14px}
.muted{color:var(--muted)}
.small{font-size:12px}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px}
.lead{font-size:15px;max-width:980px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:10px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin:10px 0}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px 14px}
.tile .big{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums}
.tile .cap{color:var(--muted);font-size:13px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:10px}
.chart svg{display:block;width:100%;height:70px}
.bar{fill:#4f7fcf}.bar.f{fill:#c98a3a}.bar.fl{fill:#d05a5a}.bar.z{fill:#2b303c}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.5px;background:var(--panel)}
tbody tr:hover{background:#171a21}
td.num,th.num{text-align:right}
table.narrow{max-width:760px}
.badge{display:inline-block;border-radius:4px;padding:0 7px;font-size:11px;font-weight:800;letter-spacing:.6px;
vertical-align:1px;margin-right:6px}
.b-posts{background:var(--flagbg);color:var(--flag);border:1px solid #7a2f36}
.b-recorded{background:#1d2738;color:#a9c4ee;border:1px solid #34486a}
.b-context{background:transparent;color:var(--note);border:1px dashed #5b6478}
.chip.witness{color:#a9c4ee;border-color:#34486a}
.chip.source{color:var(--warn);border-color:#6b5520}
.alert{border:2px solid #b2444c;background:#2a1519;border-radius:8px;padding:14px 16px;margin:14px 0}
.alert h2{margin:0 0 6px;color:#ffb3b3}
.grp{background:var(--panel);border:1px solid var(--line);border-radius:8px;margin:12px 0}
.grp>summary{cursor:pointer;padding:12px 16px;list-style-position:inside}
.grp>summary .t{font-weight:650;font-size:15px}
.grp>summary .rid{margin-left:10px}
.recby{margin-bottom:2px}
.chip.bychk{white-space:normal}
.grp>.body{padding:0 8px 8px}
.quiet{padding:10px 16px;border-top:1px solid #23272f}
.quiet li{margin:2px 0}
.chip{display:inline-block;border-radius:4px;padding:0 7px;font-size:12px;border:1px solid var(--line);color:var(--muted);
margin:0 4px 2px 0;white-space:nowrap}
.chip.post{color:var(--warn);border-color:#6b5520}
.chip.posted{color:var(--flag);border-color:#7a2f36;background:var(--flagbg)}
.chip.marked{color:var(--flag);border-color:#7a2f36}
.cheat{background:var(--panel);border:1px solid var(--line);border-radius:8px;margin:12px 0;overflow:hidden}
.cheat>.hd{padding:12px 16px;border-bottom:1px solid var(--line)}
.cheat>.hd .row{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.cheat>.hd .no{color:var(--muted);font-weight:700;min-width:22px}
.check{padding:12px 16px;border-top:1px solid #23272f;display:grid;grid-template-columns:minmax(0,1fr) 180px;gap:4px 18px}
.check.posts{border-left:3px solid #b2444c}.check.recorded{border-left:3px solid #34486a}.check.context{border-left:3px dashed #5b6478}
.check>*{grid-column:1}
.check .t{font-weight:650;font-size:15px}
.check .spark{grid-column:2;grid-row:1/span 5;align-self:center}
.check .spark svg{display:block;width:180px;height:36px}
.warnline{color:var(--warn)}
.okline{color:var(--ok)}
.empty{border:1px dashed var(--line);border-radius:8px;padding:18px;color:var(--muted);margin:10px 0;font-size:15px}
.error{border:1px solid #7a2f36;background:var(--flagbg);color:#ffd2d2;border-radius:8px;padding:14px 16px;margin:10px 0}
.login{border:1px solid #6b5520;background:var(--warnbg);color:#ffe7ad;border-radius:8px;padding:18px;margin:20px 0;font-size:16px}
.loading{color:var(--muted);padding:18px 0}
ul.nums{margin:4px 0 0;padding-left:18px}
ul.nums li{margin:1px 0}
.rendered{font-weight:600}
.col{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:14px 16px;min-width:0}
.col.marked{border-color:#7a2f36}
.lane{border-top:1px solid #23272f;padding:7px 0}
.lane.missing .lt{color:var(--warn)}
.finding{border:1px solid var(--line);border-radius:6px;padding:8px 10px;margin:8px 0;background:var(--panel2)}
.finding.posts{border-left:3px solid #b2444c}.finding.recorded{border-left:3px solid #34486a}.finding.context{border-left:3px dashed #5b6478}
.back{margin:12px 0 4px}
.more{margin:14px 0}
details.days summary{cursor:pointer;color:var(--accent);margin:8px 0}
.guide dt{font-weight:650;margin-top:6px}.guide dd{margin:0 0 4px 0;color:var(--muted)}
footer{max-width:1560px;margin:0 auto;padding:0 20px 30px;color:var(--muted);font-size:12px}
@media (max-width:860px){
 .grid2{grid-template-columns:1fr}
 .check{grid-template-columns:1fr}
 .check .spark{grid-column:1;grid-row:auto}
}
td,.mono,.rendered,.strip span{overflow-wrap:break-word}
@media (min-width:721px){td .mono{white-space:nowrap}}
.tiles{grid-template-columns:repeat(auto-fit,minmax(min(200px,100%),1fr))}
.charts{grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr))}
@media (max-width:720px){
 header.top{position:static}
 td,.mono,.rendered,.strip span{overflow-wrap:anywhere}
 .wrap,main{padding-left:12px;padding-right:12px}
 footer{padding-left:12px;padding-right:12px}
 .tiles{grid-template-columns:1fr 1fr}
 .tile .big{font-size:22px}
 .strip{gap:2px 12px;font-size:13px}
 .filters{gap:8px}
 .filters select,.filters input[type=text]{max-width:100%}
 label.f{flex:1 1 140px}
 h2{font-size:17px}
 .lead{font-size:14px}
 table.resp thead{display:none}
 table.resp tr{display:block;border-bottom:1px solid var(--line);padding:6px 0}
 table.resp td{display:block;border:none;padding:3px 6px}
 table.resp td.num{text-align:left;display:inline-block;width:49%;vertical-align:top}
 table.resp td::before{content:attr(data-label);display:block;font-size:11px;color:var(--muted);text-transform:uppercase}
}
</style></head>
<body>
<header class="top"><div class="wrap">
<div class="brand"><h1>Cheat detection</h1></div>
<div id="strip" class="strip" role="status" aria-live="polite"><span class="pill unk">...</span><span class="muted">Checking whether judging is on.</span></div>
<div id="tabs" class="tabs" role="tablist" aria-label="Sections"></div>
</div></header>
<main id="view" tabindex="-1"></main>
<footer>Times are in your local time; hold the pointer on a time to see it in UTC. This page only reads: it changes nothing.</footer>
<script>
"use strict";
(function(){
const API="/api/v1/admin/cheat-page";
const TOKEN_HEADER="X-Cheat-Page-Token";
const SS_KEY="scr_cheat_page_token";
const LOGIN_TEXT="Open this page from Discord with /cheatpage.";

const NO_LINK_TEXT="Get your link with /cheatpage in Discord.";
// A read answers 400 with this detail when the request did not come over https (the server's check runs before
// the token is looked at). The page then shows HTTPS_TEXT alone and makes no further call.
const HTTPS_DETAIL="cheat_page_https";
const HTTPS_TEXT="This page only works at its https address. Open your link again and check that it starts with https.";

// ── Session and deep links. The fragment is "&"-separated: t=<token>,
// tab=<tab>, game=<match id>, player=<steam id>. The token never travels in a
// query. It is kept in sessionStorage (this tab only, the way /translate keeps
// its token) and is taken out of the address bar at once; the address then
// carries only the view, so it can be copied and reloaded.
function cleanToken(t){return String(t||"").replace(/[^A-Za-z0-9_.~-]/g,"").slice(0,2048);}
function cleanId(v){return String(v||"").replace(/[^A-Za-z0-9_-]/g,"").slice(0,64);}
const NAV_TABS=["overview","cheats","findings","players"];
function parseFrag(h){
  const out={t:"",tab:"",game:"",player:""};
  String(h||"").replace(/^#/,"").split("&").forEach(function(part){
    if(!part)return;
    const i=part.indexOf("=");
    const k=i<0?part:part.slice(0,i);
    let v=i<0?"":part.slice(i+1);
    try{v=decodeURIComponent(v);}catch(e){v="";}
    if(k==="t")out.t=cleanToken(v);
    else if(k==="tab"&&NAV_TABS.indexOf(v)>=0)out.tab=v;
    else if(k==="game")out.game=cleanId(v);
    else if(k==="player")out.player=cleanId(v);
  });
  return out;
}
const FRAG=parseFrag(location.hash);
// The token leaves this tab only over https. On any other protocol the page keeps no token (the fragment's is
// dropped, a stored one is removed), sends no request and shows HTTPS_TEXT alone. All of this is settled before
// the address is touched: a browser that refuses history.replaceState cannot leave a token behind.
const IS_HTTPS=String(location.protocol||"").replace(/:$/,"").toLowerCase()==="https";
let TOKEN="";
if(!IS_HTTPS){try{sessionStorage.removeItem(SS_KEY);}catch(e){}}
else if(FRAG.t){TOKEN=FRAG.t;try{sessionStorage.setItem(SS_KEY,TOKEN);}catch(e){}}
else{try{TOKEN=cleanToken(sessionStorage.getItem(SS_KEY)||"");}catch(e){TOKEN="";}}
function forgetToken(){TOKEN="";try{sessionStorage.removeItem(SS_KEY);}catch(e){}}
let LOGGED_OUT=!TOKEN;
// "none": no token reached this tab at all. "ended": the server refused the one it had.
let OUT_WHY=LOGGED_OUT?"none":"";
// Set from the start when the page is not at an https address, or once a read answered 400 HTTPS_DETAIL; never
// cleared in this page load. api() refuses every request while it is set, before fetch.
let HTTPS_ONLY=!IS_HTTPS;
// Last: the token leaves the address bar. A refusal here changes none of the state above.
if(FRAG.t){try{history.replaceState(null,"",location.pathname+location.search);}catch(e){}}

// ── DOM helpers. Data only ever becomes a text node or an attribute value.
function el(tag,props,kids){
  const n=document.createElement(tag);
  if(props){for(const k of Object.keys(props)){
    const v=props[k];
    if(v===undefined||v===null||v===false)continue;
    if(k.slice(0,2)==="on")continue;
    if(k==="class")n.className=String(v);
    else if(k==="text")n.textContent=String(v);
    else n.setAttribute(k,v===true?"":String(v));
  }}
  return add(n,kids);
}
function add(n,kids){
  if(kids===undefined||kids===null)return n;
  if(!Array.isArray(kids))kids=[kids];
  for(const c of kids){
    if(c===undefined||c===null||c===false||c==="")continue;
    n.appendChild(typeof c==="object"?c:document.createTextNode(String(c)));
  }
  return n;
}
function clear(n){while(n.firstChild)n.removeChild(n.firstChild);}
function on(n,ev,fn){n.addEventListener(ev,fn);return n;}
function button(text,fn,cls,title){return on(el("button",{class:cls||"link",type:"button",text:text,title:title}),"click",fn);}
const SVGNS="http://www.w3.org/2000/svg";
function svg(tag,attrs){const n=document.createElementNS(SVGNS,tag);
  for(const k of Object.keys(attrs||{}))n.setAttribute(k,String(attrs[k]));return n;}
function num(v){if(v===null||v===undefined||v===""||typeof v==="boolean")return null;const n=Number(v);return isFinite(n)?n:null;}
function plural(n,one,many){return fmtInt(n)+" "+(Number(n)===1?one:many);}
function fmtInt(v){const n=num(v);return n===null?"unknown":Math.round(n).toLocaleString("en-US");}
function trimNum(n){
  const a=Math.abs(n);let s=n.toFixed(a>=100?0:(a>=10?1:2));
  if(s.indexOf(".")>=0){s=s.replace(/0+$/,"");if(s.charAt(s.length-1)===".")s=s.slice(0,-1);}
  return s;
}
function pctText(v){const n=num(v);return n===null?"unknown":trimNum(n)+" percent";}
function sum(a){return a.reduce(function(x,y){return x+(num(y)||0);},0);}
function maxOf(o){let m=null;if(o&&typeof o==="object")for(const k of Object.keys(o)){const v=num(o[k]);if(v!==null&&(m===null||v>m))m=v;}return m;}

// ── Times: local time on the page, UTC in the title.
function parseTs(v){
  if(v===null||v===undefined||v==="")return null;
  const d=new Date(typeof v==="number"?(v<1e12?v*1000:v):String(v));
  return isNaN(d.getTime())?null:d;
}
function utcText(d){return d.toISOString().slice(0,16).replace("T"," ")+" UTC";}
function localText(d){return d.toLocaleString("en-GB",{day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit"});}
function agoText(d){
  const s=Math.round((Date.now()-d.getTime())/1000);
  if(s<45)return "just now";
  if(s<5400)return plural(Math.max(1,Math.round(s/60)),"minute","minutes")+" ago";
  if(s<129600)return plural(Math.round(s/3600),"hour","hours")+" ago";
  return plural(Math.round(s/86400),"day","days")+" ago";
}
function timeEl(v,opts){
  opts=opts||{};
  const d=parseTs(v);
  if(!d)return el("span",{class:"muted",text:opts.none||"never"});
  const t=opts.ago==="only"?agoText(d):(localText(d)+(opts.ago?" ("+agoText(d)+")":""));
  return el("time",{datetime:d.toISOString(),title:utcText(d),text:t});
}
function dayLabel(s){const d=parseTs(String(s)+"T12:00:00Z");return d?d.toLocaleDateString("en-GB",{weekday:"short",day:"numeric",month:"short"}):String(s);}

// ── Network. GET only; the token rides in its own header, never in the URL.
function ApiError(status,msg){this.status=status;this.message=msg||"";}
async function api(path,params){
  const q=new URLSearchParams();
  for(const k of Object.keys(params||{})){const v=params[k];
    if(v!==undefined&&v!==null&&v!=="")q.set(k,String(v));}
  if(HTTPS_ONLY)throw new ApiError(400,HTTPS_DETAIL);
  if(!TOKEN){LOGGED_OUT=true;OUT_WHY=OUT_WHY||"none";throw new ApiError(401,"");}
  const qs=q.toString();
  let r;
  try{
    r=await fetch(API+path+(qs?"?"+qs:""),{method:"GET",headers:{[TOKEN_HEADER]:TOKEN},
      credentials:"omit",cache:"no-store",referrerPolicy:"no-referrer"});
  }catch(e){throw new ApiError(0,"");}
  // An ended session on ANY request (a view's read, a later page, "load older") clears the evidence: render()
  // shows the session-ended view alone, whatever the caller's catch does after (its stale() is true from here).
  if(r.status===401){forgetToken();LOGGED_OUT=true;OUT_WHY="ended";render();throw new ApiError(401,"");}
  if(!r.ok){
    let d="";
    try{const j=await r.json();if(j&&typeof j.detail==="string")d=j.detail.slice(0,300);}catch(e){}
    if(r.status===400&&d===HTTPS_DETAIL){HTTPS_ONLY=true;render();throw new ApiError(400,HTTPS_DETAIL);}
    throw new ApiError(r.status,d);
  }
  try{return await r.json();}catch(e){throw new ApiError(-1,"");}
}
const STATUS_WORDS={400:"the server did not accept the request",403:"this account may not see this page",
  404:"the server has no such record",429:"too many requests in a short time; wait a minute and retry",
  500:"the server hit an error",502:"the server is restarting or cannot be reached",
  503:"the server is busy or briefly unavailable; retry in a minute",
  504:"the server took too long to answer"};
// Two 503 answers of the page's own reads, each with its own words.
const SLOW_DETAIL="cheat_page_slow", SLOW_TEXT="This view took too long. Try a shorter time range.";
const AUDIT_DETAIL="audit_unavailable";
function errorText(what,e){
  const s=e&&typeof e.status==="number"?e.status:null;
  if(s===503&&e.message===SLOW_DETAIL)return SLOW_TEXT;
  if(s===503&&e.message===AUDIT_DETAIL)return "Could not load "+what+": the server could not write its audit record, so it showed nothing; retry in a minute.";
  if(s===-2&&e.message===RULES_UNSETTLED)return "Could not load "+what+": the rule set kept changing while the list was loading, so no findings are shown. Retry in a minute.";
  if(s===0)return "Could not load "+what+": the server could not be reached. Check the connection and retry.";
  if(s===-1)return "Could not load "+what+": the server's answer could not be read.";
  const w=STATUS_WORDS[s]||"the server answered with an error";
  return "Could not load "+what+": "+w+" (status "+s+")."+(e&&e.message?" The server said: "+e.message:"");
}
function loginBox(){
  if(OUT_WHY==="ended")return el("div",{class:"login",role:"alert"},[
    el("strong",{text:"Your page session has ended. "}),
    LOGIN_TEXT+" The bot answers you alone with a new link; a link opens this page for 12 hours."]);
  return el("div",{class:"login",role:"alert"},[el("strong",{text:NO_LINK_TEXT})]);
}
function errorBox(what,e,retry){
  if(e&&e.status===401){showLoggedOut();return loginBox();}
  const box=el("div",{class:"error",role:"alert"},[el("div",{text:errorText(what,e)})]);
  if(retry)box.appendChild(el("div",{style:"margin-top:8px"},[button("Retry",retry,"btn")]));
  return box;
}
function loadingBox(what){return el("div",{class:"loading",role:"status",text:"Loading "+what+"..."});}
function emptyBox(text,sub){return el("div",{class:"empty"},[el("div",{text:text}),sub?el("div",{class:"small",style:"margin-top:4px",text:sub}):null]);}

// ── Words.
const CHEAT_NAMES={extra_cards:"Extra cards",card_draw:"Card draw RNG",auto_block:"Auto-block",aimbot:"Aimbot",
  game_speed:"Game speed or timing changes",extra_shots:"Extra shots",instant_reload:"Instant reload",
  modified_client:"A modified client or mod",vpn_shared:"VPNs or shared connections",other:"Other checks"};
const CHEAT_KEYS=Object.keys(CHEAT_NAMES);
function cheatName(k){return CHEAT_NAMES[k]||(k?String(k).replace(/_/g," "):"Other checks");}
const LANE_NAMES={seat:"Seat evidence",card:"Card evidence",combat:"Combat evidence",identity_clock:"Identity and clock evidence"};
const LANE_WORDS={seat:"what each player's client reported about the game",card:"the cards offered, picked and played",
  combat:"shots, blocks, hits and reloads",identity_clock:"who was connected, and how their game clock ran"};
function laneName(k){return LANE_NAMES[k]||String(k||"").replace(/_/g," ");}
// Lanes in one fixed order everywhere, whatever order the server's keys arrive in; unknown lanes after.
const LANE_ORDER=["seat","card","combat","identity_clock"];
function laneKeys(o){const ks=(o&&typeof o==="object")?Object.keys(o):[];
  return LANE_ORDER.filter(function(k){return ks.indexOf(k)>=0;}).concat(ks.filter(function(k){return LANE_ORDER.indexOf(k)<0;}));}
const MODE_WORDS={ranked_1v1:"ranked 1v1",casual_1v1:"casual 1v1",ranked_2v2:"ranked 2v2",ffa:"free-for-all","1v2":"1v2"};
function modeText(m){return MODE_WORDS[m]||String(m||"unknown mode").replace(/_/g," ");}
function isFlag(effect){return String(effect||"").toLowerCase()==="flag";}
// Three grades of check. "posts": stored and posted to the admin channel; "recorded": stored, posted
// nowhere; "context": a note that is never stored on its own. Red is for "posts" alone.
const GRADE_WORDS={posts:"Posts to admins",recorded:"Recorded only",context:"Context note"};
const GRADE_TITLES={posts:"Stored as a finding, and posted to the admin channel and the in-game Flagged Matches list.",
  recorded:"Stored as a finding and posted nowhere: this page is the only place it shows.",
  context:"Adds context to another check's finding. Never stored on its own, so it has no count."};
function gradeOf(k){
  k=k||{};const g=String(k.grade||"").toLowerCase();
  if(GRADE_WORDS[g])return g;
  if(k.effect&&!isFlag(k.effect))return "context";
  if(k.posts===true)return "posts";
  // A finding's check may carry no grade: borrow the cheat list's entry for the same check.
  const r=k.rule_id?rateOf(k.rule_id):null;
  if(r&&r!==k)return gradeOf(r);
  return "recorded";
}
function gradeBadge(g){
  g=GRADE_WORDS[g]?g:"recorded";
  return el("span",{class:"badge b-"+g,title:GRADE_TITLES[g],text:GRADE_WORDS[g]});
}

// ── Numbers with their meaning: "hit rate 54 percent, his own rate elsewhere 31 percent".
// Any JSON shape as text, never a throw: String() throws on an object whose toString is not a function.
function anyText(v){
  if(v===null||v===undefined)return "";
  if(typeof v==="string")return v;
  if(typeof v==="number"||typeof v==="boolean")return String(v);
  try{const s=JSON.stringify(v);return typeof s==="string"?s:"";}catch(e){return "";}
}
function valueText(v,unit){
  if(v===null||v===undefined)return "no value";
  if(typeof v==="boolean")return v?"yes":"no";
  if(typeof v!=="number")return anyText(v)||"a value that cannot be shown";
  if(!isFinite(v))return "a value that cannot be shown";
  const u=anyText(unit);
  switch(u){
    case "percent":return trimNum(v)+" percent";
    case "ratio":return trimNum(v*100)+" percent";
    case "ms":return trimNum(v)+" ms";
    case "seconds":return trimNum(v)+" seconds";
    case "ppm":return trimNum(v)+" per million";
    case "count":return Math.round(v).toLocaleString("en-US");
    default:return trimNum(v)+(u?" "+u:"");
  }
}
function pairLabel(p){return anyText(p.label)||(anyText(p.name)||"value").replace(/_/g," ");}
// "seat" and "witness" say which seat's record raised the item; the page shows that as words beside the
// players and in the "Recorded by" line, never among the numbers.
const HIDDEN_ITEM_KEYS=["seat","witness"];
function pairsLine(pairs){
  // Names are read through anyText: a key made from a stored value never calls its toString.
  const list=Array.isArray(pairs)?pairs.filter(function(p){return p&&typeof p==="object"&&HIDDEN_ITEM_KEYS.indexOf(anyText(p.name))<0;}):[];
  const nm=function(p){return anyText(p.name);};
  const byName={};list.forEach(function(p){if(nm(p))byName["n:"+nm(p)]=p;});
  const used={};const parts=[];
  list.forEach(function(p){
    if(nm(p)&&used["n:"+nm(p)])return;
    let s=pairLabel(p)+" "+valueText(p.value,p.unit);
    const o=anyText(p.compare_to)?byName["n:"+anyText(p.compare_to)]:null;
    if(o&&!used["n:"+nm(o)]){s+=" against "+pairLabel(o)+" "+valueText(o.value,o.unit);used["n:"+nm(o)]=1;}
    if(nm(p))used["n:"+nm(p)]=1;parts.push(s);
  });
  return parts.join(", ");
}
function numbersList(numbers,truncated){
  let rows=Array.isArray(numbers)?numbers:[];
  if(rows.length&&!Array.isArray(rows[0]))rows=[rows];
  const lines=rows.map(pairsLine).filter(function(s){return s;});
  if(!lines.length&&!truncated)return null;
  const ul=el("ul",{class:"nums"},lines.map(function(s,i){return el("li",{text:(lines.length>1?"Row "+(i+1)+": ":"")+s});}));
  if(truncated)add(ul,el("li",{class:"muted",text:"More numbers were stored than the server sends here."}));
  return ul;
}
function notesList(notes){
  const list=Array.isArray(notes)?notes:[];
  if(!list.length)return null;
  return el("ul",{class:"nums"},list.map(function(n){
    const t=(n&&typeof n==="object")?(n.text||n.label||n.rule_id||""):n;
    return el("li",{},[gradeBadge("context"),anyText(t)]);}));
}

// ── Bar strips (no library). Oldest on the left.
function barStrip(values,opts){
  opts=opts||{};
  const vals=(values||[]).map(function(v){return num(v)||0;});
  const n=vals.length||1, max=Math.max(1,Math.max.apply(null,vals.concat([0])));
  const W=n*6, H=opts.h||36;
  const s=svg("svg",{viewBox:"0 0 "+W+" "+H,preserveAspectRatio:"none",role:"img","aria-label":(opts.label||"bars")+", highest day "+max});
  const t=svg("title",{});t.textContent=(opts.label||"")+": highest day "+max;s.appendChild(t);
  vals.forEach(function(v,i){
    const h=v>0?Math.max(2,Math.round((H-2)*v/max)):1;
    const r=svg("rect",{x:i*6,y:H-h,width:4.5,height:h,"class":"bar"+(v>0?(opts.cls?" "+opts.cls:""):" z")});
    const tt=svg("title",{});tt.textContent=(opts.names&&opts.names[i]?opts.names[i]+": ":"")+v;r.appendChild(tt);
    s.appendChild(r);
  });
  return s;
}

// ── State and navigation. Browser Back works between views.
const FDEF={days:30,cheat:"",rule:"",player:"",flags_only:false,group:true};
const S={tab:FRAG.tab||"overview",view:FRAG.game?{kind:"game",id:FRAG.game}:(FRAG.player?{kind:"player",id:FRAG.player}:null),
  f:Object.assign({},FDEF),cheatsDays:30,playersDays:30};
let OVERVIEW=null, OVERVIEW_P=null, SEQ=0;
// The cheat list, kept per window for the findings, player and game views (cheatsFor): one answer per number of
// days. The Cheat list view reads its own answer every time; when that answer arrives every kept answer is older
// than one already seen, so cheatsSeen() drops them all, and a cheatsFor read that was already out then is not
// kept (CHEATS_GEN). CHEATS is the answer for the window of the view on screen, or null; render() clears it, so no
// view borrows a rate from another window. rateOf() also refuses a check whose cheat list is of another rule set
// than the finding.
const CHEATS_BY={};
let CHEATS=null, CHEATS_GEN=0;
function cheatsSeen(){CHEATS_GEN++;Object.keys(CHEATS_BY).forEach(function(k){delete CHEATS_BY[k];});}
async function cheatsFor(days){
  const k=String(days);
  if(CHEATS_BY[k])return CHEATS_BY[k];
  const gen=CHEATS_GEN;let a;
  try{a=await api("/cheats",{days:days});}catch(e){if(e&&e.status===401)throw e;return null;}
  if(gen===CHEATS_GEN)CHEATS_BY[k]=a;
  return a;
}
// The overview this page load already has or is asking for; never a second request.
function overviewKnown(){return OVERVIEW?Promise.resolve(OVERVIEW):(OVERVIEW_P?OVERVIEW_P.catch(function(){return null;}):Promise.resolve(null));}
const TABS=[["overview","Overview"],["cheats","Cheat list"],["findings","Findings"],["players","Players"]];
function snap(){return {cp:1,tab:S.tab,view:S.view,f:Object.assign({},S.f),cheatsDays:S.cheatsDays,playersDays:S.playersDays};}
// The address names the view only (never the token), so a copied link opens the same view.
function navFrag(){
  const parts=[];
  if(S.view&&S.view.kind==="game")parts.push("game="+encodeURIComponent(S.view.id));
  else if(S.view&&S.view.kind==="player")parts.push("player="+encodeURIComponent(S.view.id));
  else parts.push("tab="+S.tab);
  return "#"+parts.join("&");
}
function navUrl(){return location.pathname+location.search+navFrag();}
function go(next){Object.assign(S,next);try{history.pushState(snap(),"",navUrl());}catch(e){}render(true);}
window.addEventListener("popstate",function(ev){
  const st=ev.state;if(!st||!st.cp)return;
  S.tab=st.tab;S.view=st.view;S.f=Object.assign({},FDEF,st.f);S.cheatsDays=st.cheatsDays;S.playersDays=st.playersDays;render(true);
});
// A link pasted into this same tab changes only the fragment: load it as a fresh visit.
window.addEventListener("hashchange",function(){if(location.hash!==navFrag())location.reload();});
function openGame(id){if(id)go({view:{kind:"game",id:String(id)}});}
function openPlayer(id){if(id)go({view:{kind:"player",id:String(id)}});}
function backButton(){return el("div",{class:"back"},[button("\u2190 Back",function(){history.back();},"btn")]);}
function gameButton(g,text){return (g&&g.match_id)?button(text||"Open game",function(){openGame(g.match_id);}):el("span",{class:"muted",text:"no game"});}
function playerButton(p){return button((p&&(p.name||p.steam_id))||"unknown player",function(){openPlayer(p.steam_id);});}

const tabsEl=document.getElementById("tabs");
const viewEl=document.getElementById("view");
function buildTabs(){
  clear(tabsEl);
  TABS.forEach(function(t,i){
    const b=el("button",{class:"tab",type:"button",role:"tab",id:"tab-"+t[0],"aria-controls":"view",text:t[1]});
    on(b,"click",function(){go({tab:t[0],view:null});});
    on(b,"keydown",function(ev){
      let j=null;
      if(ev.key==="ArrowRight")j=(i+1)%TABS.length;else if(ev.key==="ArrowLeft")j=(i+TABS.length-1)%TABS.length;
      else if(ev.key==="Home")j=0;else if(ev.key==="End")j=TABS.length-1;
      if(j!==null){ev.preventDefault();go({tab:TABS[j][0],view:null});document.getElementById("tab-"+TABS[j][0]).focus();}
    });
    tabsEl.appendChild(b);
  });
}
function markTabs(){
  TABS.forEach(function(t){const b=document.getElementById("tab-"+t[0]);if(!b)return;
    // In a game or player view no tab is shown as the current one; the tab it came from stays reachable.
    b.setAttribute("aria-selected",(S.view===null&&S.tab===t[0])?"true":"false");b.setAttribute("tabindex",(S.tab===t[0])?"0":"-1");});
}
function showLoggedOut(){
  LOGGED_OUT=true;
  clear(tabsEl);
  const st=document.getElementById("strip");clear(st);
  add(st,el("span",{class:"pill unk",text:"NO SESSION"}));  // the instruction itself is the one line in the view
}
function showHttpsOnly(){
  clear(tabsEl);
  clear(document.getElementById("strip"));
}
function render(moveFocus){
  // The https sentence is the whole page: no tabs, no strip, no other error text, no retry.
  if(HTTPS_ONLY){++SEQ;showHttpsOnly();clear(viewEl);viewEl.appendChild(el("div",{class:"error",role:"alert"},[el("div",{text:HTTPS_TEXT})]));return;}
  if(LOGGED_OUT){showLoggedOut();clear(viewEl);viewEl.appendChild(loginBox());return;}
  markTabs();
  const my=++SEQ;
  CHEATS=null;
  clear(viewEl);
  const stale=function(){return my!==SEQ||LOGGED_OUT||HTTPS_ONLY;};
  if(S.view&&S.view.kind==="game")viewGame(S.view.id,stale);
  else if(S.view&&S.view.kind==="player")viewPlayer(S.view.id,stale);
  else if(S.tab==="cheats")viewCheats(stale);
  else if(S.tab==="findings")viewFindings(stale);
  else if(S.tab==="players")viewPlayers(stale);
  else viewOverview(stale);
  if(moveFocus&&!(document.activeElement&&document.activeElement.getAttribute("role")==="tab"))viewEl.focus({preventScroll:true});
  window.scrollTo(0,0);
}
function fail(stale,box,what,e,lead){
  if(stale()&&!(e&&e.status===401))return;
  clear(box);add(box,lead||null);box.appendChild(errorBox(what,e,function(){render();}));
}

// ── The top strip: is judging on, since when, the last pass, which modes.
function judgingWords(j){
  const r=j.rules||{};
  if(r.state==="absent")return "No rule set is loaded, so no game is judged.";
  if(r.state==="refused")return "A rule set failed to load"+(r.reason?" ("+r.reason+")":"")+", so no game is judged.";
  const w=j.workers||{};const off=Object.keys(w).filter(function(k){return w[k]&&w[k].worker===false;});
  if(j.on===false&&off.length===Object.keys(w).length&&off.length)return "Every judging worker is switched off.";
  return "";
}
function renderStrip(ov){
  const st=document.getElementById("strip");clear(st);
  const j=(ov&&ov.judging)||{};
  const known=(j.on===true||j.on===false), isOn=j.on===true;
  add(st,el("span",{class:"pill "+(known?(isOn?"on":"off"):"unk"),text:known?(isOn?"JUDGING ON":"JUDGING OFF"):"JUDGING UNKNOWN"}));
  const why=judgingWords(j);
  if(j.summary)add(st,el("span",{text:String(j.summary)}));
  else if(why)add(st,el("span",{text:why}));
  if(j.on_since)add(st,el("span",{title:j.on_since_words?String(j.on_since_words):null},["On since ",timeEl(j.on_since),"."]));
  if(j.rules&&j.rules.first_finding_at)add(st,el("span",{},["First finding stored ",timeEl(j.rules.first_finding_at),"."]));
  const last=parseTs(j.last_pass_at), every=num(j.pass_every_minutes)||10;
  const lp=el("span",{},["Last pass ",timeEl(j.last_pass_at,{ago:"only",none:"never"}),"."]);
  if(isOn&&!last){lp.className="warnline";add(lp," No pass has been recorded yet.");}
  if(isOn&&last&&(Date.now()-last.getTime())>3*every*60000){lp.className="warnline";add(lp," That is late: it normally runs every "+every+" minutes.");}
  add(st,lp);
  const w=j.workers||{};
  laneKeys(w).forEach(function(k){
    if(w[k]&&w[k].worker===false)add(st,el("span",{class:"warnline",text:laneName(k)+": worker switched off."}));
    if(w[k]&&w[k].accept===false)add(st,el("span",{class:"warnline",text:laneName(k)+": not accepting new evidence."}));
  });
  const modes=Array.isArray(ov&&ov.modes)?ov.modes:[];
  const judged=modes.filter(function(m){return m.judged===true;}).map(function(m){return modeText(m.mode);});
  const not=modes.filter(function(m){return m.judged!==true;}).map(function(m){return modeText(m.mode);});
  add(st,el("span",{text:judged.length?("Judged: "+judged.join(", ")+" only."+(not.length?" Not judged: "+not.join(", ")+".":"")):"Judged modes: the server did not say."}));
  const hl=heldLine(ov&&ov.checks);
  if(hl)add(st,el("span",{class:"warnline",text:hl}));
  if(j.on_since_words)add(st,el("span",{class:"muted small",text:String(j.on_since_words)}));
}
// After an ended session (or the https refusal) no late answer of this request draws: the strip keeps the
// session-ended or https state that render() drew.
async function loadStrip(){
  try{OVERVIEW_P=api("/overview",{});OVERVIEW=await OVERVIEW_P;if(LOGGED_OUT||HTTPS_ONLY)return;renderStrip(OVERVIEW);}
  catch(e){
    if(HTTPS_ONLY||LOGGED_OUT||(e&&e.status===401)){render();return;}
    const st=document.getElementById("strip");clear(st);
    add(st,[el("span",{class:"pill unk",text:"JUDGING UNKNOWN"}),el("span",{class:"warnline",text:errorText("the judging status",e)})]);
  }
}

// ── Overview tab.
// Games judged in at least one kind of evidence: the server's own distinct count, never the largest lane's.
function judgedAny(d){return num(d&&d.judged_any);}
// One line when the stored findings outnumber the ones on games of the overview's 30-day range. It promises no
// range: "in all" counts every finding of the loaded rule set, a range only those on ranked games that are still
// valid and stored (WINDOW_GAME), so a finding on a game made invalid or no longer stored shows in no range.
function allTimeLine(ov){
  const all=num(ov&&ov.findings_all_time), win=num(ov&&ov.findings_in_window);
  if(all===null||win===null||all===win)return null;
  return el("p",{class:"warnline",text:plural(all,"finding","findings")+" in all; "+fmtInt(win)+
    " on games that ended in the last 30 days. The rest are on games this range does not count, such as older games, games made invalid and games no longer stored. A time range counts only ranked games that ended in it and are still valid and stored."});
}
// When the answer says no rule set is loaded, its empty lists say that, not "nothing fired".
function rulesMissing(a){const s=a&&a.rules_state;return (s==="absent"||s==="refused")?s:"";}
function rulesBox(a){const s=rulesMissing(a);if(!s)return null;
  return emptyBox(s==="absent"?"No rule set is loaded, so no game is judged.":"A rule set failed to load, so no game is judged.",
    "The lists stay empty until a rule set is loaded.");}
async function viewOverview(stale){
  viewEl.appendChild(loadingBox("the overview"));
  let ov;
  try{ov=await api("/overview",{});}catch(e){fail(stale,viewEl,"the overview",e);return;}
  if(stale())return;
  OVERVIEW=ov;renderStrip(ov);clear(viewEl);
  const j=ov.judging||{};
  const days=(Array.isArray(ov.days)?ov.days:[]).slice().sort(function(a,b){return String(a.day)<String(b.day)?-1:1;});
  const ended=sum(days.map(function(d){return d.games_ended;}));
  const jv=days.map(judgedAny);
  const judged=jv.every(function(v){return v!==null;})?sum(jv):null;
  const found=sum(days.map(function(d){return d.findings;}));
  const flags=sum(days.map(function(d){return d.flags_posted;}));
  const plug=pluginBlock(ov.plugins,false,ov.plugins_capped===true?"only the newest 5,000 plugin findings were read":"");
  if(plug)add(viewEl,plug);
  add(viewEl,el("h2",{text:"Games that ended in the last "+(days.length||30)+" days"}));
  add(viewEl,el("p",{class:"lead muted",text:"A worker looks at every finished ranked 1v1 game a few minutes after it ends. Each check either stays silent or stores a finding. Most findings are never posted anywhere: this page is where you see them."}));
  if(j.on===false)add(viewEl,emptyBox("Judging is off: no new game is being judged. "+judgingWords(j),"Anything below is from before it was switched off."));
  const r=j.rules||{};
  add(viewEl,checksLine(ov.checks,r));
  add(viewEl,el("div",{class:"tiles"},[
    tile(fmtInt(ended),"ranked 1v1 games ended"),
    tile(fmtInt(judged),"games judged"+(judged===null?" (the server did not send a count of distinct games judged)":
      (ended?" ("+pctText(100*judged/ended)+" of those ended)":""))),
    tile(fmtInt(found),"findings stored"),
    tile(fmtInt(flags),"findings posted to admins")]));
  add(viewEl,allTimeLine(ov));
  const hist=ov.history;
  if(hist&&typeof hist==="object"&&num(hist.findings))add(viewEl,el("p",{class:"small muted",title:hist.words?String(hist.words):null,
    text:plural(hist.findings,"finding","findings")+" from "+plural(hist.rule_sets,"earlier rule set","earlier rule sets")+" are kept, not shown here."+
    " Every count on this page is for the rule set in use now"+(r.rev?" ("+r.rev+")":"")+"."}));
  if(!days.length||judged===0){
    add(viewEl,emptyBox(j.on===false?"No game judged: judging is off.":"No data yet: no game has been judged in this window.",
      j.on===false?"":"Results appear a few minutes after a ranked 1v1 game ends."));
  }else{
    const names=days.map(function(d){return dayLabel(d.day);});
    add(viewEl,el("div",{class:"charts"},[
      judged===null?null:chartBox("Games judged per day",jv,names,""),
      chartBox("Findings per day",days.map(function(d){return d.findings;}),names,"f"),
      chartBox("Posted to admins per day",days.map(function(d){return d.flags_posted;}),names,"fl")]));
    if(found===0)add(viewEl,emptyBox("Nothing fired in this window.","Every judged game passed every check."));
  }
  // Coverage, per lane, 7 and 30 days.
  add(viewEl,el("h2",{text:"Evidence coverage and judging, by kind of evidence"}));
  add(viewEl,el("p",{class:"muted",text:"Of the ranked 1v1 games that ended, how many sent this kind of evidence from at least one player, from both players, and how many were judged. A check cannot fire on evidence that never arrived."}));
  const cov=ov.coverage||{};
  const wins=["7","30"].filter(function(w){return cov[w];});
  if(!wins.length){add(viewEl,emptyBox("No coverage numbers yet.","They appear once ranked games with evidence have ended."));}
  else{
    const lanes=laneKeys(cov[wins[0]]&&cov[wins[0]].lanes);
    const tb=el("tbody");
    const lp=j.last_pass_by_lane||{};
    lanes.forEach(function(l){
      const cells=[el("td",{"data-label":"Evidence"},[el("div",{text:laneName(l)}),el("div",{class:"small muted",text:LANE_WORDS[l]||""}),
        el("div",{class:"small muted"},["last pass ",timeEl(lp[l],{ago:"only",none:"never"})])])];
      wins.forEach(function(w){cells.push(el("td",{"data-label":"Last "+w+" days"},covLines(cov[w],l)));});
      add(tb,el("tr",{},cells));
    });
    add(viewEl,el("table",{class:"resp"},[el("thead",{},el("tr",{},[el("th",{text:"Evidence"})].concat(wins.map(function(w){
      const ja=num(cov[w].judged_any);
      return el("th",{text:"Games that ended in the last "+w+" days ("+plural(cov[w].games,"game","games")+
        (ja!==null?", "+fmtInt(ja)+" judged in any kind of evidence":"")+")"});})))),tb]));
  }
  if(days.length){
    const tb=el("tbody");
    days.slice().reverse().forEach(function(d){
      const jd=d.judged||{};
      add(tb,el("tr",{},[el("td",{"data-label":"Day",text:dayLabel(d.day),title:String(d.day)+" (UTC day)"}),
        el("td",{class:"num","data-label":"Ended",text:fmtInt(d.games_ended)}),
        el("td",{"data-label":"Judged",text:laneKeys(jd).map(function(k){return laneName(k).replace(" evidence","")+" "+fmtInt(jd[k]);}).join(", ")}),
        el("td",{class:"num","data-label":"Findings",text:fmtInt(d.findings)}),
        el("td",{class:"num","data-label":"Flags posted",text:fmtInt(d.flags_posted)})]));
    });
    add(viewEl,el("details",{class:"days"},[el("summary",{text:"Day by day (UTC days)"}),
      el("table",{class:"resp"},[el("thead",{},el("tr",{},[el("th",{text:"Day"}),el("th",{class:"num",text:"Ended"}),
        el("th",{text:"Judged, by evidence"}),el("th",{class:"num",text:"Findings"}),el("th",{class:"num",text:"Flags posted"})])),tb])]));
  }
  add(viewEl,guide());
}
function covLines(w,l){
  const g=num(w&&w.games), c=(w&&w.lanes&&w.lanes[l])||null;
  if(!c)return [el("span",{class:"muted",text:"no numbers"})];
  if(!g)return [el("span",{class:"muted",text:"no games ended"})];
  function line(v,what){const n=num(v);return el("div",{text:fmtInt(n)+" "+what+" ("+pctText(n===null?null:100*n/g)+")"});}
  return [line(c.one,"from at least one player"),line(c.both,"from both players"),line(c.judged,"judged")];
}
function tile(big,cap){return el("div",{class:"tile"},[el("div",{class:"big",text:big}),el("div",{class:"cap",text:cap})]);}
function namesText(a){return (Array.isArray(a)?a:[]).map(String).join(", ");}
function dayText(s){const d=parseTs(String(s||"").length===10?String(s)+"T12:00:00Z":s);
  return d?d.toLocaleDateString("en-GB",{day:"numeric",month:"short"}):"an unknown day";}
// Players whose own client reports a plugin outside the allowed list: shown first wherever it is not empty.
// partial: words saying what was read when the server's scan was cut; each total then says "at least".
function pluginBlock(list,one,partial){
  list=Array.isArray(list)?list.filter(function(x){return x&&typeof x==="object";}):[];
  if(!list.length)return null;
  const box=el("section",{class:"alert",role:"region","aria-label":"Plugins outside the allowed list"});
  // A cut scan may have missed a player, so the count of players says "at least" too.
  add(box,el("h2",{text:one?"This player's game runs a plugin that is not on the allowed list":
    (list.length===1?(partial?"At least one player's game runs":"One player's game runs"):
      (partial?"At least ":"")+plural(list.length,"player's game runs","players' games run"))+" a plugin that is not on the allowed list"}));
  const ul=el("ul",{});
  list.forEach(function(x){
    const shown=namesText(x.shown&&x.shown.length?x.shown:x.names)||"a plugin";
    const games=num(x.games);
    const first=x.first_at||x.first_day, last=x.last_at||x.last_day;
    add(ul,el("li",{style:"margin:4px 0"},[
      one?null:el("strong",{},[playerButton({steam_id:x.steam_id,name:x.name})]),one?null:": ",
      el("span",{class:"rendered",text:shown}),
      " - in "+(games===null?"some games":(partial?"at least ":"")+plural(games,"game","games"))+", first seen "+dayText(first)+", last seen "+dayText(last)+".",
      one&&x.sentence?el("div",{class:"small muted",text:String(x.sentence)}):null]));
  });
  add(box,ul);
  if(partial)add(box,el("div",{class:"small warnline",text:"These counts say \"at least\": "+partial+", so a first day seen may be earlier."}));
  add(box,el("div",{class:"small muted",text:"The player's own client sent this list with its record of each game. A plugin is not proof of cheating by itself: "+
    (one?"the findings below show the games.":"open the player to see the games and anything else that was found.")}));
  return box;
}
// One line: how many checks of each grade the loaded rule set holds, and how many are held back.
// A held check is not in the loaded rule set: the line names it only from the server's checks.held, above 0.
function heldLine(c){
  const h=(c&&typeof c==="object")?num(c.held):null;
  if(h===null||!(h>0))return "";
  return h===1?"1 more check is held back and does not run yet.":fmtInt(h)+" more checks are held back and do not run yet.";
}
function checksLine(c,r){
  let posts,rec,ctx;
  if(c&&typeof c==="object"){posts=num(c.posts);rec=num(c.recorded);ctx=num(c.context);}
  else if(r&&num(r.checks)!==null){posts=num(r.posting);rec=(num(r.flags)===null||posts===null)?null:num(r.flags)-posts;ctx=num(r.notes);}
  else return null;
  const hl=heldLine(c);
  return el("div",{class:"panel"},[el("strong",{text:"What is checked: "}),
    gradeBadge("posts"),plural(posts,"check","checks")+",  ",gradeBadge("recorded"),plural(rec,"check","checks")+",  ",
    gradeBadge("context"),plural(ctx,"note","notes")+"."+(hl?"  "+hl:""),
    el("div",{class:"small muted",style:"margin-top:4px",text:"The Cheat list tab names every check and says what it looks at."})]);
}
function chartBox(title,vals,names,cls){
  return el("div",{class:"panel chart"},[el("h3",{text:title}),barStrip(vals,{h:70,cls:cls,names:names,label:title}),
    el("div",{class:"small muted",text:"Total "+fmtInt(sum(vals))+". Oldest day on the left; hold the pointer on a bar for its day."})]);
}
function guide(){
  return el("div",{class:"panel guide"},[el("h3",{text:"How to read this page"}),el("dl",{},[
    el("dt",{},[gradeBadge("posts")]),el("dd",{text:"Stored as a finding every time it fires, and posted to the admin channel and the in-game Flagged Matches list."}),
    el("dt",{},[gradeBadge("recorded")]),el("dd",{text:"Stored as a finding every time it fires, and posted nowhere: this page is the only place it shows."}),
    el("dt",{},[gradeBadge("context")]),el("dd",{text:"Adds context to another check's finding. It is never stored on its own, so it has no count."}),
    el("dt",{text:"Who a finding is about"}),el("dd",{},[el("span",{class:"chip marked",text:"about this player"}),"the server says the finding is about this player. ",
      el("span",{class:"chip witness",text:"saw it"}),"this player's record saw it happen to the other player. ",
      el("span",{class:"chip source",text:"raised from this player's record"}),"the finding came from this player's record, but the server does not know which of the two players it is about. ",
      "No mark at all: the server did not record which player it is about, so it is about neither player until you look."]),
    el("dt",{text:"Seen in N of M judged games"}),el("dd",{text:"What one finding is worth. A check that fires in many games says little about one game; a check that almost never fires says more."}),
    el("dt",{text:"Little data"}),el("dd",{text:"The check has judged few games so far, so its rate can still move a lot."}),
    el("dt",{text:"A finding is not a verdict"}),el("dd",{text:"It says a number crossed a level. Open the game to see both players side by side before deciding anything."})])]);
}

// ── Cheat list tab.
function daysSelect(cur,choices,onPick,label){
  const s=el("select",{"aria-label":label||"Window"});
  choices.forEach(function(d){const o=el("option",{value:String(d),text:"Games that ended in the last "+d+" days"});if(d===cur)o.selected=true;s.appendChild(o);});
  on(s,"change",function(){onPick(parseInt(s.value,10));});
  return s;
}
function cheatGroups(c){
  const list=(c&&Array.isArray(c.cheats))?c.cheats.slice():[];
  list.sort(function(a,b){return (num(a.order)||99)-(num(b.order)||99);});
  return list;
}
async function viewCheats(stale){
  const days=S.cheatsDays;
  viewEl.appendChild(loadingBox("the cheat list"));
  let c;
  try{c=await api("/cheats",{days:days});}catch(e){fail(stale,viewEl,"the cheat list",e);return;}
  cheatsSeen();
  if(stale())return;
  CHEATS=c;clear(viewEl);
  add(viewEl,el("h2",{text:"Your cheats, in your order, and the checks that look for each"}));
  add(viewEl,el("p",{class:"lead muted",text:"Each check says in one sentence what it looks at, when it fires, and how often it fires. The rate is what one mark is worth: the rarer the check, the more one mark means."}));
  add(viewEl,el("div",{class:"filters"},[el("label",{class:"f"},["Window",daysSelect(days,[7,30,90],function(d){go({cheatsDays:d});},"Window for the cheat list")])]));
  // The games judged under the loaded rule set: the base of every rate below and the overview's figure for the
  // window. The count of every rule set (retired ones included) stands only in its own words.
  const gj=c.games_judged_this_rule_set, ga=c.games_judged;
  const hasRev=!!(gj&&typeof gj==="object"), hasAll=!!(ga&&typeof ga==="object");
  function laneCounts(o){return laneKeys(o).map(function(k){return laneName(k)+" "+fmtInt(o[k]);}).join(", ");}
  if(hasRev)add(viewEl,el("p",{text:"Games judged under the loaded rule set, of the games that ended in the last "+days+" days: "+laneCounts(gj)+"."}));
  if(hasAll&&(!hasRev||laneCounts(ga)!==laneCounts(gj)))add(viewEl,el("p",{class:"muted",text:"Games judged under any rule set, retired ones included, of the games that ended in the last "+days+" days: "+laneCounts(ga)+"."}));
  // The sitting checks' base (the games whose sitting was judged under the loaded rule set) is a count of its
  // own: a game can be judged there and in no evidence lane.
  const sit=num(c.games_judged_sitting);
  if(sit!==null)add(viewEl,el("p",{text:"Games whose sitting was judged under the loaded rule set (the base of the sitting checks), of the games that ended in the last "+days+" days: "+fmtInt(sit)+"."}));
  // "No game was judged" clears the whole list: said only when every base the answer holds is zero (the lanes,
  // the sittings and every counted check's own base).
  const bases=[hasRev?maxOf(gj):(hasAll?maxOf(ga):null),sit];
  cheatGroups(c).forEach(function(g){(Array.isArray(g.checks)?g.checks:[]).forEach(function(k){if(k.counted!==false)bases.push(baseOf(k));});});
  const known=bases.filter(function(b){return b!==null;});
  const noneJudged=known.length>0&&Math.max.apply(null,known)===0;
  if(c.rules_state&&c.rules_state!=="loaded")add(viewEl,emptyBox(c.rules_state==="absent"?"No rule set is loaded, so no check runs.":"The rule set failed to load, so no check runs.","The checks below are what the server knows of; none of them judged a game."));
  else if(noneJudged)add(viewEl,emptyBox("No data yet: no game that ended in the last "+days+" days was judged under the loaded rule set.",(OVERVIEW&&OVERVIEW.judging&&OVERVIEW.judging.on===false)?"Judging is off.":"Rates appear once games have been judged."));
  const groups=cheatGroups(c);
  if(!groups.length){add(viewEl,emptyBox("The server sent no cheat list."));return;}
  groups.forEach(function(g,i){
    const checks=Array.isArray(g.checks)?g.checks:[];
    const gf=num(g.games_fired), nf=num(g.findings)||0;
    // A group can hold findings that none of its listed checks counts: a check id this rule set does not contain
    // (under Other), whether or not the group lists checks of its own. The server counts such a finding in the
    // group's findings and on no game (it is in no check's base), so the FINDINGS count says it exists.
    const own=sum(checks.filter(function(k){return k.counted!==false;}).map(function(k){return k.times_fired;}));
    const foreignN=Math.max(0,nf-own);
    const firedText=gf?"fired on "+plural(gf,"game","games")+" ("+plural(nf,"finding","findings")+")":
      (nf?plural(nf,"finding","findings")+" (no counted game)":"");
    const head=el("div",{class:"hd"},[el("div",{class:"row"},[el("span",{class:"no",text:g.key==="other"?"":String(num(g.order)||i+1)+"."}),
      el("h3",{style:"margin:0",text:g.name||cheatName(g.key)}),
      el("span",{class:"muted",text:checks.length?(plural(checks.length,"check","checks")+(firedText?", "+firedText:", nothing fired")):
        (firedText||"no check yet")})]),
      g.words?el("div",{class:"muted",text:g.words}):null]);
    const box=el("section",{class:"cheat","aria-label":g.name||cheatName(g.key)},[head]);
    if(foreignN>0)add(box,el("div",{class:"check"},[el("div",{text:plural(foreignN,"finding","findings")+" of a check this rule set does not contain."})]));
    else if(!checks.length)add(box,el("div",{class:"check"},[el("div",{class:"muted",text:"No check looks for this yet, so nothing about it can show up on this page."})]));
    // Checks that fired get a full block; the quiet ones and the context notes stand in one short list each.
    const fired=checks.filter(function(k){return k.counted!==false&&num(k.games_fired);});
    const quiet=checks.filter(function(k){return k.counted!==false&&!num(k.games_fired);});
    const notes=checks.filter(function(k){return k.counted===false;});
    fired.forEach(function(k){add(box,checkBlock(k,g,days));});
    // Quiet checks stand in one list per base: each list's games judged is every one of its checks' own base.
    const qkeys=[],qby={};
    quiet.forEach(function(k){const b=baseOf(k);const key=b===null?"none":String(b);if(!qby[key]){qby[key]=[];qkeys.push(key);}qby[key].push(k);});
    qkeys.forEach(function(key){const b=key==="none"?null:Number(key);
      add(box,quietList(qby[key],"Also checked; nothing found on games that ended in the last "+days+" days"+
        (b===null?"":(b===0?" (no game judged)":" ("+plural(b,"game","games")+" judged)"))+":"));});
    if(notes.length)add(box,quietList(notes,"Context notes (never stored on their own):"));
    add(viewEl,box);
  });
  const ret=Array.isArray(c.retired)?c.retired:[];
  if(ret.length){
    add(viewEl,el("h2",{text:"Retired checks"}));
    add(viewEl,el("p",{class:"muted",text:"Findings from checks that are no longer in the loaded rule set."}));
    const tb=el("tbody");
    ret.forEach(function(r){add(tb,el("tr",{},[el("td",{"data-label":"Check",class:"mono",text:r.rule_id||""}),
      el("td",{"data-label":"Cheat",text:cheatName(r.cheat)}),el("td",{class:"num","data-label":"Findings",text:fmtInt(r.findings)}),
      el("td",{"data-label":"Last fired"},[timeEl(r.last_fired,{ago:true})])]));});
    add(viewEl,el("table",{class:"resp"},[el("thead",{},el("tr",{},[el("th",{text:"Check"}),el("th",{text:"Cheat"}),el("th",{class:"num",text:"Findings"}),el("th",{text:"Last fired"})])),tb]));
  }
}
function checkBlock(k,g,days){
  const flag=isFlag(k.effect);
  const counted=k.counted!==false;
  const judged=baseOf(k), gf=num(k.games_fired), tf=num(k.times_fired);
  const rate=num(k.rate_pct)!==null?num(k.rate_pct):((judged&&gf!==null)?100*gf/judged:null);
  let rateLine;
  if(!counted)rateLine=el("div",{class:"muted",text:"Not counted on its own. "+(k.counted_words||"")});
  else if(!judged)rateLine=el("div",{class:"muted",text:"Has not judged any game that ended in the last "+days+" days."});
  else if(!gf)rateLine=el("div",{class:"okline",text:"Has not fired on games that ended in the last "+days+" days (0 of "+fmtInt(judged)+" judged games)."});
  else{
    const pm=num(k.players_marked), pig=num(k.players_in_games);
    const oneIn=(gf&&judged)?Math.max(1,Math.round(judged/gf)):null;
    rateLine=el("div",{},[el("div",{},[el("strong",{text:"Seen in "+fmtInt(gf)+" of "+fmtInt(judged)+" judged games"}),
        " ("+pctText(rate)+(oneIn?", about 1 game in "+fmtInt(oneIn):"")+")"]),
      el("div",{class:"small muted"},[plural(tf||0,"finding","findings")+" in all; "+
      (pm!==null?(k.players_marked_partial===true?"at least ":"about ")+plural(pm,"different player","different players"):(pig!==null?plural(pig,"player","players")+" in those games (it does not say which player it is about)":""))+". Last fired ",
      timeEl(k.last_fired,{ago:true,none:"never"}),"."])]);
  }
  const little=counted&&(k.little_data===true);
  const gr=gradeOf(k);
  const blk=el("div",{class:"check "+gr},[
    el("div",{},[gradeBadge(gr),el("span",{class:"t",text:checkTitle(k)}),"  ",
      el("span",{class:"mono muted",text:k.rule_id||""}),"  ",
      (gr==="posts"&&k.post_since)?el("span",{class:"chip",text:"posting since "+localText(parseTs(k.post_since)||new Date(0))}):null,
      k.lane?el("span",{class:"chip",text:laneName(k.lane)}):null]),labelUnder(k),
    el("div",{text:"Looks at: "+(k.sentence||"the server sent no description.")}),
    k.condition?el("div",{class:"small"},[el("span",{class:"muted",text:"Fires when: "}),String(k.condition)]):null,
    rateLine,
    little?el("div",{class:"warnline small",text:"Little data: judged on only "+plural(judged||0,"game","games")+" so far, so this rate can still move a lot."}):null,
    (flag&&counted&&gf)?el("div",{},[button("Show its findings",function(){
      go({tab:"findings",view:null,f:{days:days,cheat:g.key||"",rule:k.rule_id||"",player:"",flags_only:false}});})]):null]);
  if(Array.isArray(k.daily)&&k.daily.length){
    add(blk,el("div",{class:"spark"},[barStrip(k.daily,{h:36,cls:gr==="posts"?"fl":"f",label:"Times fired per day, last "+k.daily.length+" days"}),
      el("div",{class:"small muted",text:"fired per day, last "+k.daily.length+" days"})]));
  }
  return blk;
}
function quietList(list,title){
  return el("div",{class:"quiet"},[el("div",{class:"small muted",text:title}),
    el("ul",{class:"nums"},list.map(function(k){return el("li",{},[gradeBadge(gradeOf(k)),el("span",{text:k.label||k.rule_id||"unnamed check"}),
      k.sentence?el("span",{class:"small muted",text:"  "+String(k.sentence)}):null,"  ",el("span",{class:"mono muted",text:k.rule_id||""})]);}))]);
}

// ── Findings.
// Whom a finding is about, as the server says it: "named" (the server says which player), "source" (it knows
// whose record raised it, not which of the two players it is about), "unknown" (neither). The page puts a
// player beside a finding only in the words the server's answer allows.
// A finding whose stored details the server could not read: one sentence, no numbers, nobody named.
const UNREADABLE_TEXT="This finding's stored details could not be read.";
function isUnreadable(f){return !!(f&&f.unreadable===true);}
// The unhandled case always falls to "unknown": an unreadable finding, a state word the page does not know, or a
// "named" finding in which no player is marked (true, never null) names nobody.
function aboutState(f){
  if(!f||isUnreadable(f))return "unknown";
  const s=String(f.about_state||"");
  const ps=Array.isArray(f.players)?f.players:[];
  const named=ps.some(function(p){return p&&(p.role==="marked"||p.marked===true);});
  if(s==="named")return named?"named":"unknown";
  if(s==="source"||s==="unknown")return s;
  if(s)return "unknown";
  // An older answer without about_state: only a marked player (marked true) names anybody.
  if(named)return "named";
  if(ps.some(function(p){return p&&p.role==="source";}))return "source";
  return "unknown";
}
// A player's part in one finding, as the finding's own state allows; null when the finding names nobody.
function roleOf(p,f){
  if(!p)return null;
  const st=aboutState(f);
  if(st==="named"&&(p.role==="marked"||p.marked===true))return "marked";
  if(st==="named"&&p.role==="witness")return "witness";
  if(st==="source"&&p.role==="source")return "source";
  return null;
}
const ROLE_CHIPS={marked:["chip marked","about this player"],witness:["chip witness","saw it"],
  source:["chip source","raised from this player's record"]};
function roleChip(p,f){const r=roleOf(p,f);if(!r)return null;
  return el("span",{class:ROLE_CHIPS[r][0],style:"margin-left:6px",text:ROLE_CHIPS[r][1]});}
// The plugin names of ONE player's own items (plugin.by_player); never the finding's whole list.
function pluginNamesFor(f,sid){
  const bp=(f&&f.plugin&&Array.isArray(f.plugin.by_player))?f.plugin.by_player:[];
  const x=bp.filter(function(y){return y&&typeof y==="object"&&y.steam_id===sid;})[0];
  if(!x)return "";
  return namesText(Array.isArray(x.shown)&&x.shown.length?x.shown:x.names);
}
function pluginLine(f,p){
  const n=(p&&roleOf(p,f)==="marked")?pluginNamesFor(f,p.steam_id):"";
  return n?el("div",{class:"small muted",text:"Plugins its client reported: "+n}):null;
}
function aboutNote(f){
  if(isUnreadable(f))return "Its stored details could not be read, so it names nobody.";
  const s=aboutState(f);
  if(s==="unknown")return "Not recorded which player this is about.";
  if(s==="source")return "Not recorded which of the two players this is about.";
  return "";
}
function checkName(c){return c.known===false?"Retired check":(c.label||c.rule_id||"unknown check");}
// A check's heading: its own sentence (`title`) when the server sends a non-empty one, else its label. Several
// checks can share one label, so small places (chips, quiet lists, the Check filter) keep the label.
function checkTitle(c){c=c||{};
  if(c.known!==false&&typeof c.title==="string"&&c.title.trim())return c.title;
  return checkName(c);}
// Under a heading that shows the title: the label once, small, when it differs (it says what the check looks at).
function labelUnder(c){c=c||{};const l=(typeof c.label==="string")?c.label:"";
  return (l&&l!==checkTitle(c))?el("div",{class:"small muted chklabel",text:l}):null;}
// A line that says only "raised for review" says nothing: the check's sentence and its numbers stand instead.
function isEmptyLine(s){return /^\s*raised for review\.?\s*$/i.test(String(s||""));}
// CONTRACT v3 (J's answer): `recorded_by` names the player(s) whose own record raised the finding.
function recordedByLine(f){
  const rb=Array.isArray(f&&f.recorded_by)?f.recorded_by.filter(function(x){return x&&typeof x==="object"&&(x.name||x.steam_id);}):[];
  if(!rb.length)return null;
  return el("div",{class:"small muted recby",text:"Recorded by "+rb.map(function(x){return String(x.name||x.steam_id)+"'s client";}).join(" and ")});
}
function whatItSaw(f){
  // The server's own sentence for it, as sent; the page's sentence when the answer has none.
  if(isUnreadable(f))return [el("div",{class:"rendered",text:(typeof f.sentence==="string"&&f.sentence.trim())?f.sentence:UNREADABLE_TEXT})];
  const c=f.check||{};
  const plain=!!(f.rendered&&!isEmptyLine(f.rendered));
  const head=plain?String(f.rendered):(f.sentence?String(f.sentence):checkName(c)+" fired.");
  const box=numbersList(f.numbers,f.truncated);
  if(box&&plain)box.className="nums small muted";
  return [recordedByLine(f),el("div",{class:"rendered",text:head}),box,notesList(f.notes),
    (plain&&f.sentence)?el("div",{class:"small muted",text:(f.plugin?"":"Looks at: ")+f.sentence}):null];
}
function postedChip(f,onClick){
  const t="Posted to admins"+(f.flag.reviewed_at?", reviewed":", not reviewed yet");
  return onClick?button(t,onClick,"link chip posted","Open the game this was posted for"):el("span",{class:"chip posted",text:t});
}
// How common the check is, from the cheat list: what one mark of it is worth.
// CHEATS is the cheat list of the view's own window. With rev (the finding's rule set), a list of another rule
// set gives no rate at all.
function rateOf(ruleId,rev){
  if(!CHEATS)return null;
  if(rev&&CHEATS.rules_rev&&String(rev)!==String(CHEATS.rules_rev))return null;
  const groups=cheatGroups(CHEATS);
  for(const g of groups)for(const k of (g.checks||[]))if(k.rule_id===ruleId)return k;
  return null;
}
// A check's base: the games judged under the loaded rule set (the server's rate divides by it).
function baseOf(k){
  if(!k)return null;
  const b=num(k.games_judged_this_rule_set);
  return b!==null?b:num(k.games_judged);
}
// How rare a check is: games fired over games judged; null when the cheat list cannot say.
function rarityOf(ruleId,rev){
  const k=rateOf(ruleId,rev);if(!k||k.counted===false)return null;
  const b=baseOf(k), gf=num(k.games_fired);
  return (b&&gf!==null)?gf/b:null;
}
// What one finding of this check is worth: in how many of the judged games the check fired.
function worthLine(ruleId,rev){
  const k=rateOf(ruleId,rev);
  if(!k||k.counted===false)return null;
  const judged=baseOf(k), gf=num(k.games_fired);
  if(!judged||!gf)return null;
  const days=num(CHEATS&&CHEATS.days);
  return el("div",{class:"small"},[el("div",{class:k.little_data===true?"warnline":"",
      text:"Seen in "+fmtInt(gf)+" of "+fmtInt(judged)+" judged games"+(k.little_data===true?"; little data so far":"")}),
    el("div",{class:"muted",text:"about 1 game in "+fmtInt(Math.max(1,Math.round(judged/gf)))+
      (days?", on games that ended in the last "+days+" days":"")}) ]);
}
function findingRow(f,inGroup){
  const c=f.check||{};
  const g=f.game||null;
  const players=Array.isArray(f.players)?f.players:[];
  const what=el("td",{"data-label":"What it saw"},whatItSaw(f));
  // Inside a group the group's head carries the check (badge, title, id, worth): the row drops that column
  // and its "Posted to admins" chip moves under WHEN.
  const posted=f.flag?el("div",{},[postedChip(f,function(){openGame(g&&g.match_id);})]):null;
  const checkCell=inGroup?null:el("td",{"data-label":"Check"},[gradeBadge(gradeOf(c)),el("span",{text:checkTitle(c)}),labelUnder(c),
    el("div",{class:"small muted",text:(c.cheat_name||cheatName(c.cheat))+(c.rule_id?"  -  "+c.rule_id:"")}),worthLine(c.rule_id,f.rules_rev),posted]);
  const pcell=el("td",{"data-label":"Players"});
  players.forEach(function(p){add(pcell,el("div",{},[playerButton(p),roleChip(p,f),pluginLine(f,p)]));});
  const mt=aboutNote(f);if(mt)add(pcell,el("div",{class:"small muted",text:mt}));
  const gcell=el("td",{"data-label":"Game"},g?[gameButton(g),el("div",{class:"small muted"},[el("span",{class:"mono",text:g.code||""})," ",modeText(g.mode)])]
    :[el("span",{class:"muted",text:f.scope==="sitting"?"a sitting, not one game":"no game"})]);
  return el("tr",{},[el("td",{"data-label":"When"},[el("div",{},[timeEl(f.found_at,{ago:"only"})]),el("div",{class:"small muted"},[timeEl(f.found_at)]),inGroup?posted:null]),checkCell,what,gcell,pcell]);
}
// inGroup: the group's head already shows the check and what one finding of it is worth.
function findingsTable(items,inGroup){
  const tb=el("tbody");items.forEach(function(f){tb.appendChild(findingRow(f,inGroup));});
  return el("table",{class:"resp"},[el("thead",{},el("tr",{},[el("th",{text:"When"}),inGroup?null:el("th",{text:"Check"}),el("th",{text:"What it saw"}),el("th",{text:"Game"}),el("th",{text:"Players"})])),tb]);
}
// Set when "load older" met a page of another rule set than the flat list's first page: the view is drawn again
// from the newest page and says so once.
let FLAT_RULES_CHANGED=false;
async function viewFindings(stale){
  const F=S.f;
  const rulesChanged=FLAT_RULES_CHANGED;FLAT_RULES_CHANGED=false;
  // The cheat list of this view's own window (other failures: the filters fall back to the fixed cheat names).
  let ch=null;
  try{ch=await cheatsFor(F.days);}catch(e){render();return;}
  if(stale())return;
  CHEATS=ch;
  const ov=await overviewKnown();
  if(stale())return;
  const groups=cheatGroups(CHEATS);
  const bar=el("div",{class:"filters",role:"search"});
  const dsel=daysSelect(F.days,[7,30,90],function(d){go({f:Object.assign({},F,{days:d})});},"Window for findings");
  const csel=el("select",{"aria-label":"Cheat"});add(csel,el("option",{value:"",text:"All cheats"}));
  (groups.length?groups.map(function(x){return x.key;}):CHEAT_KEYS).forEach(function(key){
    const x=groups.filter(function(y){return y.key===key;})[0];
    const o=el("option",{value:key,text:(x&&x.name)||cheatName(key)});if(key===F.cheat)o.selected=true;csel.appendChild(o);});
  on(csel,"change",function(){go({f:Object.assign({},F,{cheat:csel.value,rule:""})});});
  const rsel=el("select",{"aria-label":"Check"});add(rsel,el("option",{value:"",text:"All checks"}));
  groups.forEach(function(x){if(F.cheat&&x.key!==F.cheat)return;(x.checks||[]).forEach(function(k){
    if(k.counted===false)return;
    const o=el("option",{value:k.rule_id,text:(k.label&&k.rule_id)?k.label+" ("+k.rule_id+")":(k.label||k.rule_id)});if(k.rule_id===F.rule)o.selected=true;rsel.appendChild(o);});});
  if(F.rule&&!Array.prototype.some.call(rsel.options,function(o){return o.value===F.rule;})){const o=el("option",{value:F.rule,text:F.rule});o.selected=true;rsel.appendChild(o);}
  on(rsel,"change",function(){go({f:Object.assign({},F,{rule:rsel.value})});});
  const pin=el("input",{type:"text",placeholder:"Steam id",value:F.player,"aria-label":"Player Steam id",size:"20",inputmode:"numeric"});
  const fl=el("input",{type:"checkbox"});fl.checked=!!F.flags_only;
  on(fl,"change",function(){go({f:Object.assign({},F,{flags_only:fl.checked})});});
  const apply=button("Show",function(){go({f:Object.assign({},F,{player:pin.value.trim()})});},"btn");
  on(pin,"keydown",function(ev){if(ev.key==="Enter"){ev.preventDefault();apply.click();}});
  const grp=el("input",{type:"checkbox"});grp.checked=F.group!==false;
  on(grp,"change",function(){go({f:Object.assign({},F,{group:grp.checked})});});
  add(bar,[el("label",{class:"f"},["Window",dsel]),el("label",{class:"f"},["Cheat",csel]),el("label",{class:"f"},["Check",rsel]),
    el("label",{class:"f"},["Player",pin]),el("label",{class:"chk"},[fl,"Posted to admins only"]),
    el("label",{class:"chk"},[grp,"Group by check"]),apply,
    button("Clear filters",function(){go({f:Object.assign({},FDEF)});},"btn")]);
  const grouped=F.group!==false&&!F.rule;
  add(viewEl,[el("h2",{text:grouped?"Findings, grouped by check, the rarest check first":"Findings, newest first"}),
    el("p",{class:"lead muted",text:(grouped?"A rare check means more than a common one, so it comes first. A check with more than "+GROUP_OPEN_MAX+" findings starts closed: its line says how many and about whom. ":"")+
      "Each row is one time a check fired. Beside each player: \"about this player\", \"saw it\", or \"raised from this player's record\"; no mark means the server did not record it."}),bar]);
  // The overview's two counts are for its 30-day range: the line stands only when this view shows that range.
  if(F.days===30)add(viewEl,allTimeLine(ov));
  const listBox=el("div");add(viewEl,listBox);
  listBox.appendChild(loadingBox("findings"));
  if(grouped){await groupedFindings(listBox,F,stale);return;}
  const params={days:F.days,cheat:F.cheat,rule:F.rule,player:F.player,flags_only:F.flags_only?"1":"0",limit:50};
  let res;
  try{res=await api("/findings",params);}catch(e){fail(stale,listBox,"findings",e);return;}
  if(stale())return;
  clear(listBox);
  add(listBox,rulesChangedLine(rulesChanged));
  const items=Array.isArray(res.items)?res.items:[];
  if(!items.length){listBox.appendChild(rulesBox(res)||noFindingsBox(F));return;}
  const table=findingsTable(items);listBox.appendChild(table);
  let next=res.next_before;
  const moreBox=el("div",{class:"more"});listBox.appendChild(moreBox);
  function moreButton(){
    clear(moreBox);
    if(next===null||next===undefined||next===""){add(moreBox,el("span",{class:"muted small",text:"That is every finding in this window."}));return;}
    const b=button("Load older findings",async function(){
      b.disabled=true;b.textContent="Loading...";
      let r2;
      try{r2=await api("/findings",Object.assign({},params,{before:next}));}
      catch(e){if(stale())return;clear(moreBox);moreBox.appendChild(errorBox("older findings",e,moreButton));return;}
      if(stale())return;
      if(rulesKey(r2)!==rulesKey(res)){FLAT_RULES_CHANGED=true;render();return;}
      const tb=table.querySelector("tbody");(r2.items||[]).forEach(function(f){tb.appendChild(findingRow(f));});
      next=r2.next_before;moreButton();
    },"btn");
    add(moreBox,b);
  }
  moreButton();
}
function noFindingsBox(F){
  const filtered=F.cheat||F.rule||F.player||F.flags_only;
  const off=OVERVIEW&&OVERVIEW.judging&&OVERVIEW.judging.on===false;
  return emptyBox(filtered?"Nothing fired that matches these filters on games that ended in the last "+F.days+" days.":
    (off?"No findings: judging is off.":"Nothing fired on games that ended in the last "+F.days+" days."),
    filtered?"Clear the filters to see everything.":(off?"":"Either every judged game passed every check, or no game has been judged yet: the Overview tab says which."));
}
// Grouped view: every finding of the window (pages of 200, at most GROUP_PAGES of them), one group per check,
// the group with the fewest findings first.
const GROUP_OPEN_MAX=20, GROUP_PAGES=10;
// Every finding of a window, newest first, in pages of 200 (at most GROUP_PAGES). null when the view went stale;
// next is not null when older findings were left unloaded.
// A list holds the findings of ONE rule set: the rules_rev and rules_state of its first page. A later page of
// another is never appended; the list is emptied and read again from the newest, at most RULES_RESTARTS times.
// One more change throws ApiError(-2,RULES_UNSETTLED): the caller's fail() then shows no finding at all, only
// errorText's sentence and a retry, so no list mixes rule sets or shows one the server has left. changed: the rule
// set changed while the list was loading (the view says so in RULES_CHANGED_TEXT).
const RULES_RESTARTS=2, RULES_UNSETTLED="rules_unsettled";
const RULES_CHANGED_TEXT="The rule set changed while this list was loading, so the list was loaded again from the start.";
function rulesKey(r){const v=function(x){return (x===undefined||x===null)?"":String(x);};
  return v(r&&r.rules_rev)+"|"+v(r&&r.rules_state);}
function rulesChangedLine(changed){return changed?el("p",{class:"warnline",text:RULES_CHANGED_TEXT}):null;}
async function loadAllFindings(params,stale){
  let items=[],next=null,pages=0,first=null,changed=false,restarts=0;
  for(;;){
    const r=await api("/findings",next===null?params:Object.assign({},params,{before:next}));
    if(stale())return null;
    if(first!==null&&rulesKey(r)!==rulesKey(first)){
      changed=true;
      if(restarts>=RULES_RESTARTS)throw new ApiError(-2,RULES_UNSETTLED);
      restarts++;items=[];next=null;pages=0;first=null;continue;
    }
    if(first===null)first=r;
    items=items.concat(Array.isArray(r&&r.items)?r.items:[]);
    next=(r&&r.next_before!==undefined&&r.next_before!==null&&r.next_before!=="")?r.next_before:null;
    pages++;
    if(next===null||pages>=GROUP_PAGES)break;
  }
  return {items:items,next:next,first:first,changed:changed};
}
// The distinct games of a list of findings (a finding with no game counts once on its own).
function gamesIn(list){const s={};list.forEach(function(f){s[(f.game&&f.game.match_id)?"g"+f.game.match_id:"f"+f.id]=1;});return Object.keys(s).length;}
// One group per check, the rarest check first: games fired over games judged, from the cheat list of the view's
// window and the finding's rule set. Checks the cheat list cannot rate come after, fewest games first. With
// pluginFirst, a group of plugin findings stands before all of them.
function groupByCheck(items,pluginFirst){
  const by={},keys=[];
  items.forEach(function(f){const k=String((f.check&&f.check.rule_id)||"?");if(!by[k]){by[k]=[];keys.push(k);}by[k].push(f);});
  function plug(k){return (pluginFirst&&by[k].some(function(f){return !!f.plugin;}))?0:1;}
  const rar={};keys.forEach(function(k){rar[k]=rarityOf(k,by[k][0].rules_rev);});
  keys.sort(function(a,b){const ra=rar[a],rb=rar[b];
    return (plug(a)-plug(b))||((ra===null)-(rb===null))||((ra!==null&&rb!==null)?ra-rb:0)||(gamesIn(by[a])-gamesIn(by[b]))||(a<b?-1:1);});
  return keys.map(function(k){return by[k];});
}
async function groupedFindings(box,F,stale){
  const params={days:F.days,cheat:F.cheat,player:F.player,flags_only:F.flags_only?"1":"0",limit:200};
  let res;
  try{res=await loadAllFindings(params,stale);}catch(e){fail(stale,box,"findings",e);return;}
  if(!res)return;
  const items=res.items,next=res.next;
  clear(box);
  add(box,rulesChangedLine(res.changed));
  if(!items.length){box.appendChild(rulesBox(res.first)||noFindingsBox(F));return;}
  const groups=groupByCheck(items,false);
  add(box,el("p",{text:plural(items.length,"finding","findings")+" from "+plural(groups.length,"check","checks")+" on games that ended in the last "+F.days+" days"+
    (next!==null?". These are the newest "+fmtInt(items.length)+"; older ones were not loaded, so the counts below stop there":"")+"."}));
  groups.forEach(function(list){add(box,findingGroup(list));});
}
// closed: the group starts closed whatever its size (the player view's "Other findings" list).
function findingGroup(list,closed){
  const c=list[0].check||{};
  const games={};list.forEach(function(f){if(f.game&&f.game.match_id)games[f.game.match_id]=1;});
  const det=el("details",{class:"grp"});
  const shut=closed===true||list.length>GROUP_OPEN_MAX;
  add(det,el("summary",{},[gradeBadge(gradeOf(c)),el("span",{class:"t",text:checkTitle(c)}),
    el("span",{class:"muted small",text:"  "+(c.cheat_name||cheatName(c.cheat))}),
    c.rule_id?el("span",{class:"mono muted small rid",text:String(c.rule_id)}):null,labelUnder(c),
    el("div",{},[el("strong",{text:plural(list.length,"finding","findings")+" in "+plural(Object.keys(games).length,"game","games")}),
      shut?el("span",{class:"muted small",text:"   closed: open it to see every row"}):null]),
    worthLine(c.rule_id,list[0].rules_rev),groupPlayers(list)]));
  const body=el("div",{class:"body"});add(det,body);
  function fill(){if(!body.firstChild)body.appendChild(findingsTable(list,true));}
  if(!shut){det.open=true;fill();}
  on(det,"toggle",function(){if(det.open)fill();});
  return det;
}
// The players of one group with their counts, in the words the server's answer allows.
// Each count is of distinct GAMES (a finding is never counted as a game); a finding with no game is counted apart.
// A game counts ONCE for a player, under its strongest class: the /players answer's own order (about them, from
// their record, nobody named), then "saw it", which that answer does not count at all.
const GAME_CLASS_ORDER=["marked","source","open","witness"];
function groupPlayers(list){
  const t={},ids=[];
  list.forEach(function(f){const st=aboutState(f);const gk=(f.game&&f.game.match_id)?String(f.game.match_id):null;
    (Array.isArray(f.players)?f.players:[]).forEach(function(p){
    const id=String((p&&(p.steam_id||p.name))||"");if(!id)return;
    if(!t[id]){t[id]={p:p,games:{},nogame:0};ids.push(id);}
    const r=roleOf(p,f);const cls=r?r:(st!=="named"?"open":null);
    if(!cls)return;
    if(gk){const gs=t[id].games;(gs[gk]=gs[gk]||{})[cls]=1;}else t[id].nogame++;});});
  const c={};ids.forEach(function(id){const x=t[id],k={marked:0,witness:0,source:0,open:0,nogame:x.nogame};
    Object.keys(x.games).forEach(function(gk){for(const cl of GAME_CLASS_ORDER)if(x.games[gk][cl]){k[cl]++;break;}});
    c[id]=k;});
  const shown=ids.filter(function(id){const x=c[id];return x.marked||x.source||x.witness||x.open||x.nogame;});
  shown.sort(function(a,b){const x=c[a],y=c[b];return (y.marked-x.marked)||(y.source-x.source)||(y.witness-x.witness)||(y.open-x.open)||(a<b?-1:1);});
  const parts=shown.slice(0,8).map(function(id){const x=c[id];const w=[];
    if(x.marked)w.push("about them in "+plural(x.marked,"game","games"));
    if(x.source)w.push("from their record in "+plural(x.source,"game","games"));
    if(x.witness)w.push("saw it in "+plural(x.witness,"game","games"));
    if(x.open)w.push("nobody named in "+plural(x.open,"game","games"));
    if(x.nogame)w.push(plural(x.nogame,"finding","findings")+" with no game");
    x.p=t[id].p;
    return el("span",{style:"margin-right:16px;display:inline-block"},[el("strong",{text:x.p.name||x.p.steam_id}),": "+w.join(", ")]);});
  if(shown.length>8)parts.push(el("span",{class:"muted",text:"and "+plural(shown.length-8,"more player","more players")}));
  return parts.length?el("div",{class:"small"},[el("span",{class:"muted",text:"Players: "})].concat(parts)):null;
}

// A total drawn from a cut read: "at least N".
function atLeast(v,partial){return (partial?"at least ":"")+fmtInt(v);}
// A count of ONE CLASS of games (from their record, names nobody) drawn from a cut read is not a lower bound:
// an older finding about the player moves its game into the named count, so the number can also fall. It says
// what was read instead of "at least".
function readCount(v,partial){return fmtInt(v)+(partial?" among the findings read":"");}
// The player answer's three counts of games are exclusive: a game counts once, in the first class that fits.
const GAMES_SOURCE_WORDS="games with a finding raised from their record (which player it is about is not recorded) and none about this player";
const GAMES_UNNAMED_WORDS="games with a finding that names nobody and none about this player or raised from their record";
const READ_COUNT_NOTE="A count that says \"among the findings read\" counts only the newest 5,000 findings: a game in it may move to another count once older findings are read.";
// An empty list that was cut says what was read: lead + "; M more were not read." (or "older ones were not read"
// when the whole count is unknown).
function readNote(lead,shown,total){const m=(total!==null&&total>shown)?total-shown:null;
  return lead+"; "+(m===null?"older ones were not read.":fmtInt(m)+(shown>0?" more":"")+(m===1?" was":" were")+" not read.");}

// ── Players tab.
async function viewPlayers(stale){
  const days=S.playersDays;
  add(viewEl,[el("h2",{text:"Players ranked by games with a finding about them"}),
    el("p",{class:"lead muted",text:"Three counts of games stand apart: games with a finding the server says is about this player; games with a finding raised from this player's record that does not say which of the two players it is about; and games with a finding that names nobody. Each game counts once, in the first that fits. Only the first points at the player."}),
    el("div",{class:"filters"},[el("label",{class:"f"},["Window",daysSelect(days,[7,30,90],function(d){go({playersDays:d});},"Games that ended in the window, for the player ranking")])])]);
  const box=el("div");add(viewEl,box);box.appendChild(loadingBox("the player ranking"));
  let r;
  try{r=await api("/players",{days:days,limit:100});}catch(e){fail(stale,box,"the player ranking",e);return;}
  if(stale())return;clear(box);
  const list=Array.isArray(r.players)?r.players:[];
  if(!list.length){box.appendChild(rulesBox(r)||(r.scan_capped===true?emptyBox("No player is named among the newest 5,000 findings that were read; older ones were not read."):
    emptyBox("No player has a finding on games that ended in the last "+days+" days.","Either nothing fired, or no game was judged in this window.")));return;}
  const tb=el("tbody");
  // One heading for the whole column: with the checks heading (games about them), every row shows only its
  // checks that name the player; a row without one shows none, never its by-cheat counts of every kind.
  const byCheck=list.some(function(p){return Array.isArray(p.by_check)&&p.by_check.length;});
  list.forEach(function(p,i){
    const played=num(p.games_played);
    const v3=num(p.games_named)!==null;
    // Before CONTRACT v3 the server sent one count that mixed the three; it is shown as such, never as "about them".
    const gn=v3?num(p.games_named):null, gs=v3?num(p.games_source):null, gu=v3?num(p.games_unnamed):null;
    const share=(gn!==null&&played)?100*gn/played:null;
    const by=el("td",{"data-label":byCheck?"Checks":"By cheat"});
    const bc=p.by_cheat;
    // With the optional by_check (the rarest check first, at most 4), the chips name the checks.
    const bk=Array.isArray(p.by_check)?p.by_check.filter(function(x){return x&&typeof x==="object"&&num(x.games);}).slice(0,4):[];
    if(byCheck)bk.forEach(function(x){add(by,el("span",{class:"chip bychk",title:x.rule_id?String(x.rule_id):null},
      [gradeBadge(gradeOf({grade:x.grade,rule_id:x.rule_id})),String(x.label||x.rule_id||"unknown check")+": "+plural(x.games,"game","games")]));});
    else if(bc&&typeof bc==="object"&&!Array.isArray(bc))
      CHEAT_KEYS.concat(Object.keys(bc).filter(function(k){return CHEAT_KEYS.indexOf(k)<0;})).forEach(function(k){
        if(num(bc[k]))add(by,el("span",{class:"chip",text:cheatName(k)+": "+plural(bc[k],"game","games")}));});
    add(tb,el("tr",{},[el("td",{class:"num","data-label":"Rank",text:String(i+1)}),
      el("td",{"data-label":"Player"},[playerButton(p),el("div",{class:"mono muted",text:p.steam_id||""})]),
      el("td",{class:"num","data-label":"Games played",text:fmtInt(played)}),
      v3?el("td",{class:"num","data-label":"About them"},[el("strong",{text:fmtInt(gn)}),share!==null?el("div",{class:"small muted",text:pctText(share)+" of their games"}):null])
        :el("td",{class:"num","data-label":"About them",text:"not sent"}),
      el("td",{class:"num","data-label":"From their record, none about them",text:v3?fmtInt(gs):"not sent"}),
      el("td",{class:"num","data-label":"Names nobody, none about them or from their record",text:v3?fmtInt(gu):"not sent"}),
      by,
      el("td",{class:"num","data-label":"Posted to admins",text:fmtInt(p.flags)})]));
  });
  if(list.some(function(p){return num(p.games_named)===null;}))box.appendChild(emptyBox("The server sent one mixed count of games for these players, not the three counts.",
    "Its count of games with a finding is in the player's own view; it is not shown here as \"about them\"."));
  box.appendChild(el("table",{class:"resp"},[el("thead",{},el("tr",{},[el("th",{class:"num",text:"#"}),el("th",{text:"Player"}),
    el("th",{class:"num",text:"Games played"}),el("th",{class:"num",text:"Games with a finding about them"}),
    el("th",{class:"num",text:"Games with a finding from their record, whom not recorded, and none about them"}),el("th",{class:"num",text:"Games with a finding that names nobody, and none about them or from their record"}),
    el("th",{text:byCheck?"Checks, the rarest first (games about them)":"By cheat (games with a finding, whomever it is about)"}),el("th",{class:"num",text:"Posted to admins"})])),tb]));
  // A capped scan: the counts about them and the checks can only grow; the two other classes can also fall.
  if(r.scan_capped===true)box.appendChild(el("p",{class:"small warnline",text:"The server stopped counting at its limit (the newest 5,000 findings), so the counts about them may be short, and a game counted as from their record or as naming nobody may move to another count once older findings are read."}));
}

/// ── One player over time.
// A flag row says whether it is about this player (about_this_player true or false); a row that does not say
// (null, or an older answer without the word) is only "on a game this player took part in".
function flagItems(list){return el("ul",{},list.map(function(fl){return el("li",{},["Posted ",timeEl(fl.created_at,{ago:true}),
    fl.reviewed_at?el("span",{},[", reviewed ",timeEl(fl.reviewed_at)]):", not reviewed yet","  ",gameButton({match_id:fl.match_id})]);}));}
async function viewPlayer(id,stale){
  add(viewEl,[backButton(),loadingBox("this player")]);
  let r,ch;
  try{ch=await cheatsFor(90);}catch(e){render();return;}
  if(stale())return;
  try{r=await api("/player",{id:id,days:90});}catch(e){fail(stale,viewEl,"this player",e,backButton());return;}
  if(stale())return;clear(viewEl);
  CHEATS=ch;
  const p=r.player||{};
  const days=num(r.days)||90;
  const flags=Array.isArray(r.flags)?r.flags.filter(function(x){return x&&typeof x==="object";}):[];
  const fa=flags.filter(function(x){return x.about_this_player===true;});
  const fo=flags.filter(function(x){return x.about_this_player===false;});
  const fu=flags.filter(function(x){return x.about_this_player!==true&&x.about_this_player!==false;});
  const said=fa.length+fo.length>0;
  const gj=r.games_judged;
  add(viewEl,[backButton(),el("h2",{},[p.name||"Unknown player","  ",el("span",{class:"mono muted",text:p.steam_id||id})]),
    el("p",{class:"muted",text:"Games that ended in the last "+days+" days."})]);
  add(viewEl,rulesBox(r));
  // totals_partial: the server read only the newest SITTING_SCAN (5,000) findings of the player's games, so every
  // total drawn from them (tiles, per-cheat, plugins) is a lower bound and says "at least".
  const part=r.totals_partial===true;
  const plug=pluginBlock(Array.isArray(r.plugins)?r.plugins.map(function(x){return Object.assign({},x,{steam_id:p.steam_id,name:p.name});}):[],true,
    part?"only the newest 5,000 findings were read":"");
  if(plug)add(viewEl,plug);
  const v3=num(r.games_named)!==null;
  // flags_total is the whole count; the rows are the newest of them.
  const ftot=num(r.flags_total), fcut=ftot!==null&&ftot>flags.length;
  add(viewEl,el("div",{class:"tiles"},[tile(fmtInt(r.games_played),"ranked 1v1 games played"),
    tile(fmtInt(num(r.games_judged_any)),"games judged"+(gj&&typeof gj==="object"?" (by kind of evidence: "+laneKeys(gj).map(function(k){return laneName(k).replace(" evidence","")+" "+fmtInt(gj[k]);}).join(", ")+")":"")),
    v3?tile(atLeast(r.games_named,part),"games with a finding about this player"):null,
    // The server counts each game once, in the first class that fits (about them, from their record, names
    // nobody): the captions of the two later classes say that the game holds no finding of an earlier class.
    v3?tile(readCount(r.games_source,part),GAMES_SOURCE_WORDS):null,
    v3?tile(readCount(r.games_unnamed,part),GAMES_UNNAMED_WORDS):null,
    said?tile((fcut?"at least ":"")+fmtInt(fa.length),"flags about this player posted to admins"):tile(fmtInt(fcut?ftot:flags.length),"flags posted on games this player took part in")]));
  if(part)add(viewEl,el("p",{class:"small warnline",text:"A count that says \"at least\" may be short: only the newest 5,000 findings were read."}));
  if(part&&v3)add(viewEl,el("p",{class:"small warnline",text:READ_COUNT_NOTE}));
  add(viewEl,el("div",{},[button("Show these findings in the Findings tab",function(){go({tab:"findings",view:null,f:Object.assign({},FDEF,{days:90,player:p.steam_id||id})});},"btn")]));
  const by=Array.isArray(r.by_cheat)?r.by_cheat.filter(function(b){return b&&typeof b==="object";}):[];
  // A table headed as about this player holds only the games whose finding names this player (games_named);
  // the games whose finding names nobody stand apart under their own heading. An older answer without the three
  // counts shows its mixed counts under a heading that says so, never as "about this player".
  const bv3=by.length>0&&by.every(function(b){return num(b.games_named)!==null;});
  // moves: the cells count one class of games (they can fall when older findings are read), not a lower bound.
  function byTable(heads,cells,moves){const tb=el("tbody");by.forEach(function(b){const vs=cells(b);
      add(tb,el("tr",{class:vs.some(function(v){return num(v);})?"":"muted"},[el("td",{"data-label":"Cheat",text:b.name||cheatName(b.key)})]
        .concat(vs.map(function(v,i){return el("td",{class:"num","data-label":heads[i],text:moves?readCount(v,part):atLeast(v,part)});}))));});
    // Short columns fit a phone, so these stay tables at every width.
    return el("table",{class:"narrow"},[el("thead",{},el("tr",{},[el("th",{text:"Cheat"})].concat(heads.map(function(h){return el("th",{class:"num",text:h});})))),tb]);}
  if(!by.length){add(viewEl,el("h3",{style:"margin-top:16px",text:"By cheat, in your order"}));add(viewEl,emptyBox("The server sent no per-cheat totals."));}
  else if(bv3){
    add(viewEl,el("h3",{style:"margin-top:16px",text:"By cheat, in your order: games with a finding about this player"}));
    add(viewEl,byTable(["Games about this player"],function(b){return [b.games_named];}));
    add(viewEl,el("h3",{style:"margin-top:16px",text:"By cheat: this player's games with a finding that names nobody and none about this player"}));
    add(viewEl,el("p",{class:"small muted",text:"These findings do not say which player they are about, so they are not counted above. Each game counts once, in the first count that fits: about this player, then raised from their record, then names nobody."}));
    add(viewEl,byTable(["From their record, none about them","Names nobody, none about them or from their record"],function(b){return [b.games_source,b.games_unnamed];},true));
  }else{
    add(viewEl,el("h3",{style:"margin-top:16px",text:"By cheat, in your order (findings of this player's games, whomever they are about)"}));
    add(viewEl,el("p",{class:"small muted",text:"The server sent one mixed count per cheat, not the three counts; it is not shown as about this player."}));
    add(viewEl,byTable(["Findings","Games"],function(b){return [b.findings,b.games];}));
  }
  // The flags headings carry the whole count: "showing N of M" when cut, else the total.
  const fline=fcut?el("p",{class:"small warnline",text:"Showing "+fmtInt(flags.length)+" of "+fmtInt(ftot)+" flags posted on games this player took part in."}):
    ((ftot!==null&&ftot>0)?el("p",{class:"small muted",text:plural(ftot,"flag","flags")+" posted on games this player took part in, in all."}):null);
  const fnone=function(){return el("p",{class:"muted",text:fcut?readNote("None among the newest "+plural(flags.length,"flag","flags"),flags.length,ftot):"None in this window."});};
  if(said){
    add(viewEl,el("h3",{style:"margin-top:16px",text:"Posted to admins about this player"}));
    if(fline)add(viewEl,fline);
    add(viewEl,fa.length?flagItems(fa):fnone());
    if(fo.length){add(viewEl,el("h3",{style:"margin-top:16px",text:"Posted to admins about the other player"}));
      add(viewEl,el("p",{class:"small muted",text:"Posted for games this player took part in; the server says each one is about the other player."}));
      add(viewEl,flagItems(fo));}
  }
  if(fu.length||!said){
    add(viewEl,el("h3",{style:"margin-top:16px",text:"Flags on games this player took part in"}));
    if(fline&&!said)add(viewEl,fline);
    if(fu.length){add(viewEl,el("p",{class:"small muted",text:"The server does not say which player each of these is about."}));add(viewEl,flagItems(fu));}
    else add(viewEl,fnone());
  }
  const box=el("div");add(viewEl,box);box.appendChild(loadingBox("this player's findings"));
  await playerFindings(box,p.steam_id||id,p.name||p.steam_id||id,days,r,stale);
}
// The player's findings, grouped as the Findings tab groups them (pages of /findings for this player's games
// and the view's window), in three lists: the findings that name this player; the findings that name the other
// player; and the findings that name nobody (about_state not "named", unreadable, or no player marked true).
async function playerFindings(box,sid,name,days,r,stale){
  let res;
  try{res=await loadAllFindings({days:days,player:sid,flags_only:"0",limit:200},stale);}
  catch(e){fail(stale,box,"this player's findings",e);return;}
  if(!res)return;
  clear(box);
  add(box,rulesChangedLine(res.changed));
  const mine=[],other=[],nobody=[];
  // Each list holds every finding that marks its player: a finding that marks both players stands in both.
  res.items.forEach(function(f){
    const st=aboutState(f);
    if(st!=="named"){nobody.push(f);return;}
    // A "named" finding marks at least one player (aboutState), so it lands in one list or both, never none.
    const ps=Array.isArray(f.players)?f.players:[];
    const marks=function(q){return !!q&&roleOf(q,f)==="marked";};
    const mk=ps.some(function(q){return marks(q)&&q.steam_id===sid;});
    const ot=ps.some(function(q){return marks(q)&&q.steam_id!==sid;});
    if(mk)mine.push(f);
    if(ot)other.push(f);});
  // The /player answer's findings_total counts the findings of ITS rule set. It is this list's total only when
  // the list was read under that same rule set and never started again; otherwise the list stands on its own
  // pages (the /findings pages carry no total), so a cut rests on next_before alone.
  const sameRules=!res.changed&&res.first!==null&&rulesKey(r)===rulesKey(res.first);
  const total=sameRules?num(r&&r.findings_total):null;
  // A list cut by the page limit or by the server's total clears nobody: each empty list says what was read.
  const n=res.items.length, cut=res.next!==null||(total!==null&&total>n);
  const noneOf=function(tail){return emptyBox(readNote("None among the newest "+plural(n,"finding","findings")+" of "+name+"'s games"+tail,n,total));};
  const more=res.next!==null?" These are the newest "+fmtInt(res.items.length)+" findings of their games; older ones were not loaded.":"";
  add(box,el("h3",{style:"margin-top:16px",text:"Findings about "+name}));
  if(total!==null&&total>res.items.length)add(box,el("p",{class:"warnline",text:"Showing "+fmtInt(res.items.length)+" of "+fmtInt(total)+" findings of this player's games."}));
  add(box,el("p",{class:"small muted",text:"Findings the server says are about this player, one group per check: plugin findings first, then the rarest check first."+more}));
  if(!res.items.length){
    const gja=num(r&&r.games_judged_any), anyJudged=gja!==null?gja>0:!!maxOf(r&&r.games_judged);
    box.appendChild(rulesBox(r)||rulesBox(res.first)||(cut?emptyBox(readNote("No finding of "+name+"'s games was loaded",0,total))
      :emptyBox(anyJudged?"Nothing fired on this player in this window.":"No game of this player was judged in this window.")));return;}
  if(!mine.length)box.appendChild(cut?noneOf(" says it is about "+name):emptyBox("No finding on games that ended in the last "+days+" days says it is about "+name+"."));
  else groupByCheck(mine,true).forEach(function(list){add(box,findingGroup(list));});
  add(box,el("h3",{style:"margin-top:16px",text:"Findings about the other player in "+name+"'s games"}));
  add(box,el("p",{class:"lead",text:"These name the other player. In some of them "+name+"'s record saw it happen."}));
  if(!other.length)box.appendChild(cut?noneOf(" names the other player"):emptyBox("None in this window."));
  else groupByCheck(other,false).forEach(function(list){add(box,findingGroup(list,true));});
  add(box,el("h3",{style:"margin-top:16px",text:"In this player's games, nobody named"}));
  add(box,el("p",{class:"lead",text:"These do not say which player they are about, so they are not about "+name+" until you look."}));
  if(!nobody.length)box.appendChild(cut?noneOf(" names nobody"):emptyBox("None in this window."));
  else groupByCheck(nobody,false).forEach(function(list){add(box,findingGroup(list,true));});
}
// ── One game, both players side by side.
// The game and player views borrow each check's rate from the cheat list of their own window (cheatsFor); a
// failure there only drops the rate lines (a 401 still shows on the view's own read).
// whoLine: in a game's shared panel, the words for whose record raised it and whom it is about.
// sid: in a player's column, that player's own plugin names.
function findingCard(f,whoLine,sid){
  const c=f.check||{};
  let who=null;
  if(whoLine){
    const ps=Array.isArray(f.players)?f.players:[];
    const from=ps.filter(function(p){return roleOf(p,f)==="source";})[0];
    who=el("div",{class:"small"},from?[el("span",{class:"chip source",text:"raised from "+(from.name||from.steam_id||"one player")+"'s record"}),aboutNote(f)]
      :[el("span",{class:"muted",text:aboutNote(f)})]);
  }
  const me=sid?(Array.isArray(f.players)?f.players:[]).filter(function(q){return q&&q.steam_id===sid;})[0]:null;
  return el("div",{class:"finding "+gradeOf(c)},[
    el("div",{},[gradeBadge(gradeOf(c)),el("strong",{text:checkTitle(c)}),
      el("span",{class:"muted small",text:"  "+(c.cheat_name||cheatName(c.cheat))})]),labelUnder(c),
    worthLine(c.rule_id,f.rules_rev),who,me?pluginLine(f,me):null].concat(whatItSaw(f),[f.flag?el("div",{},[postedChip(f)]):null]));
}
async function viewGame(id,stale){
  add(viewEl,[backButton(),loadingBox("this game")]);
  let r,ch;
  try{ch=await cheatsFor(30);}catch(e){render();return;}
  if(stale())return;
  try{r=await api("/game",{match_id:id});}catch(e){fail(stale,viewEl,"this game",e,backButton());return;}
  if(stale())return;clear(viewEl);
  CHEATS=ch;
  const g=r.game||{};
  const cols=Array.isArray(r.columns)?r.columns:[];
  const rounds=Array.isArray(g.rounds)?g.rounds:null;
  const names=cols.map(function(c){return (c.player&&(c.player.name||c.player.steam_id))||"unknown player";});
  // Every finding the answer holds, once. A finding stands in the column of EVERY player it names (marked true
  // in a "named" finding); one that names nobody stands in the shared panel, whichever list it came in.
  const seen={},shared=[],about=cols.map(function(){return [];}),wit=cols.map(function(){return [];});
  function key(f){return (f&&f.id!==undefined&&f.id!==null)?"i"+f.id:null;}
  function place(f){
    if(!f||typeof f!=="object")return;
    const k=key(f);if(k&&seen[k])return;if(k)seen[k]=1;
    const ps=Array.isArray(f.players)?f.players:[];
    const at=[];
    cols.forEach(function(col,i){const sid=col.player&&col.player.steam_id;
      const me=ps.filter(function(q){return q&&q.steam_id===sid;})[0];if(roleOf(me,f)==="marked")at.push(i);});
    if(at.length)at.forEach(function(i){about[i].push(f);});else shared.push(f);
  }
  cols.forEach(function(col){(Array.isArray(col.findings)?col.findings:[]).forEach(place);});
  (Array.isArray(r.both)?r.both:[]).forEach(place);
  cols.forEach(function(col,i){const sid=col.player&&col.player.steam_id;
    (Array.isArray(col.witnessed)?col.witnessed:[]).forEach(function(f){
      if(!f||typeof f!=="object")return;
      const me=(Array.isArray(f.players)?f.players:[]).filter(function(q){return q&&q.steam_id===sid;})[0];
      if(roleOf(me,f)==="witness")wit[i].push(f);else place(f);
      const k=key(f);if(k)seen[k]=1;});});
  const shown=Object.keys(seen).length;
  const total=num(r.findings_total);
  // The answer holds only the newest findings of the game: a cut list clears nobody (each count is "at least").
  const gcut=total!==null&&total>shown, least=gcut?"at least ":"";
  const counts=cols.map(function(c,i){return least+plural(about[i].length,"finding","findings")+" about "+names[i];});
  if(shared.length)counts.push(least+plural(shared.length,"finding","findings")+" that do"+(shared.length===1?"es":"")+" not say which player");
  add(viewEl,[backButton(),el("h2",{},[names.length===2?names[0]+" against "+names[1]:"Game","  ",el("span",{class:"mono muted",text:g.code||g.match_id||id})]),
    el("p",{},[modeText(g.mode)+(rounds&&rounds.length===2?", rounds "+rounds[0]+" to "+rounds[1]:"")+", ended ",timeEl(g.ended_at,{ago:true,none:"at an unknown time"}),"."]),
    el("p",{class:"rendered",text:counts.join("; ")+"."}),
    (total!==null&&total>shown)?el("p",{class:"warnline",text:"Showing "+fmtInt(shown)+" of "+fmtInt(total)+" findings of this game."}):null,
    g.match_id?el("div",{class:"mono muted small",text:"match "+g.match_id}):null]);
  add(viewEl,rulesBox(r));
  const flags=Array.isArray(r.flags)?r.flags:[];
  const gft=num(r.flags_total);
  // A heading over the flags shows how many there are (flags_total when the answer sends it).
  const gfn=Math.max(gft===null?0:gft,flags.length);
  if(gfn>0)add(viewEl,el("h3",{text:plural(gfn,"flag","flags")+" posted to admins for this game"}));
  if(gft!==null&&gft>flags.length)add(viewEl,el("p",{class:"warnline",text:"Showing "+fmtInt(flags.length)+" of "+fmtInt(gft)+" flags posted to admins for this game."}));
  flags.forEach(function(fl){add(viewEl,el("p",{},[el("span",{class:"chip posted",text:"Posted to admins"}),"Posted ",timeEl(fl.created_at,{ago:true}),
    fl.reviewed_at?el("span",{},[", reviewed ",timeEl(fl.reviewed_at)]):", not reviewed yet","."]));});
  const jd=r.judged||{};
  // A lane counts as judged only when its row carries the rule set that judged it.
  if(laneKeys(jd).length)add(viewEl,el("p",{class:"small muted",text:"Judged: "+laneKeys(jd).map(function(k){
    return laneName(k)+((jd[k]&&jd[k].rev)?" yes":" not judged");}).join(", ")+"."}));
  if(shared.length){add(viewEl,el("div",{class:"panel"},[el("h3",{text:"Findings that do not say which player they are about"}),
    el("p",{class:"small muted",text:"They stand here, between the two players, because the server did not record which of them they are about."})]
    .concat(shared.map(function(f){return findingCard(f,true);}))));}
  if(!cols.length){add(viewEl,emptyBox("The server sent no players for this game."));return;}
  const grid=el("div",{class:"grid2"});
  cols.forEach(function(col,i){
    const p=col.player||{};
    const fs=about[i];
    const box=el("section",{class:"col"+(fs.length?" marked":""),"aria-label":p.name||p.steam_id||"player"},[
      el("h3",{},[playerButton(p),
        fs.length?el("span",{class:"chip marked",style:"margin-left:8px",text:least+plural(fs.length,"finding","findings")}):el("span",{class:"chip",style:"margin-left:8px",text:gcut?"none among the newest "+fmtInt(shown):(shared.length?"none names them":"no findings")})]),
      el("div",{class:"mono muted",text:(p.side?p.side+"  ":"")+(p.steam_id||"")})]);
    add(box,el("h3",{style:"margin-top:12px",text:"Findings about this player"}));
    // A finding that does not say whom it is about (unreadable, raised from a record, or naming nobody) may be
    // about this player: with one in the game, the column clears nobody; it says what the list holds.
    if(!fs.length)add(box,el("p",{class:"muted",text:gcut?readNote("None among the newest "+plural(shown,"finding","findings")+" of this game names this player",shown,total)
      :shared.length?"No finding of this game says it is about this player; "+(shared.length===1?"1 finding does not say which player it is about (shown above).":
        fmtInt(shared.length)+" findings do not say which player they are about (shown above).")
      :"No check fired on this player in this game."}));
    fs.forEach(function(f){add(box,findingCard(f,false,p.steam_id));});
    if(wit[i].length){add(box,el("h3",{style:"margin-top:12px",text:"Seen by this player's record, about the other player"}));
      wit[i].forEach(function(f){add(box,findingCard(f));});}
    add(box,el("h3",{style:"margin-top:14px",text:"Evidence from this player's client"}));
    const lanes=col.lanes||{};
    const keys=laneKeys(lanes);
    if(!keys.length)add(box,el("p",{class:"muted",text:"The server sent no evidence summary for this player."}));
    keys.forEach(function(k){
      const l=lanes[k]||{};
      const got=l.record===true;
      add(box,el("div",{class:"lane"+(got?"":" missing")},[el("div",{class:"lt"},[el("strong",{text:laneName(k)})," ",
          got?el("span",{class:"muted"},["arrived ",timeEl(l.received_at,{none:"(time not recorded)"}),l.mod_version?" from mod "+l.mod_version:""]):"nothing arrived"]),
        el("div",{class:"small muted",text:LANE_WORDS[k]||""}),
        l.conflict?el("div",{class:"warnline small",text:"Two records for this game disagree."}):null]));
    });
    grid.appendChild(box);
  });
  add(viewEl,grid);
}

// ── Boot.
try{history.replaceState(snap(),"",navUrl());}catch(e){}
if(LOGGED_OUT){render();}
else{buildTabs();
  // One request per answer: the overview view reads /overview itself and draws the strip from it, so the strip
  // asks for it only when the first view is another one (and asks first, so that view can wait on that answer).
  if(S.view||S.tab!=="overview")loadStrip();
  render();
  setInterval(function(){if(!LOGGED_OUT&&!HTTPS_ONLY&&document.visibilityState==="visible")loadStrip();},120000);}
})();
</script>
</body></html>
"""

# The served page, exactly as written above: it holds no demo of any kind.
CHEAT_PAGE_HTML = _PAGE

# The demo-only block that demo_page_html() puts in front of the page's own code (after "use strict"). It never
# reaches CHEAT_PAGE_HTML. It answers the page's fetch calls from the embedded made-up month (150 ms later, filtered
# as the server would), turns the fragment word "demo" into a stand-in session, and shows a DEMO badge.
_CP_HTML_DEMO_BLOCK = r"""(function(){
const DEMO_RAW=/*DEMO_DATA*/null;
if(DEMO_RAW===null)return;
// A value written once and used in many places arrives as "@r:<n>" (DEMO_RAW.refs[n]); times are relative.
const DEMO_REFS=Array.isArray(DEMO_RAW.refs)?DEMO_RAW.refs:[];
function resolveDemo(v,now){
  if(typeof v==="string"){
    if(v.indexOf("@r:")===0)return resolveDemo(DEMO_REFS[Number(v.slice(3))],now);
    if(v.indexOf("@s-")===0)return new Date(now-Number(v.slice(3))*1000).toISOString();
    if(v.indexOf("@day-")===0)return new Date(now-Number(v.slice(5))*86400000).toISOString().slice(0,10);
    return v;
  }
  if(Array.isArray(v))return v.map(function(x){return resolveDemo(x,now);});
  if(v&&typeof v==="object"){const o={};for(const k of Object.keys(v))o[k]=resolveDemo(v[k],now);return o;}
  return v;
}
const DD=resolveDemo(DEMO_RAW.data,Date.now());
function dnum(v){if(v===null||v===undefined||v==="")return null;const x=Number(v);return isFinite(x)?x:null;}
function expand(ids){const byId={};DD.findings.forEach(function(f){byId[f.id]=f;});
  return (ids||[]).map(function(i){return byId[i];}).filter(function(f){return f;});}
function pick(path,p){
  if(path==="/overview")return DD.overview;
  if(path==="/cheats")return DD.cheats;
  if(path==="/players")return DD.players;
  if(path==="/game"){const g=DD.games[p.match_id];if(!g)return null;
    return Object.assign({},g,{both:expand(g.both),columns:g.columns.map(function(c){return Object.assign({},c,{findings:expand(c.findings),witnessed:expand(c.witnessed)});})});}
  if(path==="/player"){const g=DD.player[p.id];if(!g)return null;return Object.assign({},g,{findings:expand(g.findings)});}
  if(path==="/findings"){
    const days=dnum(p.days)||30, cut=Date.now()-days*86400000, lim=Math.min(dnum(p.limit)||50,200), before=dnum(p.before);
    const items=DD.findings.filter(function(f){
      if(new Date(f.found_at).getTime()<cut)return false;
      if(p.cheat&&f.check.cheat!==p.cheat)return false;
      if(p.rule&&f.check.rule_id!==p.rule)return false;
      if(String(p.flags_only)==="1"&&!f.flag)return false;
      if(p.player&&!f.players.some(function(q){return q.steam_id===p.player;}))return false;
      if(before!==null&&f.id>=before)return false;
      return true;});
    const pg=items.slice(0,lim);
    return {generated_at:new Date().toISOString(),limit:lim,items:pg,next_before:items.length>lim?pg[pg.length-1].id:null};
  }
  return null;
}
window.fetch=function(url){
  return new Promise(function(res){setTimeout(function(){
    const s=String(url),qi=s.indexOf("?"),base=qi<0?s:s.slice(0,qi);
    const p={};new URLSearchParams(qi<0?"":s.slice(qi+1)).forEach(function(v,k){p[k]=v;});
    const body=pick(base.slice(base.lastIndexOf("/")),p);
    const txt=JSON.stringify(body===null?{detail:"not_found"}:body);
    res({ok:body!==null,status:body===null?404:200,json:function(){return Promise.resolve(JSON.parse(txt));}});
  },150);});
};
const parts=String(location.hash||"").replace(/^#/,"").split("&");
if(parts.indexOf("demo")>=0)history.replaceState(null,"",location.pathname+location.search+"#"+
  parts.map(function(x){return x==="demo"?"t=made-up-session":x;}).join("&"));
document.title="DEMO - "+document.title;
const badge=document.createElement("div");
badge.setAttribute("style","position:fixed;top:6px;right:8px;z-index:9;background:#3a3010;color:#e8c060;"+
  "border:1px solid #6b5520;border-radius:4px;padding:1px 8px;font:700 12px sans-serif");
badge.textContent="DEMO: made-up data, no server";
document.body.appendChild(badge);
})();
"""


def demo_page_html():
    """The served page with the demo-only block in front of its own code, for the picture tools and the tests.

    No route calls this. Open the result with ``#demo`` (plus ``&tab=...``, ``&game=<id>`` or ``&player=<id>``).
    """
    anchor = '"use strict";\n'
    assert CHEAT_PAGE_HTML.count(anchor) == 1
    block = _CP_HTML_DEMO_BLOCK.replace("/*DEMO_DATA*/null", _demo_json(), 1)
    # The demo answers from made-up data and sends no request at all, so its copy (opened from a file by the
    # picture tools) takes the page's https test out. The served page keeps it whole.
    https_test = 'const IS_HTTPS=String(location.protocol||"").replace(/:$/,"").toLowerCase()==="https";'
    assert CHEAT_PAGE_HTML.count(https_test) == 1
    shell = CHEAT_PAGE_HTML.replace(https_test, "const IS_HTTPS=true;", 1)
    return shell.replace(anchor, anchor + block, 1)
