"""What the other player's game counted about a player whose own game sent
nothing (R-009, migration 449).

A 1v1 match report may carry five `seen_*` values: the reporter's game counted
the OTHER player's shots, hits, blocks and absorbed shots while the game ran.
They are stored on that other player's side of the match row and shown in the
session report only, as counted by the other player's game.

They are one player's statement about another. Nothing else reads them: no
lifetime total, no compare, no leaderboard, no achievement, no check and no
finding (test_seen_play.py names the files and holds them to it).

STORED. `shots`, `hits`, `used` and `ok` are whole numbers or NULL; `about` is
true when the block count can hold blocks the player did not press. A counter
that never ran is NULL, never 0. When none of the four counts says anything
(each absent or 0) the whole side stays NULL.

ANSWERED by GET /api/v1/report?stats=1 only, as game["seen"]: a list with one
part per player who has such values and whose own four counters of that game
are all NULL. A game without such a player has no `seen` key.
  {"id", "state": "seen", "shots", "hits", "used", "ok", "about"}
A value that is NULL has no key. {"id", "state": "omit"} says the part did not
fit under the body's bound. The values never enter `totals`.

This module has no import and runs no statement, and gives every name of its
own a prefix: the route manifest folds a module's names into the fingerprint
of each route that reaches the same name.
"""

# (column suffix, request field, key in the answer)
SEENPLAY_COUNTS = (
    ("seen_bullets_fired", "seen_bullets_fired", "shots"),
    ("seen_bullets_hit", "seen_bullets_hit", "hits"),
    ("seen_blocks_activated", "seen_blocks_activated", "used"),
    ("seen_blocks_successful", "seen_blocks_successful", "ok"),
)
SEENPLAY_ABOUT = "seen_blocks_about"      # the column suffix and the request field
SEENPLAY_OWN = ("bullets_fired", "bullets_hit", "blocks_activated", "blocks_successful")


def seenplay_columns(report, reporter_is_p1):
    """The ten seen columns of one match row. The reporter speaks about the
    other player, so the values go to the side that did not report; the
    reporter's own side is always NULL."""
    about_seat = "p2" if reporter_is_p1 else "p1"
    out = {f"{seat}_{column}": None for seat in ("p1", "p2")
           for column in [c for c, _f, _k in SEENPLAY_COUNTS] + [SEENPLAY_ABOUT]}
    if not any(getattr(report, field) for _c, field, _k in SEENPLAY_COUNTS):
        return out
    for column, field, _k in SEENPLAY_COUNTS:
        out[f"{about_seat}_{column}"] = getattr(report, field)
    if report.seen_blocks_activated is not None:      # `about` speaks of that count
        out[f"{about_seat}_{SEENPLAY_ABOUT}"] = getattr(report, SEENPLAY_ABOUT)
    return out


def seenplay_of_row(row):
    """{players.id: the part's values} of one loaded match row, for each
    player whose own four counters are all NULL and who has a seen value."""
    out = {}
    for seat, pid in (("p1", row["player1_id"]), ("p2", row["player2_id"])):
        if any(row.get(f"{seat}_{own}") is not None for own in SEENPLAY_OWN):
            continue
        vals = {key: int(row.get(f"{seat}_{column}")) for column, _f, key in SEENPLAY_COUNTS
                if row.get(f"{seat}_{column}") is not None}
        if not vals:
            continue
        if row.get(f"{seat}_{SEENPLAY_ABOUT}") is not None:
            vals["about"] = bool(row.get(f"{seat}_{SEENPLAY_ABOUT}"))
        out[str(pid)] = vals
    return out


def seenplay_parts(shown, game, *, reader, cpid, live):
    """The `seen` list of one game of the body. `shown` is the body's game
    object, `game` the loaded one. The asker's body id and players.id are
    known; the other name belongs to the other side. A deleted account gets no
    part (`live` tells one from a live id)."""
    seen = game.get("seen") or {}
    pids = [str(s["pid"]) for s in game.get("slots") or () if s.get("pid") is not None]
    names = list(shown.get("scores") or {})
    if not seen or len(pids) != 2 or len(names) != 2 or str(reader) not in names or str(cpid) not in pids:
        return []
    other = next(n for n in names if n != str(reader))
    theirs = next(p for p in pids if p != str(cpid))
    return [{"id": name, "state": "seen", **seen[pid]}
            for name, pid in ((str(reader), str(cpid)), (other, theirs)) if pid in seen and live(name)]


def seenplay_block_words(shown, parts):
    """The game's `blk` list with the word "nomod" on each missing part of a
    player who has a seen part, or None when nothing changes. A part that
    itself shows the player had the mod in this game is left as it is: it has
    a measured value of one of the player's own records, or a word that rests
    on such a record or on a known build (lost, old, gone)."""
    ids = {p["id"] for p in parts}
    old = shown.get("blk")
    if not isinstance(old, list):
        return None

    def had_mod(b):
        return (any(b.get(k) in ("ok", "none") for k in ("hit_state", "ref_state", "echo_state"))
                or any(b.get(k) in ("lost", "old", "gone") for k in ("why", "hit_why", "ref_why", "echo_why")))

    new = [{**b, "why": "nomod"} if b.get("id") in ids and b.get("state") == "missing"
           and not had_mod(b) else b for b in old]
    return new if new != old else None


def seenplay_attach(envelope, games, reader, cpid, *, live, max_bytes, wire_bytes):
    """The route's last step with stats=1: the seen parts on an envelope that
    is already fitted and already holds its other parts. No game is dropped.
    Every game with parts first gets its omit form; when not even those fit,
    the envelope goes back as it came. Then, newest game first (games are
    oldest first), the omit form is replaced by the parts; the first game that
    does not fit ends the walk. Replacing a value changes the compact text by
    the two values' sizes, so the running size is exact."""
    by_id = {str(g["id"]): g for g in games}
    todo = []
    for shown in envelope["games"]:
        parts = seenplay_parts(shown, by_id.get(str(shown["match_id"])) or {},
                               reader=reader, cpid=cpid, live=live)
        if parts:
            todo.append((shown, parts))
    if not todo:
        return envelope
    for shown, parts in todo:
        shown["seen"] = [{"id": p["id"], "state": "omit"} for p in parts]
    size = wire_bytes(envelope)
    if size > max_bytes:
        for shown, _parts in todo:
            del shown["seen"]
        return envelope
    for shown, parts in reversed(todo):
        new = {"seen": parts}
        words = seenplay_block_words(shown, parts)
        if words is not None:
            new["blk"] = words
        grow = sum(wire_bytes(new[k]) - wire_bytes(shown[k]) for k in new)
        if size + grow > max_bytes:
            break
        shown.update(new)
        size += grow
    return envelope
