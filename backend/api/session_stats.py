"""The Session report's "Your play" part (SESSION-STATS-1): pure reshaping.

GET /api/v1/report?stats=1 carries, on each game object, a LIST `pstats`
of one part per participant of the session (FORM B, RULING-7: the asker's
own part first, then the others in the body's `players` order). Each part
is one flat object (no nested arrays, every list bounded by its record
limit) and names its player by `of`, the player's `id` in the body's
`players` list and nothing more. This module turns the one reader's answer
(combat_player_events.player_block_aim, REPORT-LEAD-1's R17, with
only_met=True and source="self") into a part, decides what is not there
(the state words) and attaches the parts under the envelope's bound.

It imports nothing at all: the route hands it the answers and its own wire
measure (a first-party module's import line is folded by name into every
route fingerprint that reaches the same name, so a module with no imports
moves no other route). Every player's numbers come from THAT player's own
record of the game, through the builder called once per participant with
source="self"; what one game measured about the other player is never
read here.

What the record's sender states and the page takes as measured (RULING-17
FIX 4): the omit counts and the reaction bit only take away (`cut`, no
reaction rows); a press's window length `len` decides whether the press
counts as matched to a contact and whether it was active at it; `hits` is
the number shown as the shots that reached the player, and a total under
the contacts the record kept is not sent. A sender's own false value changes
only what this page shows of that sender's own play: it moves no result,
rating, gold or stored row, and the page judges nothing.

State words, decided per part in this order (the client shows the words):
  "mode"  the game is not a ranked 1v1, the only mode that records this;
  "gone"  the body shows the player as a deleted account (pstats_live_id),
          or the player's record's lists are past their retention; the part
          carries no number at all;
  "none"  a ranked 1v1 with no record of that player's own game;
  "ok"    the bar and the tiles; `cut` 1 when the record cut presses or
          contacts at its limits;
  "omit"  the game's parts did not fit under the body's bound (attach_pstats()).
"""

PSTATS_WIRE_V = 2

PSTATS_OFF_CAP = 64        # presses that met a shot (b5_s carries 80, the builder answers 64)
PSTATS_RX_CAP = 48         # reaction rows (rx_s)
PSTATS_CYC_CAP = 160       # cycles
PSTATS_AIM_BINS = 16       # combat_measures AIM_EDGES


def pstats_lower_middle(values):
    """The lower middle of `values`: always an observed value; None when empty."""
    xs = sorted(int(v) for v in values)
    if not xs:
        return None
    return xs[(len(xs) - 1) // 2]


def _pstats_int_or_none(v):
    return None if v is None else int(v)


def _pstats_hits(contacts):
    """`hits`, the shots that reached the player: the record's own total as its
    sender measured it. A total under the count of the contacts the record
    kept for the same game contradicts the record's own rows and is not sent;
    the page then shows its absence form (RULING-17 FIX 4)."""
    total, listed = contacts.get("total"), contacts.get("listed")
    if total is None or (listed is not None and int(total) < int(listed)):
        return None
    return int(total)


def _pstats_aim(answer):
    vol = ((answer.get("aim") or {}).get("volley")) or None
    if not vol or not int(vol.get("n") or 0):
        return None
    hist = [int(x) for x in (vol.get("hist") or [])][:PSTATS_AIM_BINS]
    hist += [0] * (PSTATS_AIM_BINS - len(hist))
    return {"n": int(vol["n"]), "h": hist}


def _pstats_reaction(answer):
    rx = (answer.get("aim") or {}).get("reaction") or {}
    if not rx.get("collected"):
        return None
    rows = list(rx.get("rows") or ())[:PSTATS_RX_CAP]
    return {"on": [int(r["aim_on"]) for r in rows if r.get("aim_on") is not None],
            "first": [int(r["first"]) for r in rows if r.get("first") is not None]}


def _pstats_cycles(answer):
    """The complete cycles' unit counts and magazine sizes, each list over the
    cycles that measured it (D7: two independent middles), and their reloads.
    A cycle without a unit count, or without a magazine size (no gun snapshot
    applies to it), adds nothing to that list; a list with nothing in it is
    left out, and with neither list `cyc` is None (RULING-17 FIX 2: a missing
    measurement is never a 0)."""
    cyc = [c for c in (answer.get("cycles") or ())[:PSTATS_CYC_CAP] if c.get("complete")]
    if not cyc:
        return None, None
    rl = [int(c["reload_ms"]) for c in cyc if c.get("reload_ms") is not None]
    units = [int(c["units"]) for c in cyc if c.get("units") is not None]
    mag = [int(c["mag"]) for c in cyc if c.get("mag") is not None]
    lists = {k: v for k, v in (("units", units), ("mag", mag)) if v}
    return (lists or None), (rl or None)


def pstats_game_part(*, recorded_mode, records, subject, build):
    """One game's `pstats`. `recorded_mode` is True for a ranked 1v1 game;
    `records` the loader's records of the match; `subject` the caller's
    players.id; `build(records, subject)` the builder bound to only_met=True,
    source="self", whose `record` word says whether the subject's own record
    is "present", "purged" (past retention) or "absent"."""
    if not recorded_mode:
        return {"state": "mode"}
    answer = build(records or [], subject) or {}
    contacts = answer.get("contacts") or {}
    word = answer.get("record")
    if word == "purged":
        return {"state": "gone"}
    if word != "present":
        return {"state": "none"}
    presses = list(answer.get("presses") or ())[:PSTATS_OFF_CAP]
    off = [int(p["offset_ms"]) for p in presses]
    rx = _pstats_reaction(answer)
    cyc, rl = _pstats_cycles(answer)
    return {
        "state": "ok",
        "cut": 1 if answer.get("cut") else 0,
        "hits": _pstats_hits(contacts),
        "drawn": _pstats_int_or_none(contacts.get("listed")),
        "on": _pstats_int_or_none(contacts.get("active")),
        "off": off,
        "act": [1 if p.get("active") else 0 for p in presses],
        "mid": pstats_lower_middle(off),
        "aim": _pstats_aim(answer),
        "rx": rx,
        "cyc": cyc,
        "rl": rl,
    }


def pstats_live_id(body_id):
    """True when the body names the player by a live account's id: a
    17-digit Steam id. The body shows a deleted account by the placeholder
    the account deletion writes in place of its Steam id (main.py's
    _report_roster copies players.steam_id as stored), so any other form is
    read as a deleted account and its part carries no number."""
    s = str(body_id)
    return len(s) == 17 and all(c in "0123456789" for c in s)


def pstats_game_parts(*, order, recorded_mode, records, pid_of, seats, build, unread=None):
    """One game's `pstats` list: one part per id of `order` (the asker's
    body id first, then the other players' in the body's order), each
    `{"of": <body id>, ...}`. `pid_of` maps a body id to its players.id;
    `seats` holds the players.ids of the game's rows. A player's part is
    built from THAT player's own record (`build(records, players_id)`, the
    builder bound to only_met=True, source="self"), and it is left out (a
    state word and no number) when the game is of another mode, when the
    body shows the player as a deleted account, when the player has no row
    in the game, or when the record is absent or past retention. A player
    whose stored record lacks a key the builder indexes gets no part at all
    (no state word), and `unread` is called once with the error's class
    name; the game's other parts are built as before (RULING-16 F-E)."""
    out = []
    for body_id in order:
        head = {"of": str(body_id)}
        if not recorded_mode:
            out.append(dict(head, state="mode"))
            continue
        if not pstats_live_id(body_id):
            out.append(dict(head, state="gone"))
            continue
        pid = pid_of.get(str(body_id))
        if pid is None or str(pid) not in seats:
            out.append(dict(head, state="none"))
            continue
        try:
            part = pstats_game_part(recorded_mode=True, records=records, subject=str(pid), build=build)
        except (LookupError, TypeError, ValueError) as ex:
            if unread is not None:
                unread(type(ex).__name__)
            continue
        out.append(dict(head, **part))
    return out


def pstats_omit_form(parts):
    """A game's parts as they stand when they did not fit: each part's name
    and the word "omit"."""
    return [{"of": p["of"], "state": "omit"} for p in parts]


def attach_pstats(envelope, parts, *, max_bytes, wire_bytes):
    """Attach the parts to an envelope ALREADY FITTED without them (T10: the
    kept games are the games the body without the part keeps; this never
    drops a game). `parts` maps a kept game's match id to its list of parts.
    Every kept game first carries its omit form (each part's `of` and
    "omit"); then, newest game first (games are oldest-first), each game's
    whole list replaces it while the body stays within `max_bytes`; the
    first game whose list does not fit stops the walk, so it and every older
    game stay "omit". Replacing one dict value changes the compact dump by
    exactly the two values' sizes (both measured with the route's own
    `wire_bytes`), so the running size is exact. When not even the omit
    forms fit, the envelope goes back without the part (the client says the
    stats are not in it)."""
    games = envelope["games"]
    lists = [list(parts.get(str(g.get("match_id"))) or []) for g in games]
    envelope["pstats_v"] = PSTATS_WIRE_V
    for g, lst in zip(games, lists):
        g["pstats"] = pstats_omit_form(lst)
    size = wire_bytes(envelope)
    if size > max_bytes:
        for g in games:
            del g["pstats"]
        del envelope["pstats_v"]
        return envelope
    for g, lst in reversed(list(zip(games, lists))):
        grow = wire_bytes(lst) - wire_bytes(g["pstats"])
        if size + grow > max_bytes:
            break
        g["pstats"] = lst
        size += grow
    return envelope
