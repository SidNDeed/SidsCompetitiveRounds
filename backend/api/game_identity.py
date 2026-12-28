"""Which stored game a match report is about (GAME-IDENTITY).

A game is the room, the set of players and when it started. The order in
which a report lists the players, its round total, its series id and its
result do not take part. The 1v1, 2v2 and 1v2 settle cores and the report
window ask `recorded_game` before their first write.

A report room is "{room}_{6 digits}_r{rounds played}". In 1v1 the digits are
one number the room's master publishes for both players, or the reporting
seat's own start time (HHmmss UTC) when it published none; in 2v2 and 1v2
they are always the reporting seat's own start time.

Two reports of one room and one set of players are the same game when
  R0  two different seats sent them and each is known to be of one started
      game (its row in match_games, which a 2v2 or 1v2 report names with a
      signed id): the same row is one game, two rows are two games, whatever
      a clock says. One seat's two reports are two games when they name two
      rows and carry two room strings. Without both rows, for two 2v2 or 1v2
      reports that both name a length:
  RE  their games over (own start plus length) lie at most OVER_APART_S
      apart, and two games when they lie further apart, whatever start and
      length they carry: a seat that came back names its return as the start,
      but one moment as the game over. A stored game that was on record before
      the named game can have lasted as long as this report says is another
      game. Where a length is missing, in 1v1, and where a receipt does not
      confirm the game over (below), the times decide:
  R1  they carry the same digits, or
  R2  two different seats sent them and the two starts are at most
      NEAR_START_S apart. In 1v1 two different published numbers are two
      games; a published number and a start time are two kinds and say
      nothing, equal or not, so there the starts decide.
R1 and R2 hold only when the two times agree too: the two named starts, at
most NEAR_START_S apart for one seat (one clock) and less than OTHER_GAME_S
for two; when one report names no start, the stored row's own time and the
time of receipt, at most OTHER_GAME_S. One seat with two digit groups is two
games, and a game of which this seat has filed another report is not the one
it reports now, unless the two are over at one moment (a stored game can hang
on the row of the game before it).

A game over counts only when its receipt confirms it: at most CONFIRMED_S lie
between the two (`receipt_confirms`). Else a clock is wrong or the report is
late, and nothing in it tells which of the two. In the window of a started game
its times are not asked then, not against this seat's own reports either: the
ids and the whole room string alone tell, and a report that names no game is of
the latest one.

Which STARTED game a report is of that no stored game answers: the one it
names; or, when it names none, the latest that `latest_start` allows, unless
something on file proves that it is of another game (`game_of`).

When several stored games fit, the answer is the one under the same room
string, then the one with the named game's row, then one with the report's
own digits, then the nearest start.

A room that does not have the form above is compared as a whole string.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import text

# Above the largest difference seen between two seats' clocks for one game
# (96 s), below the shortest gap seen between two games in one room (232 s) and
# the shortest whole game seen (204 s): two games never start this near each other.
NEAR_START_S = 120
# A started game's row can be this late. Client 1.42.0 asks for it twice (20 s, a pause of 3 s, 10 s: about 35 s with
# its timers of whole seconds), and the server ends a request after 8 s: 43 s at the latest. A client before it asks
# once: 28 s.
LATE_START_S = 55
# So near to its receipt a game over is confirmed.
CONFIRMED_S = 60
# Two confirmed games over so near each other are one: above the 96 s between
# two clocks, below the 108 s that the shortest whole game (204 s) leaves of them.
# And no later game can be over so soon behind a game's end, even when that end is
# reckoned from a start LATE_START_S late: the shortest game measured took 145 s,
# less 30 = 115.
OVER_APART_S = 102
# A room name and a digit group can come back on another day.
OTHER_GAME_S = 12 * 3600
_DAY_S = 24 * 3600

_REPORT_ROOM = re.compile(r"(.+)_([0-9]{6})_r([0-9]+)", re.S)


class ReportRoom(NamedTuple):
    room: str
    token: str | None
    total: int | None


def parse(report_room) -> ReportRoom:
    """The three parts of a report room, or the whole string with no token."""
    whole = report_room or ""
    m = _REPORT_ROOM.fullmatch(whole)
    return ReportRoom(m[1], m[2], int(m[3])) if m else ReportRoom(whole, None, None)


def as_utc(at):
    """A start stamp in UTC; one sent without a zone is UTC. A stamp whose UTC
    time has no date (years 1 and 9999) is no start."""
    if at is None or at.tzinfo is None:
        return at if at is None else at.replace(tzinfo=timezone.utc)
    try:
        return at.astimezone(timezone.utc)
    except OverflowError:
        return None


def _clock(token):
    """The second of the day a token names, None when it names none."""
    h, m, s = int(token[:2]), int(token[2:4]), int(token[4:])
    return h * 3600 + m * 60 + s if h < 24 and m < 60 and s < 60 else None


def _hms(at):
    return at.strftime("%H%M%S")


def _apart(a, b) -> float:
    return abs((a - b).total_seconds())


def _clocks_apart(token, other_token) -> float:
    """Seconds between two times of the day, the short way round midnight; a
    whole day when one token names none."""
    a, b = _clock(token), _clock(other_token)
    if a is None or b is None:
        return _DAY_S
    apart = abs(a - b)
    return min(apart, _DAY_S - apart)


def _near_start(mode, token, started_at, other_token, other_started) -> bool:
    if mode != "1v1":
        return _clocks_apart(token, other_token) <= NEAR_START_S
    if started_at is None or other_started is None:
        return False
    if token != _hms(started_at) and other_token != _hms(other_started):
        return False
    return _apart(started_at, other_started) <= NEAR_START_S


def _times_agree(started_at, other_started, same_seat, received, other_ended) -> bool:
    if started_at is not None and other_started is not None:
        apart = _apart(started_at, other_started)
        return apart <= NEAR_START_S if same_seat else apart < OTHER_GAME_S
    if received is None or other_ended is None:
        return True
    return _apart(as_utc(received), as_utc(other_ended)) <= OTHER_GAME_S


def same_game(mode, report_room, started_at, reporter, other_room, other_started, other_reporter, *,
              received=None, other_ended=None, game=None, other_game=None, game_started=None, length=0,
              overs=None) -> bool:
    """R0, else RE, else R1 or R2, for two reports that name the same set of players.
    `overs` is how many seconds the two games over lie apart, None when one of them is not known.
    `received` is when this report is judged, `other_ended` the stored row's
    own time; `game` and `other_game` are the started games' ids, None when
    not known, `game_started` is when the server recorded `game`'s start, and
    `length` is how many seconds this report says that `game` lasted."""
    one, two = parse(report_room), parse(other_room)
    if one.token is None or two.token is None:
        return one == two
    if one.room != two.room:
        return False
    same_seat = reporter is not None and str(reporter) == str(other_reporter)
    if game is not None and other_game is not None and not same_seat:
        return str(game) == str(other_game)
    if same_seat and one != two and None not in (game, other_game) and str(game) != str(other_game):
        return False   # whatever the seat's clock said; the same room string is the same report
    # Both times are the server's own: the stored game was on record before the named one can have been over.
    before = game_started is not None and other_ended is not None and as_utc(other_ended) < as_utc(
        game_started) + timedelta(seconds=max(0, length - LATE_START_S))
    if overs is not None and one != two:   # one whole string is one report: the unique key takes no second one
        return overs <= OVER_APART_S and not before
    if before and other_game is None and one != two:
        return False
    started_at, other_started = as_utc(started_at), as_utc(other_started)
    if not _times_agree(started_at, other_started, same_seat, received, other_ended):
        # A report without a start whose whole room string is stored is the
        # stored report sent again: the unique key takes no second one.
        return one == two and (started_at is None or other_started is None)
    if one.token == two.token:
        if mode != "1v1" or started_at is None or other_started is None:
            return True
        # One of the two can be a published number that happens to be the
        # other report's start time.
        own, other_own = one.token == _hms(started_at), two.token == _hms(other_started)
        return own == other_own or _apart(started_at, other_started) <= NEAR_START_S
    if same_seat or reporter is None or other_reporter is None:
        return False
    return _near_start(mode, one.token, started_at, two.token, other_started)


def _length(report):
    """The length a report names, None when it names none."""
    return None if report.match_duration is None else min(report.match_duration, OTHER_GAME_S)


def start_of(started_at, report_room, received):
    """When a 2v2 or 1v2 game began by its reporter's clock: the start it names,
    or without one the digits of its report room, on the last day that puts them
    at most NEAR_START_S after `received` (its receipt, or any time in the day
    after it). None when it names neither."""
    own, token = as_utc(started_at), parse(report_room).token
    second = None if token is None else _clock(token)
    if own is not None or second is None or received is None:
        return own
    limit = as_utc(received) + timedelta(seconds=NEAR_START_S)
    at = limit.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(seconds=second)
    return at if at <= limit else at - timedelta(days=1)


def own_start(report, received):
    """start_of a report. Its digits count only beside a length, which every
    client's report names: v1.41.0's 1v2 report has no start field."""
    if report.started_at is None and report.match_duration is None:
        return None
    return start_of(report.started_at, report.photon_room_id, received)


def receipt_confirms(report, received):
    """Whether a report was received at most CONFIRMED_S from the game over it
    names, its start plus its length: one moment for every seat. Else its clock
    is wrong or it is late, and its times prove nothing about any game. None
    when it names no start or no length."""
    own, length = own_start(report, received), _length(report)
    if own is None or not length:
        return None
    return abs((as_utc(received) - own).total_seconds() - length) <= CONFIRMED_S


def latest_start(report, received):
    """(time, seconds): the report's game had started by that time plus the
    seconds. From its own start; without one, from its length, because the
    game was over when the report was received. (None, 0) when it names
    neither, or when its receipt does not confirm its times."""
    if receipt_confirms(report, received) is False:
        return None, 0
    own = own_start(report, received)
    if own is not None:
        return own, NEAR_START_S
    if report.match_duration is None:
        return None, 0
    return received, NEAR_START_S - min(report.match_duration, OTHER_GAME_S)


class _Filed(NamedTuple):
    """What the server keeps of a report: the times it names."""
    photon_room_id: str
    started_at: datetime | None
    match_duration: int | None


def _filed(row):
    """A report's times as the journal holds them: `room`, `began` and `lasted` of its payload."""
    return _Filed(row["room"], datetime.fromisoformat(row["began"]) if row["began"] else None,
                  int(row["lasted"]) if row["lasted"] else None)


def _game_over(report, received, now, unproven=False):
    """The game over a report names, in seconds from `now` (so that no stamp is
    moved out of its range). None unless its receipt confirms it, or `unproven`
    asks for what the report says."""
    confirmed = receipt_confirms(report, received)
    if confirmed is None or not (confirmed or unproven):
        return None
    return (own_start(report, received) - now).total_seconds() + _length(report)


def _told(row):
    """The report that a stored 2v2 or 1v2 row was made from, and when the row was made."""
    return _Filed(row["photon_room_id"], row["started_at"], row["lasted"]), row["ended_at"]


async def shows_its_game(db, report, row, named, received) -> bool:
    """Whether this report shows by itself that the stored `row` is its game. An
    answer names a row only then: the client drops a report on any 2xx, and its
    player is shown the result of the row. `made` is the journal row of the
    report that the row was made from. In this order:
      - this report names one started game by its valid id (`named`), and `made`
        is filed under another one and tells it (tells_its_game): two games, unless
        the two have one whole room string and one length;
      - each game over is confirmed by the receipt of its report: one game when
        they lie at most OVER_APART_S apart. Further apart, an id that both name
        is left over from the game before, and a room string that both have came
        back with a clock that was set;
      - it has the row's whole room string, and nothing above speaks against it:
        the same report sent again, or another seat whose clock agrees to the
        second;
      - it names the started game that `made` tells. An id which `made` only got
        from the window it fell to says nothing. When both say a game over,
        confirmed or not, these lie no further apart than that, or this report
        came so soon behind the end of that game, by the server's clock, that no
        later one can be over: its start on record plus the length `made` names.
    A fast clock and a slow delivery can look like another game, so this decides
    an answer only, never that a game is stored. `received` is this report's
    receipt."""
    whole, now, made, tells = (report.photon_room_id or "")[:64], as_utc(received), None, False
    if None not in (named, row["game_id"]):
        made = (await db.execute(text(
            "SELECT j.payload ->> 'photon_room_id' AS room, j.payload ->> 'started_at' AS began,"
            "       j.payload ->> 'match_duration' AS lasted, j.payload ->> 'game_id' AS named, j.received_at,"
            "       g.started_at AS game_started"
            "  FROM match_report_journal j LEFT JOIN match_games g ON g.id = j.game_id"
            " WHERE j.room_name = CAST(:room AS varchar) AND j.game_id = CAST(:g AS uuid) AND j.state = 'settled'"),
            {"room": parse(whole).room, "g": str(row["game_id"])})).mappings().first()
        tells = made is not None and tells_its_game(made, row["game_id"])
        if tells and str(named) != str(row["game_id"]) and (
                (made["room"] or "")[:64], _filed(made).match_duration) != (whole, report.match_duration):
            return False
    times, at = _told(row) if made is None else (_filed(made), made["received_at"])   # a row can be made long after
    here, there = _game_over(report, now, now), _game_over(times, at, now)
    if None not in (here, there):
        return abs(here - there) <= OVER_APART_S
    if row["photon_room_id"] == whole:
        return True
    if not tells or str(named) != str(row["game_id"]):
        return False
    here, there = _game_over(report, now, now, True), _game_over(times, at, now, True)
    if None in (here, there) or abs(here - there) <= OVER_APART_S:
        return True
    began = as_utc(made["game_started"])
    return began is not None and (now - began).total_seconds() - _length(times) <= OVER_APART_S


def is_shown_of(report, received, started, next_start) -> bool:
    """Whether a report, whatever game it names, is shown to be of the game that
    began at `started`: its receipt confirms its game over, and that lies more
    than OVER_APART_S behind this start, for the game before was over in front
    of it, and not more than that behind the start of the next game (None: there
    is no next one on record)."""
    def behind(start):
        return None if start is None else _game_over(report, received, as_utc(start))
    own, other = behind(started), behind(next_start)
    return own is not None and own > OVER_APART_S and (other is None or other <= OVER_APART_S)


def tells_its_game(filed, game) -> bool:
    """Whether a report that was filed under the started game `game` shows by
    itself that it is of it: it names that game, or its receipt confirms a game
    over more than NEAR_START_S behind that game's start, which no earlier game
    has. A report that is there only because nothing spoke against it tells
    nothing of what else its seat reports. `filed` is its journal row: the
    times, `named` (the id it names), `received_at` and `game_started`."""
    if str(filed["named"]) == str(game):
        return True
    if not filed["room"] or filed["game_started"] is None:
        return False
    over = _game_over(_filed(filed), filed["received_at"], as_utc(filed["game_started"]))
    return over is not None and over > NEAR_START_S


async def game_of(db, report, game, received):
    """(id, sure): the started game that a report is of which names none and was
    taken for one of `game`: that id, the id of an earlier game of the same
    series and room, or None when no started game is its own. `sure` is
    whether a game before it is ruled out too: only then can the report alone
    give a result to a game whose window ran out empty.

    The report stays with `game` unless it is PROVED to be of another one.
    Each proof holds for two clocks up to NEAR_START_S apart and a start row up
    to LATE_START_S late, and none needs to know how long the cards were picked.
    The first two ask only games over that their receipts confirm:
      - the game has a result, and that report's game over and this one's lie
        further apart. (Start plus length: one moment for every seat, also
        for one that came back, whose start is its return.)
      - this report's game over lies behind the start of the next game.
      - this report lasted longer than the server has known the game.
    What nothing proves stays where it was: a wrong guess here would store a
    game with another game's result."""
    now, length = as_utc(received), _length(report)
    if receipt_confirms(report, received) is None:
        return game, False
    end = _game_over(report, received, now)
    games = (await db.execute(text(
        "SELECT b.id, b.started_at, j.payload ->> 'photon_room_id' AS room, j.payload ->> 'started_at' AS began,"
        "       j.payload ->> 'match_duration' AS lasted, j.received_at"
        "  FROM match_games g JOIN match_games b ON b.series_id = g.series_id AND b.room_name = g.room_name"
        "       AND b.mode = g.mode"
        "  LEFT JOIN match_report_journal j ON j.room_name = b.room_name AND j.game_id = b.id AND j.state = 'settled'"
        " WHERE g.id = CAST(:g AS uuid) ORDER BY b.seq"), {"g": str(game)})).mappings().all()
    ids = [str(g["id"]) for g in games]
    starts = [(as_utc(g["started_at"]) - now).total_seconds() for g in games]
    if str(game) not in ids or report.started_at is None and starts[ids.index(str(game))] < -OTHER_GAME_S:
        return game, False   # its row went meanwhile, or digits alone do not tell the day
    overs = [_game_over(_filed(g), g["received_at"], now) if g["room"] else None for g in games]

    def another(at):
        """Whether the report is proved to be of another game than the one at `at`."""
        return (end is not None and (overs[at] is not None and abs(end - overs[at]) > NEAR_START_S
                                     or at + 1 < len(games) and end > starts[at + 1] + NEAR_START_S)
                or -starts[at] < length - LATE_START_S)
    for at in range(ids.index(str(game)), -1, -1):
        if not another(at):
            # A game over so far behind this game's start is of no game before it, with a row or without. A start
            # would not tell: that of a seat which came back is its return.
            return games[at]["id"], end is not None and end > starts[at] + OVER_APART_S
    return None, True


# The games that can be the reported one: a superset by room or start, with
# the exact set of players. `same_game` decides. A game has 1 to 9 rounds (a
# side has at most 5 and there is no draw), so one token has nine room strings.
_CANDIDATES = {
    "1v1": """
        SELECT id, series_id, photon_room_id, started_at, ended_at, clock_timestamp() AS received,
               NULL AS game_id, reported_by, winner_id,
               player1_id, player2_id, p1_rounds_won, p2_rounds_won
          FROM matches
         WHERE player1_id = ANY(CAST(:who AS uuid[])) AND player2_id = ANY(CAST(:who AS uuid[]))
           AND (photon_room_id = ANY(CAST(:rooms AS varchar[]))
                OR started_at BETWEEN CAST(:started AS timestamptz) - make_interval(secs => CAST(:near AS integer))
                                  AND CAST(:started AS timestamptz) + make_interval(secs => CAST(:near AS integer)))
         ORDER BY ended_at, id""",
    "team": """
        SELECT id, series_id, photon_room_id, started_at, ended_at, clock_timestamp() AS received,
               (SELECT j.game_id FROM match_report_journal j
                 WHERE j.room_name = CAST(:room AS varchar) AND j.state = 'settled'
                   AND LEFT(j.payload ->> 'photon_room_id', 64) = team_matches.photon_room_id
                 LIMIT 1) AS game_id, reported_by, winner_team,
               t1a_id, t1b_id, t2a_id, t2b_id, t1_rounds_won, t2_rounds_won
               , duration_seconds AS lasted
          FROM team_matches
         WHERE (photon_room_id = ANY(CAST(:rooms AS varchar[]))
                OR series_id = CAST(:sid AS uuid)
                OR series_id = ANY(ARRAY(SELECT s.id FROM team_series s
                                          WHERE s.photon_room_id = CAST(:room AS varchar))))
           AND ARRAY[t1a_id, t1b_id, t2a_id, t2b_id] @> CAST(:who AS uuid[])
           AND ARRAY[t1a_id, t1b_id, t2a_id, t2b_id] <@ CAST(:who AS uuid[])
         ORDER BY ended_at, id""",
    "ovt": """
        SELECT id, series_id, photon_room_id, started_at, ended_at, clock_timestamp() AS received,
               (SELECT j.game_id FROM match_report_journal j
                 WHERE j.room_name = CAST(:room AS varchar) AND j.state = 'settled'
                   AND LEFT(j.payload ->> 'photon_room_id', 64) = ovt_matches.photon_room_id
                 LIMIT 1) AS game_id, reported_by, winner_side,
               solo_id, duo_a_id, duo_b_id, solo_rounds_won, duo_rounds_won
               , duration_seconds AS lasted
          FROM ovt_matches
         WHERE (photon_room_id = ANY(CAST(:rooms AS varchar[]))
                OR series_id = CAST(:sid AS uuid)
                OR series_id = ANY(ARRAY(SELECT s.id FROM ovt_series s
                                          WHERE s.photon_room_id = CAST(:room AS varchar))))
           AND ARRAY[solo_id, duo_a_id, duo_b_id] @> CAST(:who AS uuid[])
           AND ARRAY[solo_id, duo_a_id, duo_b_id] <@ CAST(:who AS uuid[])
         ORDER BY ended_at, id""",
}


async def recorded_game(db, mode, report, player_ids, *, at_key=False, game=None, window=False, stores=False,
                        unproven=False, received=None):
    """The stored row of the game this report is about, or None.

    `player_ids` maps the Steam id of every player the report names to the
    player's id. `game` is the started game of this series and room that the
    report itself names with a valid signature. With `at_key` a
    row stored under the report's exact room string is the answer too,
    whatever its start: the caller has met the unique constraint on that
    string. A game that this seat has told in another report (tells_its_game) is
    the answer only when the stored game and this one are over at one moment. In
    the `window` of a started game, which answers when nothing is found here,
    times that a receipt does not confirm are not asked: the ids tell, or the
    whole room string. `unproven` compares the games over as the two reports say
    them, whenever they were received: what it finds alone can be another game's
    from a wrong clock, so it ends a report and is never an answer. `received` is
    when a report that waited came: its times are asked by that receipt.
    When times told a 2v2 or 1v2 report's game, note_clocks says so: with an
    answer, and without one when the caller `stores` the report now. It reads
    only and takes no lock; the caller holds the lock that keeps reports of one
    game in turn.
    """
    whole = (report.photon_room_id or "")[:64]
    mine = parse(whole)
    rooms = {whole}
    if mine.token is not None:
        rooms.update("%s_%s_r%d" % (mine.room, mine.token, n) for n in range(1, 10))
    binds = {"who": [str(p) for p in player_ids.values()], "rooms": sorted(rooms)}
    if mode == "1v1":
        binds.update(started=as_utc(report.started_at), near=NEAR_START_S)
    else:
        binds.update(sid=str(report.series_id), room=mine.room)
    rows = (await db.execute(text(_CANDIDATES[mode]), binds)).mappings().all()
    if at_key:
        for row in rows:
            if row["photon_room_id"] == whole:
                return row
    game_started = None
    if game is not None and rows:
        game_started = (await db.execute(text("SELECT started_at FROM match_games WHERE id = CAST(:g AS uuid)"),
                                         {"g": str(game)})).scalar()
    reporter, own = player_ids.get(report.reported_by_steam_id), as_utc(report.started_at)
    known = {str(r["game_id"]): r["received"] for r in rows if r["game_id"] is not None}
    filed = [] if not known or reporter is None else (await db.execute(text(
        "SELECT j.game_id, j.payload ->> 'photon_room_id' AS room, j.payload ->> 'started_at' AS began,"
        "       j.payload ->> 'match_duration' AS lasted, j.payload ->> 'game_id' AS named, j.received_at,"
        "       g.started_at AS game_started"
        "  FROM match_report_journal j LEFT JOIN match_games g ON g.id = j.game_id"
        " WHERE j.room_name = CAST(:room AS varchar)"
        "   AND j.reporter_id = CAST(:pid AS uuid) AND j.game_id = ANY(CAST(:games AS uuid[]))"),
        {"room": mine.room, "pid": str(reporter), "games": sorted(known)})).mappings().all()
    now = as_utc(received or rows[0]["received"]) if rows else None
    end = _game_over(report, now, now, unproven) if rows and mode != "1v1" else None

    def overs(row):
        """Seconds between the stored game's end and this report's, None when one of them is not known."""
        stored = None if end is None else _game_over(*_told(row), now, unproven)
        return None if stored is None else abs(end - stored)

    def asked(row):
        """Whether times may tell here that the row is this report's game, or need not."""
        return (not window or row["photon_room_id"] == whole or None not in (game, row["game_id"])
                or receipt_confirms(report, now) is not False and receipt_confirms(*_told(row)) is not False)
    others = {str(f["game_id"]) for f in filed if tells_its_game(f, f["game_id"]) and not same_game(
        mode, whole, report.started_at, reporter, f["room"],
        datetime.fromisoformat(f["began"]) if f["began"] else None, reporter,
        received=known[str(f["game_id"])], other_ended=f["received_at"])}
    ends = {r["id"]: overs(r) for r in rows}
    same = [r for r in rows if (str(r["game_id"]) not in others
                                or ends[r["id"]] is not None and ends[r["id"]] <= OVER_APART_S)
            and asked(r) and same_game(
        mode, whole, report.started_at, reporter, r["photon_room_id"], r["started_at"], r["reported_by"],
        received=r["received"], other_ended=r["ended_at"], game=game, other_game=r["game_id"],
        game_started=game_started, length=_length(report) or 0, overs=ends[r["id"]])]

    def rank(row):
        """The same room string, the named game's row, this report's own digits, the nearest start."""
        token, began = parse(row["photon_room_id"]).token, as_utc(row["started_at"])
        apart = _clocks_apart(mine.token, token) if own is None or began is None else _apart(own, began)
        return (row["photon_room_id"] != whole, game is None or str(row["game_id"]) != str(game),
                token != mine.token, apart)
    if mine.token is not None:   # without one, only the same whole string fits
        same.sort(key=rank)
    by_times = [] if mode == "1v1" or game is not None else [
        r for r in (same[:1] or (rows if stores else [])) if r["photon_room_id"] != whole and asked(r)]
    if by_times:
        note_clocks(mode, mine.room, None if unproven else bool(same), (report, now), _told(min(
            by_times, key=lambda r: _DAY_S if ends[r["id"]] is None else ends[r["id"]])))
    return same[0] if same else None


def note_clocks(mode, room, answered, here, there):
    """One log line when a report without a game id was told from a stored game,
    or found to be of it, by the times of the two: so each such game can be
    counted, and one stored a second time be found. `answered` is None when that
    is no answer and stores nothing by itself. `here` is this report and its
    receipt, `there` the stored one and its own. It names no player."""
    def times(report, received):
        began, length = own_start(report, received), _length(report)
        start = "-" if began is None else began.isoformat()
        if began is None or not length:
            return "start=%s over=- receipt=-" % start
        return "start=%s over=start+%ds receipt=over%+ds" % (
            start, length, (as_utc(received) - began).total_seconds() - length)
    print("[GAME-CLOCK] mode=%s room=%s %s; this report: %s; the stored game: %s" % (
        mode, room, {True: "answered with a stored game", False: "taken as another game than the stored one",
                     None: "put at a stored game by its times"}[answered],
        times(*here), times(*there)))


def _sides(mode, row, report, player_ids):
    """((side, rounds), (side, rounds)) of the stored row and of the report,
    a side being the set of its players."""
    if mode == "1v1":
        listed = ((report.player1,), report.p1_rounds_won), ((report.player2,), report.p2_rounds_won)
        stored = ("player1_id",), "p1_rounds_won", ("player2_id",), "p2_rounds_won"
    elif mode == "team":
        listed = ((report.t1a, report.t1b), report.t1_rounds_won), ((report.t2a, report.t2b), report.t2_rounds_won)
        stored = ("t1a_id", "t1b_id"), "t1_rounds_won", ("t2a_id", "t2b_id"), "t2_rounds_won"
    else:
        listed = ((report.solo,), report.solo_rounds_won), ((report.duo_a, report.duo_b), report.duo_rounds_won)
        stored = ("solo_id",), "solo_rounds_won", ("duo_a_id", "duo_b_id"), "duo_rounds_won"
    a, a_rounds, b, b_rounds = stored
    return ([(frozenset(str(row[c]) for c in a), row[a_rounds]), (frozenset(str(row[c]) for c in b), row[b_rounds])],
            [(frozenset(str(player_ids.get(p.steam_id)) for p in side), rounds) for side, rounds in listed])


def note_second_account(mode, row, report, player_ids):
    """One log line when a second report of a stored game names another score
    or other sides. The stored result stands."""
    stored, listed = _sides(mode, row, report, player_ids)
    if dict(stored) == dict(listed):
        return None
    if {side for side, _ in stored} == {side for side, _ in listed} and stored[0][0] != listed[0][0]:
        listed.reverse()
    line = "[GAME-ID] second account differs: mode=%s match=%s stored=%d-%d reported=%d-%d" % (
        mode, row["id"], stored[0][1], stored[1][1], listed[0][1], listed[1][1])
    if stored[0][0] != listed[0][0]:
        line += " with a different solo seat" if mode == "ovt" else " with other sides"
    print(line)
    return line
