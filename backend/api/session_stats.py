"""The Session report's "Your play" part (SESSION-STATS-1): pure reshaping.

GET /api/v1/report?stats=1 carries, on each game object, the caller's own
measured numbers of that game in one flat key `pstats` (no nested arrays,
every list bounded by its record limit). This module turns the one reader's
answer (combat_player_events.player_block_aim, REPORT-LEAD-1's R17, with
only_met=True and source="self") into that key, decides what is not there
(the state words) and attaches the parts under the envelope's bound.

It imports nothing at all: the route hands it the answers and its own wire
measure (a first-party module's import line is folded by name into every
route fingerprint that reaches the same name, so a module with no imports
moves no other route). Every number is the caller's own record of the
game; nothing here reads another player's copy.

State words, decided per game in this order (the client shows the words):
  "mode"  the game is not a ranked 1v1, the only mode that records this;
  "none"  a ranked 1v1 with no record of the caller's own game;
  "gone"  the record's lists are past their retention (`hits`, the shot
          count, only when the reader still gives it);
  "ok"    the bar and the tiles; `cut` 1 when the record cut presses or
          contacts at its limits;
  "omit"  the part did not fit under the body's bound (attach_pstats(), below).
"""

PSTATS_WIRE_V = 1

PSTATS_OFF_CAP = 64        # presses that met a shot (b5_s carries 80, the builder answers 64)
PSTATS_RX_CAP = 48         # reaction rows (rx_s)
PSTATS_CYC_CAP = 160       # cycles
PSTATS_AIM_BINS = 16       # combat_measures AIM_EDGES

PSTATS_OMIT = {"state": "omit"}


def pstats_lower_middle(values):
    """The lower middle of `values`: always an observed value; None when empty."""
    xs = sorted(int(v) for v in values)
    if not xs:
        return None
    return xs[(len(xs) - 1) // 2]


def _pstats_int_or_none(v):
    return None if v is None else int(v)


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
    cyc = [c for c in (answer.get("cycles") or ())[:PSTATS_CYC_CAP] if c.get("complete")]
    if not cyc:
        return None, None
    rl = [int(c["reload_ms"]) for c in cyc if c.get("reload_ms") is not None]
    return ({"units": [int(c.get("units") or 0) for c in cyc],
             "mag": [int(c.get("mag") or 0) for c in cyc]},
            rl or None)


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
        part = {"state": "gone"}
        if contacts.get("total") is not None:
            part["hits"] = int(contacts["total"])
        return part
    if word != "present":
        return {"state": "none"}
    presses = list(answer.get("presses") or ())[:PSTATS_OFF_CAP]
    off = [int(p["offset_ms"]) for p in presses]
    rx = _pstats_reaction(answer)
    cyc, rl = _pstats_cycles(answer)
    return {
        "state": "ok",
        "cut": 1 if answer.get("cut") else 0,
        "hits": _pstats_int_or_none(contacts.get("total")),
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


def attach_pstats(envelope, parts, owner, *, max_bytes, wire_bytes):
    """Attach the parts to an envelope ALREADY FITTED without them (T10: the
    kept games are the games the body without the part keeps; this never
    drops a game). Every kept game first carries {"state": "omit"}; then,
    newest game first (games are oldest-first), each game's own part replaces
    it while the body stays within `max_bytes`; the first part that does not
    fit stops the walk, so it and every older game stay "omit". Replacing one
    dict value changes the compact dump by exactly the two values' sizes (both
    measured with the route's own `wire_bytes`), so the running size is
    exact. When not even the omit form fits, the envelope goes back without
    the part (the client says the stats are not in it)."""
    games = envelope["games"]
    envelope["pstats_v"] = PSTATS_WIRE_V
    envelope["pstats_of"] = str(owner)
    for g in games:
        g["pstats"] = dict(PSTATS_OMIT)
    size = wire_bytes(envelope)
    if size > max_bytes:
        for g in games:
            del g["pstats"]
        del envelope["pstats_v"], envelope["pstats_of"]
        return envelope
    omit_bytes = wire_bytes(PSTATS_OMIT)
    for g in reversed(games):
        part = parts.get(str(g.get("match_id")))
        if part is None:
            continue
        grow = wire_bytes(part) - omit_bytes
        if size + grow > max_bytes:
            break
        g["pstats"] = part
        size += grow
    return envelope
